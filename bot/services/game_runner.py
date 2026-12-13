"""Setting up, running and tearing down a game."""

import asyncio
import logging
import random
import time

import discord

from bot.engine import (MIN_PLAYERS, Game, NightResult, Phase, Role, SaveNotice, Team,
                        VoteResult)
from bot.services.channels import (create_game_channels, missing_permissions,
                                   remove_from_thread, set_speakers)
from bot.services.lobby import Lobby
from bot.services.narrator import TURN_LINES, Narration, has_any_clip
from bot.services.sticky import Sticky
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
DEATH_LINES = ("*The town wakes. {} does not.*",
               "*A scream at dawn. {} is gone.*",
               "*There is an empty chair this morning. It belongs to {}.*")
QUIET_LINES = ("✨ Nobody died.", "✨ A quiet night. Nobody died.")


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
    lobby.home = lobby_channel  # where a rematch lobby would open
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
        await warn_if_admins_can_talk(lobby)
        await start_narrator(bot, lobby, lobby_channel.guild)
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


async def warn_if_admins_can_talk(lobby: Lobby) -> None:
    """Say so in the channel: otherwise the night just looks broken to an administrator."""
    channel = lobby.channels.channel
    admins = any(getattr(getattr(m, "guild_permissions", None), "administrator", False)
                 for m in lobby.members.values())
    if admins and not channel.permissions_for(channel.guild.me).manage_messages:
        await channel.send(embed=embed(
            "info", "⚠️ Night silence",
            "Server admins can still type at night. Give my role **Manage Messages** "
            "and I'll delete what they send."))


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


async def start_narrator(bot, lobby: Lobby, guild: discord.Guild) -> None:
    """Join the host's voice channel to read the game out, if that is switched on."""
    host = lobby.members.get(lobby.host_id)
    state = host.voice if host is not None and lobby.settings.narrator else None
    if state is None or state.channel is None:
        return
    allowed = state.channel.permissions_for(guild.me)
    if not (allowed.connect and allowed.speak):
        await lobby.channels.channel.send(embed=embed(
            "info", "🔈 Narrator",
            "I need **Connect** and **Speak** in your voice channel to narrate."))
        return
    clips = await bot.repo.get_voice(lobby.guild_id)
    if not bot.lobbies.is_current(lobby) or not has_any_clip(clips):
        return
    previous = bot.narrations.get(lobby.guild_id)
    if previous is not None:
        await previous.stop()  # the last game may still be announcing its winner
    lobby.narration = bot.narrations[lobby.guild_id] = Narration(state.channel, clips)


def say(lobby: Lobby, moment: str) -> None:
    if lobby.narration is not None:
        lobby.narration.say(moment)


async def hush(lobby: Lobby) -> None:
    narration, lobby.narration = lobby.narration, None
    if narration is not None:
        await narration.stop()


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
        await unstick(lobby)
        await hush(lobby)
        channel = lobby.channels.channel if lobby.channels else None
        if channel is not None:
            try:
                await channel.send("Something went wrong. Use /mafia cancel and start again.")
            except discord.HTTPException:
                pass


def decorate(lobby: Lobby, message: discord.Embed) -> discord.Embed:
    """Add who is still in and who is out, a line each."""
    players = lobby.game.players.values()
    lines = []
    for label, alive in (("❤️ Alive", True), ("💀 Out", False)):
        names = [lobby.mention(p.id) for p in players if p.alive is alive]
        if names:
            lines.append(f"{label} ({len(names)}): {', '.join(names)}")
    message.description = "\n".join([message.description or "", "", *lines])
    return message


def heading(lobby: Lobby, label: str) -> str:
    """Such as "Night 2 · 7 alive"."""
    return f"{label} {lobby.game.round} · {len(lobby.game.living())} alive"


def scene(lobby: Lobby, moment: str, title: str, text: str) -> dict:
    """A new game card with this server's picture and the player lists."""
    message = card(moment, title, text, lobby.art, small=True)
    decorate(lobby, message["embed"])
    return message


def refreshed(lobby: Lobby, moment: str, title: str, text: str) -> discord.Embed:
    """The same card again, for editing one already sent."""
    return decorate(lobby, embed(moment, title, text, lobby.art, small=True))


def may_write(lobby: Lobby, user_id: int) -> bool:
    """Nobody talks at night, and the dead don't talk by day.

    Channel permissions already stop ordinary players. Administrators ignore
    those, so what they write anyway gets deleted.
    """
    if lobby.game.phase is Phase.ENDED:
        return True
    if lobby.game.phase is Phase.NIGHT:
        return False
    player = lobby.game.players.get(user_id)
    return player is None or player.alive


def action_buttons(bot, lobby: Lobby, label: str, emoji: str, current) -> ActionView:
    view = ActionView(label, emoji, current)
    view.add_item(MyRoleButton(bot, lobby))
    return view


async def stick(lobby: Lobby, render, buttons) -> Sticky:
    """Send a card that stays at the bottom of the game channel until closed."""
    lobby.sticky = sticky = Sticky(lobby.channels.channel, render, buttons)
    await sticky.send()
    return sticky


