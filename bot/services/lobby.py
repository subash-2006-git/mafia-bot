"""Lobbies and which server has a game. No Discord calls here."""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from bot.engine import MAX_PLAYERS, MIN_PLAYERS, Game


class LobbyError(Exception):
    """A lobby action that is not allowed. The message is safe to show."""


@dataclass(eq=False)
class Lobby:
    guild_id: int
    channel_id: int
    host_id: int
    players: list[int] = field(default_factory=list)  # join order
    started: bool = False
    game: Game | None = None  # set once roles are dealt
    message: Any = None  # the lobby message, set by the Discord layer
    view: Any = None
    fakes: set[int] = field(default_factory=set)  # test players, not Discord users
    channels: Any = None  # GameChannels while a game is running
    game_id: int | None = None  # database ID
    voice_channel_id: int | None = None  # set when the game uses voice
    settings: Any = None
    pinged: dict[int, Any] = field(default_factory=dict)  # who got the ping role
    art: dict = field(default_factory=dict)  # this server's own pictures
    members: dict[int, Any] = field(default_factory=dict)  # real players only
    task: asyncio.Task | None = None  # runs the rounds
    turn: Any = None  # the night turn in progress
    vote: Any = None  # the day vote in progress
    narration: Any = None  # the spoken narrator, while it is in a voice channel
    sticky: Any = None  # the card being kept at the bottom of its channel
    sticky_card: bool = True  # whether the server wants the lobby card to follow the chat
    touched: float = field(default_factory=time.monotonic)  # last lobby button press

    def name(self, user_id: int) -> str:
        """Plain-text name, for menus where mentions don't render."""
        member = self.members.get(user_id)
        return member.display_name if member else f"Test player {user_id}"

    def mention(self, user_id: int) -> str:
        return f"Test player {user_id}" if user_id in self.fakes else f"<@{user_id}>"

    @property
    def has_people(self) -> bool:
        return any(user_id not in self.fakes for user_id in self.players)

    def fill(self, user_id: int, total: int) -> int:
        """Add fake players until there are `total`. Returns how many were added."""
        self._require_open()
        if user_id != self.host_id:
            raise LobbyError("Only the host can add fake players.")
        added = 0
        while len(self.players) < min(total, MAX_PLAYERS):
            fake = len(self.fakes) + 1  # real Discord IDs are never this small
            self.fakes.add(fake)
            self.players.append(fake)
            added += 1
        return added

    def reopen(self) -> None:
        """Undo begin() after a failed start."""
        self.started = False
        self.game = None

    def join(self, user_id: int) -> None:
        self._require_open()
        if user_id in self.players:
            raise LobbyError("You're already in the lobby.")
        if len(self.players) >= MAX_PLAYERS:
            raise LobbyError(f"The lobby is full ({MAX_PLAYERS} players).")
        self.players.append(user_id)

    def leave(self, user_id: int) -> None:
        """Remove a player. The host role passes to whoever joined next."""
        self._require_open()
        if user_id not in self.players:
            raise LobbyError("You're not in the lobby.")
        self.players.remove(user_id)
        if user_id == self.host_id and self.has_people:
            self.host_id = next(p for p in self.players if p not in self.fakes)

    def begin(self, user_id: int) -> None:
        """Lock the lobby so the game can be set up."""
        self._require_open()
        if user_id != self.host_id:
            raise LobbyError("Only the host can start the game.")
        if len(self.players) < MIN_PLAYERS:
            raise LobbyError(f"You need at least {MIN_PLAYERS} players to start.")
        self.started = True

    def _require_open(self) -> None:
        if self.started:
            raise LobbyError("The game has already started.")


class LobbyManager:
    """At most one lobby or game per server."""

    def __init__(self) -> None:
        self._lobbies: dict[int, Lobby] = {}

    def get(self, guild_id: int) -> Lobby | None:
        return self._lobbies.get(guild_id)

    def is_current(self, lobby: Lobby) -> bool:
        return self._lobbies.get(lobby.guild_id) is lobby

    def create(self, guild_id: int, channel_id: int, host_id: int) -> Lobby:
        if guild_id in self._lobbies:
            raise LobbyError("This server already has a Mafia game. See /mafia status.")
        lobby = Lobby(guild_id, channel_id, host_id, players=[host_id])
        self._lobbies[guild_id] = lobby
        return lobby

    def all(self) -> list[Lobby]:
        return list(self._lobbies.values())

    def remove(self, lobby: Lobby) -> None:
        if self.is_current(lobby):
            del self._lobbies[lobby.guild_id]

    def cancel(self, guild_id: int, user_id: int, *, moderator: bool) -> Lobby:
        lobby = self.get(guild_id)
        if lobby is None:
            raise LobbyError("There is no game to cancel.")
        if user_id != lobby.host_id and not moderator:
            raise LobbyError("Only the host or a server manager can cancel the game.")
        self.remove(lobby)
        return lobby
