"""Queries. A game must stay playable when the database is down.

Game bookkeeping and settings reads never raise: they log and fall back.
Commands whose whole point is the database raise DatabaseUnavailable.
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Collection, Mapping

import asyncpg

from bot.services.layout import LayoutIds
from bot.engine import (MafiaRule, Role, RoleBands, Rules, SaveNotice, Team, TieRule,
                        check_role_bands)

log = logging.getLogger(__name__)

# OSError includes timeouts and refused connections.
CONNECTION_ERRORS = (OSError, asyncpg.PostgresConnectionError,
                     asyncpg.CannotConnectNowError, asyncpg.InterfaceError)
DATABASE_ERRORS = CONNECTION_ERRORS + (asyncpg.PostgresError,)


class DatabaseUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    discussion_seconds: int = 90  # for five players
    vote_seconds: int = 60
    night_seconds: int = 40  # each role's turn
    tie_rule: TieRule = TieRule.NO_ELIMINATION
    mafia_rule: MafiaRule = MafiaRule.MAJORITY
    reveal_roles: bool = False
    voice: bool = True  # mute players in the host's voice channel
    first_night_seconds: int = 15  # "Get ready" before night one
    extra_player_seconds: int = 15  # added to discussion per living player over five
    role_bands: RoleBands | None = None  # None = the default table
    announce_saves: SaveNotice = SaveNotice.NAMED
    doctor_self_save: bool = True
    doctor_repeat_save: bool = False
    anonymous_votes: bool = False
    first_night_kill: bool = True
    narrator: bool = True  # speak in the host's voice channel
    slowmode_seconds: int = 15  # in the game channel; 0 is off
    sticky_cards: bool = True  # keep cards with buttons at the bottom

    def rules(self) -> Rules:
        return Rules(self.mafia_rule, self.tie_rule, self.reveal_roles, self.role_bands,
                     self.announce_saves, self.doctor_self_save, self.doctor_repeat_save,
                     self.anonymous_votes, self.first_night_kill)


def _bands(value: str | None) -> RoleBands | None:
    """A stored table that no longer passes the checks falls back to the default."""
    if value is None:
        return None
    try:
        bands = tuple(tuple(int(n) for n in row) for row in json.loads(value))
        check_role_bands(bands)
    except (ValueError, TypeError):
        log.warning("Ignoring an invalid role table in the database.")
        return None
    return bands


@dataclass(frozen=True)
class GameRecord:
    id: int
    status: str
    winner: str | None
    started_at: datetime
    players: int


@dataclass(frozen=True)
class PlayerStats:
    games: int = 0
    wins: int = 0
    survived: int = 0
    mafia_games: int = 0
    mafia_wins: int = 0


@dataclass(frozen=True)
class LeaderboardEntry:
    user_id: int
    wins: int
    games: int


@dataclass(frozen=True)
class StatsSummary:
    """A server's finished games as a whole."""

    games: int = 0
    town_wins: int = 0
    average_players: float = 0.0
    roles: Mapping[str, tuple[int, int]] = field(default_factory=dict)  # role: (played, won)


