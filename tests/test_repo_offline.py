"""Behaviour when there is no database, or it cannot be reached."""

import pytest

from bot.db.pool import clean_dsn, create_pool
from bot.db.repo import DatabaseUnavailable, Repository, Settings
from bot.engine import Role, Team


@pytest.fixture(params=["not configured", "unreachable"])
async def repo(request):
    if request.param == "not configured":
        yield Repository(None)
        return
    pool = await create_pool("postgresql://u:p@127.0.0.1:1/db", timeout=2)
    yield Repository(pool)
    await pool.close()


async def test_game_calls_fall_back(repo):
    assert await repo.get_settings(1) == Settings()
    assert await repo.record_start(1, 2, 3, {4: Role.MAFIA}) is None
    assert await repo.finish_game(None, Team.TOWN, []) is False
    assert await repo.finish_game(1, Team.TOWN, []) is False
    await repo.cancel_game(1)
    assert await repo.cancel_unfinished() == []


async def test_database_commands_raise(repo):
    with pytest.raises(DatabaseUnavailable):
        await repo.save_settings(1, Settings())
    with pytest.raises(DatabaseUnavailable):
        await repo.stats(1, 2)
    with pytest.raises(DatabaseUnavailable):
        await repo.leaderboard(1)


def test_clean_dsn():
    dsn = "postgresql://u:p%40w@host/db?sslmode=require&channel_binding=require"
    assert clean_dsn(dsn) == "postgresql://u:p%40w@host/db?sslmode=require"
