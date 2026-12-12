"""Categories and channels."""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord_server import BOT, Server
from fakes import hidden

from bot.client import MafiaBot
from bot.config import Config
from bot.services import layout
from bot.services.channels import archive_channel
from bot.services.layout import LayoutIds

TEXT, CATEGORY = discord.TextChannel, discord.CategoryChannel


async def test_set_up_creates_once_and_moves_old_games():
    server = Server()
    old = server.add(TEXT, "mafia-game", hidden=True)
    live = server.add(TEXT, "mafia-game-4")
    other = server.add(TEXT, "secrets", hidden=True)

    places, done = await layout.set_up(server, BOT)
    assert {c.name for c in server.channels} >= {
        "🎭 Mafia", "mafia-lobby", "Mafia Voice", "📁 Mafia Archive"}
    assert places.lobby.category_id == places.play.id
    assert old.category_id == places.archive.id
    assert live.category_id is None and other.category_id is None
    assert layout.is_hidden(places.archive) and "Moved 1" in done[-1]

    before = len(server.channels)
    again, done = await layout.set_up(server, BOT, places.ids())
    assert done == [] and len(server.channels) == before and again.ids() == places.ids()


async def test_chosen_channels_win_and_renames_are_followed():
    server = Server()
    places, _ = await layout.set_up(server, BOT)
    await places.lobby.edit(name="play-here")
    assert layout.find(server.channels, places.ids()).lobby is places.lobby
    assert layout.find(server.channels).lobby is None
    gone = LayoutIds(lobby=12345)
    assert layout.find(server.channels, gone).play.name == "🎭 Mafia"


def test_game_numbers():
    server = Server()
    assert layout.next_game_name(server.channels) == "mafia-game-1"
    for name in ("mafia-game", "mafia-game-7", "mafia-game-2", "mafia-game-old", "mafia-games-9"):
        server.add(TEXT, name)
    assert layout.next_game_name(server.channels) == "mafia-game-8"


async def test_full_archive_overflows():
    server = Server()
    archive = server.add(CATEGORY, "📁 Mafia Archive")
    for number in range(1, 51):
        server.add(TEXT, f"mafia-game-{number}", archive, hidden=True)
    server.add(TEXT, "mafia-game-51", hidden=True)
    server.add(TEXT, "mafia-game-52", hidden=True)

    await layout.set_up(server, BOT)
    second = server.named("📁 Mafia Archive 2")
    assert server.named("mafia-game-51").category_id == second.id
    assert server.named("mafia-game-52").category_id == second.id
    assert sum(c.name == "📁 Mafia Archive 2" for c in server.channels) == 1


async def test_only_archived_games_can_be_deleted():
    server = Server()
    places, _ = await layout.set_up(server, BOT)
    done = server.add(TEXT, "mafia-game-1", places.archive, hidden=True)
    visible = server.add(TEXT, "mafia-game-2", places.archive)
    elsewhere = server.add(TEXT, "mafia-game-3", places.play, hidden=True)
    unrelated = server.add(TEXT, "admin-notes", places.archive, hidden=True)

    assert layout.deletable(server.channels, places) == [done]
    chosen = [done.id, visible.id, elsewhere.id, unrelated.id, places.lobby.id, 5]
    assert await layout.delete_games(server, places.ids(), chosen) == (1, 5)
    assert done not in server.channels
    for channel in (visible, elsewhere, unrelated, places.lobby):
        channel.delete.assert_not_awaited()


async def test_archiving_moves_and_hides():
    channel = AsyncMock()
    channel.guild.id = 1
    category = MagicMock()
    await archive_channel(channel, BOT, category)
    assert hidden(channel) and channel.edit.await_args.kwargs["category"] is category

    refused = discord.Forbidden(MagicMock(status=403), "no")
    channel.edit.side_effect = [refused, None]
    await archive_channel(channel, BOT, category)
    assert hidden(channel) and "category" not in channel.edit.await_args.kwargs


async def test_archive_works_before_the_server_is_cached():
    bot = MafiaBot(Config(token="x"))
    server = Server()
    archive = server.add(CATEGORY, "📁 Mafia Archive")
    bot.fetch_guild = AsyncMock(return_value=server)
    assert await bot.archive_category(1) is archive
    await bot.close()


@pytest.mark.parametrize("channel_id, allowed", [(None, True), (50, False)])
async def test_create_only_in_the_lobby(channel_id, allowed):
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
    server = Server()
    places, _ = await layout.set_up(server, BOT)
    interaction = AsyncMock()
    interaction.client, interaction.guild = bot, server
    interaction.guild_id = 1
    interaction.channel_id = channel_id or places.lobby.id
    interaction.channel = MagicMock(spec=TEXT)
    interaction.user.guild.roles = []
    interaction.user.guild.create_role = AsyncMock(return_value=MagicMock(mention="<@&1>"))
    interaction.original_response.return_value = MagicMock(id=7)

    await bot.mafia.get_command("create").callback(interaction)
    assert (bot.lobbies.get(1) is not None) is allowed
    if not allowed:
        assert places.lobby.mention in interaction.response.send_message.await_args.args[0]
    await bot.close()


async def test_setup_command():
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
    server = Server()
    interaction = AsyncMock()
    interaction.client, interaction.guild, interaction.guild_id = bot, server, 1
    command = bot.mafia.get_command("setup")

    interaction.permissions.manage_guild = False
    await command.callback(interaction)
    assert server.channels == []

    interaction.permissions.manage_guild = True
    await command.callback(interaction)
    assert "mafia-lobby" in {c.name for c in server.channels}
    assert server.named("mafia-lobby").mention in interaction.followup.send.await_args.args[0]
    await bot.close()


async def test_a_channel_type_discord_py_cannot_read_is_skipped():
    guild = MagicMock()
    guild.id = 1
    guild.fetch_channels = AsyncMock(side_effect=discord.InvalidData("Unknown channel type 20"))
    text = {"id": "5", "type": 0, "name": "mafia-game-3", "position": 0, "guild_id": "1"}
    guild._state.http.get_all_guild_channels = AsyncMock(
        return_value=[text, {"id": "6", "type": 20, "name": "new-thing"}])
    (channel,) = await layout.fetch_channels(guild)
    assert isinstance(channel, TEXT) and layout.is_game(channel)

