"""Server-muting players in the game's voice channel.

The bot only ever lifts mutes it applied itself, so a moderator's mute stays.
Discord allows changing a mute only while the member is connected, so anyone who
disconnects while muted is unmuted the next time they join a voice channel.
"""

import asyncio
import logging

import discord

log = logging.getLogger(__name__)


class VoiceControl:
    def __init__(self) -> None:
        self.wanted: set[tuple[int, int]] = set()  # (guild, user) to be muted now
        self.muted: set[tuple[int, int]] = set()  # mutes the bot has not lifted yet
        self._channels: dict[int, int] = {}  # guild -> the game's voice channel
        self._members: dict[tuple[int, int], discord.Member] = {}

    async def set_muted(self, guild_id: int, channel_id: int,
                        members: dict[int, discord.Member], muted: set[int]) -> None:
        """Mute exactly `muted` among these players; unmute the others."""
        self._channels[guild_id] = channel_id
        for user_id, member in members.items():
            key = (guild_id, user_id)
            self._members[key] = member
            if user_id in muted:
                self.wanted.add(key)
            else:
                self.wanted.discard(key)
        await asyncio.gather(*(self._apply((guild_id, user_id)) for user_id in members))

    async def release(self, guild_id: int) -> None:
        """The game is over: lift every mute the bot applied in this server."""
        self._channels.pop(guild_id, None)
        self.wanted = {key for key in self.wanted if key[0] != guild_id}
        await asyncio.gather(*(self._apply(key) for key in list(self.muted)
                               if key[0] == guild_id))

    async def release_all(self) -> None:
        for guild_id in {key[0] for key in self.wanted | self.muted}:
            await self.release(guild_id)

    async def member_changed(self, guild_id: int, member: discord.Member) -> None:
        """Someone joined, left or moved: bring their mute up to date."""
        key = (guild_id, member.id)
        if key in self.wanted or key in self.muted:
            self._members[key] = member
            await self._apply(key)

    async def _apply(self, key: tuple[int, int]) -> None:
        member = self._members[key]
        state = member.voice
        if state is None or state.channel is None:
            return  # not connected, so Discord won't allow a change
        should = key in self.wanted and state.channel.id == self._channels.get(key[0])
        try:
            if should and key not in self.muted and not state.mute:
                self.muted.add(key)
                await member.edit(mute=True, reason="Mafia: not their turn to speak")
            elif not should and key in self.muted:
                self.muted.discard(key)
                await member.edit(mute=False, reason="Mafia: may speak again")
        except discord.HTTPException as error:
            if should:
                self.muted.discard(key)  # it didn't happen
            else:
                self.muted.add(key)  # still muted; try again on their next change
            log.warning("Could not change a voice mute: %s", error)
