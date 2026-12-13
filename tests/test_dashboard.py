"""The local dashboard, with a pretend database and Discord."""

import asyncio
import io
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from discord_server import BOT, Server

from bot.db.repo import (DatabaseUnavailable, GameRecord, LeaderboardEntry, Settings,
                         StatsSummary)
from bot.engine import TieRule
from bot.services import narrator
from bot.services.layout import LayoutIds
from dashboard import channels
from dashboard.app import MAX_UPLOAD, TOKEN, create_app
from dashboard.channels import ChannelManager
from dashboard.forms import parse

PORT = 8080
HOST = {"Host": f"127.0.0.1:{PORT}"}
URL = "/g/5/settings"


def form(**changes):
    data = {"first_night_seconds": "15", "night_seconds": "40", "discussion_seconds": "90",
            "extra_player_seconds": "15", "vote_seconds": "60", "tie_rule": "none",
            "mafia_rule": "majority", "voice": "on", "announce_saves": "named",
            "doctor_self_save": "on", "first_night_kill": "on", "narrator": "on", "action": "save",
            "slowmode_seconds": "15", "sticky_cards": "on"}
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
    repo.summary.return_value = StatsSummary(4, 3, 6.5, {"mafia": (4, 1), "doctor": (4, 3)})
    directory = AsyncMock()
    directory.guilds.return_value = {5: "<b>Soul</b>"}
    directory.names.return_value = {7: "<script>x</script>"}
    server = Server()
    fake = MagicMock()
    fake.user.id = BOT
    fake.fetch_guild = AsyncMock(return_value=server)
    manager = ChannelManager("x")
    manager.client = fake
    repo.load_layout.return_value = LayoutIds()
    repo.server = server
    app = create_app(repo, directory, manager, PORT)
    async with TestClient(TestServer(app)) as client:
        yield client, repo, app[TOKEN]


async def test_a_refused_form_keeps_what_was_typed(site):
    client, repo, token = site
    data = form(token=token, role_0_0="4", night_seconds="33", tie_rule="revote",
                reveal_roles="on")
    del data["voice"]
    text = await (await client.post(URL, headers=HOST, data=data)).text()
    assert "Not saved." in text and 'value="33"' in text and 'value="4"' in text
    assert 'value="revote" selected' in text and 'name="reveal_roles" checked' in text
    assert 'name="voice" checked' not in text
    repo.save_settings.assert_not_awaited()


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
    assert "75%" in text and "6.5" in text and "Doctor" in text and "Civilian" not in text


async def test_script_is_served_and_only_from_here(site):
    client, _, _ = site
    page = await client.get(URL, headers=HOST)
    assert "script-src 'self';" in page.headers["Content-Security-Policy"]
    assert '<script src="/static/dashboard.js" defer></script>' in await page.text()
    script = await client.get("/static/dashboard.js", headers=HOST)
    assert script.status == 200 and script.content_type == "text/javascript"


async def test_settings_show_presets_and_round_length(site):
    client, repo, _ = site
    text = await (await client.get(URL, headers=HOST)).text()
    assert 'aria-pressed="true" data-preset' in text and "up to 6 minutes" in text
    assert "2 at 5 players" in text and "6 at 10 players" in text
    repo.load_settings.return_value = Settings(night_seconds=100)
    text = await (await client.get(URL, headers=HOST)).text()
    assert 'aria-pressed="true"' not in text and "up to 9 minutes" in text


async def test_database_problems(site):
    client, repo, _ = site
    repo.needs_migration.return_value = True
    text = await (await client.get(URL, headers=HOST)).text()
    assert "bot.db.migrate" in text and "<form" not in text
    repo.needs_migration.side_effect = DatabaseUnavailable()
    assert "be reached" in await (await client.get(URL, headers=HOST)).text()


CHANNELS = "/g/5/channels"


async def act(client, token, **data):
    response = await client.post(CHANNELS, headers=HOST, data={"token": token} | data)
    return await response.text()


async def test_set_up_choose_and_rename(site):
    client, repo, token = site
    server = repo.server
    assert "Set up channels" in await (await client.get(CHANNELS, headers=HOST)).text()

    assert "Created #mafia-lobby" in await act(client, token, action="setup")
    saved = repo.save_layout.await_args.args[1]
    assert saved.lobby == server.named("mafia-lobby").id
    repo.load_layout.return_value = saved

    other = server.add(discord.TextChannel, "<i>chat</i>")
    choice = dict(action="choose", play=str(saved.play), lobby=str(other.id),
                  voice=str(saved.voice), archive=str(saved.archive))
    page = await act(client, token, **choice)
    assert "&lt;i&gt;chat" in page and "<i>chat" not in page
    assert repo.save_layout.await_args.args[1].lobby == other.id

    repo.save_layout.reset_mock()
    assert "must be different" in await act(client, token, **choice | {"archive": choice["play"]})
    assert "isn&#x27;t in this server" in await act(
        client, token, **choice | {"lobby": str(saved.play)})
    repo.save_layout.assert_not_awaited()

    assert "Renamed 1" in await act(client, token, action="rename", name_play="Town Square")
    assert server.named("Town Square").id == saved.play
    assert repo.save_layout.await_args.args[1].play == saved.play