async def unstick(lobby: Lobby) -> None:
    """The game stopped early: leave the card where it is."""
    sticky, lobby.sticky = lobby.sticky, None
    if sticky is not None:
        await sticky.stop()


async def before_first_night(bot, lobby: Lobby) -> None:
    """Everyone is silent, in chat and voice, while they read their roles."""
    await set_speakers(lobby.channels, lobby.members, chat=(), thread=())
    await mute(bot, lobby, set(lobby.members))
    seconds = lobby.settings.first_night_seconds
    peace = ("" if lobby.settings.first_night_kill
             else "\n🕊️ The Mafia don't kill on the first night.")
    say(lobby, "get_ready")
    await lobby.channels.channel.send(**scene(
        lobby, "night", "🌆 Get ready",
        f"👇 Check your role with **My role**.\n⏳ Night falls {_deadline(seconds)}.{peace}"))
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

    title = f"🌙 {heading(lobby, 'Night')}"
    seconds = lobby.settings.night_seconds
    status = None
    say(lobby, "night")
    for role in TURNS:
        if not any(p.role is role for p in game.players.values()):
            continue  # never dealt, which everyone knows from the role counts
        if role is Role.MAFIA and game.mafia_sleeps():
            continue  # a rule everyone was told
        deadline = _deadline(seconds)
        text = (f"{WAITING[role]}\n👇 If that's you, press **Night action**.\n"
                f"⏳ This turn ends {deadline}.")
        turn = lobby.turn = NightTurn(bot, lobby, role, deadline)
        say(lobby, TURN_LINES[role])  # said for a dead role too, so it gives nothing away
        if status is None:
            status = await stick(  # title and text are read again each time it moves
                lobby, lambda: scene(lobby, "night", title, text),
                lambda: action_buttons(bot, lobby, "Night action", "🌙", lambda: lobby.turn))
        else:
            await status.edit(embed=refreshed(lobby, "night", title, text))
        if game.living(role):
            fake_actions(lobby, role)
            turn.check()
            await _wait(turn.done, seconds)
        else:  # skipping would tell everyone this role is dead
            low, high = DEAD_TURN_SECONDS
            await asyncio.sleep(random.uniform(min(low, seconds), min(high, seconds)))
        await turn.close()
        lobby.turn = None
    if status is not None:  # no turn at all: a peaceful first night with no other roles
        lobby.sticky = None
        await status.close()

    result = game.resolve_night()
    if result.killed is not None:
        await bury(bot, lobby, result.killed)
    else:
        living = {p.id for p in game.living()}
        await set_speakers(channels, lobby.members, chat=living, thread=living)
        await mute(bot, lobby, dead(lobby))
    say(lobby, morning_line(lobby, result))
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


def morning_line(lobby: Lobby, result: NightResult) -> str:
    """The voice tells no more than the morning card does."""
    if result.killed is not None:
        return "morning_death"
    if result.saved is not None and lobby.settings.announce_saves is not SaveNotice.SILENT:
        return "morning_saved"
    return "morning_quiet"


