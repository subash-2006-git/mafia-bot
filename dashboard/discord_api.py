"""Server and player names, read with the bot's token. Without them, IDs are shown."""

import asyncio
import logging

import aiohttp

log = logging.getLogger(__name__)

API = "https://discord.com/api/v10"


class Directory:
    def __init__(self, token: str) -> None:
        self._headers = {"Authorization": f"Bot {token}",
                         "User-Agent": "DiscordBot (local-dashboard, 1.0)"}
        self._session: aiohttp.ClientSession | None = None
        self._guilds: dict[int, str] = {}
        self._members: dict[tuple[int, int], str] = {}

    async def _get(self, path: str):
        if self._session is None:
            self._session = aiohttp.ClientSession(
                headers=self._headers, timeout=aiohttp.ClientTimeout(total=10))
        try:
            async with self._session.get(API + path) as response:
                if response.status != 200:
                    log.warning("Discord answered %s for %s", response.status, path)
                    return None
                return await response.json()
        except (aiohttp.ClientError, TimeoutError) as error:
            log.warning("Could not reach Discord: %s", type(error).__name__)
            return None

    async def guilds(self) -> dict[int, str]:
        if not self._guilds:
            found = await self._get("/users/@me/guilds")
            self._guilds = {int(g["id"]): g["name"] for g in found or []}
        return self._guilds

    async def names(self, guild_id: int, user_ids: list[int]) -> dict[int, str]:
        async def one(user_id: int) -> None:
            member = await self._get(f"/guilds/{guild_id}/members/{user_id}")
            if member:
                user = member["user"]
                self._members[guild_id, user_id] = (
                    member.get("nick") or user.get("global_name") or user["username"])

        await asyncio.gather(*(one(u) for u in user_ids if (guild_id, u) not in self._members))
        return {u: self._members.get((guild_id, u), f"Player {u}") for u in user_ids}

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
