"""Setting up, running and tearing down a game."""

import asyncio
import logging
import random
import time

import discord

from bot.engine import Game, NightResult, Phase, Role, Team, VoteResult
from bot.services.channels import (create_game_channels, missing_permissions,
                                   remove_from_thread, set_speakers)
from bot.services.lobby import Lobby
from bot.services.fake_players import (fake_actions, fake_nomination, fake_second,
                                       fake_votes)
from bot.views.day import DayView, VoteView, safe_name, vote_status
from bot.services.dm import send_dm
from bot.views.night import TURNS, WAITING, NightTurn
from bot.views.picker import FallbackView
from bot.views.role import (RoleView, all_roles, intro_card, report_closed_dms,
                            send_roles)
from bot.views.theme import ROLE_EMOJI, card, embed

log = logging.getLogger(__name__)

# A dead Doctor or Detective's turn still takes a while, so nobody can tell.
DEAD_TURN_SECONDS = (10, 25)
HIDE_AFTER_SECONDS = 5 * 60


class SetupError(Exception):
    """The game could not start. The message is safe to show."""


async def start_game(bot, lobby: Lobby, lobby_channel: discord.TextChannel) -> bool:
    """Deal roles and open the game channels for a lobby that has begun.

    Returns False if the game was cancelled meanwhile. On SetupError the lobby
    is open again.
    """
    try:
        return await _set_up(bot, lobby, lobby_channel)
    except SetupError:
        await teardown(bot, lobby)
        lobby.reopen()
        raise
    except Exception as error:
        await teardown(bot, lobby)
        lobby.reopen()
        log.exception("Could not start a game in server %s", lobby.guild_id)
        raise SetupError("Something went wrong while setting up the game.") from error


async def _set_up(bot, lobby: Lobby, lobby_channel: discord.TextChannel) -> bool:
    missing = missing_permissions(lobby_channel)
    if missing:
        raise SetupError("I'm missing these permissions here: " + ", ".join(missing) + ".")

    settings = await bot.repo.get_settings(lobby.guild_id)

    members: dict[int, discord.Member] = {}
    for user_id in lobby.players:
        if user_id in lobby.fakes:
            continue
        try:
            members[user_id] = await lobby_channel.guild.fetch_member(user_id)
        except discord.NotFound:
            raise SetupError(f"<@{user_id}> is no longer in this server. "
                             "Cancel and create a new lobby.") from None
    if not bot.lobbies.is_current(lobby):
        return False

    lobby.settings, lobby.members = settings, members
    lobby.server = lobby_channel.guild.name
    lobby.voice_channel_id, voice_note = choose_voice(lobby, lobby_channel.guild)
    lobby.game = Game(lobby.players, settings.rules())
    mafia = [members[p.id] for p in lobby.game.living(Role.MAFIA) if p.id in members]
    lobby.channels = await create_game_channels(lobby_channel, members.values(), mafia)
    if bot.lobbies.is_current(lobby) and not lobby.fakes:  # test games aren't recorded
        lobby.game_id = await bot.repo.record_start(
            lobby.guild_id, lobby.channels.channel.id, lobby.host_id,
            {p.id: p.role for p in lobby.game.players.values()})
    if bot.lobbies.is_current(lobby):
        await send_roles(lobby)
        await lobby.channels.channel.send(
            **intro_card(lobby), view=RoleView(bot, lobby) if lobby.dm_failed else None)
        if voice_note:
            await lobby.channels.channel.send(voice_note)
    if not bot.lobbies.is_current(lobby):
        await teardown(bot, lobby)
        return False
    return True


def choose_voice(lobby: Lobby, guild: discord.Guild) -> tuple[int | None, str | None]:
    """The host's voice channel, if voice is on and the bot may mute there."""
    host = lobby.members.get(lobby.host_id)
    state = host.voice if host is not None and lobby.settings.voice else None
    if state is None or state.channel is None:
        return None, None
    if not state.channel.permissions_for(guild.me).mute_members:
        return None, ("🔇 I can't mute in your voice channel (I need **Mute Members**), "
                      "so this game is text only.")
    return state.channel.id, (f"🔊 Voice is on: join <#{state.channel.id}>. "
                              "I mute everyone at night, and the dead for good.")


async def mute(bot, lobby: Lobby, user_ids: set[int]) -> None:
    """In a voice game, mute exactly these players."""
    if lobby.voice_channel_id is not None:
        await bot.voice.set_muted(lobby.guild_id, lobby.voice_channel_id,
                                  lobby.members, user_ids)


def dead(lobby: Lobby) -> set[int]:
    return {p.id for p in lobby.game.players.values() if not p.alive}


