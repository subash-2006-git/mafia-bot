"""A pretend server with real channel types, for the layout and dashboard tests."""

from itertools import count
from unittest.mock import AsyncMock, MagicMock

import discord

from fakes import Target

GUILD, BOT = 1, 999


class Server:
    def __init__(self):
        self.id = GUILD
        self.channels = []
        self._ids = count(100)
        self.create_category = AsyncMock(side_effect=self._maker(discord.CategoryChannel))
        self.create_text_channel = AsyncMock(side_effect=self._maker(discord.TextChannel))
        self.create_voice_channel = AsyncMock(side_effect=self._maker(discord.VoiceChannel))

    def add(self, kind, name, category=None, hidden=False):
        channel = MagicMock(spec=kind)
        channel.id = next(self._ids)
        channel.name, channel.guild = name, self
        channel.mention = f"<#{channel.id}>"
        channel.category_id = category and category.id
        channel.overwrites = ({Target(GUILD): discord.PermissionOverwrite(view_channel=False)}
                              if hidden else {})

        async def edit(**changes):
            if "name" in changes:
                channel.name = changes["name"]
            if "category" in changes:
                channel.category_id = changes["category"].id

        async def delete(**_):
            self.channels.remove(channel)

        channel.edit = AsyncMock(side_effect=edit)
        channel.delete = AsyncMock(side_effect=delete)
        self.channels.append(channel)
        return channel

    def _maker(self, kind):
        def make(name, category=None, overwrites=None, **_):
            channel = self.add(kind, name, category)
            channel.overwrites = {Target(t.id): o for t, o in (overwrites or {}).items()}
            return channel
        return make

    async def fetch_channels(self):
        return list(self.channels)

    def named(self, name):
        return next(c for c in self.channels if c.name == name)
