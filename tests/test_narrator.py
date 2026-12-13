"""The spoken narrator, without Discord or a real voice connection."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import imageio_ffmpeg
import pytest
from fakes import make_lobby_channel
from test_day import bot, started  # noqa: F401 (fixture)

from bot.db.repo import Settings
from bot.engine import NightResult, SaveNotice
from bot.services import game_runner, narrator
from bot.services.narrator import LINES, Narration


class Voice:
    """A voice connection that "plays" each clip at once."""

    def __init__(self):
        self.played = []
        self.disconnect = AsyncMock()
        self.stop = MagicMock()

    def play(self, source, *, after):
        self.played.append(source)
        after(None)


def room(voice):
    channel = MagicMock()
    channel.guild.voice_client = None
    channel.connect = AsyncMock(return_value=voice)
    return channel


@pytest.fixture
def clips(tmp_path, monkeypatch):
    """Default clips for two moments, and FFmpeg replaced by the file it would read."""
    (tmp_path / "night.wav").write_bytes(b"default night")
    (tmp_path / "town_wins.mp3").write_bytes(b"default win")
    monkeypatch.setattr(narrator, "CLIP_DIR", tmp_path)
    monkeypatch.setattr(discord, "FFmpegPCMAudio",
                        lambda path, **_: open(path, "rb").read())
    return tmp_path


async def test_an_upload_wins_and_a_moment_without_a_clip_is_silent(clips):
    voice = Voice()
    narration = Narration(room(voice), {"night": ("night.mp3", b"our night")})
    for moment in ("night", "discussion", "town_wins"):
        narration.say(moment)
    narration.finish()
    await narration.task
    assert voice.played == [b"our night", b"default win"]
    voice.disconnect.assert_awaited_once()


async def test_stopping_leaves_at_once(clips):
    voice = Voice()
    narration = Narration(room(voice), {})
    await asyncio.sleep(0.01)
    await narration.stop()
    voice.disconnect.assert_awaited_once()


async def test_a_failed_connection_is_only_logged(clips, caplog):
    channel = room(Voice())
    channel.connect.side_effect = RuntimeError("PyNaCl library needed")
    narration = Narration(channel, {})
    narration.say("night")
    await narration.task
    assert "narrator stopped" in caplog.text


def test_the_real_ffmpeg_is_there():
    assert imageio_ffmpeg.get_ffmpeg_exe()


async def test_the_voice_tells_no_more_than_the_card(bot):
    lobby = await started(bot)
    for notice, line in ((SaveNotice.NAMED, "morning_saved"),
                         (SaveNotice.SILENT, "morning_quiet")):
        lobby.settings = Settings(announce_saves=notice)
        assert game_runner.morning_line(lobby, NightResult(saved=101)) == line
    assert game_runner.morning_line(lobby, NightResult(killed=101)) == "morning_death"


async def test_a_night_is_read_out_in_order(bot):
    lobby = await started(bot, night_seconds=0)
    said = []
    lobby.narration = SimpleNamespace(say=said.append, stop=AsyncMock())
    await game_runner.play_night(bot, lobby)
    assert said[:4] == ["night", "mafia_turn", "doctor_turn", "detective_turn"]
    assert said[4].startswith("morning_") and set(said) <= set(LINES)


@pytest.mark.parametrize("on, in_voice, joins",
                         [(True, True, True), (False, True, False), (True, False, False)])
async def test_when_the_narrator_joins(bot, clips, on, in_voice, joins):
    lobby = await started(bot)
    lobby.settings = Settings(narrator=on)
    channel = room(Voice())
    channel.permissions_for.return_value = discord.Permissions.all()
    host = SimpleNamespace(voice=SimpleNamespace(channel=channel) if in_voice else None)
    lobby.members = {lobby.host_id: host}
    bot.repo.get_voice = AsyncMock(return_value={})
    await game_runner.start_narrator(bot, lobby, make_lobby_channel().guild)
    assert (lobby.narration is not None) is joins
    await game_runner.hush(lobby)
