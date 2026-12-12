"""/mafia create, status and cancel."""

import discord
from discord import app_commands
from discord.ext import commands

from bot.services import ping_role
from bot.services.game_runner import teardown
from bot.services.lobby import LobbyError
from bot.views.lobby import LobbyView, close_message, lobby_card, player_list


@app_commands.command(name="create", description="Open a Mafia lobby in this channel")
async def create(interaction: discord.Interaction) -> None:
    bot = interaction.client
    if not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message(
            "Use this in a normal text channel.", ephemeral=True)
        return
    try:
        lobby = bot.lobbies.create(
            interaction.guild_id, interaction.channel_id, interaction.user.id)
    except LobbyError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    view = LobbyView(bot, lobby)
    try:
        await interaction.response.send_message(**lobby_card(lobby), view=view)
    except discord.HTTPException:
        view.stop()
        bot.lobbies.remove(lobby)
        raise
    # A plain channel message: the interaction's own token expires after 15 minutes.
    sent = await interaction.original_response()
    lobby.message = interaction.channel.get_partial_message(sent.id)
    await ping_role.give(bot, lobby, interaction.user)  # the host joins too


@app_commands.command(name="status", description="Show this server's Mafia game")
async def status(interaction: discord.Interaction) -> None:
    lobby = interaction.client.lobbies.get(interaction.guild_id)
    if lobby is None:
        text = "No game here. Start one with /mafia create."
    else:
        state = "Game in progress" if lobby.started else "Waiting for players"
        text = f"**{state}** in <#{lobby.channel_id}>\n{player_list(lobby)}"
    await interaction.response.send_message(text, ephemeral=True)


@app_commands.command(name="cancel", description="Cancel the lobby or game")
async def cancel(interaction: discord.Interaction) -> None:
    try:
        lobby = interaction.client.lobbies.cancel(
            interaction.guild_id, interaction.user.id,
            moderator=interaction.permissions.manage_guild)
    except LobbyError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    await interaction.response.send_message("Cancelled.", ephemeral=True)
    await close_message(lobby, f"Cancelled by <@{interaction.user.id}>.")
    await teardown(interaction.client, lobby)
    await ping_role.take_all(lobby)


async def setup(bot: commands.Bot) -> None:
    for command in (create, status, cancel):
        bot.mafia.add_command(command)
