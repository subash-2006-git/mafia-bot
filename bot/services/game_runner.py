"""Setting up, running and tearing down a game."""

import asyncio
import logging
import random
import time

import discord

from bot.engine import MIN_PLAYERS, Game, NightResult, Phase, Role, Team, VoteResult
from bot.services.channels import (create_game_channels, missing_permissions,
                                   remove_from_thread, set_speakers)
from bot.services.lobby import Lobby
from bot.services.fake_players import fake_actions, fake_votes
from bot.views.day import DayVote, safe_name, vote_status
from bot.services import layout, ping_role
from bot.views.night import TURNS, WAITING, NightTurn
from bot.views.picker import ActionView
from bot.views.role import MyRoleButton, RoleView, intro_card
from bot.views.theme import ROLE_EMOJI, bar, card, embed

log = logging.getLogger(__name__)

HIDE_AFTER_SECONDS = 5 * 60
DEAD_TURN_SECONDS = (8, 25)  # how long an eliminated role appears to take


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
    lobby.art = await bot.repo.get_art(lobby.guild_id)
    lobby.voice_channel_id, voice_note = choose_voice(lobby, lobby_channel.guild)
    lobby.game = Game(lobby.players, settings.rules())
    mafia = [members[p.id] for p in lobby.game.living(Role.MAFIA) if p.id in members]
    existing = list(lobby_channel.guild.channels)
    places = layout.find(existing, await bot.repo.get_layout(lobby.guild_id))
    lobby.channels = await create_game_channels(
        lobby_channel, members.values(), mafia,
        category=places.play, name=layout.next_game_name(existing))
    if bot.lobbies.is_current(lobby) and not lobby.fakes:  # test games aren't recorded
        lobby.game_id = await bot.repo.record_start(
            lobby.guild_id, lobby.channels.channel.id, lobby.host_id,
            {p.id: p.role for p in lobby.game.players.values()})
    if bot.lobbies.is_current(lobby):
        await lobby.channels.channel.send(
            **ping_players(lobby), **intro_card(lobby), view=RoleView(bot, lobby))
        if voice_note:
            await lobby.channels.channel.send(embed=embed("info", "🎙️ Voice", voice_note))
    if not bot.lobbies.is_current(lobby):
        await teardown(bot, lobby)
        return False
    return True


def ping_players(lobby: Lobby) -> dict:
    """Mention the Mafia Ping role so players find the game channel. Empty without the role."""
    roles = {role for _, role in lobby.pinged.values()}
    if not roles:
        return {}
    return {"content": " ".join(r.mention for r in roles) + " 👇 Check your role here.",
            "allowed_mentions": discord.AllowedMentions(roles=list(roles))}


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
        await before_first_night(bot, lobby)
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


def decorate(lobby: Lobby, message: discord.Embed) -> discord.Embed:
    """Who is still in, who is out, and which round it is."""
    players = lobby.game.players.values()
    for label, alive in (("❤️ Alive", True), ("💀 Out", False)):
        names = [lobby.mention(p.id) for p in players if p.alive is alive]
        if names:
            message.add_field(name=f"{label} ({len(names)})", value=" ".join(names), inline=False)
    return message.set_footer(text=f"Round {lobby.game.round}")


def scene(lobby: Lobby, moment: str, title: str, text: str) -> dict:
    """A new game card with this server's picture and the player lists."""
    message = card(moment, title, text, lobby.art)
    decorate(lobby, message["embed"])
    return message


async def before_first_night(bot, lobby: Lobby) -> None:
    """Everyone is silent, in chat and voice, while they read their roles."""
    await set_speakers(lobby.channels, lobby.members, chat=(), thread=())
    await mute(bot, lobby, set(lobby.members))
    seconds = lobby.settings.first_night_seconds
    await lobby.channels.channel.send(**scene(
        lobby, "night", "🌆 Get ready",
        f"👇 Check your role with **My role**.\n⏳ Night falls {_deadline(seconds)}."))
    await asyncio.sleep(seconds)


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
    seconds = lobby.settings.night_seconds
    button = ActionView("Night action", "🌙", lambda: lobby.turn)
    button.add_item(MyRoleButton(bot, lobby))
    status = None
    for role in TURNS:
        if not any(p.role is role for p in game.players.values()):
            continue  # never dealt, which everyone knows from the role counts
        deadline = _deadline(seconds)
        text = (f"{WAITING[role]}\n👇 If that's you, press **Night action**.\n"
                f"⏳ This turn ends {deadline}.")
        turn = lobby.turn = NightTurn(bot, lobby, role, deadline)
        if status is None:
            status = await channels.channel.send(
                **scene(lobby, "night", title, text), view=button)
        else:
            await status.edit(embed=decorate(lobby, embed("night", title, text, lobby.art)))
        if game.living(role):
            fake_actions(lobby, role)
            turn.check()
            await _wait(turn.done, seconds)
        else:  # skipping would tell everyone this role is dead
            low, high = DEAD_TURN_SECONDS
            await asyncio.sleep(random.uniform(min(low, seconds), min(high, seconds)))
        await turn.close()
        lobby.turn = None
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
    if result.killed is not None:
        await tell_mafia_role(lobby, result.killed)
    return result


async def tell_mafia_role(lobby: Lobby, victim: int) -> None:
    """Only the Mafia learn who they killed: it goes to their private thread."""
    role = lobby.game.players[victim].role
    try:
        await lobby.channels.mafia_thread.send(
            f"🩸 {discord.utils.escape_markdown(lobby.name(victim))} was "
            f"{ROLE_EMOJI[role]} **{role.value}**.")
    except discord.HTTPException as error:
        log.warning("Could not tell the Mafia a role: %s", error)


