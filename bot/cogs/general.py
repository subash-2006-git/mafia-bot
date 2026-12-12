"""/mafia help."""

import discord
from discord import app_commands
from discord.ext import commands

from bot.views.theme import COLOURS

HELP_TEXT = (
    "**Mafia** is a party game of hidden roles. I am the narrator.\n\n"
    "🔪 **Mafia** pick someone to kill each night. They win when they are at least "
    "as many as everyone else.\n"
    "💉 **Doctor** saves one player each night, themself included.\n"
    "🔍 **Detective** learns one player's role each night.\n"
    "🧑‍🌾 **Civilians** discuss by day. The town wins when all Mafia are gone.\n\n"
    "👇 Press **My role** to see your role. At night the Mafia, Doctor and Detective press "
    "**Night action** in turn; by day everyone presses **Vote**. Only you see what you pick. "
    "Choose a name, then **Confirm**.\n\n"
    "🛠️ Admins: **/mafia setup** creates the Mafia categories and channels."
)


@app_commands.command(name="help", description="How to play Mafia")
async def help_command(interaction: discord.Interaction) -> None:
    embed = discord.Embed(title="📖 How to play", description=HELP_TEXT, colour=COLOURS["info"])
    await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    bot.mafia.add_command(help_command)
