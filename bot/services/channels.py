"""The temporary game channel and private mafia thread."""

import logging
from dataclasses import dataclass, field
from typing import Collection

import discord

log = logging.getLogger(__name__)

REQUIRED_PERMISSIONS = (
    "view_channel", "send_messages", "embed_links", "read_message_history",
    "manage_channels", "manage_roles", "create_private_threads",
    "send_messages_in_threads", "manage_threads",
)
# Ways of talking that non-players must not have.
SPEECH = ("send_messages", "send_messages_in_threads", "create_public_threads",
          "create_private_threads", "add_reactions")
THREAD_ARCHIVE_MINUTES = 1440
SLOWMODE_SECONDS = 15  # between one player's messages in the game channel


@dataclass
class GameChannels:
    channel: discord.TextChannel
    mafia_thread: discord.Thread
    overwrites: dict = field(default_factory=dict)


def missing_permissions(channel: discord.TextChannel) -> list[str]:
    """Human-readable names of the permissions the bot lacks in this channel."""
    granted = channel.permissions_for(channel.guild.me)
    return [name.replace("_", " ").title().replace("Manage Roles", "Manage Roles / Permissions")
            for name in REQUIRED_PERMISSIONS if not getattr(granted, name)]


def build_overwrites(lobby_channel: discord.TextChannel,
                     players: Collection[discord.Member]) -> dict:
    """Keep the lobby channel's visibility; only living players may talk.

    Discord rejects overwrites for permissions the bot doesn't hold itself, so
    everything is limited to those.
    """
    guild = lobby_channel.guild
    held = lobby_channel.permissions_for(guild.me)
    mask = held.value
    if not held.administrator:
        # Only administrators may set this one in a channel overwrite.
        mask &= ~discord.Permissions(manage_roles=True).value
    silence = {name: False for name in SPEECH if getattr(held, name)}

    overwrites = {}
    for target, original in lobby_channel.overwrites.items():
        allow, deny = original.pair()
        overwrites[target] = discord.PermissionOverwrite.from_pair(
            discord.Permissions(allow.value & mask), discord.Permissions(deny.value & mask))
    overwrites.setdefault(guild.default_role, discord.PermissionOverwrite())
    for overwrite in overwrites.values():
        overwrite.update(**silence)

    for member in players:
        overwrites[member] = discord.PermissionOverwrite(
            view_channel=True, read_message_history=True,
            send_messages=True, send_messages_in_threads=True)
    overwrites[guild.me] = discord.PermissionOverwrite(
        **{name: True for name in REQUIRED_PERMISSIONS
           if name != "manage_roles" or held.administrator})
    return overwrites


async def create_game_channels(lobby_channel: discord.TextChannel,
                               players: Collection[discord.Member],
                               mafia: Collection[discord.Member],
                               category: discord.CategoryChannel | None = None,
                               name: str = "mafia-game") -> GameChannels:
    """Create both, or neither: a half-made channel is deleted again."""
    overwrites = build_overwrites(lobby_channel, players)
    channel = await lobby_channel.guild.create_text_channel(
        name, category=category or lobby_channel.category, overwrites=overwrites,
        slowmode_delay=SLOWMODE_SECONDS,
        reason="Mafia game started")
    try:
        thread = await channel.create_thread(
            name="mafia-only", type=discord.ChannelType.private_thread, invitable=False,
            auto_archive_duration=THREAD_ARCHIVE_MINUTES)
        for member in mafia:
            await thread.add_user(member)
    except discord.HTTPException:
        await delete_channel(channel)
        raise
    return GameChannels(channel, thread, overwrites)


async def set_speakers(channels: GameChannels, members: dict[int, discord.Member],
                       chat: Collection[int], thread: Collection[int]) -> None:
    """Who may write in the channel and in threads. One API call for everyone.

    A failure is reported in the channel rather than ending the game.
    """
    for user_id, member in members.items():
        channels.overwrites[member].update(
            send_messages=user_id in chat, send_messages_in_threads=user_id in thread)
    try:
        await channels.channel.edit(overwrites=channels.overwrites)
    except discord.HTTPException as error:
        log.warning("Could not update chat permissions: %s", error)
        await channels.channel.send(
            "I couldn't update who may talk. Please stick to the rules yourselves.")


async def remove_from_thread(channels: GameChannels, member: discord.Member) -> None:
    try:
        await channels.mafia_thread.remove_user(member)
    except discord.HTTPException as error:
        log.warning("Could not remove a player from the mafia thread: %s", error)

async def delete_channel(channel: discord.TextChannel) -> None:
    try:
        await channel.delete(reason="Mafia game over")  # threads go with it
    except discord.NotFound:
        pass
    except discord.HTTPException as error:
        log.warning("Could not delete game channel %s: %s", channel.id, error)


async def archive_channel(channel: discord.TextChannel, bot_id: int,
                          category: discord.CategoryChannel | None = None) -> None:
    """Keep the channel but hide it from everyone except administrators.

    Administrators ignore overwrites, so hiding it from @everyone and dropping the
    players' overwrites is enough. Plain IDs are used because after a restart the
    server isn't cached yet. The @everyone role has the server's ID.
    """
    overwrites = {
        discord.Object(channel.guild.id, type=discord.Role):
            discord.PermissionOverwrite(view_channel=False),
        discord.Object(bot_id, type=discord.Member):
            discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                        manage_channels=True),
    }
    try:
        if category is not None:  # passing None would take it out of its category
            try:
                await channel.edit(overwrites=overwrites, category=category,
                                   reason="Mafia game over")
                return
            except discord.NotFound:
                raise
            except discord.HTTPException as error:
                log.warning("Could not move game channel %s: %s", channel.id, error)
        await channel.edit(overwrites=overwrites, reason="Mafia game over")
    except discord.NotFound:
        pass
    except discord.HTTPException as error:
        log.warning("Could not hide game channel %s: %s", channel.id, error)
