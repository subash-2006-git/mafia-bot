from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from fakes import Target, make_lobby_channel

from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import Settings
from bot.engine import Role
from bot.services import game_runner
from bot.services.voice import VoiceControl

ROOM = 700


class Player(Target):
    """A member whose voice state follows the bot's edits."""

    def __init__(self, id, channel_id=ROOM, *, mute=False, may_mute=True):
        super().__init__(id)
        channel = MagicMock(id=channel_id)
        channel.permissions_for.return_value = discord.Permissions(mute_members=may_mute)
        self.voice = SimpleNamespace(channel=channel, mute=mute)
        self.edit = AsyncMock(side_effect=self._edit)

    async def _edit(self, *, mute, reason):
        self.voice.mute = mute


async def test_mutes_and_unmutes():
    control, a, b = VoiceControl(), Player(1), Player(2)
    await control.set_muted(9, ROOM, {1: a, 2: b}, {1, 2})
    assert a.voice.mute and b.voice.mute
    await control.set_muted(9, ROOM, {1: a, 2: b}, {2})
    assert (a.voice.mute, b.voice.mute) == (False, True)
    await control.release(9)
    assert not b.voice.mute and control.muted == set()


async def test_moderator_mute_is_left_alone():
    control, player = VoiceControl(), Player(1, mute=True)
    await control.set_muted(9, ROOM, {1: player}, {1})
    await control.release(9)
    player.edit.assert_not_awaited()
    assert player.voice.mute


async def test_leaving_muted_is_undone_on_return():
    control, player = VoiceControl(), Player(1)
    await control.set_muted(9, ROOM, {1: player}, {1})
    connected, player.voice = player.voice, None
    await control.release(9)  # can't change it while they're gone
    player.voice = connected
    await control.member_changed(9, player)
    assert not player.voice.mute


async def test_other_channels_are_not_muted():
    control, player = VoiceControl(), Player(1, channel_id=1)
    await control.set_muted(9, ROOM, {1: player}, {1})
    player.edit.assert_not_awaited()
    player.voice.channel.id = ROOM  # they move into the game's channel at night
    await control.member_changed(9, player)
    assert player.voice.mute


async def test_failed_unmute_is_retried():
    control, player = VoiceControl(), Player(1)
    await control.set_muted(9, ROOM, {1: player}, {1})
    player.edit.side_effect = discord.HTTPException(MagicMock(status=500), "no")
    await control.release(9)
    assert (9, 1) in control.muted
    player.edit.side_effect = player._edit
    await control.member_changed(9, player)
    assert not player.voice.mute


@pytest.fixture
async def bot():
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
    yield bot
    await bot.close()


async def start(bot, settings=Settings(night_seconds=0), **host):
    bot.repo.get_settings = AsyncMock(return_value=settings)
    people = {uid: Player(uid, **(host if uid == 100 else {})) for uid in range(100, 107)}
    lobby = bot.lobbies.create(1, 50, 100)
    for uid in range(101, 107):
        lobby.join(uid)
    lobby.begin(100)
    channel = make_lobby_channel()
    channel.guild.fetch_member = AsyncMock(side_effect=people.__getitem__)
    assert await game_runner.start_game(bot, lobby, channel)
    return lobby, people


def muted(people):
    return {uid for uid, p in people.items() if p.voice.mute}


async def test_night_day_and_cancel(bot):
    lobby, people = await start(bot)
    assert lobby.voice_channel_id == ROOM
    lobby.game.resolve_night()
    lobby.game.start_vote()
    lobby.game.resolve_vote()

    seen = []
    send = lobby.channels.channel.send

    async def record(*args, **kwargs):
        seen.append(muted(people))
        return AsyncMock()

    send.side_effect = record
    victim = next(p.id for p in lobby.game.living(Role.CIVILIAN))
    for actor in lobby.game.living(Role.MAFIA):
        lobby.game.night_action(actor.id, victim)
    await game_runner.play_night(bot, lobby)

    assert seen[0] == set(people)  # everyone at night
    assert muted(people) == {victim}  # only the dead by morning
    await game_runner.teardown(bot, lobby)
    assert muted(people) == set()


@pytest.mark.parametrize("settings, host", [
    (Settings(voice=False), {}),
    (Settings(), {"may_mute": False}),
])
async def test_text_only_when_off_or_not_allowed(bot, settings, host):
    lobby, people = await start(bot, settings, **host)
    assert lobby.voice_channel_id is None
    await game_runner.mute(bot, lobby, set(people))
    assert muted(people) == set()


async def test_everyone_is_muted_while_getting_ready(bot):
    lobby, people = await start(bot)
    await game_runner.before_first_night(bot, lobby)
    assert muted(people) == set(people)
    await game_runner.teardown(bot, lobby)
    assert muted(people) == set()

