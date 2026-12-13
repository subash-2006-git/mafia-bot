import asyncio
from unittest.mock import AsyncMock

import pytest
from fakes import hidden, make_lobby_channel, text_of

from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import Settings
from bot.engine import Phase, Role, Team, TieRule
from bot.services import game_runner

PEOPLE = [100, 101, 102, 103, 104, 105, 106]


@pytest.fixture
async def bot():
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
    bot.repo.record_start = AsyncMock(return_value=7)
    bot.repo.finish_game = AsyncMock()
    bot.repo.cancel_game = AsyncMock()
    yield bot
    await bot.close()


async def started(bot, people=PEOPLE, total=7, **settings):
    settings.setdefault("extra_player_seconds", 0)
    settings.setdefault("first_night_seconds", 0)
    bot.repo.get_settings = AsyncMock(return_value=Settings(**settings))
    lobby = bot.lobbies.create(1, 50, people[0])
    for user_id in people[1:]:
        lobby.join(user_id)
    lobby.fill(people[0], total)
    lobby.begin(people[0])
    assert await game_runner.start_game(bot, lobby, make_lobby_channel())
    return lobby


def interaction(user_id):
    mock = AsyncMock()
    mock.user.id = user_id
    mock.original_response.return_value = AsyncMock()
    return mock


def sent(lobby):
    return " | ".join(map(text_of, lobby.channels.channel.send.await_args_list))


async def settle():
    await asyncio.sleep(0.05)


async def press(view, label, user_id=0):
    mock = interaction(user_id)
    await next(b for b in view.children if b.label == label).callback(mock)
    return mock


def vote_button(lobby):
    return [c.kwargs["view"] for c in lobby.channels.channel.send.await_args_list
            if c.kwargs.get("view") is not None
            and c.kwargs["view"].children[0].label == "Vote"][-1]


async def ballot(lobby, voter):
    pressed = await press(vote_button(lobby), "Vote", voter)
    assert pressed.response.send_message.await_args.kwargs["ephemeral"]
    return pressed.response.send_message.await_args.kwargs["view"]


async def cast(lobby, voter, choice):
    view = await ballot(lobby, voter)
    await press(view, "Skip" if choice is None else lobby.name(choice))
    await press(view, "Confirm")


async def open_day(bot, lobby):
    lobby.game.resolve_night()
    day = asyncio.create_task(game_runner.play_day(bot, lobby))
    await settle()
    return day


@pytest.mark.parametrize("living, seconds", [(3, 90), (5, 90), (7, 120), (10, 165), (20, 315)])
def test_discussion_grows_with_players(living, seconds):
    assert game_runner.discussion_time(90, living) == seconds


async def test_voting_is_open_as_soon_as_the_day_starts(bot):
    lobby = await started(bot, discussion_seconds=30, vote_seconds=5, reveal_roles=True)
    day = await open_day(bot, lobby)
    assert "Day 1" in sent(lobby) and lobby.game.phase is Phase.VOTE
    labels = [b.label for b in (await ballot(lobby, 100)).children]
    assert "Skip" in labels and lobby.name(100) not in labels and len(labels) == 7
    for voter in PEOPLE:
        await cast(lobby, voter, 101 if voter != 101 else None)
    await asyncio.wait_for(day, 2)  # everyone voted, so nobody waits out the timer

    assert not lobby.game.players[101].alive
    assert lobby.channels.overwrites[lobby.members[101]].send_messages is False
    assert "was eliminated. They were" in sent(lobby) and "←" in sent(lobby)
    assert lobby.vote is None


async def test_count_is_right_after_the_last_vote(bot):
    lobby = await started(bot, discussion_seconds=30, vote_seconds=5)
    status = AsyncMock()
    lobby.channels.channel.send.return_value = status
    day = await open_day(bot, lobby)
    for voter in PEOPLE:
        await cast(lobby, voter, 101 if voter != 101 else None)
    await asyncio.wait_for(day, 2)
    shown = [c.kwargs["embed"].description for c in status.edit.await_args_list
             if "embed" in c.kwargs]
    assert "7 of 7 have voted" in shown[-1]  # not "7 of 6", once 101 is out


