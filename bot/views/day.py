"""Nominating, seconding and voting."""

import discord

from bot.engine import GameError, Phase
from bot.engine.game import MAX_NOMINEES
from bot.services.fake_players import fake_second
from bot.views.common import PhaseView, SafeView
from bot.views.theme import card, embed


def safe_name(lobby, user_id: int) -> str:
    return discord.utils.escape_markdown(lobby.name(user_id))


class PlayerMenu(SafeView):
    """A private drop-down of players that calls `chosen(interaction, user_id)`."""

    def __init__(self, lobby, targets: list[int], chosen) -> None:
        super().__init__(timeout=None)
        self.chosen = chosen
        self.menu = discord.ui.Select(placeholder="Choose a player", options=[
            discord.SelectOption(label=lobby.name(t)[:100], value=str(t)) for t in targets])
        self.menu.callback = self.picked
        self.add_item(self.menu)

    async def picked(self, interaction: discord.Interaction) -> None:
        await self.chosen(interaction, int(self.menu.values[0]))


class DayView(PhaseView):
    phase = Phase.DAY
    over = "Discussion is over."

    async def _offer(self, interaction, targets, prompt, chosen, none_text) -> None:
        refusal = self.refusal(interaction.user.id)
        if refusal is None and len(self.lobby.game.nominees) >= MAX_NOMINEES:
            refusal = "Nominations are closed."
        if refusal is None and not targets:
            refusal = none_text
        if refusal:
            await interaction.response.send_message(refusal, ephemeral=True)
            return
        await interaction.response.send_message(
            prompt, view=PlayerMenu(self.lobby, targets, chosen), ephemeral=True)

    @discord.ui.button(label="Nominate", emoji="👉",
                       style=discord.ButtonStyle.primary)
    async def nominate_button(self, interaction: discord.Interaction,
                              button: discord.ui.Button) -> None:
        game = self.lobby.game
        targets = [p.id for p in game.living()
                   if p.id != interaction.user.id and p.id not in game.nominations]
        await self._offer(interaction, targets, "Who do you want to nominate?",
                          self.nominate, "Everyone is already nominated.")

    @discord.ui.button(label="Second", emoji="🤝",
                       style=discord.ButtonStyle.secondary)
    async def second_button(self, interaction: discord.Interaction,
                            button: discord.ui.Button) -> None:
        game, user_id = self.lobby.game, interaction.user.id
        targets = [nominee for nominee, nominator in game.nominations.items()
                   if nominee not in game.nominees and user_id not in (nominee, nominator)]
        await self._offer(interaction, targets, "Which nomination do you second?",
                          self.second, "There is no nomination you can second.")

    async def nominate(self, interaction: discord.Interaction, target: int) -> None:
        if not await self._act(interaction, self.lobby.game.nominate, target, "You nominated"):
            return
        await self.lobby.channels.channel.send(**card(
            "day", "👉 Nomination",
            f"{self.lobby.mention(interaction.user.id)} nominated "
            f"{self.lobby.mention(target)}. It needs a second."))
        if fake_second(self.lobby, target):
            await self._seconded(target)

    async def second(self, interaction: discord.Interaction, target: int) -> None:
        if await self._act(interaction, self.lobby.game.second, target, "You seconded"):
            await self._seconded(target)

    async def _act(self, interaction, move, target: int, done: str) -> bool:
        refusal = self.refusal(interaction.user.id)
        if refusal is None:
            try:
                move(interaction.user.id, target)
            except GameError as error:
                refusal = str(error)
        text = refusal or f"{done} {safe_name(self.lobby, target)}."
        await interaction.response.edit_message(content=text, view=None)
        return refusal is None

    async def _seconded(self, target: int) -> None:
        full = len(self.lobby.game.nominees) >= MAX_NOMINEES
        await self.lobby.channels.channel.send(**card(
            "day", "🤝 Seconded",
            f"{self.lobby.mention(target)}'s nomination is seconded."
            + (" Time to vote." if full else "")))
        if full:
            self.lobby.day_done.set()


def vote_status(lobby) -> str:
    game = lobby.game
    return f"🗳️ {len(game.ballots)} of {len(game.living())} have voted."


class VoteView(PhaseView):
    phase = Phase.VOTE
    over = "Voting is over."

    def __init__(self, bot, lobby, header: str) -> None:
        super().__init__(bot, lobby)
        self.header = header
        for nominee in lobby.game.nominees:
            self._add(f"Eliminate {lobby.name(nominee)}"[:80], nominee,
                      discord.ButtonStyle.danger, "⚰️")
        self._add("Skip", None, discord.ButtonStyle.secondary, "⏭️")

    def _add(self, label: str, choice: int | None, style: discord.ButtonStyle,
             emoji: str) -> None:
        button = discord.ui.Button(label=label, style=style, emoji=emoji)

        async def pressed(interaction: discord.Interaction) -> None:
            await self.vote(interaction, choice)

        button.callback = pressed
        self.add_item(button)

    async def vote(self, interaction: discord.Interaction, choice: int | None) -> None:
        refusal = self.refusal(interaction.user.id)
        if refusal:
            await interaction.response.send_message(refusal, ephemeral=True)
            return
        game = self.lobby.game
        game.cast_vote(interaction.user.id, choice)
        done = game.all_voted()
        await interaction.response.edit_message(
            embed=embed("vote", "⚖️ Vote", f"{self.header}\n{vote_status(self.lobby)}"))
        picked = "skip" if choice is None else safe_name(self.lobby, choice)
        await interaction.followup.send(
            f"Your vote: **{picked}**. You can change it until voting ends.", ephemeral=True)
        if done:
            self.lobby.vote_done.set()
