import asyncio
from unittest.mock import AsyncMock

import pytest
from fakes import make_lobby_channel, text_of

from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import Settings
from bot.engine import Phase, Role
from bot.services import game_runner
from bot.services.fake_players import fake_actions
from bot.views.night import ASLEEP, NightView, TargetView

PEOPLE = [100, 101, 102, 103, 104, 105, 106]  # 7 players: 2 mafia


@pytest.fixture
async def bot(monkeypatch):
    monkeypatch.setattr(game_runner, "FIRST_NIGHT_SECONDS", 0)
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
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


def to_second_night(lobby):
    lobby.game.resolve_night()
    lobby.game.start_vote()


def by_role(lobby, role):
    return [p.id for p in lobby.game.living(role)]


def interaction(user_id):
    mock = AsyncMock()
    mock.user.id = user_id
    return mock


async def press(view, user_id):
    mock = interaction(user_id)
    await view.children[0].callback(mock)
    return mock.response.send_message.await_args


def speakers(lobby, permission="send_messages"):
    return {uid for uid, member in lobby.members.items()
            if getattr(lobby.channels.overwrites[member], permission)}


async def test_button_answers_by_role(bot):
    lobby = await started(bot)
    to_second_night(lobby)
    view = NightView(bot, lobby)

    civilian = by_role(lobby, Role.CIVILIAN)[0]
    assert (await press(view, civilian)).args[0] == ASLEEP
    assert "not playing" in (await press(view, 555)).args[0]
    mafia = by_role(lobby, Role.MAFIA)
    reply = await press(view, mafia[0])
    offered = {int(o.value) for o in reply.kwargs["view"].menu.options}
    assert reply.kwargs["ephemeral"] and offered == set(PEOPLE) - set(mafia)

    lobby.game.players[civilian].alive = False
    assert "dead" in (await press(view, civilian)).args[0]


async def test_choices_and_early_end(bot):
    lobby = await started(bot)
    to_second_night(lobby)
    view = NightView(bot, lobby)
    mafia, civilians = by_role(lobby, Role.MAFIA), by_role(lobby, Role.CIVILIAN)
    doctor, detective = by_role(lobby, Role.DOCTOR)[0], by_role(lobby, Role.DETECTIVE)[0]

    check = interaction(detective)
    await TargetView(view, [mafia[0]]).choose(check, mafia[0])
    assert "**is** in the Mafia" in check.response.edit_message.await_args.kwargs["content"]
    assert "already" in (await press(view, detective)).args[0]

    for actor in mafia:
        await TargetView(view, [civilians[0]]).choose(interaction(actor), civilians[0])
    assert not lobby.night_done.is_set()
    await TargetView(view, [civilians[1]]).choose(interaction(doctor), civilians[1])
    assert lobby.night_done.is_set()


async def test_stale_menu_is_refused(bot):
    lobby = await started(bot)
    to_second_night(lobby)
    view = NightView(bot, lobby)
    mafia = by_role(lobby, Role.MAFIA)[0]
    lobby.game.resolve_night()
    lobby.game.start_vote()  # night 3
    stale = interaction(mafia)
    await TargetView(view, [100]).choose(stale, 100)
    assert stale.response.edit_message.await_args.kwargs["content"] == "This night is over."
    assert lobby.game.mafia_votes == {}


async def test_night_locks_chat_then_kills(bot):
    lobby = await started(bot, night_seconds=5, reveal_roles=True)
    to_second_night(lobby)
    night = asyncio.create_task(game_runner.play_night(bot, lobby))
    await asyncio.sleep(0.05)
    assert speakers(lobby) == set()
    assert speakers(lobby, "send_messages_in_threads") == set(PEOPLE)

    victim = by_role(lobby, Role.CIVILIAN)[0]
    for actor in by_role(lobby, Role.MAFIA):
        lobby.game.night_action(actor, victim)
    lobby.night_done.set()
    result = await asyncio.wait_for(night, 2)

    assert result.killed == victim
    assert speakers(lobby) == set(PEOPLE) - {victim}
    assert speakers(lobby, "send_messages_in_threads") == set(PEOPLE) - {victim}
    text = text_of(lobby.channels.channel.send.await_args)
    assert f"<@{victim}>" in text and "civilian" in text


async def test_timer_ends_a_silent_night(bot):
    lobby = await started(bot, night_seconds=0)
    to_second_night(lobby)
    assert (await game_runner.play_night(bot, lobby)).killed is None
    assert lobby.game.phase is Phase.DAY


async def test_dead_mafia_leaves_thread(bot):
    lobby = await started(bot, night_seconds=0)
    to_second_night(lobby)
    mafia = by_role(lobby, Role.MAFIA)[0]
    # Mafia can't target each other through the menu; force it to test the cleanup.
    lobby.game.mafia_votes = {by_role(lobby, Role.MAFIA)[1]: mafia}
    await game_runner.play_night(bot, lobby)
    lobby.channels.mafia_thread.remove_user.assert_awaited_once()


async def test_cancel_stops_the_rounds(bot):
    lobby = await started(bot, night_seconds=0)
    lobby.task = asyncio.create_task(asyncio.sleep(60))
    task = lobby.task
    await game_runner.teardown(bot, lobby)
    await asyncio.sleep(0)
    assert task.cancelled()


async def test_fake_players_follow_a_real_mafioso(bot):
    for _ in range(30):
        lobby = await started(bot, people=[100])
        to_second_night(lobby)
        fake_actions(lobby)
        real = [p for p in by_role(lobby, Role.MAFIA) if p not in lobby.fakes]
        if not real:
            assert len(set(lobby.game.mafia_votes.values())) == 1
        else:
            assert lobby.game.mafia_votes == {}
            target = lobby.game.night_targets(real[0])[0]
            lobby.game.night_action(real[0], target)
            fake_actions(lobby)
            assert set(lobby.game.mafia_votes.values()) == {target}
        await game_runner.teardown(bot, lobby)
        bot.lobbies.remove(lobby)
