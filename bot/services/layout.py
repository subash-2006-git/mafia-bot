"""The Mafia categories and channels. Shared by the bot and the dashboard.

Everything works on a server plus its channel list, so it doesn't matter whether that
list came from the gateway cache or was fetched.
"""

import logging
from dataclasses import dataclass
from typing import Collection, Sequence

import discord

log = logging.getLogger(__name__)

PLAY_NAME = "🎭 Mafia"
ARCHIVE_NAME = "📁 Mafia Archive"
LOBBY_NAME = "mafia-lobby"
VOICE_NAME = "Mafia Voice"
GAME_PREFIX = "mafia-game"
CATEGORY_LIMIT = 50  # Discord's limit


@dataclass(frozen=True)
class LayoutIds:
    play: int | None = None
    lobby: int | None = None
    voice: int | None = None
    archive: int | None = None


# field: (channel type, default name)
KINDS = {
    "play": (discord.CategoryChannel, PLAY_NAME),
    "lobby": (discord.TextChannel, LOBBY_NAME),
    "voice": (discord.VoiceChannel, VOICE_NAME),
    "archive": (discord.CategoryChannel, ARCHIVE_NAME),
}


@dataclass
class Layout:
    play: discord.CategoryChannel | None = None
    lobby: discord.TextChannel | None = None
    voice: discord.VoiceChannel | None = None
    archive: discord.CategoryChannel | None = None

    def ids(self) -> LayoutIds:
        return LayoutIds(*(getattr(self, name) and getattr(self, name).id for name in KINDS))


def find(channels: Sequence, ids: LayoutIds = LayoutIds()) -> Layout:
    """The chosen channel if it still exists, otherwise the one with the usual name."""
    layout = Layout()
    for name, (kind, default) in KINDS.items():
        suitable = [c for c in channels if isinstance(c, kind)]
        chosen = getattr(ids, name)
        setattr(layout, name,
                next((c for c in suitable if c.id == chosen), None)
                or next((c for c in suitable if c.name == default), None))
    return layout


async def fetch_channels(guild) -> list:
    """The server's channels as they are now, leaving out kinds discord.py can't read.

    guild.fetch_channels() gives up on the whole server if it meets one new channel type,
    and asking a second time would use up Discord's small allowance for this request.
    """
    if not isinstance(guild, discord.Guild):  # a stand-in in the tests
        return list(await guild.fetch_channels())
    state = guild._state  # no public way to convert the channels one at a time
    channels = []
    for data in await state.http.get_all_guild_channels(guild.id):
        kind, _ = discord.channel._guild_channel_factory(data["type"])
        if kind is not None:
            channels.append(kind(guild=guild, state=state, data=data))
    return channels


def is_game(channel) -> bool:
    if not isinstance(channel, discord.TextChannel):
        return False
    rest = channel.name.removeprefix(GAME_PREFIX)
    return rest != channel.name and (rest == "" or (rest[0] == "-" and rest[1:].isdigit()))


def is_hidden(channel) -> bool:
    """Hidden from @everyone, which is how a finished game is left."""
    return any(target.id == channel.guild.id and overwrite.view_channel is False
               for target, overwrite in channel.overwrites.items())


def next_game_name(channels: Sequence) -> str:
    numbers = [int(c.name.rpartition("-")[2]) for c in channels
               if is_game(c) and c.name != GAME_PREFIX]
    return f"{GAME_PREFIX}-{max(numbers, default=0) + 1}"


def archive_categories(channels: Sequence, archive) -> list:
    """The archive and its overflow categories ("… 2", "… 3")."""
    if archive is None:
        return []
    more = [c for c in channels if isinstance(c, discord.CategoryChannel)
            and c.name.startswith(f"{archive.name} ")
            and c.name.removeprefix(f"{archive.name} ").isdigit()]
    return [archive, *sorted(more, key=lambda c: int(c.name.rpartition(" ")[2]))]


