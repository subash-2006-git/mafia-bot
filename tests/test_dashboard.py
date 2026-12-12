"""The local dashboard, with a pretend database and Discord."""

import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from bot.db.repo import (DatabaseUnavailable, GameRecord, LeaderboardEntry, Settings)
from bot.engine import TieRule
from dashboard.app import TOKEN, create_app
from dashboard.forms import parse

PORT = 8080
HOST = {"Host": f"127.0.0.1:{PORT}"}
URL = "/g/5/settings"


def form(**changes):
    data = {"first_night_seconds": "15", "night_seconds": "40", "discussion_seconds": "90",
            "extra_player_seconds": "15", "vote_seconds": "60", "tie_rule": "none",
            "mafia_rule": "majority", "voice": "on", "action": "save"}
    for row, counts in enumerate(((1, 1, 1), (2, 1, 1), (3, 2, 2))):
        data |= {f"role_{row}_{column}": str(n) for column, n in enumerate(counts)}
    return data | changes


@pytest.fixture
async def site():
    repo = AsyncMock()
    repo.needs_migration.return_value = False
    repo.load_settings.return_value = Settings()
    repo.leaderboard.return_value = [LeaderboardEntry(7, 2, 4)]
    repo.recent_games.return_value = [
        GameRecord(3, "finished", "town", datetime(2026, 12, 1, 20, 5, tzinfo=timezone.utc), 6)]
    directory = AsyncMock()
    directory.guilds.return_value = {5: "<b>Soul</b>"}
    directory.names.return_value = {7: "<script>x</script>"}
    app = create_app(repo, directory, PORT)
    async with TestClient(TestServer(app)) as client:
        yield client, repo, app[TOKEN]


def test_form_parsing():
    assert parse(form()) == Settings()
    changed = parse(form(tie_rule="revote", role_0_1="0", voice="off"))
    assert changed.tie_rule is TieRule.REVOTE
    assert changed.role_bands == ((1, 0, 1), (2, 1, 1), (3, 2, 2))
    for bad in ({"night_seconds": "5"}, {"vote_seconds": "abc"}, {"role_0_0": "4"},
                {"tie_rule": "coin"}, {"first_night_seconds": "-1"}):
        with pytest.raises(ValueError):
            parse(form(**bad))


async def test_shows_and_saves_settings(site):
    client, repo, token = site
    page = await client.get(URL, headers=HOST)
    text = await page.text()
    assert page.status == 200 and 'value="40"' in text and token in text
    assert "&lt;b&gt;Soul" in text and "<b>Soul" not in text
    assert "default-src 'none'" in page.headers["Content-Security-Policy"]

    saved = await client.post(URL, headers=HOST, data=form(token=token, night_seconds="30"))
    assert "Saved" in await saved.text()
    repo.save_settings.assert_awaited_once_with(5, Settings(night_seconds=30))

    await client.post(URL, headers=HOST, data={"token": token, "action": "reset"})
    repo.save_settings.assert_awaited_with(5, Settings())


async def test_refuses_what_it_should(site):
    client, repo, token = site
    assert (await client.post(URL, headers=HOST, data=form())).status == 403  # no token
    assert (await client.post(URL, headers=HOST, data=form(token="é"))).status == 403
    assert (await client.get(URL, headers={"Host": "evil.example:8080"})).status == 403
    assert (await client.get("/g/6/settings", headers=HOST)).status == 404
    bad = await client.post(URL, headers=HOST, data=form(token=token, role_0_0="9"))
    assert "Not saved" in await bad.text()
    repo.save_settings.assert_not_awaited()


async def test_stats(site):
    client, _, _ = site
    text = await (await client.get("/g/5/stats", headers=HOST)).text()
    assert "Town won" in text and "50%" in text
    assert "&lt;script&gt;" in text and "<script>" not in text


async def test_database_problems(site):
    client, repo, _ = site
    repo.needs_migration.return_value = True
    text = await (await client.get(URL, headers=HOST)).text()
    assert "bot.db.migrate" in text and "<form" not in text
    repo.needs_migration.side_effect = DatabaseUnavailable()
    assert "be reached" in await (await client.get(URL, headers=HOST)).text()
