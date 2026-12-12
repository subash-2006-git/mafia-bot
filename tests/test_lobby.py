from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from fakes import make_lobby_channel

from bot.client import MafiaBot
from bot.config import Config
from bot.services.lobby import LobbyError, LobbyManager
from bot.views.lobby import LobbyView

GUILD = 1


def interaction_for(bot, user_id, *, manage_guild=False):
    interaction = AsyncMock()
    interaction.client = bot
    interaction.guild_id = GUILD
    interaction.channel_id = 50
    interaction.user.id = user_id
    interaction.permissions.manage_guild = manage_guild
    if not hasattr(bot, "test_channel"):
        bot.test_channel = make_lobby_channel()
    interaction.channel = bot.test_channel
    interaction.channel.get_partial_message.return_value = AsyncMock()
    interaction.original_response.return_value = MagicMock(id=77)
    return interaction


@pytest.fixture
async def bot():
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
    yield bot
    await bot.close()


async def run(bot, name, user_id, **kwargs):
    interaction = interaction_for(bot, user_id, **kwargs)
    await bot.mafia.get_command(name).callback(interaction)
    return interaction


async def press(bot, view, label, user_id):
    interaction = interaction_for(bot, user_id)
    button = next(item for item in view.children if item.label == label)
    if await view.interaction_check(interaction):
        await button.callback(interaction)
    return interaction


def reply(interaction):
    return interaction.response.send_message.await_args.args[0]


async def open_lobby(bot, players=1):
    await run(bot, "create", 100)
    lobby = bot.lobbies.get(GUILD)
    for user_id in range(101, 100 + players):
        await press(bot, lobby.view, "Join", user_id)
    return lobby


def test_manager_limits():
    manager = LobbyManager()
    lobby = manager.create(1, 2, 0)
    with pytest.raises(LobbyError):
        manager.create(1, 3, 9)
    manager.create(2, 3, 9)  # another server is fine
    for user_id in range(1, 20):
        lobby.join(user_id)
    for bad in (20, 5):  # full, duplicate
        with pytest.raises(LobbyError):
            lobby.join(bad)


async def test_create_and_join(bot):
    lobby = await open_lobby(bot, 3)
    assert lobby.players == [100, 101, 102]
    assert lobby.message is not None
    assert "already has" in reply(await run(bot, "create", 200))
    assert "already in" in reply(await press(bot, lobby.view, "Join", 101))


async def test_host_passes_on_and_empty_lobby_closes(bot):
    lobby = await open_lobby(bot, 2)
    await press(bot, lobby.view, "Leave", 100)
    assert lobby.host_id == 101
    last = await press(bot, lobby.view, "Leave", 101)
    assert last.response.edit_message.await_args.kwargs["view"] is None
    assert bot.lobbies.get(GUILD) is None
    assert "closed" in reply(await press(bot, lobby.view, "Join", 102))


async def test_start_rules(bot):
    lobby = await open_lobby(bot, 4)
    assert "at least 5" in reply(await press(bot, lobby.view, "Start", 100))
    await press(bot, lobby.view, "Join", 104)
    assert "Only the host" in reply(await press(bot, lobby.view, "Start", 101))

    interaction = await press(bot, lobby.view, "Start", 100)
    assert set(lobby.game.players) == {100, 101, 102, 103, 104}
    interaction.response.defer.assert_awaited_once()
    assert interaction.edit_original_response.await_args.kwargs["view"] is None
    assert "already started" in reply(await press(bot, lobby.view, "Join", 105))
    assert "already started" in reply(await press(bot, lobby.view, "Start", 100))


async def test_cancel_during_start(bot):
    lobby = await open_lobby(bot, 5)

    async def cancel_while_loading(guild_id):
        bot.lobbies.remove(lobby)

    bot.repo.get_settings = cancel_while_loading
    interaction = await press(bot, lobby.view, "Start", 100)
    assert lobby.game is None
    interaction.edit_original_response.assert_not_awaited()


async def test_cancel(bot):
    assert "no game" in reply(await run(bot, "cancel", 100))
    lobby = await open_lobby(bot, 2)
    assert "Only the host" in reply(await run(bot, "cancel", 101))
    await run(bot, "cancel", 999, manage_guild=True)
    assert bot.lobbies.get(GUILD) is None
    assert lobby.message.edit.await_args.kwargs["view"] is None
    assert lobby.view.is_finished()


async def test_status(bot):
    assert "No game" in reply(await run(bot, "status", 100))
    await open_lobby(bot, 2)
    text = reply(await run(bot, "status", 100))
    assert "Waiting" in text and "<@101>" in text


async def test_timeout_closes_only_an_open_lobby(bot):
    lobby = await open_lobby(bot, 5)
    view: LobbyView = lobby.view
    await view.on_timeout()
    assert bot.lobbies.get(GUILD) is None
    lobby.message.edit.assert_awaited_once()

    other = await open_lobby(bot, 5)
    await press(bot, other.view, "Start", 100)
    await other.view.on_timeout()
    assert bot.lobbies.get(GUILD) is other


async def test_everyone_who_joins_is_asked_to_open_dms(bot):
    host = await run(bot, "create", 100)
    lobby = bot.lobbies.get(GUILD)
    joiner = await press(bot, lobby.view, "Join", 101)
    for interaction in (host, joiner):
        call = interaction.followup.send.await_args
        assert "Turn on your DMs" in call.args[0] and call.kwargs["ephemeral"]

    again = await press(bot, lobby.view, "Join", 101)  # refused, so no reminder
    again.followup.send.assert_not_awaited()
