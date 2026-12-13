from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from fakes import Target, hidden, make_lobby_channel

from bot.client import MafiaBot
from bot.config import Config
from bot.engine import Role
from bot.services.channels import create_game_channels, build_overwrites, missing_permissions
from bot.services.game_runner import SetupError, start_game, teardown
from bot.views.role import RoleView, role_text

GUILD = 1
PEOPLE = [100, 101, 102, 103, 104]
pytestmark = pytest.mark.usefixtures("two_mafia_at_seven")


@pytest.fixture
async def bot():
    bot = MafiaBot(Config(token="x", dev_guild_id=GUILD))
    bot.tree.sync = AsyncMock(return_value=[])
    await bot.setup_hook()
    bot.repo.record_start = AsyncMock(return_value=7)
    bot.repo.cancel_game = AsyncMock()
    yield bot
    await bot.close()


def begun_lobby(bot, people=PEOPLE, total=5):
    lobby = bot.lobbies.create(GUILD, 50, people[0])
    for user_id in people[1:]:
        lobby.join(user_id)
    lobby.fill(people[0], total)
    lobby.begin(people[0])
    return lobby


async def test_start_creates_channel_and_thread(bot):
    lobby, channel = begun_lobby(bot), make_lobby_channel()
    assert await start_game(bot, lobby, channel) is True

    overwrites = channel.guild.create_text_channel.await_args.kwargs["overwrites"]
    assert overwrites[channel.guild.default_role].send_messages is False
    speakers = {t.id for t, o in overwrites.items() if o.send_messages}
    assert speakers == {*PEOPLE, 999}

    game_channel = channel.guild.create_text_channel.return_value
    assert game_channel.create_thread.await_args.kwargs["type"] is discord.ChannelType.private_thread
    thread = game_channel.create_thread.return_value
    added = {call.args[0].id for call in thread.add_user.await_args_list}
    assert added == {p.id for p in lobby.game.living(Role.MAFIA)}

    assert lobby.game_id == 7
    game_channel.send.assert_awaited_once()
    assert game_channel.send.await_args.kwargs["view"] is not None  # "My role"


async def test_game_channel_has_slow_mode(bot):
    channel = make_lobby_channel()
    await create_game_channels(channel, [], [])
    assert channel.guild.create_text_channel.await_args.kwargs["slowmode_delay"] == 15


async def test_overwrites_keep_visibility_and_stay_within_bot_permissions():
    held = discord.Permissions(view_channel=True, send_messages=True, manage_roles=True)
    channel = make_lobby_channel(held)
    moderators = Target(2)
    channel.overwrites = {
        channel.guild.default_role: discord.PermissionOverwrite(view_channel=False),
        moderators: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, manage_messages=True, manage_roles=True),
    }
    overwrites = build_overwrites(channel, [])

    assert overwrites[channel.guild.default_role].view_channel is False
    mods = overwrites[moderators]
    assert (mods.view_channel, mods.send_messages) == (True, False)
    assert mods.manage_messages is None and mods.manage_roles is None
    assert mods.add_reactions is None  # the bot doesn't hold it, so can't deny it


async def test_missing_permissions_reopens_lobby(bot):
    lobby = begun_lobby(bot)
    channel = make_lobby_channel(discord.Permissions(view_channel=True))
    assert "Manage Channels" in missing_permissions(channel)
    with pytest.raises(SetupError, match="Manage Channels"):
        await start_game(bot, lobby, channel)
    assert (lobby.started, lobby.game) == (False, None)
    assert bot.lobbies.is_current(lobby)
    channel.guild.create_text_channel.assert_not_awaited()


async def test_member_who_left(bot):
    lobby, channel = begun_lobby(bot), make_lobby_channel()
    channel.guild.fetch_member.side_effect = discord.NotFound(MagicMock(status=404), "gone")
    with pytest.raises(SetupError, match="no longer"):
        await start_game(bot, lobby, channel)
    assert not lobby.started


