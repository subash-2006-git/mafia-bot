from unittest.mock import AsyncMock

import pytest
from discord.app_commands import Choice

from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import (DatabaseUnavailable, LeaderboardEntry, PlayerStats, Repository,
                         Settings)
from bot.engine import TieRule


@pytest.fixture
async def bot():
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
    bot.repo = AsyncMock(spec=Repository)
    bot.repo.pool = None
    bot.repo.load_settings.return_value = Settings(vote_seconds=90)
    yield bot
    await bot.close()


async def run(bot, name, *, manage_guild=True, **options):
    interaction = AsyncMock()
    interaction.client = bot
    interaction.guild_id = 1
    interaction.user.id = 100
    interaction.user.display_name = "me_here"
    interaction.permissions.manage_guild = manage_guild
    await bot.mafia.get_command(name).callback(interaction, **options)
    return interaction


def embed(interaction):
    return interaction.followup.send.await_args.kwargs["embed"]


async def test_settings_needs_manage_server(bot):
    interaction = await run(bot, "settings", manage_guild=False, night=30)
    assert "Manage Server" in interaction.response.send_message.await_args.args[0]
    bot.repo.save_settings.assert_not_awaited()


async def test_settings_shows_without_saving(bot):
    interaction = await run(bot, "settings")
    assert "**Voting:** 90s" in embed(interaction).description
    bot.repo.save_settings.assert_not_awaited()


async def test_settings_changes_only_what_was_given(bot):
    await run(bot, "settings", night=30, tie=Choice(name="", value="revote"),
              reveal_roles=False)
    bot.repo.save_settings.assert_awaited_once_with(
        1, Settings(vote_seconds=90, night_seconds=30, tie_rule=TieRule.REVOTE))


async def test_settings_never_overwrites_after_a_failed_read(bot):
    bot.repo.load_settings.side_effect = DatabaseUnavailable()
    interaction = await run(bot, "settings", night=30)
    assert "can't be reached" in interaction.followup.send.await_args.args[0]
    bot.repo.save_settings.assert_not_awaited()


async def test_stats(bot):
    bot.repo.stats.return_value = PlayerStats(4, 3, 2, 1, 0)
    interaction = await run(bot, "stats")
    bot.repo.stats.assert_awaited_once_with(1, 100)
    assert "3 (75%)" in embed(interaction).description
    assert embed(interaction).title == "📊 Stats for me\\_here"

    bot.repo.stats.return_value = PlayerStats()
    assert "No finished games" in embed(await run(bot, "stats")).description


async def test_leaderboard(bot):
    bot.repo.leaderboard.return_value = [LeaderboardEntry(5, 2, 4)]
    assert "🥇 <@5>: 2 wins in 4 games (50%)" in embed(await run(bot, "leaderboard")).description


@pytest.mark.parametrize("name", ["stats", "leaderboard"])
async def test_stats_when_database_is_down(bot, name):
    getattr(bot.repo, name).side_effect = DatabaseUnavailable()
    interaction = await run(bot, name)
    assert "can't be reached" in interaction.followup.send.await_args.args[0]


async def test_command_payloads_build(bot):
    options = {o["name"]: o for o in bot.mafia.to_dict(bot.tree)["options"]}
    night = next(o for o in options["settings"]["options"] if o["name"] == "night")
    assert (night["min_value"], night["max_value"], night["required"]) == (15, 300, False)
