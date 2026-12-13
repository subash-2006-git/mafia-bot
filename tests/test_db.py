"""Against the real database, inside a throwaway schema. Skipped without .env."""

import secrets
from pathlib import Path

import pytest
from dotenv import dotenv_values

from bot.db.migrate import migrate
from bot.db.pool import create_pool
from bot.db.repo import (LeaderboardEntry, PlayerStats, Repository, Settings,
                         StatsSummary)
from bot.engine import MafiaRule, Role, SaveNotice, Team, TieRule
from bot.services.layout import LayoutIds

ENV = dotenv_values(Path(__file__).resolve().parent.parent / ".env")
# The direct URL: the pooled one does not allow setting search_path.
DSN = ENV.get("DATABASE_URL_UNPOOLED")

pytestmark = pytest.mark.skipif(not DSN, reason="DATABASE_URL_UNPOOLED not set")

ROLES = {1: Role.MAFIA, 2: Role.DOCTOR, 3: Role.DETECTIVE, 4: Role.CIVILIAN, 5: Role.CIVILIAN}


@pytest.fixture
async def repo():
    schema = f"mafia_test_{secrets.token_hex(6)}"
    admin = await create_pool(DSN)
    await admin.execute(f"CREATE SCHEMA {schema}")
    try:
        # Neon ignores search_path as a startup setting, so set it on every checkout.
        pool = await create_pool(
            DSN, setup=lambda conn: conn.execute(f"SET search_path TO {schema}"))
        try:
            # Never write outside the throwaway schema.
            assert await pool.fetchval("SELECT current_schema()") == schema
            assert await migrate(pool) == ["001_init.sql", "002_voice.sql", "003_turn_time.sql",
                                           "004_dashboard.sql", "005_layout.sql",
                                           "006_artwork.sql",
                                           "007_rules.sql",
                                           "008_voice.sql", "009_chat.sql"]
            assert await migrate(pool) == []
            yield Repository(pool)
        finally:
            await pool.close()
    finally:
        await admin.execute(f"DROP SCHEMA {schema} CASCADE")
        await admin.close()


async def test_settings(repo):
    assert await repo.get_settings(10) == Settings()
    custom = Settings(120, 30, 45, TieRule.REVOTE, MafiaRule.MAJORITY, True, False)
    await repo.save_settings(10, custom)
    assert await repo.get_settings(10) == custom
    await repo.save_settings(10, Settings())
    assert await repo.get_settings(10) == Settings()
    assert await repo.get_settings(11) == Settings()


async def test_dashboard_fields(repo):
    assert await repo.needs_migration() is False
    custom = Settings(first_night_seconds=30, extra_player_seconds=0,
                      role_bands=((1, 0, 1), (3, 1, 1), (4, 3, 3)))
    await repo.save_settings(12, custom)
    assert await repo.get_settings(12) == custom
    await repo.record_start(12, 100, 1, ROLES)
    assert await repo.known_guilds() == [12]
    (game,) = await repo.recent_games(12)
    assert (game.status, game.winner, game.players) == ("active", None, 5)


async def test_layout(repo):
    assert await repo.get_layout(20) == LayoutIds()
    await repo.save_layout(20, LayoutIds(1, 2, None, 4))
    await repo.save_layout(20, LayoutIds(1, 2, 3, 4))
    assert await repo.get_layout(20) == LayoutIds(1, 2, 3, 4)


async def test_artwork(repo):
    assert await repo.get_art(30) == {}
    await repo.save_art(30, "night", "night.png", b"one")
    await repo.save_art(30, "night", "night.gif", b"two")
    assert await repo.get_art(30) == {"night": ("night.gif", b"two")}
    assert await repo.art_moments(30) == {"night"}
    await repo.delete_art(30, "night")
    assert await repo.get_art(30) == {}


async def test_finished_games_count(repo):
    first = await repo.record_start(10, 100, 1, ROLES)
    assert await repo.finish_game(first, Team.MAFIA, [1, 2]) is True
    assert await repo.finish_game(first, Team.TOWN, []) is False  # already finished
    second = await repo.record_start(10, 101, 1, ROLES)
    await repo.finish_game(second, Team.TOWN, [2, 3, 4])

    assert await repo.stats(10, 1) == PlayerStats(2, 1, 1, 2, 1)
    assert await repo.stats(10, 2) == PlayerStats(2, 1, 2, 0, 0)
    assert await repo.stats(10, 99) == PlayerStats()
    assert await repo.stats(11, 1) == PlayerStats()  # other server
    assert await repo.leaderboard(10, limit=2) == [
        LeaderboardEntry(1, 1, 2), LeaderboardEntry(2, 1, 2)]
    assert await repo.leaderboard(11) == []


async def test_cancelled_games_do_not_count(repo):
    game = await repo.record_start(10, 100, 1, ROLES)
    await repo.cancel_game(game)
    await repo.record_start(11, 200, 1, ROLES)
    assert await repo.cancel_unfinished() == [(11, 200)]
    assert await repo.cancel_unfinished() == []
    assert await repo.finish_game(game, Team.TOWN, []) is False
    assert await repo.stats(10, 1) == PlayerStats()


async def test_summary(repo):
    assert await repo.summary(10) == StatsSummary()
    for winner in (Team.TOWN, Team.MAFIA, Team.TOWN):
        game_id = await repo.record_start(10, 500, 1, ROLES)
        assert await repo.finish_game(game_id, winner, [1])
    await repo.cancel_game(await repo.record_start(10, 500, 1, ROLES))
    summary = await repo.summary(10)
    assert (summary.games, summary.town_wins, summary.average_players) == (3, 2, 5.0)
    assert summary.roles == {"mafia": (3, 1), "doctor": (3, 2), "detective": (3, 2),
                             "civilian": (6, 4)}
    assert await repo.summary(11) == StatsSummary()


async def test_optional_rules(repo):
    custom = Settings(announce_saves=SaveNotice.SILENT, doctor_self_save=False,
                      doctor_repeat_save=True, anonymous_votes=True, first_night_kill=False,
                      narrator=False, slowmode_seconds=0, sticky_cards=False)
    await repo.save_settings(10, custom)
    assert await repo.get_settings(10) == custom


async def test_voice_clips(repo):
    await repo.save_voice(10, "night", "night.mp3", b"ID3one")
    await repo.save_voice(10, "night", "night.wav", b"two")
    assert await repo.load_voice(10) == {"night": ("night.wav", b"two")}
    assert await repo.voice_moments(10) == {"night"} and await repo.voice_moments(11) == set()
    await repo.delete_voice(10, "night")
    assert await repo.get_voice(10) == {}
