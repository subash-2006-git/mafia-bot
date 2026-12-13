"""/mafia settings and /mafia setup."""

import logging
from dataclasses import replace

import discord
from discord import app_commands
from discord.app_commands import Choice, Range
from discord.ext import commands

from bot.db.repo import DatabaseUnavailable, Settings
from bot.engine import BANDS, DEFAULT_ROLE_BANDS, MafiaRule, SaveNotice, TieRule
from bot.services import layout
from bot.views.theme import COLOURS

log = logging.getLogger(__name__)

TIE_TEXT = {TieRule.NO_ELIMINATION: "nobody is eliminated", TieRule.REVOTE: "one more vote"}
SAVE_TEXT = {SaveNotice.NAMED: "the player is named",
             SaveNotice.UNNAMED: "announced without a name",
             SaveNotice.SILENT: "not announced"}
MAFIA_TEXT = {MafiaRule.UNANIMOUS: "all who vote must agree",
              MafiaRule.MAJORITY: "the most picked dies; a tie kills nobody"}


def role_table(settings: Settings) -> str:
    return "; ".join(
        f"{low}-{high}: {mafia} mafia, {doctors} doc, {detectives} det"
        for (low, high), (mafia, doctors, detectives)
        in zip(BANDS, settings.role_bands or DEFAULT_ROLE_BANDS))


def settings_embed(settings: Settings, title: str) -> discord.Embed:
    return discord.Embed(title=f"⚙️ {title}", colour=COLOURS["info"], description="\n".join((
        f"💬 **Discussion:** {settings.discussion_seconds}s for 5 players, "
        f"+{settings.extra_player_seconds}s per extra",
        f"🗳️ **Voting:** {settings.vote_seconds}s",
        f"🌆 **Get ready:** {settings.first_night_seconds}s",
        f"🌙 **Night:** {settings.night_seconds}s per turn",
        f"⚖️ **Tie or no majority:** {TIE_TEXT[settings.tie_rule]}",
        f"🔪 **Mafia kill:** {MAFIA_TEXT[settings.mafia_rule]}",
        f"👁️ **Reveal a dead player's role:** {'yes' if settings.reveal_roles else 'no'}",
        f"🔊 **Voice muting:** "
        f"{'on, when the host is in a voice channel' if settings.voice else 'off'}",
        f"💉 **A save is:** {SAVE_TEXT[settings.announce_saves]}",
        f"💉 **Doctor self-save:** {'yes' if settings.doctor_self_save else 'no'}, "
        f"**repeat save:** {'yes' if settings.doctor_repeat_save else 'no'}",
        f"🕶️ **Anonymous votes:** {'yes' if settings.anonymous_votes else 'no'}",
        f"🕊️ **Kill on the first night:** {'yes' if settings.first_night_kill else 'no'}",
        f"🔈 **Spoken narrator:** {'on' if settings.narrator else 'off'}",
        f"🐢 **Slow mode:** "
        f"{f'{settings.slowmode_seconds}s' if settings.slowmode_seconds else 'off'}",
        f"📌 **Sticky cards:** {'on' if settings.sticky_cards else 'off'}",
        f"🎭 **Roles:** {role_table(settings)}")))


@app_commands.command(name="settings", description="Show or change the game settings")
@app_commands.describe(
    discussion="Discussion seconds for 5 players (more players get longer)", vote="Voting time in seconds",
    night="Seconds each role gets at night", tie="What happens on a tie or no majority",
    mafia_vote="How the mafia agree on a kill", reveal_roles="Show a dead player's role",
    voice="Mute players in the host's voice channel")
@app_commands.choices(
    tie=[Choice(name=text, value=rule.value) for rule, text in TIE_TEXT.items()],
    mafia_vote=[Choice(name=text, value=rule.value) for rule, text in MAFIA_TEXT.items()])
async def settings_command(
        interaction: discord.Interaction,
        discussion: Range[int, 30, 900] | None = None,
        vote: Range[int, 15, 300] | None = None,
        night: Range[int, 15, 300] | None = None,
        tie: Choice[str] | None = None,
        mafia_vote: Choice[str] | None = None,
        reveal_roles: bool | None = None,
        voice: bool | None = None) -> None:
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message(
            "You need the Manage Server permission to use this.", ephemeral=True)
        return
    changes = {name: value for name, value in (
        ("discussion_seconds", discussion), ("vote_seconds", vote), ("night_seconds", night),
        ("tie_rule", TieRule(tie.value) if tie else None),
        ("mafia_rule", MafiaRule(mafia_vote.value) if mafia_vote else None),
        ("reveal_roles", reveal_roles), ("voice", voice)) if value is not None}

    repo = interaction.client.repo
    await interaction.response.defer(ephemeral=True)
    try:
        settings = replace(await repo.load_settings(interaction.guild_id), **changes)
        if changes:
            await repo.save_settings(interaction.guild_id, settings)
    except DatabaseUnavailable:
        await interaction.followup.send(
            "The database can't be reached, so settings can't be shown or saved.",
            ephemeral=True)
        return
    title = "Saved. Applies from the next game." if changes else "Mafia settings"
    await interaction.followup.send(embed=settings_embed(settings, title), ephemeral=True)


@app_commands.command(name="setup", description="Create the Mafia categories and channels")
async def setup_command(interaction: discord.Interaction) -> None:
    bot = interaction.client
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message(
            "You need the Manage Server permission to use this.", ephemeral=True)
        return
    if bot.lobbies.get(interaction.guild_id) is not None:
        await interaction.response.send_message(
            "Finish or cancel the current game first.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    try:
        places, done = await layout.set_up(
            interaction.guild, bot.user.id, await bot.repo.get_layout(interaction.guild_id))
    except discord.HTTPException as error:
        log.warning("Setup failed: %s", error)
        await interaction.followup.send(
            "I couldn't finish. I need **Manage Channels** and **Manage Roles**. "
            "Fix that and run this again.", ephemeral=True)
        return
    try:
        await bot.repo.save_layout(interaction.guild_id, places.ids())
    except DatabaseUnavailable:
        done.append("The database can't be reached, so channels will be found by name")
    lines = "\n".join(f"• {line}" for line in done) or "Everything was already in place."
    await interaction.followup.send(
        f"{lines}\nStart games in {places.lobby.mention}.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    bot.mafia.add_command(settings_command)
    bot.mafia.add_command(setup_command)
