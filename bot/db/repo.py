"""Queries. A game must stay playable when the database is down.

Game bookkeeping and settings reads never raise: they log and fall back.
Commands whose whole point is the database raise DatabaseUnavailable.
"""

import logging
from dataclasses import dataclass
from typing import Collection, Mapping

import asyncpg

from bot.engine import MafiaRule, Role, Rules, Team, TieRule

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

    def rules(self) -> Rules:
        return Rules(self.mafia_rule, self.tie_rule, self.reveal_roles)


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
                        row["reveal_roles"], row["voice"])

    async def save_settings(self, guild_id: int, settings: Settings) -> None:
        await self._run(lambda c: c.execute(
            """
            INSERT INTO guild_settings (guild_id, discussion_seconds, vote_seconds,
                night_seconds, tie_rule, mafia_vote_rule, reveal_roles, voice)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (guild_id) DO UPDATE SET
                discussion_seconds = EXCLUDED.discussion_seconds,
                vote_seconds = EXCLUDED.vote_seconds,
                night_seconds = EXCLUDED.night_seconds,
                tie_rule = EXCLUDED.tie_rule,
                mafia_vote_rule = EXCLUDED.mafia_vote_rule,
                reveal_roles = EXCLUDED.reveal_roles,
                voice = EXCLUDED.voice,
                updated_at = now()
            """,
            guild_id, settings.discussion_seconds, settings.vote_seconds,
            settings.night_seconds, settings.tie_rule.value, settings.mafia_rule.value,
            settings.reveal_roles, settings.voice))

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
