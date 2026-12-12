"""Base classes for the bot's buttons and menus."""

import logging

import discord

from bot.engine import Phase
from bot.services.errors import tell_user
from bot.services.lobby import Lobby

log = logging.getLogger(__name__)


class SafeView(discord.ui.View):
    """A view that logs failures and tells the user, instead of failing silently."""

    async def on_error(self, interaction: discord.Interaction, error: Exception,
                       item: discord.ui.Item) -> None:
        log.error("A button or menu failed", exc_info=error)
        await tell_user(interaction, "Something went wrong. Please try again.")


class PhaseView(SafeView):
    """Buttons that only work during one phase of one round."""

    phase: Phase
    over = "That part of the game is over."

    def __init__(self, bot, lobby: Lobby) -> None:
        super().__init__(timeout=None)
        self.bot = bot
        self.lobby = lobby
        self.round = lobby.game.round

    def refusal(self, user_id: int) -> str | None:
        """Why this user can't act right now, if they can't."""
        game = self.lobby.game
        if (not self.bot.lobbies.is_current(self.lobby) or game.phase is not self.phase
                or game.round != self.round):
            return self.over
        player = game.players.get(user_id)
        if player is None:
            return "You're not playing in this game."
        if not player.alive:
            return "You're dead."
        return None
