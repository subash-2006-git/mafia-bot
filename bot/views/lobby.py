"""The lobby message: embed plus Join, Leave and Start buttons."""

import logging

import discord

from bot.engine import MAX_PLAYERS, MIN_PLAYERS
from bot.services import ping_role
from bot.services.game_runner import SetupError, start_game, start_rounds
from bot.services.lobby import Lobby, LobbyError
from bot.views.common import SafeView
from bot.views.theme import COLOURS, bar, card, embed

log = logging.getLogger(__name__)

LOBBY_TIMEOUT = 15 * 60  # seconds without a button press


def player_list(lobby: Lobby) -> str:
    return "\n".join(
        f"{number}. {lobby.mention(user_id)}" + (" 👑" if user_id == lobby.host_id else "")
        for number, user_id in enumerate(lobby.players, 1))


LOBBY_TITLE = "🎭 Mafia lobby"


def lobby_footer(lobby: Lobby) -> str:
    return f"👥 {len(lobby.players)}/{MAX_PLAYERS} players, {MIN_PLAYERS} needed to start"


def lobby_text(lobby: Lobby) -> str:
    count = len(lobby.players)
    return ("✅ **Join** to play. The host presses ▶️ **Start**.\n\n"
            f"{player_list(lobby)}\n\n{bar(count, MAX_PLAYERS)} **{count}/{MAX_PLAYERS}**")


def lobby_embed(lobby: Lobby) -> discord.Embed:
    return embed("lobby", LOBBY_TITLE, lobby_text(lobby), lobby.art).set_footer(
        text=lobby_footer(lobby))


def lobby_card(lobby: Lobby) -> dict:
    message = card("lobby", LOBBY_TITLE, lobby_text(lobby), lobby.art)
    message["embed"].set_footer(text=lobby_footer(lobby))
    return message


def closed_embed(reason: str) -> discord.Embed:
    return discord.Embed(title="🚪 Mafia lobby closed", description=reason,
                         colour=COLOURS["eliminated"])


async def close_message(lobby: Lobby, reason: str) -> None:
    """Stop the buttons and replace the lobby message."""
    if lobby.view is not None:
        lobby.view.stop()
    if lobby.message is None:
        return
    try:
        await lobby.message.edit(embed=closed_embed(reason), attachments=[], view=None)
    except discord.HTTPException as error:
        log.warning("Could not update a lobby message: %s", error)


class LobbyView(SafeView):
    def __init__(self, bot, lobby: Lobby) -> None:
        super().__init__(timeout=LOBBY_TIMEOUT)
        self.bot = bot
        self.lobby = lobby
        lobby.view = self

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.bot.lobbies.is_current(self.lobby):
            return True
        await interaction.response.send_message("This lobby is closed.", ephemeral=True)
        return False

    @discord.ui.button(label="Join", emoji="✅", style=discord.ButtonStyle.success)
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        try:
            self.lobby.join(interaction.user.id)
        except LobbyError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.edit_message(embed=lobby_embed(self.lobby))
        await ping_role.give(self.bot, self.lobby, interaction.user)

    @discord.ui.button(label="Leave", emoji="🚪", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        try:
            self.lobby.leave(interaction.user.id)
        except LobbyError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        if not self.lobby.has_people:
            self.bot.lobbies.remove(self.lobby)
            self.stop()
            await interaction.response.edit_message(
                embed=closed_embed("Everyone left."), attachments=[], view=None)
        else:
            await interaction.response.edit_message(embed=lobby_embed(self.lobby))
        await ping_role.take(self.lobby, interaction.user.id)

    @discord.ui.button(label="Start", emoji="▶️", style=discord.ButtonStyle.primary)
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        try:
            self.lobby.begin(interaction.user.id)
        except LobbyError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.defer()  # setup takes longer than 3 seconds
        try:
            if not await start_game(self.bot, self.lobby, interaction.channel):
                return  # cancelled during setup
        except SetupError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        self.stop()
        start_rounds(self.bot, self.lobby)
        started = discord.Embed(
            title="🎬 The game has started", colour=COLOURS["town_wins"],
            description=f"{player_list(self.lobby)}\n\n"
                        f"👉 Play in {self.lobby.channels.channel.mention}.")
        await interaction.edit_original_response(embed=started, attachments=[], view=None)

    async def on_timeout(self) -> None:
        if self.bot.lobbies.is_current(self.lobby) and not self.lobby.started:
            self.bot.lobbies.remove(self.lobby)
            await close_message(self.lobby, "Closed after 15 minutes without activity.")
            await ping_role.take_all(self.lobby)
