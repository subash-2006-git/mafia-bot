"""/mafia stats and leaderboard."""

import discord
from discord import app_commands
from discord.ext import commands

from bot.db.repo import DatabaseUnavailable, PlayerStats
from bot.views.theme import COLOURS

UNAVAILABLE = "The database can't be reached, so stats aren't available right now."


def percent(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "-"


def stats_embed(name: str, stats: PlayerStats) -> discord.Embed:
    if not stats.games:
        text = "No finished games yet."
    else:
        text = "\n".join((
            f"🎮 **Games:** {stats.games}",
            f"🏆 **Wins:** {stats.wins} ({percent(stats.wins, stats.games)})",
            f"❤️ **Survived:** {stats.survived} ({percent(stats.survived, stats.games)})",
            f"🔪 **As Mafia:** {stats.mafia_games} games, {stats.mafia_wins} wins "
            f"({percent(stats.mafia_wins, stats.mafia_games)})"))
    return discord.Embed(title=f"📊 Stats for {discord.utils.escape_markdown(name)}",
                         description=text, colour=COLOURS["info"])


@app_commands.command(name="stats", description="Show a player's record in this server")
@app_commands.describe(player="Whose stats; yours if left empty")
async def stats_command(interaction: discord.Interaction,
                        player: discord.User | None = None) -> None:
    target = player or interaction.user
    await interaction.response.defer()
    try:
        stats = await interaction.client.repo.stats(interaction.guild_id, target.id)
    except DatabaseUnavailable:
        await interaction.followup.send(UNAVAILABLE)
        return
    await interaction.followup.send(embed=stats_embed(target.display_name, stats))


@app_commands.command(name="leaderboard", description="Top 10 players by wins")
async def leaderboard_command(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    try:
        entries = await interaction.client.repo.leaderboard(interaction.guild_id)
    except DatabaseUnavailable:
        await interaction.followup.send(UNAVAILABLE)
        return
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [f"{medals.get(rank, f'{rank}.')} <@{e.user_id}>: {e.wins} wins in {e.games} games "
             f"({percent(e.wins, e.games)})" for rank, e in enumerate(entries, 1)]
    await interaction.followup.send(embed=discord.Embed(
        title="🏆 Mafia leaderboard", colour=COLOURS["info"], description="\n".join(lines) or "No finished games yet."))


async def setup(bot: commands.Bot) -> None:
    bot.mafia.add_command(stats_command)
    bot.mafia.add_command(leaderboard_command)