def _children(channels: Sequence, category) -> int:
    return sum(1 for c in channels if getattr(c, "category_id", None) == category.id)


def _admin_only(guild, bot_id: int) -> dict:
    return {
        discord.Object(guild.id, type=discord.Role):
            discord.PermissionOverwrite(view_channel=False),
        discord.Object(bot_id, type=discord.Member):
            discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                        manage_channels=True),
    }


async def archive_with_room(guild, channels: list, archive, bot_id: int):
    """An archive category with space, making the next overflow one if needed."""
    existing = archive_categories(channels, archive)
    for category in existing:
        if _children(channels, category) < CATEGORY_LIMIT:
            return category
    number = len(existing) + 1
    category = await guild.create_category(
        f"{archive.name} {number}", overwrites=_admin_only(guild, bot_id),
        reason="Mafia archive is full")
    channels.append(category)
    return category


async def set_up(guild, bot_id: int, ids: LayoutIds = LayoutIds()) -> tuple[Layout, list[str]]:
    """Create what is missing and move finished games to the archive. Safe to repeat."""
    channels = await fetch_channels(guild)
    layout = find(channels, ids)
    done = []
    reason = "Mafia setup"
    if layout.play is None:
        layout.play = await guild.create_category(PLAY_NAME, reason=reason)
        done.append(f"Created the {PLAY_NAME} category")
    if layout.lobby is None:
        layout.lobby = await guild.create_text_channel(
            LOBBY_NAME, category=layout.play, reason=reason)
        done.append(f"Created #{LOBBY_NAME}")
    if layout.voice is None:
        layout.voice = await guild.create_voice_channel(
            VOICE_NAME, category=layout.play, reason=reason)
        done.append(f"Created the {VOICE_NAME} channel")
    if layout.archive is None:
        layout.archive = await guild.create_category(
            ARCHIVE_NAME, overwrites=_admin_only(guild, bot_id), reason=reason)
        done.append(f"Created the {ARCHIVE_NAME} category")

    moved, failed = 0, 0
    archived = {c.id for c in archive_categories(channels, layout.archive)}
    for channel in [c for c in channels if is_game(c) and is_hidden(c)]:
        if channel.category_id in archived:
            continue
        try:
            target = await archive_with_room(guild, channels, layout.archive, bot_id)
            await channel.edit(category=target, reason=reason)
        except discord.HTTPException as error:
            log.warning("Could not archive channel %s: %s", channel.id, error)
            failed += 1
            continue
        archived.add(target.id)
        channels.remove(channel)  # keep the category counts right
        channels.append(_Moved(target.id))
        moved += 1
    if moved:
        done.append(f"Moved {moved} finished game channel(s) to the archive")
    if failed:
        done.append(f"Could not move {failed} channel(s); check my permissions there")
    return layout, done


@dataclass
class _Moved:
    category_id: int


def deletable(channels: Sequence, layout: Layout) -> list:
    """Finished games in the archive: the only channels that may ever be deleted."""
    archived = {c.id for c in archive_categories(channels, layout.archive)}
    return sorted((c for c in channels
                   if is_game(c) and c.category_id in archived and is_hidden(c)),
                  key=lambda c: c.id)


async def delete_games(guild, ids: LayoutIds, chosen: Collection[int]) -> tuple[int, int]:
    """Delete the chosen archived games; return (deleted, refused or failed)."""
    deleted = 0
    for channel_id in chosen:
        channels = await fetch_channels(guild)  # as it is right now
        allowed = {c.id: c for c in deletable(channels, find(channels, ids))}
        if channel_id not in allowed:
            continue
        try:
            await allowed[channel_id].delete(reason="Deleted from the Mafia dashboard")
            deleted += 1
        except discord.HTTPException as error:
            log.warning("Could not delete channel %s: %s", channel_id, error)
    return deleted, len(chosen) - deleted