def morning_card(lobby: Lobby, result: NightResult) -> dict:
    title = heading(lobby, "Morning")
    notice = lobby.settings.announce_saves
    if result.saved is not None and notice is not SaveNotice.SILENT:
        saved = lobby.mention(result.saved) if notice is SaveNotice.NAMED else None
        return scene(lobby, "morning_safe", f"🌅 {title}",
                     f"🔪 The Mafia tried to kill {saved or 'someone'}, "
                     f"but 💉 the Doctor saved {saved or 'them'}!")
    if result.killed is None:
        return scene(lobby, "morning_safe", f"🌅 {title}", random.choice(QUIET_LINES))
    line = random.choice(DEATH_LINES).format(lobby.mention(result.killed))
    return scene(lobby, "morning_death", f"🩸 {title}",
                 line + revealed_role(lobby, result.killed))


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
    game.start_vote()
    result = await hold_vote(
        bot, lobby, "day", f"☀️ {heading(lobby, 'Day')}",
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
        return refreshed(lobby, moment, title, f"{header}\n{progress()}")

    async def show_count(_choice=None) -> None:
        # The last voter's update arrives after voting closes, when the numbers have moved on.
        if status is not None and vote.open:
            await status.edit(embed=counted())

    vote = lobby.vote = DayVote(bot, lobby, deadline, show_count)
    fake_votes(lobby)
    say(lobby, "discussion" if moment == "day" else "revote")
    status = await stick(
        lobby, lambda: scene(lobby, moment, title, f"{header}\n{progress()}"),
        lambda: action_buttons(bot, lobby, "Vote", "⚖️", lambda: lobby.vote))
    if game.all_voted():
        vote.done.set()
    await _wait(vote.done, seconds)
    await vote.close()
    lobby.vote = None
    lobby.sticky = None
    await status.close(embed=counted())  # the final count, before anyone is removed

    ballots, day = dict(game.ballots), game.round  # resolving moves on to the next round
    voters = [p.id for p in game.living()]
    result = game.resolve_vote()
    tally = vote_tally(lobby, ballots, voters)
    if result.revote:
        await channel.send(**card("vote", f"🗳️ Day {day} · the vote is tied", tally,
                                  lobby.art, small=True))
        return result
    title = f"🗳️ Day {day} · the town has voted"
    say(lobby, "no_elimination" if result.eliminated is None else "eliminated")
    if result.eliminated is None:
        await channel.send(**scene(lobby, "morning_safe", title,
                                   f"{tally}\n\n🕊️ **Nobody is eliminated.**"))
        return result
    await bury(bot, lobby, result.eliminated)
    await channel.send(**scene(
        lobby, "eliminated", title,
        f"{tally}\n\n⚰️ {lobby.mention(result.eliminated)} was eliminated."
        + revealed_role(lobby, result.eliminated)))
    return result


def vote_tally(lobby: Lobby, ballots: dict[int, int | None], voters: list[int]) -> str:
    """One line for each choice, the most picked first and skips last."""
    if not ballots:
        return "Nobody voted."
    anonymous = lobby.settings.anonymous_votes
    backers: dict[int | None, list[str]] = {}
    for voter, choice in ballots.items():
        backers.setdefault(choice, []).append(safe_name(lobby, voter))
    ranked = sorted(backers.items(), key=lambda item: (item[0] is None, -len(item[1])))
    lines = [f"{bar(len(names), len(ballots), 8)} **{len(names)}** "
             f"{'Skip' if choice is None else safe_name(lobby, choice)}"
             + ("" if anonymous else f" ← {', '.join(names)}")
             for choice, names in ranked]
    silent = [safe_name(lobby, voter) for voter in voters if voter not in ballots]
    if silent:
        lines.append(f"Didn't vote: {len(silent) if anonymous else ', '.join(silent)}")
    return "\n".join(lines)


async def bury(bot, lobby: Lobby, user_id: int) -> None:
    """Take a dead player out of the chat and the mafia thread."""
    game, channels = lobby.game, lobby.channels
    if user_id in lobby.members and game.players[user_id].role is Role.MAFIA:
        await remove_from_thread(channels, lobby.members[user_id])
    living = {p.id for p in game.living()}
    await set_speakers(channels, lobby.members, chat=living, thread=living)
    await mute(bot, lobby, dead(lobby))


def revealed_role(lobby: Lobby, user_id: int) -> str:
    """A caught Mafioso is always announced; other roles only if the server reveals them."""
    role = lobby.game.players[user_id].role
    if role is Role.MAFIA:
        return f" They were {ROLE_EMOJI[role]} **Mafia**!"
    if not lobby.settings.reveal_roles:
        return ""
    return f" They were {ROLE_EMOJI[role]} **{role.value}**."


def recap(lobby: Lobby) -> str:
    """What happened each night and day."""
    lines = []
    for number, result in lobby.game.history:
        if isinstance(result, VoteResult):
            what = ("Nobody was voted out." if result.eliminated is None
                    else f"{lobby.mention(result.eliminated)} was voted out.")
            lines.append(f"**Day {number}** · {what}")
            continue
        if result.killed is not None:
            what = f"The Mafia killed {lobby.mention(result.killed)}."
        elif result.saved is not None:
            what = f"The Doctor saved {lobby.mention(result.saved)}."
        else:
            what = "Nobody died."
        lines.append(f"**Night {number}** · {what}")
    return "\n".join(lines)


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
    ending = card(moment, title, f"{roles}\n\n📜 **How it went**\n{recap(lobby)}\n\n"
                                 f"🔒 This channel becomes admin-only "
                                 f"{_deadline(HIDE_AFTER_SECONDS)}.", lobby.art)
    winners = [lobby.mention(p.id) for p in game.players.values() if p.role.team is game.winner]
    ending["embed"].add_field(name="🏆 Winners", value=" ".join(winners), inline=False)
    ending["embed"].set_footer(text=f"Game over after {game.round} round(s)")
    from bot.views.lobby import RematchView  # imported late: that module imports this one
    say(lobby, moment)
    if lobby.narration is not None:
        lobby.narration.finish()  # says who won, then leaves
    await channels.channel.send(**ending, view=RematchView(bot, lobby, HIDE_AFTER_SECONDS))


async def teardown(bot, lobby: Lobby) -> None:
    """Cancel the database record and hide the channel. Safe to call twice."""
    task, lobby.task = lobby.task, None
    if task is not None and task is not asyncio.current_task():
        task.cancel()
    game_id, lobby.game_id = lobby.game_id, None
    channels, lobby.channels = lobby.channels, None
    lobby.turn = lobby.vote = None
    await unstick(lobby)
    await hush(lobby)
    if lobby.voice_channel_id is not None:
        lobby.voice_channel_id = None
        await bot.voice.release(lobby.guild_id)
    await bot.repo.cancel_game(game_id)
    if channels is not None:
        await bot.archive(channels.channel)
