"""The "Night action" button and the private target menu."""

import discord

from bot.engine import GameError, Phase, Role
from bot.services.fake_players import fake_actions
from bot.views.common import PhaseView, SafeView

PROMPTS = {
    Role.MAFIA: "🔪 Who should the Mafia kill?",
    Role.DOCTOR: "💉 Who do you want to protect?",
    Role.DETECTIVE: "🔍 Who do you want to check?",
}
ASLEEP = "You are asleep. 💤"


class NightView(PhaseView):
    phase = Phase.NIGHT
    over = "This night is over."

    @discord.ui.button(label="Night action", emoji="🌙",
                       style=discord.ButtonStyle.primary)
    async def act(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        user_id = interaction.user.id
        refusal = self.refusal(user_id)
        if refusal:
            await interaction.response.send_message(refusal, ephemeral=True)
            return
        targets = self.lobby.game.night_targets(user_id)
        role = self.lobby.game.players[user_id].role
        if not targets:
            text = "You've already made your check." if role is Role.DETECTIVE else ASLEEP
            await interaction.response.send_message(text, ephemeral=True)
            return
        await interaction.response.send_message(
            PROMPTS[role], view=TargetView(self, targets), ephemeral=True)


class TargetView(SafeView):
    def __init__(self, night: NightView, targets: list[int]) -> None:
        super().__init__(timeout=None)
        self.night = night
        self.menu = discord.ui.Select(placeholder="Choose a player", options=[
            discord.SelectOption(label=night.lobby.name(t)[:100], value=str(t))
            for t in targets])
        self.menu.callback = self.chosen
        self.add_item(self.menu)

    async def chosen(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, int(self.menu.values[0]))

    async def choose(self, interaction: discord.Interaction, target: int) -> None:
        lobby, user_id = self.night.lobby, interaction.user.id
        refusal = self.night.refusal(user_id)
        if refusal:
            await interaction.response.edit_message(content=refusal, view=None)
            return
        game = lobby.game
        role = game.players[user_id].role
        try:
            found = game.night_action(user_id, target)
        except GameError as error:
            await interaction.response.edit_message(content=str(error), view=None)
            return
        name = discord.utils.escape_markdown(lobby.name(target))
        if role is Role.DETECTIVE:
            verdict = "**is** in the Mafia" if found is Role.MAFIA else "is **not** in the Mafia"
            await interaction.response.edit_message(content=f"🔍 {name} {verdict}.", view=None)
        else:
            verb = "kill" if role is Role.MAFIA else "protect"
            await interaction.response.edit_message(
                content=f"✅ You chose to {verb} **{name}**. You can change this "
                        "until the night ends.")
        fake_actions(lobby)
        if game.night_complete():
            lobby.night_done.set()
