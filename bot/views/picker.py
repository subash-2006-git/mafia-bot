"""A grid of player buttons with a confirm step, shown only to whoever asked."""

import asyncio
from typing import Awaitable, Callable

import discord

from bot.engine import GameError, Phase
from bot.views.common import SafeView

OVER = "That part of the game is over."


class Picker(SafeView):
    """Pick, then Confirm or Back. Nothing counts until Confirm."""

    def __init__(self, choices: list[tuple[int, str]], *, prompt: str,
                 question: Callable[[str], str], commit: Callable[[int | None], str],
                 refusal: Callable[[], str | None], skip: bool = False,
                 after: Callable[[int | None], Awaitable[None]] | None = None) -> None:
        super().__init__(timeout=None)
        self.choices = choices
        self.prompt = prompt
        self.question = question
        self.commit = commit
        self.refusal = refusal
        self.after = after
        self.skip = skip
        self.message = None  # set once sent, so it can be closed when time runs out
        self._show_grid()

    def _button(self, label: str, style: discord.ButtonStyle, row: int, action,
                emoji: str | None = None) -> None:
        button = discord.ui.Button(label=label[:80], style=style, row=row, emoji=emoji)
        button.callback = action
        self.add_item(button)

    def _show_grid(self) -> None:
        self.clear_items()
        entries = [(choice, name, None) for choice, name in self.choices]
        if self.skip:
            entries.append((None, "Skip", "⏭️"))
        # Discord allows five rows of five; three to a row reads best.
        per_row = 3 if len(entries) <= 15 else 4 if len(entries) <= 20 else 5
        for index, (choice, name, emoji) in enumerate(entries):
            self._button(name, discord.ButtonStyle.secondary, index // per_row,
                         self._picking(choice, name), emoji)

    def _picking(self, choice: int | None, name: str):
        async def pick(interaction: discord.Interaction) -> None:
            if await self._refused(interaction):
                return
            self.clear_items()
            self._button("Confirm", discord.ButtonStyle.success, 0,
                         self._confirming(choice), "✅")
            self._button("Back", discord.ButtonStyle.secondary, 0, self.back, "↩️")
            text = ("Skip this vote?" if choice is None
                    else self.question(discord.utils.escape_markdown(name)))
            await interaction.response.edit_message(content=text, view=self)
        return pick

    def _confirming(self, choice: int | None):
        async def confirm(interaction: discord.Interaction) -> None:
            if await self._refused(interaction):
                return
            try:
                text = self.commit(choice)
            except GameError as error:
                text, self.after = str(error), None
            self.stop()
            await interaction.response.edit_message(content=text, view=None)
            if self.after is not None:
                await self.after(choice)
        return confirm

    async def back(self, interaction: discord.Interaction) -> None:
        if await self._refused(interaction):
            return
        self._show_grid()
        await interaction.response.edit_message(content=self.prompt, view=self)

    async def _refused(self, interaction: discord.Interaction) -> bool:
        refusal = self.refusal()
        if refusal:
            self.stop()
            await interaction.response.edit_message(content=refusal, view=None)
        return refusal is not None

    async def expire(self) -> None:
        """Take the buttons away from someone who never confirmed."""
        if self.is_finished():
            return
        self.stop()
        if self.message is not None:
            try:
                await self.message.edit(content="⌛ Time's up.", view=None)
            except discord.HTTPException:
                pass


class Decision:
    """One moment when some players each choose once: a night turn or a vote."""

    phase: Phase

    def __init__(self, bot, lobby) -> None:
        self.bot = bot
        self.lobby = lobby
        self.round = lobby.game.round
        self.confirmed: set[int] = set()
        self.done = asyncio.Event()
        self.open = True
        self.views: list[Picker] = []

    def picker(self, user_id: int) -> Picker:
        raise NotImplementedError

    def refusal(self, user_id: int) -> str | None:
        game = self.lobby.game
        if (not self.open or not self.bot.lobbies.is_current(self.lobby)
                or game.phase is not self.phase or game.round != self.round):
            return OVER
        player = game.players.get(user_id)
        if player is None:
            return "You're not playing in this game."
        if not player.alive:
            return "You're dead."
        if user_id in self.confirmed:
            return "You've already chosen."
        return None

    async def offer(self, interaction: discord.Interaction) -> None:
        """Show the presser their choices; only they can see them."""
        refusal = self.refusal(interaction.user.id)
        if refusal:
            await interaction.response.send_message(refusal, ephemeral=True)
            return
        view = self.picker(interaction.user.id)
        await interaction.response.send_message(view.prompt, view=view, ephemeral=True)
        view.message = await interaction.original_response()
        self.views.append(view)

    async def close(self) -> None:
        self.open = False
        for view in self.views:
            await view.expire()


class ActionView(SafeView):
    """A channel button that opens whatever the presser has to choose right now."""

    def __init__(self, label: str, emoji: str, current: Callable[[], Decision | None]) -> None:
        super().__init__(timeout=None)
        self.current = current
        button = discord.ui.Button(label=label, emoji=emoji, style=discord.ButtonStyle.primary)
        button.callback = self.pressed
        self.add_item(button)

    async def pressed(self, interaction: discord.Interaction) -> None:
        decision = self.current()
        if decision is None:
            await interaction.response.send_message(OVER, ephemeral=True)
            return
        await decision.offer(interaction)
