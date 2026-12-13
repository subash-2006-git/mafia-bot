import asyncio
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
    interaction.guild.channels = []  # no Mafia channels set up
    interaction.guild.id = GUILD
    interaction.user.guild.roles = []  # a plain list, as in discord.py
    interaction.user.guild.create_role = AsyncMock(return_value=MagicMock(mention="<@&1>"))
    interaction.permissions.manage_guild = manage_guild
    if not hasattr(bot, "test_channel"):
        bot.test_channel = make_lobby_channel()
    interaction.channel = bot.test_channel
    interaction.channel.get_partial_message.return_value = AsyncMock(id=77)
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
    interaction.message.id = 77  # buttons are pressed on the lobby card itself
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


def member_of(guild, user_id):
    member = AsyncMock()
    member.id, member.guild = user_id, guild
    return member


async def test_ping_role_lasts_as_long_as_the_game(bot):
    role = MagicMock()
    role.name = "Mafia Ping"
    guild = MagicMock(roles=[])
    guild.create_role = AsyncMock(return_value=role)
    host, friend = member_of(guild, 100), member_of(guild, 101)

    interaction = interaction_for(bot, 100)
    interaction.user = host
    await bot.mafia.get_command("create").callback(interaction)
    lobby = bot.lobbies.get(GUILD)
    host.add_roles.assert_awaited_once_with(role, reason="Joined a Mafia game")
    guild.create_role.assert_awaited_once()
    guild.roles.append(role)  # it exists now, so it isn't made twice

    async def click(label):
        click_ = interaction_for(bot, 101)
        click_.user = friend
        await next(b for b in lobby.view.children if b.label == label).callback(click_)

    await click("Join")
    friend.add_roles.assert_awaited_once()
    guild.create_role.assert_awaited_once()
    await click("Leave")
    friend.remove_roles.assert_awaited_once()
    host.remove_roles.assert_not_awaited()

    await click("Join")
    cancel = interaction_for(bot, 100)
    cancel.user = host
    await bot.mafia.get_command("cancel").callback(cancel)
    host.remove_roles.assert_awaited_once()
    assert friend.remove_roles.await_count == 2 and lobby.pinged == {}


async def test_no_permission_for_the_role_does_not_stop_joining(bot):
    lobby = await open_lobby(bot)
    joiner = interaction_for(bot, 101)
    joiner.user.guild.roles = []
    joiner.user.guild.create_role = AsyncMock(
        side_effect=discord.Forbidden(MagicMock(status=403), "no"))
    await next(b for b in lobby.view.children if b.label == "Join").callback(joiner)
    assert lobby.players == [100, 101] and lobby.pinged.get(101) is None


async def test_the_lobby_card_follows_the_chat(bot, monkeypatch):
    monkeypatch.setattr("bot.services.sticky.SETTLE_SECONDS", 0.01)
    lobby = await open_lobby(bot)
    channel, first, first_view = bot.test_channel, lobby.message, lobby.view
    channel.send = AsyncMock(return_value=MagicMock(id=90, edit=AsyncMock()))
    lobby.sticky.channel = channel
    lobby.sticky.pushed(80)
    await asyncio.sleep(0.05)
    assert lobby.message.id == 90 and lobby.view is not first_view
    first.delete.assert_awaited_once()
    assert first_view.is_finished() and not lobby.view.is_finished()
