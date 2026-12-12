import asyncio
from unittest.mock import AsyncMock

import pytest
from fakes import hidden, make_lobby_channel

from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import Settings
from bot.engine import Phase, Role, Team, TieRule
from bot.services import game_runner
from bot.services.fake_players import fake_nomination, fake_second
from bot.views.day import DayView, VoteView

PEOPLE = [100, 101, 102, 103, 104, 105, 106]


@pytest.fixture
async def bot(monkeypatch):
    monkeypatch.setattr(game_runner, "FIRST_NIGHT_SECONDS", 0)
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
    bot.repo.record_start = AsyncMock(return_value=7)
    bot.repo.finish_game = AsyncMock()
    bot.repo.cancel_game = AsyncMock()
    yield bot
    await bot.close()


async def started(bot, people=PEOPLE, total=7, **settings):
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
    return mock


def edited(mock):
    return mock.response.edit_message.await_args.kwargs["content"]


def sent(lobby):
    return " | ".join(str(c.args[0]) for c in lobby.channels.channel.send.await_args_list
                      if c.args)


async def settle():
    await asyncio.sleep(0.02)


async def test_nominate_and_second_end_discussion(bot):
    lobby = await started(bot)
    lobby.game.resolve_night()
    view = DayView(bot, lobby)

    await view.nominate(interaction(100), 101)
    again = interaction(100)
    await view.nominate(again, 102)
    assert "already nominated someone" in edited(again)
    await view.second(interaction(102), 101)
    assert not lobby.day_done.is_set()
    await view.nominate(interaction(103), 104)
    await view.second(interaction(105), 104)
    assert lobby.day_done.is_set() and lobby.game.nominees == [101, 104]

    closed = interaction(106)
    await view.nominate_button.callback(closed)
    assert "closed" in closed.response.send_message.await_args.args[0]


async def test_second_menu_hides_own_nomination(bot):
    lobby = await started(bot)
    lobby.game.resolve_night()
    view = DayView(bot, lobby)
    await view.nominate(interaction(100), 101)

    for user_id in (100, 101):
        mock = interaction(user_id)
        await view.second_button.callback(mock)
        assert "no nomination" in mock.response.send_message.await_args.args[0]
    mock = interaction(102)
    await view.second_button.callback(mock)
    menu = mock.response.send_message.await_args.kwargs["view"].menu
    assert [o.value for o in menu.options] == ["101"]


async def run_day(bot, lobby, ballots, *, nominee=101):
    """Run play_day, nominate one player and cast the given votes."""
    lobby.game.resolve_night()
    day = asyncio.create_task(game_runner.play_day(bot, lobby))
    await settle()
    lobby.game.nominate(102, nominee)
    lobby.game.second(103, nominee)
    lobby.day_done.set()
    await settle()
    view = lobby.channels.channel.send.await_args.kwargs["view"]
    assert isinstance(view, VoteView)
    for voter, choice in ballots.items():
        await view.vote(interaction(voter), choice)
    return day


async def test_vote_eliminates(bot):
    lobby = await started(bot, discussion_seconds=5, vote_seconds=5, reveal_roles=True)
    day = await run_day(bot, lobby, {user_id: 101 for user_id in PEOPLE})
    await asyncio.wait_for(day, 2)  # everyone voted, so it ends early

    assert not lobby.game.players[101].alive
    member = lobby.members[101]
    assert lobby.channels.overwrites[member].send_messages is False
    assert "was eliminated. They were" in sent(lobby) and "→" in sent(lobby)


async def test_revote_then_nobody(bot):
    lobby = await started(bot, discussion_seconds=5, vote_seconds=1,
                          tie_rule=TieRule.REVOTE)
    day = await run_day(bot, lobby, {100: None})
    await asyncio.wait_for(day, 4)
    assert "One more vote" in sent(lobby) and "Nobody is eliminated" in sent(lobby)
    assert len(lobby.game.living()) == 7 and lobby.game.phase is Phase.NIGHT


async def test_no_nomination_goes_to_night(bot):
    lobby = await started(bot, discussion_seconds=0)
    lobby.game.resolve_night()
    await game_runner.play_day(bot, lobby)
    assert (lobby.game.phase, lobby.game.round) == (Phase.NIGHT, 2)


async def test_fakes_leave_a_nomination_slot(bot):
    lobby = await started(bot, people=[100])
    lobby.game.resolve_night()
    nominee = fake_nomination(lobby)
    assert fake_second(lobby, nominee)
    assert lobby.game.nominees == [nominee]


async def test_unseconded_fake_nomination_is_announced(bot, monkeypatch):
    # With few players left there may be nobody to second it; the channel must still hear.
    monkeypatch.setattr(game_runner, "fake_second", lambda lobby, nominee: False)
    lobby = await started(bot, people=[100], discussion_seconds=0)
    lobby.game.resolve_night()
    await game_runner.play_day(bot, lobby)
    assert "was nominated. It needs a second." in sent(lobby)


async def test_finish_saves_and_hides_the_channel(bot, monkeypatch):
    monkeypatch.setattr(game_runner, "HIDE_AFTER_SECONDS", 0)
    lobby = await started(bot, discussion_seconds=5, vote_seconds=5)
    game, channel = lobby.game, lobby.channels.channel
    mafia = [p.id for p in game.living(Role.MAFIA)]
    for user_id in mafia[1:]:
        game.players[user_id].alive = False
    for user_id in mafia[:1]:
        lobby.game.resolve_night()
        game.nominate(next(u for u in PEOPLE if u not in mafia), user_id)
        game.second([u for u in PEOPLE if u not in mafia][1], user_id)
        game.start_vote()
        for voter in [p.id for p in game.living()]:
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
