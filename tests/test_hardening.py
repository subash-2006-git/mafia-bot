from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from bot import client
from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import Repository
from bot.services.channels import GameChannels, set_speakers
from bot.views.common import SafeView


@pytest.fixture
async def bot(monkeypatch):
    monkeypatch.setattr(client, "STALE_AFTER_SECONDS", 0)
    bot = MafiaBot(Config(token="x"))
    yield bot
    await bot.close()


def interaction(*, answered=False, kind=discord.InteractionType.component):
    mock = AsyncMock()
    mock.type = kind
    mock.response.is_done = MagicMock(return_value=answered)
    return mock


def http_error(cls=discord.HTTPException, status=500):
    return cls(MagicMock(status=status), "no")


async def test_leftover_games_are_hidden(bot):
    bot.repo = AsyncMock(spec=Repository)
    bot.repo.pool = None
    bot.repo.cancel_unfinished.return_value = [(1, 10), (2, 20), (3, 30)]
    first, third = AsyncMock(), AsyncMock()
    bot.fetch_channel = AsyncMock(
        side_effect=[first, http_error(discord.NotFound, 404), third])
    await bot.clean_up_unfinished()
    first.edit.assert_awaited_once()
    third.edit.assert_awaited_once()
    first.delete.assert_not_awaited()


async def test_stale_button_gets_an_answer(bot):
    stale = interaction()
    await bot.on_interaction(stale)
    assert "over" in stale.response.send_message.await_args.args[0]


@pytest.mark.parametrize("kwargs", [
    {"answered": True}, {"kind": discord.InteractionType.application_command}])
async def test_handled_interactions_are_left_alone(bot, kwargs):
    mock = interaction(**kwargs)
    await bot.on_interaction(mock)
    mock.response.send_message.assert_not_awaited()
    mock.followup.send.assert_not_awaited()


@pytest.mark.parametrize("answered", [False, True])
async def test_errors_reach_the_user(bot, answered, caplog):
    for handler in (lambda i: bot.tree.on_error(i, discord.app_commands.AppCommandError("boom")),
                    lambda i: SafeView().on_error(i, RuntimeError("boom"), MagicMock())):
        mock = interaction(answered=answered)
        await handler(mock)
        used = mock.followup.send if answered else mock.response.send_message
        assert "went wrong" in used.await_args.args[0]
    assert "boom" in caplog.text


async def test_permission_update_failure_does_not_end_the_game():
    member = object()
    channel = AsyncMock()
    channel.edit.side_effect = http_error()
    channels = GameChannels(channel, AsyncMock(), {member: discord.PermissionOverwrite()})
    await set_speakers(channels, {1: member}, chat=[1], thread=[1])
    assert "couldn't update" in channel.send.await_args.args[0]
