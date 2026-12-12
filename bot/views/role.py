"""Telling players their roles: by DM, or the private "My role" button."""

import discord

from bot.engine import Role, mafia_count
from bot.services.dm import send_dm
from bot.services.lobby import Lobby
from bot.views.common import SafeView
from bot.views.theme import ROLE_EMOJI, card

ROLE_TITLE = {
    Role.MAFIA: "You are the Mafia",
    Role.DOCTOR: "You are the Doctor",
    Role.DETECTIVE: "You are the Detective",
    Role.CIVILIAN: "You are a Civilian",
}
ROLE_TEXT = {
    Role.MAFIA: "Each night, choose someone to kill.",
    Role.DOCTOR: "Each night, save one player, yourself included. Not the same one twice running.",
    Role.DETECTIVE: "Each night, learn one player's role.",
    Role.CIVILIAN: "Find the Mafia. Discuss and vote them out.",
}
CLOSED_DMS = ("📪 I can't DM some of you, so here are private buttons. "
              "Press **My role**; only you will see the answer.")


def intro_card(lobby: Lobby) -> dict:
    players = ", ".join(lobby.mention(user_id) for user_id in lobby.players)
    where = ("👇 Press **My role**; only you will see the answer." if lobby.dm_failed
             else "📬 I've sent your role to your DMs.")
    return card(
        "lobby", "🎭 Mafia",
        f"👥 {players}\n\n🔪 {mafia_count(len(lobby.players))} mafia are among you.\n{where}")


def _name(lobby: Lobby, user_id: int) -> str:
    return discord.utils.escape_markdown(lobby.name(user_id))


def all_roles(lobby: Lobby) -> str:
    return "\n".join(
        f"{ROLE_EMOJI[p.role]} {_name(lobby, p.id)}: {p.role.value}"
        + ("" if p.alive else " (dead)")
        for p in lobby.game.players.values())


def role_text(lobby: Lobby, user_id: int) -> str:
    game = lobby.game
    player = game.players.get(user_id)
    if player is None:
        return "You're not playing in this game."
    text = f"{ROLE_EMOJI[player.role]} **{ROLE_TITLE[player.role]}.** {ROLE_TEXT[player.role]}"
    if not player.alive:
        return (f"{text}\n\nYou're dead, so you can see all roles. Keep them secret.\n"
                f"{all_roles(lobby)}")
    if player.role is Role.MAFIA:
        team = [_name(lobby, p.id) for p in game.players.values()
                if p.role is Role.MAFIA and p.id != user_id]
        text += "\nYour team: " + (", ".join(team) if team else "just you.")
    return text


def role_card(lobby: Lobby, user_id: int) -> dict:
    role = lobby.game.players[user_id].role
    return card(role.value, f"{ROLE_EMOJI[role]} {ROLE_TITLE[role]}",
                f"**{lobby.server}**\n{role_text(lobby, user_id)}")


async def send_roles(lobby: Lobby) -> None:
    """DM every real player. Marks the lobby if any of them can't be reached."""
    for user_id, member in lobby.members.items():
        if await send_dm(member, **role_card(lobby, user_id)) is None:
            lobby.dm_failed = True


async def report_closed_dms(bot, lobby: Lobby) -> None:
    """A DM failed during the game: put the "My role" button in the channel, once."""
    if lobby.dm_failed or lobby.channels is None:
        return
    lobby.dm_failed = True
    await lobby.channels.channel.send(CLOSED_DMS, view=RoleView(bot, lobby))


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