def morning_card(lobby: Lobby, result: NightResult) -> dict:
    if result.saved is not None:
        saved = lobby.mention(result.saved)
        return scene(lobby, "morning_safe", "🌅 Morning",
                    f"🔪 The Mafia tried to kill {saved}, but 💉 the Doctor saved {saved}!")
    if result.killed is None:
        return scene(lobby, "morning_safe", "🌅 Morning", "✨ Nobody died.")
    return scene(lobby, "morning_death", "🩸 Morning",
                f"🔪 The Mafia killed {lobby.mention(result.killed)}."
                + revealed_role(lobby, result.killed))


async def _wait(event: asyncio.Event, seconds: int) -> None:
    try:
        await asyncio.wait_for(event.wait(), seconds)
    except TimeoutError:
        pass


def _deadline(seconds: int) -> str:
    return f"<t:{int(time.time()) + seconds}:R>"


def discussion_time(base: int, living: int, extra: int = 15) -> int:
    """The set time is for five players; each extra living player adds to it."""
    return base + extra * max(0, living - 5)


async def play_day(bot, lobby: Lobby) -> None:
    """Discussion and voting share one window. Ends in night or a finished game."""
    game, channel = lobby.game, lobby.channels.channel
    seconds = (discussion_time(lobby.settings.discussion_seconds, len(game.living()),
                               lobby.settings.extra_player_seconds)
               + lobby.settings.vote_seconds)
    day = game.round
    game.start_vote()
    result = await hold_vote(
        bot, lobby, "day", f"☀️ Day {day}",
        "💬 Discuss in chat or voice, and press **Vote** when you've decided.", seconds)
    if result.revote:
        tied = " and ".join(lobby.mention(n) for n in game.nominees)
        await hold_vote(bot, lobby, "vote", "🔁 Revote",
                        f"A tie between {tied}. One more vote.", lobby.settings.vote_seconds)


async def hold_vote(bot, lobby: Lobby, moment: str, title: str, intro: str,
                    seconds: int) -> VoteResult:
    game, channel = lobby.game, lobby.channels.channel
    deadline = _deadline(seconds)
    header = f"{intro}\n⏳ Voting ends {deadline}."
    status = None

    def progress() -> str:
        return f"{vote_status(lobby)}\n{bar(len(game.ballots), len(game.living()))}"

    def counted() -> discord.Embed:
        return decorate(lobby, embed(moment, title, f"{header}\n{progress()}", lobby.art))

    async def show_count(_choice=None) -> None:
        # The last voter's update arrives after voting closes, when the numbers have moved on.
        if status is not None and vote.open:
            await status.edit(embed=counted())

    vote = lobby.vote = DayVote(bot, lobby, deadline, show_count)
    fake_votes(lobby)
    button = ActionView("Vote", "⚖️", lambda: lobby.vote)
    button.add_item(MyRoleButton(bot, lobby))
    status = await channel.send(
        **scene(lobby, moment, title, f"{header}\n{progress()}"), view=button)
    if game.all_voted():
        vote.done.set()
    await _wait(vote.done, seconds)
    await vote.close()
    lobby.vote = None
    button.stop()
    await status.edit(embed=counted(), view=None)  # the final count, before anyone is removed

    ballots = dict(game.ballots)
    result = game.resolve_vote()
    lines = [f"{lobby.mention(voter)} → "
             + ("skip" if choice is None else safe_name(lobby, choice))
             for voter, choice in ballots.items()]
    await channel.send(**card("vote", "🗳️ Votes", "\n".join(lines) or "Nobody voted.", lobby.art))
    if result.revote:
        return result
    if result.eliminated is None:
        await channel.send(**scene(lobby, "morning_safe", "🕊️ Spared", "Nobody is eliminated."))
        return result
    await bury(bot, lobby, result.eliminated)
    await channel.send(**scene(
        lobby, "eliminated", "⚰️ Eliminated",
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
    await ping_role.take_all(lobby)
    bot.schedule_archive(channels.channel, HIDE_AFTER_SECONDS)
    everyone = set(lobby.members)
    await set_speakers(channels, lobby.members, chat=everyone, thread=everyone)
    ending = card(moment, title, f"{roles}\n\n🔒 This channel becomes admin-only "
                                 f"{_deadline(HIDE_AFTER_SECONDS)}.", lobby.art)
    winners = [lobby.mention(p.id) for p in game.players.values() if p.role.team is game.winner]
    ending["embed"].add_field(name="🏆 Winners", value=" ".join(winners), inline=False)
    ending["embed"].set_footer(text=f"Game over after {game.round} round(s)")
    await channels.channel.send(**ending)


async def teardown(bot, lobby: Lobby) -> None:
    """Cancel the database record and hide the channel. Safe to call twice."""
    task, lobby.task = lobby.task, None
    if task is not None and task is not asyncio.current_task():
        task.cancel()
    game_id, lobby.game_id = lobby.game_id, None
    channels, lobby.channels = lobby.channels, None
    lobby.turn = lobby.vote = None
    if lobby.voice_channel_id is not None:
        lobby.voice_channel_id = None
        await bot.voice.release(lobby.guild_id)
    await bot.repo.cancel_game(game_id)
    if channels is not None:
        await bot.archive(channels.channel)