async def test_a_long_wait_is_given_up(site, monkeypatch):
    client, repo, token = site
    await act(client, token, action="setup")

    async def wait_for_discord(**_):
        await asyncio.sleep(60)

    monkeypatch.setattr(channels, "WAIT_SECONDS", 0.1)
    repo.server.named("mafia-lobby").edit.side_effect = wait_for_discord
    assert "making us wait" in await act(client, token, action="rename", name_lobby="x")


async def test_delete_asks_first(site):
    client, repo, token = site
    server = repo.server
    await act(client, token, action="setup")
    archive = server.named("📁 Mafia Archive")
    old = server.add(discord.TextChannel, "mafia-game-1", archive, hidden=True)
    lobby = server.named("mafia-lobby")
    ticked = {f"game_{old.id}": "on", f"game_{lobby.id}": "on"}

    assert "Tick the channels" in await act(client, token, action="delete")
    asked = await act(client, token, action="delete", **ticked)
    assert "cannot be undone" in asked and "#mafia-game-1" in asked
    assert "#mafia-lobby" not in asked
    old.delete.assert_not_awaited()

    forged = await client.post(CHANNELS, headers=HOST,
                               data={"action": "delete_confirmed"} | ticked)
    assert forged.status == 403
    old.delete.assert_not_awaited()

    done = await act(client, token, action="delete_confirmed", **ticked)
    assert "Deleted 1" in done and "1 could not" in done
    old.delete.assert_awaited_once()
    lobby.delete.assert_not_awaited()


async def test_artwork_upload(site, artwork):
    client, repo, token = site
    repo.art_moments.return_value = set()
    repo.load_art.return_value = {}
    (artwork / "night.gif").write_bytes(b"GIF89a-default")
    url = "/g/5/artwork"

    assert "Night" in await (await client.get(url, headers=HOST)).text()
    shown = await client.get("/g/5/art/night", headers=HOST)
    assert shown.content_type == "image/gif" and await shown.read() == b"GIF89a-default"
    assert (await client.get("/g/5/art/nothing", headers=HOST)).status == 404

    async def upload(contents, **extra):
        data = {"token": token, "moment": "night", "action": "upload"} | extra
        data["file"] = io.BytesIO(contents)
        return await client.post(url, headers=HOST, data=data)

    png = b"\x89PNG\r\n\x1a\nrest"
    assert "Saved" in await (await upload(png)).text()
    repo.save_art.assert_awaited_once_with(5, "night", "night.png", png)

    repo.save_art.reset_mock()
    assert "Not saved" in await (await upload(b"<script>")).text()
    assert "over 4 MB" in await (await upload(png + b"0" * MAX_UPLOAD)).text()
    assert (await upload(png, moment="../x")).status == 400
    assert (await upload(png, token="no")).status == 403
    repo.save_art.assert_not_awaited()

    await client.post(url, headers=HOST,
                      data={"token": token, "moment": "night", "action": "reset"})
    repo.delete_art.assert_awaited_once_with(5, "night")



async def test_voice_upload(site, tmp_path, monkeypatch):
    client, repo, token = site
    monkeypatch.setattr(narrator, "CLIP_DIR", tmp_path)
    repo.voice_moments.return_value = set()
    repo.load_voice.return_value = {}
    url = "/g/5/voice"
    page = await client.get(url, headers=HOST)
    assert "media-src 'self'" in page.headers["Content-Security-Policy"]
    assert "Silent: no clip yet" in await page.text()
    assert (await client.get("/g/5/clip/night", headers=HOST)).status == 404

    def upload(data):
        body = FormData({"token": token, "moment": "night", "action": "upload"})
        body.add_field("file", data, filename="x.bin")
        return client.post(url, headers=HOST, data=body)

    assert "Saved for Night falls" in await (await upload(b"ID3 sound")).text()
    repo.save_voice.assert_awaited_once_with(5, "night", "night.mp3", b"ID3 sound")
    repo.save_voice.reset_mock()
    assert "Not saved." in await (await upload(b"not a sound")).text()
    repo.save_voice.assert_not_awaited()

    repo.load_voice.return_value = {"night": ("night.m4a", b"mine")}
    played = await client.get("/g/5/clip/night", headers=HOST)
    assert played.content_type == "audio/mp4" and await played.read() == b"mine"
    await client.post(url, headers=HOST,
                      data={"token": token, "moment": "night", "action": "reset"})
    repo.delete_voice.assert_awaited_once_with(5, "night")


def test_chat_settings_are_read_and_limited():
    saved = parse(form(slowmode_seconds="0", sticky_cards="on"))
    assert (saved.slowmode_seconds, saved.sticky_cards) == (0, True)
    with pytest.raises(ValueError, match="Slow mode"):
        parse(form(slowmode_seconds="121"))