def start_rounds(bot, lobby: Lobby) -> None:
    lobby.task = asyncio.create_task(_run_rounds(bot, lobby))


async def _run_rounds(bot, lobby: Lobby) -> None:
    try:
        game = lobby.game
        while game.phase is not Phase.ENDED:
            if game.phase is Phase.NIGHT:
                await play_night(bot, lobby)
            else:
                await play_day(bot, lobby)
        await finish_game(bot, lobby)
    except Exception:
        log.exception("Game in server %s stopped", lobby.guild_id)
        await bot.voice.release(lobby.guild_id)
        channel = lobby.channels.channel if lobby.channels else None
        if channel is not None:
            try:
                await channel.send("Something went wrong. Use /mafia cancel and start again.")
            except discord.HTTPException:
                pass


async def play_night(bot, lobby: Lobby) -> NightResult:
    """The Mafia, the Doctor and the Detective take turns; then it is morning."""
    game, channels = lobby.game, lobby.channels
    living = {p.id for p in game.living()}
    await set_speakers(channels, lobby.members, chat=(), thread=living)
    await mute(bot, lobby, set(lobby.members))
    if game.round == 1:
        team = ", ".join(lobby.mention(p.id) for p in game.living(Role.MAFIA))
        await channels.mafia_thread.send(f"You are the Mafia: {team}. Get to know each other.")

    title = f"🌙 Night {game.round}"
    status = await channels.channel.send(**card("night", title, WAITING[Role.MAFIA]))
    button = None
    for role in TURNS:
        if role is not TURNS[0]:
            await status.edit(embed=embed("night", title, WAITING[role]))
        seconds = lobby.settings.night_seconds
        if not game.living(role):
            await asyncio.sleep(min(seconds, random.uniform(*DEAD_TURN_SECONDS)))
            continue
        turn = lobby.turn = NightTurn(bot, lobby, role, _deadline(seconds))
        fake_actions(lobby, role)
        turn.check()
        await turn.deliver()
        if lobby.dm_failed and button is None:
            button = FallbackView("Night action", "🌙", lambda: lobby.turn)
            await status.edit(view=button)
        await _wait(turn.done, seconds)
        await turn.close()
    lobby.turn = None
    if button is not None:
        button.stop()
        await status.edit(view=None)

    result = game.resolve_night()
    if result.killed is not None:
        await bury(bot, lobby, result.killed)
    else:
        living = {p.id for p in game.living()}
        await set_speakers(channels, lobby.members, chat=living, thread=living)
        await mute(bot, lobby, dead(lobby))
    await channels.channel.send(**morning_card(lobby, result))
    return result


def morning_card(lobby: Lobby, result: NightResult) -> dict:
    if result.saved is not None:
        saved = lobby.mention(result.saved)
        return card("morning_safe", "🌅 Morning",
                    f"🔪 The Mafia tried to kill {saved}, but 💉 the Doctor saved {saved}!")
    if result.killed is None:
        return card("morning_safe", "🌅 Morning", "✨ Nobody died.")
    return card("morning_death", "🩸 Morning",
                f"🔪 The Mafia killed {lobby.mention(result.killed)}."
                + revealed_role(lobby, result.killed))


async def _wait(event: asyncio.Event, seconds: int) -> None:
    try:
        await asyncio.wait_for(event.wait(), seconds)
    except TimeoutError:
        pass


def _deadline(seconds: int) -> str:
    return f"<t:{int(time.time()) + seconds}:R>"


async def play_day(bot, lobby: Lobby) -> None:
    """Discussion and nominations, then the vote. Ends in night or a finished game."""
    game, channel = lobby.game, lobby.channels.channel
    seconds = lobby.settings.discussion_seconds
    lobby.day_done = asyncio.Event()
    view = DayView(bot, lobby)
    message = await channel.send(**card(
        "day", f"☀️ Day {game.round}",
        f"💬 Discuss, then **Nominate** and **Second**.\n"
        f"⚖️ Up to two seconded players go to a vote.\n"
        f"⏳ Discussion ends {_deadline(seconds)}."), view=view)
    nominee = fake_nomination(lobby)
    if nominee is not None:
        state = ("nominated and seconded." if fake_second(lobby, nominee)
                 else "nominated. It needs a second.")
        await channel.send(**card("day", "👉 Nomination", f"{lobby.mention(nominee)} was {state}"))
    await _wait(lobby.day_done, seconds)
    view.stop()
    await message.edit(view=None)

    if not game.start_vote():
        await channel.send(**card("night", "🤷 No vote",
                                  "Nobody was nominated and seconded. Night falls."))
        return
    result = await hold_vote(bot, lobby)
    if result.revote:
        await channel.send(**card("vote", "🔁 Revote", "No majority. One more vote."))
        await hold_vote(bot, lobby)