async def test_revote_then_nobody(bot):
    lobby = await started(bot, discussion_seconds=1, vote_seconds=1,
                          tie_rule=TieRule.REVOTE)
    day = await open_day(bot, lobby)
    await cast(lobby, 100, 101)
    await cast(lobby, 101, 100)
    await asyncio.wait_for(day, 6)
    assert "One more vote" in sent(lobby) and "Nobody is eliminated" in sent(lobby)
    assert len(lobby.game.living()) == 7 and lobby.game.phase is Phase.NIGHT


async def test_finish_saves_and_hides_the_channel(bot, monkeypatch):
    monkeypatch.setattr(game_runner, "HIDE_AFTER_SECONDS", 0)
    lobby = await started(bot, discussion_seconds=5, vote_seconds=5)
    game, channel = lobby.game, lobby.channels.channel
    mafia = [p.id for p in game.living(Role.MAFIA)]
    for user_id in mafia[1:]:
        game.players[user_id].alive = False
    for user_id in mafia[:1]:
        lobby.game.resolve_night()
        game.start_vote()
        for voter in [p.id for p in game.living() if p.id != user_id]:
            game.cast_vote(voter, user_id)
        game.resolve_vote()
    assert game.winner is Team.TOWN

    game_runner.start_rounds(bot, lobby)
    await asyncio.wait_for(lobby.task, 2)
    bot.repo.finish_game.assert_awaited_once()
    assert bot.repo.finish_game.await_args.args[:2] == (7, Team.TOWN)
    assert bot.lobbies.get(1) is None  # a new game can start
    assert "wins" in channel.send.await_args.kwargs["embed"].title
    await settle()
    assert hidden(channel)
    channel.delete.assert_not_awaited()
    bot.repo.cancel_game.assert_not_awaited()


async def test_shutdown_hides_finished_channels(bot):
    channel = AsyncMock()
    channel.guild.id = 1
    bot.schedule_archive(channel, 60)
    await bot.close()
    assert hidden(channel)


@pytest.mark.parametrize("run", range(20))
async def test_full_game_with_test_players_finishes(bot, run):
    # One real player who never acts; fake players carry the game.
    lobby = await started(bot, people=[100], discussion_seconds=0, vote_seconds=0,
                          night_seconds=0)
    game = lobby.game
    # A real mafioso who never votes means no kills, so keep the human on the town side.
    human = game.players[100]
    if human.role is Role.MAFIA:
        other = next(p for p in game.players.values() if p.role is Role.CIVILIAN)
        human.role, other.role = other.role, human.role
    game_runner.start_rounds(bot, lobby)
    await asyncio.wait_for(lobby.task, 5)
    assert game.winner is not None
    bot.repo.finish_game.assert_awaited_once()


async def test_votes_are_grouped_by_who_got_them(bot):
    lobby = await started(bot)
    name = lobby.name
    ballots = {100: None, 101: 103, 102: 103, 103: 101}
    tally = game_runner.vote_tally(lobby, ballots, [100, 101, 102, 103, 104])
    first, second, skipped, silent = tally.split("\n")
    assert first.endswith(f"**2** {name(103)} ← {name(101)}, {name(102)}")
    assert second.endswith(f"**1** {name(101)} ← {name(103)}")
    assert skipped.endswith(f"**1** Skip ← {name(100)}")
    assert silent == f"Didn't vote: {name(104)}"
    assert game_runner.vote_tally(lobby, {}, [100]) == "Nobody voted."


async def test_recap_lists_each_night_and_day(bot):
    lobby = await started(bot)
    game = lobby.game
    victim, doctor = (game.living(Role.CIVILIAN)[0].id, game.living(Role.DOCTOR)[0].id)
    for mafioso in game.living(Role.MAFIA):
        game.night_action(mafioso.id, victim)
    game.resolve_night()
    game.start_vote()
    game.resolve_vote()
    for mafioso in game.living(Role.MAFIA):
        game.night_action(mafioso.id, doctor)
    game.night_action(doctor, doctor)
    game.resolve_night()
    assert game_runner.recap(lobby).split("\n") == [
        f"**Night 1** · The Mafia killed {lobby.mention(victim)}.",
        "**Day 1** · Nobody was voted out.",
        f"**Night 2** · The Doctor saved {lobby.mention(doctor)}."]
