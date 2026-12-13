"""Telling players their roles through the private "My role" button."""

import discord

from bot.engine import Role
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
    Role.DOCTOR: "Each night, save one player.",
    Role.DETECTIVE: "Each night, learn one player's role.",
    Role.CIVILIAN: "Find the Mafia. Discuss and vote them out.",
}

def intro_card(lobby: Lobby) -> dict:
    players = ", ".join(lobby.mention(user_id) for user_id in lobby.players)
    message = card(
        "lobby", "🎭 Mafia",
        f"👥 {players}\n\n🔪 {len(lobby.game.living(Role.MAFIA))} mafia are among you.\n"
        "👇 Press **My role**; only you will see the answer.", lobby.art)
    for role in (Role.MAFIA, Role.DOCTOR, Role.DETECTIVE, Role.CIVILIAN):
        message["embed"].add_field(
            name=f"{ROLE_EMOJI[role]} {role.value.title()}",
            value=str(len(lobby.game.living(role))))
    return message


def role_rule(lobby: Lobby, role: Role) -> str:
    """What the role does under this game's rules."""
    if role is not Role.DOCTOR:
        return ROLE_TEXT[role]
    rules = lobby.game.rules
    text = ("Each night, save one player, yourself included." if rules.doctor_self_save
            else "Each night, save one other player.")
    return text if rules.doctor_repeat_save else f"{text} Not the same one twice running."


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
    text = f"{ROLE_EMOJI[player.role]} **{ROLE_TITLE[player.role]}.** {role_rule(lobby, player.role)}"
    if not player.alive:
        return (f"{text}\n\nYou're dead, so you can see all roles. Keep them secret.\n"
                f"{all_roles(lobby)}")
    if player.role is Role.MAFIA:
        team = [_name(lobby, p.id) for p in game.players.values()
                if p.role is Role.MAFIA and p.id != user_id]
        text += "\nYour team: " + (", ".join(team) if team else "just you.")
    checks = game.checks.get(user_id)
    if checks:
        text += "\n\n**Your checks**\n" + "\n".join(
            f"Night {night}: {_name(lobby, target)} is {ROLE_EMOJI[role]} {role.value}"
            for night, target, role in checks)
    return text


class MyRoleButton(discord.ui.Button):
    """Shows the presser their role. It sits on every message that has buttons."""

    def __init__(self, bot, lobby: Lobby,
                 style: discord.ButtonStyle = discord.ButtonStyle.secondary) -> None:
        super().__init__(label="My role", emoji="🎭", style=style)
        self.bot = bot
        self.lobby = lobby

    async def callback(self, interaction: discord.Interaction) -> None:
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
            **card(role.value, f"{ROLE_EMOJI[role]} Your role", text, self.lobby.art),
            ephemeral=True)


class RoleView(SafeView):
    def __init__(self, bot, lobby: Lobby) -> None:
        super().__init__(timeout=None)
        self.add_item(MyRoleButton(bot, lobby, discord.ButtonStyle.primary))
