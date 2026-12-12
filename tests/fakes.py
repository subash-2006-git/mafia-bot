"""Stand-ins for the Discord server and channels."""

from unittest.mock import AsyncMock, MagicMock

import discord


class Target:
    """A hashable role or member."""

    def __init__(self, id):
        self.id = id
        self.display_name = f"user{id}"
        self.voice = None
        self.remove_roles = AsyncMock()


def make_lobby_channel(permissions=None):
    guild = MagicMock()
    guild.id = 1
    guild.me = Target(999)
    guild.default_role = Target(1)
    guild.fetch_member = AsyncMock(side_effect=Target)

    game_channel = AsyncMock()
    game_channel.id = 500
    game_channel.guild = guild
    game_channel.mention = "<#500>"
    game_channel.create_thread.return_value = AsyncMock()
    guild.create_text_channel = AsyncMock(return_value=game_channel)

    channel = MagicMock(spec=discord.TextChannel)
    channel.guild = guild
    channel.category = None
    channel.overwrites = {}
    channel.permissions_for.return_value = (
        permissions if permissions is not None else discord.Permissions.all())
    return channel


def hidden(channel) -> bool:
    """Whether the last edit made the channel admin-only."""
    overwrites = channel.edit.await_args.kwargs["overwrites"]
    views = {target.id: o.view_channel for target, o in overwrites.items()}
    return views == {channel.guild.id: False, 999: True}


def text_of(call) -> str:
    """Everything readable in a sent message, plain or card."""
    parts = [str(arg) for arg in call.args]
    card = call.kwargs.get("embed")
    if card is not None:
        parts += [card.title or "", card.description or ""]
        parts += [f"{field.name} {field.value}" for field in card.fields]
    return " ".join(parts)
