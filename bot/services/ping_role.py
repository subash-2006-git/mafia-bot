"""The "Mafia Ping" role: given on joining, taken back when the game is over."""

import asyncio
import logging

import discord

from bot.services.lobby import Lobby

log = logging.getLogger(__name__)

ROLE_NAME = "Mafia Ping"
_creating = asyncio.Lock()  # two quick joins must not make two roles


async def _role(guild: discord.Guild) -> discord.Role:
    async with _creating:
        return (discord.utils.get(guild.roles, name=ROLE_NAME)
                or await guild.create_role(name=ROLE_NAME, mentionable=True,
                                           reason="Mafia players"))


async def give(bot, lobby: Lobby, member: discord.Member) -> None:
    """A failure (no permission, role placed above mine) never stops the game."""
    try:
        role = await _role(member.guild)
        await member.add_roles(role, reason="Joined a Mafia game")
    except discord.HTTPException as error:
        log.warning("Could not give the %s role: %s", ROLE_NAME, error)
        return
    lobby.pinged[member.id] = (member, role)
    # They may have left, or the game may have ended, while Discord was answering.
    if not bot.lobbies.is_current(lobby) or member.id not in lobby.players:
        await take(lobby, member.id)


async def take(lobby: Lobby, user_id: int) -> None:
    member, role = lobby.pinged.pop(user_id, (None, None))
    if member is None:
        return
    try:
        await member.remove_roles(role, reason="Left the Mafia game")
    except discord.HTTPException as error:
        log.warning("Could not remove the %s role: %s", ROLE_NAME, error)


async def take_all(lobby: Lobby) -> None:
    await asyncio.gather(*(take(lobby, user_id) for user_id in list(lobby.pinged)))
