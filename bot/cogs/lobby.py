"""/mafia create, status and cancel."""

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from bot.services import layout, ping_role
from bot.services.game_runner import teardown
from bot.services.lobby import LobbyError
from bot.views.lobby import (LobbyView, close_message, follow_chat, lobby_card,
                             player_list)


async def lobby_home(bot, guild) -> discord.TextChannel | None:
    """The only channel games may start in, once the server has been set up."""
    try:  # Discord wants an answer within three seconds
        ids = await asyncio.wait_for(bot.repo.get_layout(guild.id), 1.5)
    except TimeoutError:
        ids = layout.LayoutIds()
    return layout.find(list(guild.channels), ids).lobby


@app_commands.command(name="create", description="Open a Mafia lobby in this channel")
async def create(interaction: discord.Interaction) -> None:
    bot = interaction.client
    if not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message(
            "Use this in a normal text channel.", ephemeral=True)
        return
    home = await lobby_home(bot, interaction.guild)
    if home is not None and home.id != interaction.channel_id:
        await interaction.response.send_message(
            f"Start games in {home.mention}.", ephemeral=True)
        return
    try:
        lobby = bot.lobbies.create(
            interaction.guild_id, interaction.channel_id, interaction.user.id)
    except LobbyError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    try:  # the reply is due within three seconds
        lobby.art = await asyncio.wait_for(bot.repo.get_art(lobby.guild_id), 1.5)
    except TimeoutError:
        pass  # loaded again when the game starts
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
    lobby.sticky_card = (await bot.repo.get_settings(lobby.guild_id)).sticky_cards
    if bot.lobbies.is_current(lobby) and not lobby.started:  # reading that takes a moment
        follow_chat(bot, lobby, interaction.channel, view)
    await ping_role.give(bot, lobby, interaction.user)  # the host joins too


@app_commands.command(name="status", description="Show this server's Mafia game")
async def status(interaction: discord.Interaction) -> None:
    lobby = interaction.client.lobbies.get(interaction.guild_id)
    if lobby is None:
        text = "💤 No game here. Start one with /mafia create."
    else:
        state = "🎲 Game in progress" if lobby.started else "⏳ Waiting for players"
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