async def hold_vote(bot, lobby: Lobby) -> VoteResult:
    game, channel = lobby.game, lobby.channels.channel
    seconds = lobby.settings.vote_seconds
    nominees = " or ".join(lobby.mention(n) for n in game.nominees)
    header = (f"Eliminate {nominees}?\n📊 More than half of the votes cast is needed.\n"
              f"⏳ Voting ends {_deadline(seconds)}.")
    lobby.vote_done = asyncio.Event()
    fake_votes(lobby)
    view = VoteView(bot, lobby, header)
    message = await channel.send(
        **card("vote", "⚖️ Vote", f"{header}\n{vote_status(lobby)}"), view=view)
    await _wait(lobby.vote_done, seconds)
    view.stop()
    await message.edit(view=None)

    ballots = dict(game.ballots)
    result = game.resolve_vote()
    lines = [f"{lobby.mention(voter)} → "
             + ("skip" if choice is None else safe_name(lobby, choice))
             for voter, choice in ballots.items()]
    await channel.send(**card("vote", "🗳️ Votes", "\n".join(lines) or "Nobody voted."))
    if result.revote:
        return result
    if result.eliminated is None:
        await channel.send(**card("morning_safe", "🕊️ Spared",
                                  "No majority. Nobody is eliminated."))
        return result
    await bury(bot, lobby, result.eliminated)
    await channel.send(**card(
        "eliminated", "⚰️ Eliminated",
        f"{lobby.mention(result.eliminated)} was eliminated."
        + revealed_role(lobby, result.eliminated)))
    return result


async def bury(bot, lobby: Lobby, user_id: int) -> None:
    """Take a dead player out of the chat and the mafia thread."""
    game, channels = lobby.game, lobby.channels
    if user_id in lobby.members and game.players[user_id].role is Role.MAFIA:
        await remove_from_thread(channels, lobby.members[user_id])
    living = {p.id for p in game.living()}
    await set_speakers(channels, lobby.members, chat=living, thread=living)
    await mute(bot, lobby, dead(lobby))
    if user_id in lobby.members and await send_dm(
            lobby.members[user_id],
            content=f"**{lobby.server}** · 💀 You're out. You can see all roles now; "
                    f"keep them secret.\n{all_roles(lobby)}") is None:
        await report_closed_dms(bot, lobby)


def revealed_role(lobby: Lobby, user_id: int) -> str:
    if not lobby.settings.reveal_roles:
        return ""
    role = lobby.game.players[user_id].role
    return f" They were {ROLE_EMOJI[role]} **{role.value}**."


async def finish_game(bot, lobby: Lobby) -> None:
    """Announce the winner, save the result and free the server for a new game."""
    game, channels = lobby.game, lobby.channels
    moment, title = (("town_wins", "🎉 The town wins!") if game.winner is Team.TOWN
                     else ("mafia_wins", "🕴️ The Mafia wins!"))
    roles = "\n".join(
        f"{ROLE_EMOJI[p.role]} {lobby.mention(p.id)}: {p.role.value}"
        + ("" if p.alive else " 💀")
        for p in game.players.values())
    game_id, lobby.game_id = lobby.game_id, None  # so teardown can't cancel it
    await bot.repo.finish_game(game_id, game.winner, [p.id for p in game.living()])
    bot.lobbies.remove(lobby)
    await bot.voice.release(lobby.guild_id)
    bot.schedule_archive(channels.channel, HIDE_AFTER_SECONDS)
    everyone = set(lobby.members)
    await set_speakers(channels, lobby.members, chat=everyone, thread=everyone)
    await channels.channel.send(**card(
        moment, title, f"{roles}\n\n🔒 This channel becomes admin-only "
                       f"{_deadline(HIDE_AFTER_SECONDS)}."))


async def teardown(bot, lobby: Lobby) -> None:
    """Cancel the database record and hide the channel. Safe to call twice."""
    task, lobby.task = lobby.task, None
    if task is not None and task is not asyncio.current_task():
        task.cancel()
    game_id, lobby.game_id = lobby.game_id, None
    channels, lobby.channels = lobby.channels, None
    lobby.turn = None
    if lobby.voice_channel_id is not None:
        lobby.voice_channel_id = None
        await bot.voice.release(lobby.guild_id)
    await bot.repo.cancel_game(game_id)
    if channels is not None:
        await bot.archive(channels.channel)