async def test_thread_failure_deletes_channel(bot):
    lobby, channel = begun_lobby(bot), make_lobby_channel()
    game_channel = channel.guild.create_text_channel.return_value
    game_channel.create_thread.side_effect = discord.Forbidden(MagicMock(status=403), "no")
    with pytest.raises(SetupError):
        await start_game(bot, lobby, channel)
    game_channel.delete.assert_awaited_once()
    assert not lobby.started and lobby.channels is None


async def test_cancel_during_setup(bot):
    lobby, channel = begun_lobby(bot), make_lobby_channel()
    game_channel = channel.guild.create_text_channel.return_value

    async def cancel_meanwhile(*args, **kwargs):
        bot.lobbies.remove(lobby)
        return game_channel

    channel.guild.create_text_channel.side_effect = cancel_meanwhile
    assert await start_game(bot, lobby, channel) is False
    assert hidden(game_channel)
    game_channel.delete.assert_not_awaited()
    bot.repo.record_start.assert_not_awaited()


async def test_teardown_is_repeatable(bot):
    lobby, channel = begun_lobby(bot), make_lobby_channel()
    await start_game(bot, lobby, channel)
    await teardown(bot, lobby)
    await teardown(bot, lobby)
    game_channel = channel.guild.create_text_channel.return_value
    game_channel.edit.assert_awaited_once()
    assert hidden(game_channel)
    game_channel.delete.assert_not_awaited()
    assert [c.args[0] for c in bot.repo.cancel_game.await_args_list] == [7, None]


async def test_fake_players(bot):
    lobby = begun_lobby(bot, people=[100], total=7)
    channel = make_lobby_channel()
    assert await start_game(bot, lobby, channel)
    assert len(lobby.players) == 7
    channel.guild.fetch_member.assert_awaited_once_with(100)
    bot.repo.record_start.assert_not_awaited()
    assert lobby.mention(1) == "Test player 1"


async def test_host_does_not_pass_to_a_fake(bot):
    lobby = bot.lobbies.create(GUILD, 50, 100)
    lobby.fill(100, 5)
    lobby.join(101)
    lobby.leave(100)
    assert lobby.host_id == 101
    lobby.leave(101)
    assert not lobby.has_people


async def test_role_texts(bot):
    lobby = begun_lobby(bot, total=7)
    await start_game(bot, lobby, make_lobby_channel())
    assert "not playing" in role_text(lobby, 555)
    mafia = [p.id for p in lobby.game.living(Role.MAFIA)]
    assert lobby.name(mafia[1]) in role_text(lobby, mafia[0])
    town = next(p for p in lobby.game.players.values() if p.role is Role.CIVILIAN)
    assert "Your team" not in role_text(lobby, town.id)
    town.alive = False
    assert "You're dead" in role_text(lobby, town.id)
    assert not any(lobby.name(p) in role_text(lobby, town.id) for p in mafia)

    view = RoleView(bot, lobby)
    interaction = AsyncMock()
    interaction.user.id = mafia[0]
    await view.children[0].callback(interaction)
    assert interaction.response.send_message.await_args.kwargs["ephemeral"] is True
    bot.lobbies.remove(lobby)
    await view.children[0].callback(interaction)
    assert "over" in interaction.response.send_message.await_args.args[0]


async def test_fill_command_only_in_test_server(bot):
    test_server = discord.Object(id=GUILD)
    assert bot.tree.get_command("mafia-fill") is None  # not global
    names = {c.name for c in bot.tree.get_commands(guild=test_server)}
    assert names == {"mafia", "mafia-fill"}  # syncing keeps both
    for command in bot.tree.get_commands(guild=test_server):
        command.to_dict(bot.tree)  # payload builds

    plain = MafiaBot(Config(token="x"))
    await plain.setup_hook()
    assert [c.name for c in plain.tree.get_commands()] == ["mafia"]
    await plain.close()


async def test_start_pings_the_players_role(bot):
    lobby, channel = begun_lobby(bot), make_lobby_channel()
    role = MagicMock(mention="<@&42>")
    lobby.pinged = {100: (Target(100), role), 101: (Target(101), role)}
    await start_game(bot, lobby, channel)
    call = channel.guild.create_text_channel.return_value.send.await_args
    assert call.kwargs["content"].count("<@&42>") == 1
    assert call.kwargs["allowed_mentions"].roles == [role]

