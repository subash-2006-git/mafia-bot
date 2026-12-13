"""The bot class: intents, cog loading and command sync."""

import asyncio
import logging
import signal

import discord
from discord import app_commands
from discord.ext import commands

from bot.config import Config
from bot.db.pool import create_pool
from bot.db.repo import Repository
from bot.services import layout
from bot.services.channels import archive_channel
from bot.services.errors import tell_user
from bot.services.health import start_health_server
from bot.services.lobby import LobbyManager
from bot.services.ping_role import take_all as remove_ping_roles
from bot.services.game_runner import may_write
from bot.services.voice import VoiceControl

log = logging.getLogger(__name__)

# How long a view gets to answer a button press before we assume nothing is listening.
STALE_AFTER_SECONDS = 1.5

EXTENSIONS = ("bot.cogs.general", "bot.cogs.lobby",
              "bot.cogs.testing",
              "bot.cogs.admin", "bot.cogs.stats")


class MafiaBot(commands.Bot):
    def __init__(self, config: Config, *, sync_global: bool = False) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        intents.voice_states = True  # to mute players; not privileged
        intents.guild_messages = True  # to keep the buttons at the bottom; no content, not privileged
        super().__init__(
            # Slash commands only; a mention prefix needs no message content intent.
            command_prefix=commands.when_mentioned,
            help_command=None,
            intents=intents,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.config = config
        self.sync_global = sync_global
        self.repo = Repository(None)
        self.lobbies = LobbyManager()
        self.voice = VoiceControl()
        self.narrations: dict = {}  # guild -> the latest narrator, to stop on shutdown
        self.health = None
        self.pending_archives: dict = {}  # finished game channels -> task
        # Extensions add their subcommands to this group.
        self.mafia = app_commands.Group(name="mafia", description="Play Mafia", guild_only=True)
        self.tree.add_command(self.mafia)
        self.tree.error(self.on_command_error_reply)

    async def setup_hook(self) -> None:
        if self.config.port is not None:
            # First, so the host sees an open port while the database wakes up.
            self.health = await start_health_server(self.config.port)
        self.close_on_terminate()
        await self.connect_database()
        await self.clean_up_unfinished()
        for extension in EXTENSIONS:
            await self.load_extension(extension)
        await self.sync_commands()

    def close_on_terminate(self) -> None:
        """Hosts stop the bot with SIGTERM; shut down cleanly so nobody stays muted."""
        loop = asyncio.get_running_loop()
        try:
            loop.add_signal_handler(signal.SIGTERM, lambda: loop.create_task(self.close()))
        except NotImplementedError:
            pass  # Windows

    async def on_voice_state_update(self, member: discord.Member, before, after) -> None:
        await self.voice.member_changed(member.guild.id, member)

    async def on_message(self, message: discord.Message) -> None:
        """Remove talk out of turn, and keep the card with the buttons at the bottom."""
        if message.guild is None or message.flags.ephemeral:
            return
        lobby = self.lobbies.get(message.guild.id)
        if lobby is None:
            return
        if (lobby.channels is not None and message.channel.id == lobby.channels.channel.id
                and not message.author.bot and lobby.game is not None
                and not may_write(lobby, message.author.id)):
            try:
                await message.delete()
                return
            except discord.HTTPException as error:
                log.warning("Could not delete a message sent out of turn (the bot needs "
                            "Manage Messages): %s", error)
        if lobby.sticky is not None and message.channel.id == lobby.sticky.channel.id:
            lobby.sticky.pushed(message.id)

    async def connect_database(self) -> None:
        if not self.config.database_url:
            log.warning("DATABASE_URL is not set: stats and saved settings are off.")
            return
        try:
            self.repo = Repository(await create_pool(self.config.database_url))
        except ValueError:
            # The message could contain the URL, so it is not logged.
            log.error("DATABASE_URL is not a valid Postgres URL: stats and settings are off.")

    async def archive(self, channel: discord.TextChannel) -> None:
        category = None
        try:
            category = await self.archive_category(channel.guild.id)
        except Exception as error:  # hiding the channel matters more than moving it
            log.warning("Could not find the archive category: %s", type(error).__name__)
        await archive_channel(channel, self.user.id, category)

    async def archive_category(self, guild_id: int):
        """None if the server has no archive. Works before the server is cached."""
        guild = self.get_guild(guild_id)
        if guild is not None:
            channels = list(guild.channels)
        else:
            guild = await self.fetch_guild(guild_id)
            channels = await layout.fetch_channels(guild)
        archive = layout.find(channels, await self.repo.get_layout(guild_id)).archive
        if archive is None:
            return None
        return await layout.archive_with_room(guild, channels, archive, self.user.id)

    def schedule_archive(self, channel: discord.TextChannel, delay: float) -> None:
        async def later() -> None:
            await asyncio.sleep(delay)
            await self.archive(channel)
            self.pending_archives.pop(channel, None)

        self.pending_archives[channel] = asyncio.create_task(later())

    async def close(self) -> None:
        # Shutting down: hide finished channels now rather than leaving them open.
        for channel, task in list(self.pending_archives.items()):
            task.cancel()
            await self.archive(channel)
        self.pending_archives.clear()
        await self.voice.release_all()
        for narration in self.narrations.values():
            await narration.stop()
        if self.health is not None:
            await self.health.cleanup()
            self.health = None
        for lobby in self.lobbies.all():
            if lobby.task is not None:
                lobby.task.cancel()
            await remove_ping_roles(lobby)
        await super().close()
        if self.repo.pool is not None:
            await self.repo.pool.close()
            self.repo = Repository(None)

    async def clean_up_unfinished(self) -> None:
        """Games live in memory, so any still marked active died with the last run."""
        for guild_id, channel_id in await self.repo.cancel_unfinished():
            try:
                channel = await self.fetch_channel(channel_id)
            except discord.NotFound:
                continue
            except discord.HTTPException as error:
                log.warning("Could not reach old game channel %s: %s", channel_id, error)
                continue
            await self.archive(channel)
            log.info("Hid a leftover game channel in server %s", guild_id)

    async def on_command_error_reply(self, interaction: discord.Interaction,
                                     error: app_commands.AppCommandError) -> None:
        log.error("Command failed", exc_info=error)
        await tell_user(interaction, "Something went wrong. Please try again.")

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Answer buttons left over from before a restart, which no view handles."""
        if interaction.type is not discord.InteractionType.component:
            return
        await asyncio.sleep(STALE_AFTER_SECONDS)
        if not interaction.response.is_done():
            await tell_user(interaction, "This game is over. Start a new one with /mafia create.")

    async def sync_commands(self) -> None:
        """Global sync only on request; otherwise sync to the test server, if set."""
        if self.sync_global:
            synced = await self.tree.sync()
            log.info("Synced %d command(s) globally", len(synced))
        elif self.config.dev_guild_id:
            guild = discord.Object(id=self.config.dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            try:
                synced = await self.tree.sync(guild=guild)
            except discord.Forbidden:
                log.error("Cannot sync to DEV_GUILD_ID. Invite the bot to that server with the "
                          "applications.commands scope.")
                return
            log.info("Synced %d command(s) to test server %s", len(synced), guild.id)

    async def on_ready(self) -> None:
        log.info("Logged in as %s (%d server(s))", self.user, len(self.guilds))