class Repository:
    def __init__(self, pool: asyncpg.Pool | None) -> None:
        self.pool = pool

    async def _run(self, operation, *, retry: bool = True):
        """Run operation(conn). Retry once on connection errors if it is safe to repeat."""
        if self.pool is None:
            raise DatabaseUnavailable("No database is configured.")
        for attempt in (1, 2):
            try:
                async with self.pool.acquire() as conn:
                    return await operation(conn)
            except DATABASE_ERRORS as error:
                if retry and attempt == 1 and isinstance(error, CONNECTION_ERRORS):
                    continue
                log.error("Database error: %s: %s", type(error).__name__, error)
                raise DatabaseUnavailable("The database can't be reached.") from error

    # -- settings ----------------------------------------------------------

    async def get_settings(self, guild_id: int) -> Settings:
        """For running a game: falls back to the defaults if the database is down."""
        try:
            return await self.load_settings(guild_id)
        except DatabaseUnavailable:
            return Settings()

    async def load_settings(self, guild_id: int) -> Settings:
        """For editing: raises rather than passing defaults off as the saved values."""
        row = await self._run(lambda c: c.fetchrow(
            "SELECT * FROM guild_settings WHERE guild_id = $1", guild_id))
        if row is None:
            return Settings()
        return Settings(row["discussion_seconds"], row["vote_seconds"], row["night_seconds"],
                        TieRule(row["tie_rule"]), MafiaRule(row["mafia_vote_rule"]),
                        row["reveal_roles"], row["voice"], row["first_night_seconds"],
                        row["extra_player_seconds"], _bands(row["role_bands"]),
                        # .get: games must still run before the database is updated
                        SaveNotice(row.get("announce_saves", "named")),
                        row.get("doctor_self_save", True),
                        row.get("doctor_repeat_save", False),
                        row.get("anonymous_votes", False),
                        row.get("first_night_kill", True),
                        row.get("narrator", True),
                        row.get("slowmode_seconds", 15),
                        row.get("sticky_cards", True))

    async def save_settings(self, guild_id: int, settings: Settings) -> None:
        await self._run(lambda c: c.execute(
            """
            INSERT INTO guild_settings (guild_id, discussion_seconds, vote_seconds,
                night_seconds, tie_rule, mafia_vote_rule, reveal_roles, voice,
                first_night_seconds, extra_player_seconds, role_bands, announce_saves,
                doctor_self_save, doctor_repeat_save, anonymous_votes, first_night_kill,
                narrator, slowmode_seconds, sticky_cards)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12, $13, $14,
                $15, $16, $17, $18, $19)
            ON CONFLICT (guild_id) DO UPDATE SET
                discussion_seconds = EXCLUDED.discussion_seconds,
                vote_seconds = EXCLUDED.vote_seconds,
                night_seconds = EXCLUDED.night_seconds,
                tie_rule = EXCLUDED.tie_rule,
                mafia_vote_rule = EXCLUDED.mafia_vote_rule,
                reveal_roles = EXCLUDED.reveal_roles,
                voice = EXCLUDED.voice,
                first_night_seconds = EXCLUDED.first_night_seconds,
                extra_player_seconds = EXCLUDED.extra_player_seconds,
                role_bands = EXCLUDED.role_bands,
                announce_saves = EXCLUDED.announce_saves,
                doctor_self_save = EXCLUDED.doctor_self_save,
                doctor_repeat_save = EXCLUDED.doctor_repeat_save,
                anonymous_votes = EXCLUDED.anonymous_votes,
                first_night_kill = EXCLUDED.first_night_kill,
                narrator = EXCLUDED.narrator,
                slowmode_seconds = EXCLUDED.slowmode_seconds,
                sticky_cards = EXCLUDED.sticky_cards,
                updated_at = now()
            """,
            guild_id, settings.discussion_seconds, settings.vote_seconds,
            settings.night_seconds, settings.tie_rule.value, settings.mafia_rule.value,
            settings.reveal_roles, settings.voice, settings.first_night_seconds,
            settings.extra_player_seconds,
            None if settings.role_bands is None else json.dumps(settings.role_bands),
            settings.announce_saves.value, settings.doctor_self_save,
            settings.doctor_repeat_save, settings.anonymous_votes, settings.first_night_kill,
            settings.narrator, settings.slowmode_seconds, settings.sticky_cards))

    # -- channels ----------------------------------------------------------

    async def get_layout(self, guild_id: int) -> LayoutIds:
        """For running a game: without the database, channels are found by name."""
        try:
            return await self.load_layout(guild_id)
        except DatabaseUnavailable:
            return LayoutIds()

    async def load_layout(self, guild_id: int) -> LayoutIds:
        row = await self._run(lambda c: c.fetchrow(
            "SELECT * FROM guild_layout WHERE guild_id = $1", guild_id))
        if row is None:
            return LayoutIds()
        return LayoutIds(row["play_category_id"], row["lobby_channel_id"],
                         row["voice_channel_id"], row["archive_category_id"])

    async def save_layout(self, guild_id: int, ids: LayoutIds) -> None:
        await self._run(lambda c: c.execute(
            """
            INSERT INTO guild_layout (guild_id, play_category_id, lobby_channel_id,
                voice_channel_id, archive_category_id)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (guild_id) DO UPDATE SET
                play_category_id = EXCLUDED.play_category_id,
                lobby_channel_id = EXCLUDED.lobby_channel_id,
                voice_channel_id = EXCLUDED.voice_channel_id,
                archive_category_id = EXCLUDED.archive_category_id,
                updated_at = now()
            """, guild_id, ids.play, ids.lobby, ids.voice, ids.archive))

    # -- artwork -----------------------------------------------------------

    async def get_art(self, guild_id: int) -> dict[str, tuple[str, bytes]]:
        """For running a game: without the database, the default pictures are used."""
        try:
            return await self.load_art(guild_id)
        except DatabaseUnavailable:
            return {}

    async def load_art(self, guild_id: int) -> dict[str, tuple[str, bytes]]:
        rows = await self._run(lambda c: c.fetch(
            "SELECT moment, filename, data FROM guild_art WHERE guild_id = $1", guild_id))
        return {row["moment"]: (row["filename"], bytes(row["data"])) for row in rows}

    async def art_moments(self, guild_id: int) -> set[str]:
        rows = await self._run(lambda c: c.fetch(
            "SELECT moment FROM guild_art WHERE guild_id = $1", guild_id))
        return {row["moment"] for row in rows}

    async def save_art(self, guild_id: int, moment: str, filename: str, data: bytes) -> None:
        await self._run(lambda c: c.execute(
            """
            INSERT INTO guild_art (guild_id, moment, filename, data) VALUES ($1, $2, $3, $4)
            ON CONFLICT (guild_id, moment) DO UPDATE SET
                filename = EXCLUDED.filename, data = EXCLUDED.data, updated_at = now()
            """, guild_id, moment, filename, data))

    async def delete_art(self, guild_id: int, moment: str) -> None:
        await self._run(lambda c: c.execute(
            "DELETE FROM guild_art WHERE guild_id = $1 AND moment = $2", guild_id, moment))

    # -- narrator clips ----------------------------------------------------

    async def get_voice(self, guild_id: int) -> dict[str, tuple[str, bytes]]:
        """For running a game: any failure means the default clips."""
        try:
            return await self.load_voice(guild_id)
        except Exception as error:  # a sound must never stop a game starting
            log.warning("Could not load voice clips: %s", type(error).__name__)
            return {}

    async def load_voice(self, guild_id: int) -> dict[str, tuple[str, bytes]]:
        rows = await self._run(lambda c: c.fetch(
            "SELECT moment, filename, data FROM guild_voice WHERE guild_id = $1", guild_id))
        return {row["moment"]: (row["filename"], bytes(row["data"])) for row in rows}

    async def voice_moments(self, guild_id: int) -> set[str]:
        rows = await self._run(lambda c: c.fetch(
            "SELECT moment FROM guild_voice WHERE guild_id = $1", guild_id))
        return {row["moment"] for row in rows}

    async def save_voice(self, guild_id: int, moment: str, filename: str, data: bytes) -> None:
        await self._run(lambda c: c.execute(
            """
            INSERT INTO guild_voice (guild_id, moment, filename, data) VALUES ($1, $2, $3, $4)
            ON CONFLICT (guild_id, moment) DO UPDATE SET
                filename = EXCLUDED.filename, data = EXCLUDED.data, updated_at = now()
            """, guild_id, moment, filename, data))

    async def delete_voice(self, guild_id: int, moment: str) -> None:
        await self._run(lambda c: c.execute(
            "DELETE FROM guild_voice WHERE guild_id = $1 AND moment = $2", guild_id, moment))

    # -- games -------------------------------------------------------------

    async def record_start(self, guild_id: int, channel_id: int, host_id: int,
                           roles: Mapping[int, Role]) -> int | None:
        """Return the new game's ID, or None if it could not be saved."""
        async def operation(conn):
            async with conn.transaction():
                game_id = await conn.fetchval(
                    "INSERT INTO games (guild_id, channel_id, host_id) "
                    "VALUES ($1, $2, $3) RETURNING id", guild_id, channel_id, host_id)
                await conn.executemany(
                    "INSERT INTO game_players (game_id, user_id, role) VALUES ($1, $2, $3)",
                    [(game_id, user_id, role.value) for user_id, role in roles.items()])
                return game_id
        try:
            return await self._run(operation, retry=False)
        except DatabaseUnavailable:
            return None

    async def finish_game(self, game_id: int | None, winner: Team,
                          survivors: Collection[int]) -> bool:
        async def operation(conn):
            async with conn.transaction():
                updated = await conn.fetchval(
                    "UPDATE games SET status = 'finished', winner = $2, ended_at = now() "
                    "WHERE id = $1 AND status = 'active' RETURNING id", game_id, winner.value)
                if updated is None:
                    return False
                await conn.execute(
                    "UPDATE game_players SET survived = user_id = ANY($2::bigint[]), "
                    "won = (role = 'mafia') = ($3 = 'mafia') WHERE game_id = $1",
                    game_id, list(survivors), winner.value)
                return True
        if game_id is None:
            return False
        try:
            return await self._run(operation)
        except DatabaseUnavailable:
            return False

    async def cancel_game(self, game_id: int | None) -> None:
        if game_id is None:
            return
        try:
            await self._run(lambda c: c.execute(
                "UPDATE games SET status = 'cancelled', ended_at = now() "
                "WHERE id = $1 AND status = 'active'", game_id))
        except DatabaseUnavailable:
            pass

    async def cancel_unfinished(self) -> list[tuple[int, int]]:
        """Cancel games left over from an earlier run; return (guild_id, channel_id)."""
        try:
            rows = await self._run(lambda c: c.fetch(
                "UPDATE games SET status = 'cancelled', ended_at = now() "
                "WHERE status = 'active' RETURNING guild_id, channel_id"), retry=False)
        except DatabaseUnavailable:
            return []
        return [(row["guild_id"], row["channel_id"]) for row in rows]

    # -- stats -------------------------------------------------------------

    async def stats(self, guild_id: int, user_id: int) -> PlayerStats:
        row = await self._run(lambda c: c.fetchrow(
            """
            SELECT count(*) AS games,
                   count(*) FILTER (WHERE p.won) AS wins,
                   count(*) FILTER (WHERE p.survived) AS survived,
                   count(*) FILTER (WHERE p.role = 'mafia') AS mafia_games,
                   count(*) FILTER (WHERE p.role = 'mafia' AND p.won) AS mafia_wins
            FROM game_players p JOIN games g ON g.id = p.game_id
            WHERE g.guild_id = $1 AND p.user_id = $2 AND g.status = 'finished'
            """, guild_id, user_id))
        return PlayerStats(**dict(row))

    async def leaderboard(self, guild_id: int, limit: int = 10) -> list[LeaderboardEntry]:
        rows = await self._run(lambda c: c.fetch(
            """
            SELECT p.user_id, count(*) FILTER (WHERE p.won) AS wins, count(*) AS games
            FROM game_players p JOIN games g ON g.id = p.game_id
            WHERE g.guild_id = $1 AND g.status = 'finished'
            GROUP BY p.user_id
            ORDER BY wins DESC, games ASC, p.user_id
            LIMIT $2
            """, guild_id, limit))
        return [LeaderboardEntry(**dict(row)) for row in rows]

    # -- dashboard ---------------------------------------------------------

    async def summary(self, guild_id: int) -> StatsSummary:
        async def operation(conn):
            totals = await conn.fetchrow(
                """
                SELECT count(*) AS games,
                       count(*) FILTER (WHERE winner = 'town') AS town_wins,
                       coalesce(avg(players), 0)::float8 AS average_players
                FROM (SELECT g.id, g.winner, count(p.user_id) AS players
                      FROM games g LEFT JOIN game_players p ON p.game_id = g.id
                      WHERE g.guild_id = $1 AND g.status = 'finished'
                      GROUP BY g.id) AS finished
                """, guild_id)
            rows = await conn.fetch(
                """
                SELECT p.role, count(*) AS played, count(*) FILTER (WHERE p.won) AS won
                FROM game_players p JOIN games g ON g.id = p.game_id
                WHERE g.guild_id = $1 AND g.status = 'finished'
                GROUP BY p.role
                """, guild_id)
            return StatsSummary(**dict(totals),
                                roles={r["role"]: (r["played"], r["won"]) for r in rows})
        return await self._run(operation)


    async def known_guilds(self) -> list[int]:
        rows = await self._run(lambda c: c.fetch(
            "SELECT guild_id FROM guild_settings UNION SELECT guild_id FROM games"))
        return sorted(row["guild_id"] for row in rows)

    async def recent_games(self, guild_id: int, limit: int = 20) -> list[GameRecord]:
        rows = await self._run(lambda c: c.fetch(
            """
            SELECT g.id, g.status, g.winner, g.started_at, count(p.user_id) AS players
            FROM games g LEFT JOIN game_players p ON p.game_id = g.id
            WHERE g.guild_id = $1
            GROUP BY g.id ORDER BY g.id DESC LIMIT $2
            """, guild_id, limit))
        return [GameRecord(**dict(row)) for row in rows]

    async def needs_migration(self) -> bool:
        found = await self._run(lambda c: c.fetchval(
            "SELECT to_regclass('guild_settings') IS NOT NULL AND EXISTS ("
            "SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass('guild_settings') "
            "AND attname = 'sticky_cards' AND NOT attisdropped) "
            "AND to_regclass('guild_layout') IS NOT NULL "
            "AND to_regclass('guild_art') IS NOT NULL "
            "AND to_regclass('guild_voice') IS NOT NULL"))
        return not found
