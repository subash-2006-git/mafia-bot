"""The game channel's intro message and its private "My role" button."""

import discord

from bot.engine import Role, mafia_count
from bot.services.lobby import Lobby
from bot.views.common import SafeView
from bot.views.theme import ROLE_EMOJI, card

ROLE_TEXT = {
    Role.MAFIA: "Each night, agree with your team on someone to kill.",
    Role.DOCTOR: "Each night, protect one other player. Not the same one twice running.",
    Role.DETECTIVE: "Each night, check whether one player is in the Mafia.",
    Role.CIVILIAN: "Find the Mafia. Discuss and vote them out.",
}


def intro_card(lobby: Lobby) -> dict:
    players = ", ".join(lobby.mention(user_id) for user_id in lobby.players)
    return card(
        "lobby", "🎭 Mafia",
        f"👥 {players}\n\n🔪 {mafia_count(len(lobby.players))} mafia are among you.\n"
        "👇 Press **My role**; only you will see the answer.")


def role_text(lobby: Lobby, user_id: int) -> str:
    game = lobby.game
    player = game.players.get(user_id)
    if player is None:
        return "You're not playing in this game."
    text = (f"{ROLE_EMOJI[player.role]} You are **{player.role.value.title()}**. "
            f"{ROLE_TEXT[player.role]}")
    if not player.alive:
        everyone = "\n".join(
            f"{lobby.mention(p.id)}: {p.role.value}" + ("" if p.alive else " (dead)")
            for p in game.players.values())
        return f"{text}\n\nYou're dead, so you can see all roles. Keep them secret.\n{everyone}"
    if player.role is Role.MAFIA:
        team = [lobby.mention(p.id) for p in game.players.values()
                if p.role is Role.MAFIA and p.id != user_id]
        text += "\nYour team: " + (", ".join(team) if team else "just you.")
    return text


class RoleView(SafeView):
    def __init__(self, bot, lobby: Lobby) -> None:
        super().__init__(timeout=None)
        self.bot = bot
        self.lobby = lobby

    @discord.ui.button(label="My role", emoji="🎭",
                       style=discord.ButtonStyle.primary)
    async def my_role(self, interaction: discord.Interaction,
                      button: discord.ui.Button) -> None:
        if not self.bot.lobbies.is_current(self.lobby):
            await interaction.response.send_message("This game is over.", ephemeral=True)
            return
        text = role_text(self.lobby, interaction.user.id)
        player = self.lobby.game.players.get(interaction.user.id)
        if player is None:
            await interaction.response.send_message(text, ephemeral=True)
            return
        role = player.role
        await interaction.response.send_message(
            **card(role.value, f"{ROLE_EMOJI[role]} Your role", text), ephemeral=True)
