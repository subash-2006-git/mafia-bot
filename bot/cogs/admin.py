"""/mafia settings."""

from dataclasses import replace

import discord
from discord import app_commands
from discord.app_commands import Choice, Range
from discord.ext import commands

from bot.db.repo import DatabaseUnavailable, Settings
from bot.engine import BANDS, DEFAULT_ROLE_BANDS, MafiaRule, TieRule
from bot.views.theme import COLOURS

TIE_TEXT = {TieRule.NO_ELIMINATION: "nobody is eliminated", TieRule.REVOTE: "one more vote"}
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


async def setup(bot: commands.Bot) -> None:
    bot.mafia.add_command(settings_command)
