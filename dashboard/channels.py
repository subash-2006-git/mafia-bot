"""Channel management for the dashboard: Discord over HTTP only, no second connection."""

import asyncio

import discord

from bot.services import layout
from bot.services.layout import KINDS, LayoutIds


WAIT_SECONDS = 45  # Discord makes us wait out its limits; renames can be ten minutes


class ChannelError(Exception):
    """The message is shown to the admin."""


class ChannelManager:
    def __init__(self, token: str) -> None:
        self._token = token
        # Not max_ratelimit_timeout: discord.py then refuses requests that are still allowed.
        self.client = discord.Client(intents=discord.Intents.none())

    async def _guild(self, guild_id: int):
        if self.client.user is None:
            await self.client.login(self._token)
        return await self.client.fetch_guild(guild_id)

    async def _run(self, operation):
        try:
            return await asyncio.wait_for(operation(), WAIT_SECONDS)
        except TimeoutError:
            raise ChannelError(
                "Discord is making us wait, so this stopped. A channel can only be renamed "
                "about twice in 10 minutes. Reload in a minute to see what changed.") from None
        except discord.Forbidden:
            raise ChannelError("The bot isn't allowed to do that. Give it Manage Channels "
                               "and Manage Roles, and access to those channels.") from None
        except discord.HTTPException as error:
            raise ChannelError(f"Discord refused: {error.text or error.status}") from None

    async def view(self, guild_id: int, ids: LayoutIds):
        """All channels, the ones in use, and the games that may be deleted."""
        async def operation():
            guild = await self._guild(guild_id)
            channels = await layout.fetch_channels(guild)
            current = layout.find(channels, ids)
            return channels, current, layout.deletable(channels, current)
        return await self._run(operation)

    async def set_up(self, guild_id: int, ids: LayoutIds):
        async def operation():
            guild = await self._guild(guild_id)
            return await layout.set_up(guild, self.client.user.id, ids)
        return await self._run(operation)

    async def choose(self, guild_id: int, chosen: LayoutIds) -> LayoutIds:
        """Check that each choice is a channel of the right type in this server."""
        channels, _, _ = await self.view(guild_id, chosen)
        by_id = {c.id: c for c in channels}
        for name, (kind, label) in KINDS.items():
            picked = getattr(chosen, name)
            if picked is not None and not isinstance(by_id.get(picked), kind):
                raise ChannelError(f"That choice for {label} isn't in this server any more.")
        if chosen.play is not None and chosen.play == chosen.archive:
            raise ChannelError("The play and archive categories must be different.")
        return chosen

    async def rename(self, guild_id: int, ids: LayoutIds,
                     names: dict[str, str]) -> tuple[int, LayoutIds]:
        """Return how many changed, and the IDs to remember so the new names are kept."""
        _, current, _ = await self.view(guild_id, ids)
        wanted = []
        for key, name in names.items():
            channel, name = getattr(current, key), name.strip()
            if channel is None or not name or name == channel.name:
                continue
            if len(name) > 100:
                raise ChannelError("Names can be at most 100 characters.")
            wanted.append((channel, name))

        async def operation():
            for channel, name in wanted:
                await channel.edit(name=name, reason="Renamed from the Mafia dashboard")
        await self._run(operation)
        return len(wanted), current.ids()

    async def delete(self, guild_id: int, ids: LayoutIds, chosen: list[int]) -> tuple[int, int]:
        async def operation():
            return await layout.delete_games(await self._guild(guild_id), ids, chosen)
        return await self._run(operation)

    async def close(self) -> None:
        await self.client.close()
