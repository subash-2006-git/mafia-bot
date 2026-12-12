"""/mafia help."""

import discord
from discord import app_commands
from discord.ext import commands

from bot.views.theme import COLOURS

HELP_TEXT = (
    "**Mafia** is a party game of hidden roles. I am the narrator.\n\n"
    "🔪 **Mafia** pick someone to kill each night. They win when they are at least "
    "as many as everyone else.\n"
    "💉 **Doctor** protects one player each night.\n"
    "🔍 **Detective** checks one player each night.\n"
    "🧑‍🌾 **Civilians** discuss and vote by day. The town wins when all Mafia are gone."
)


@app_commands.command(name="help", description="How to play Mafia")
async def help_command(interaction: discord.Interaction) -> None:
    embed = discord.Embed(title="📖 How to play", description=HELP_TEXT, colour=COLOURS["info"])
    await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    bot.mafia.add_command(help_command)
