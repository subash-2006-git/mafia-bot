"""Startup without logging in: cogs load and commands register."""

from unittest.mock import AsyncMock

from bot.client import MafiaBot
from bot.config import Config


async def test_setup_registers_mafia_help():
    bot = MafiaBot(Config(token="x"))
    bot.tree.sync = AsyncMock(return_value=[])
    await bot.setup_hook()

    group = bot.tree.get_command("mafia")
    assert [command.name for command in group.commands] == ["help", "create", "status", "cancel", "settings", "setup", "stats",
                                                     "leaderboard"]
    assert [name for name, on in bot.intents if on] == ["guilds", "voice_states", "guild_messages"]
    bot.tree.sync.assert_not_awaited()  # no dev guild, no --sync
    await bot.close()


async def test_dev_guild_sync():
    bot = MafiaBot(Config(token="x", dev_guild_id=42))
    bot.tree.sync = AsyncMock(return_value=[])
    await bot.setup_hook()
    assert bot.tree.sync.await_args.kwargs["guild"].id == 42
    await bot.close()


async def test_help_is_private():
    bot = MafiaBot(Config(token="x"))
    await bot.load_extension("bot.cogs.general")
    interaction = AsyncMock()
    command = bot.tree.get_command("mafia").get_command("help")
    await command.callback(interaction)
    assert interaction.response.send_message.await_args.kwargs["ephemeral"] is True
    await bot.close()
