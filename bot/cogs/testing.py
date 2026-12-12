"""/mafia-fill: fake players for trying the bot alone. Test server only."""

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.lobby import LobbyError
from bot.views.lobby import lobby_embed


@app_commands.command(name="mafia-fill", description="Testing: add fake players to the lobby")
@app_commands.describe(total="Fill the lobby up to this many players")
@app_commands.guild_only()
async def fill(interaction: discord.Interaction,
               total: app_commands.Range[int, 5, 20] = 5) -> None:
    lobby = interaction.client.lobbies.get(interaction.guild_id)
    try:
        if lobby is None:
            raise LobbyError("Create a lobby first with /mafia create.")
        added = lobby.fill(interaction.user.id, total)
    except LobbyError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    await interaction.response.send_message(f"Added {added} fake player(s).", ephemeral=True)
    if lobby.message is not None:
        await lobby.message.edit(embed=lobby_embed(lobby))


async def setup(bot: commands.Bot) -> None:
    if bot.config.dev_guild_id:
        bot.tree.add_command(fill, guild=discord.Object(id=bot.config.dev_guild_id))
