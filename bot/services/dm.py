"""Private messages. A player with DMs closed must not break the game."""

import logging

import discord

log = logging.getLogger(__name__)


async def send_dm(member: discord.Member, **message) -> discord.Message | None:
    """The sent message, or None if Discord wouldn't deliver it."""
    try:
        return await member.send(**message)
    except discord.HTTPException as error:
        log.info("Could not DM a player: %s", error)
        return None
