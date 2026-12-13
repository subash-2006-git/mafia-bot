import asyncio
from unittest.mock import AsyncMock

import pytest
from fakes import make_lobby_channel, text_of

from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import Settings
from bot.views.role import role_text
from bot.engine import GameError, NightResult, Phase, Role
from bot.services import game_runner
from bot.services.fake_players import fake_actions
from bot.views.night import NightTurn

PEOPLE = [100, 101, 102, 103, 104, 105, 106]  # 7 players: 2 mafia
pytestmark = pytest.mark.usefixtures("two_mafia_at_seven")


@pytest.fixture
async def bot():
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
    lobby.channels.channel.send.reset_mock()
    return lobby


def ids(lobby, role):
    return [p.id for p in lobby.game.living(role)]


def interaction(user_id):
    mock = AsyncMock()
    mock.user.id = user_id
    mock.original_response.return_value = AsyncMock()
    return mock


async def press(view, label, user_id=0):
    mock = interaction(user_id)
    await next(b for b in view.children if b.label == label).callback(mock)
    return mock


def action_button(lobby):
    return next(c.kwargs["view"] for c in lobby.channels.channel.send.await_args_list
                if c.kwargs.get("view") is not None)


async def open_choices(lobby, actor):
    """Press "Night action" and return the reply."""
    return await press(action_button(lobby), "Night action", actor)


async def confirm(lobby, actor, target):
    pressed = await open_choices(lobby, actor)
    view = pressed.response.send_message.await_args.kwargs["view"]
    assert pressed.response.send_message.await_args.kwargs["ephemeral"]
    await press(view, lobby.name(target))
    return await press(view, "Confirm")


async def settle():
    await asyncio.sleep(0.02)


def speakers(lobby, permission="send_messages"):
    return {uid for uid, member in lobby.members.items()
            if getattr(lobby.channels.overwrites[member], permission)}


def morning(lobby):
    return text_of(lobby.channels.channel.send.await_args)


async def test_turns_go_mafia_doctor_detective(bot):
    lobby = await started(bot, night_seconds=5)
    mafia, civilians = ids(lobby, Role.MAFIA), ids(lobby, Role.CIVILIAN)
    doctor, detective = ids(lobby, Role.DOCTOR)[0], ids(lobby, Role.DETECTIVE)[0]
    victim = civilians[0]
    night = asyncio.create_task(game_runner.play_night(bot, lobby))
    await settle()

    assert speakers(lobby) == set()
    early = await open_choices(lobby, doctor)
    assert "isn't your turn" in early.response.send_message.await_args.args[0]
    await confirm(lobby, mafia[0], victim)
    assert lobby.turn.role is Role.MAFIA  # waits for the other one
    await confirm(lobby, mafia[1], victim)
    assert "chose" in lobby.channels.mafia_thread.send.await_args.args[0]
    await settle()

    assert lobby.turn.role is Role.DOCTOR
    await confirm(lobby, doctor, civilians[1])
    await settle()

    assert lobby.turn.role is Role.DETECTIVE
    answer = await confirm(lobby, detective, mafia[0])
    assert "is the **Mafia**" in answer.response.edit_message.await_args.kwargs["content"]

    assert (await asyncio.wait_for(night, 2)).killed == victim
    assert f"<@{victim}>" in morning(lobby) and "Morning 1 · 6 alive" in morning(lobby)
    assert speakers(lobby) == set(PEOPLE) - {victim}
    assert lobby.turn is None


async def test_doctor_saves_the_target(bot):
    lobby = await started(bot, night_seconds=5)
    mafia, doctor = ids(lobby, Role.MAFIA), ids(lobby, Role.DOCTOR)[0]
    night = asyncio.create_task(game_runner.play_night(bot, lobby))
    await settle()
    for actor in mafia:
        await confirm(lobby, actor, doctor)
    await settle()
    await confirm(lobby, doctor, doctor)  # saves themself
    await settle()
    lobby.turn.done.set()

    assert await asyncio.wait_for(night, 2) == NightResult(saved=doctor)
    assert f"the Doctor saved <@{doctor}>" in morning(lobby)


async def test_silent_night(bot):
    lobby = await started(bot, night_seconds=0)
    assert (await game_runner.play_night(bot, lobby)) == NightResult()
    assert "Nobody died" in morning(lobby) and lobby.game.phase is Phase.DAY


async def test_time_running_out_closes_an_open_choice(bot):
    lobby = await started(bot, night_seconds=5)
    night = asyncio.create_task(game_runner.play_night(bot, lobby))
    await settle()
    pressed = await open_choices(lobby, ids(lobby, Role.MAFIA)[0])
    reply = pressed.original_response.return_value
    await lobby.turn.close()
    assert "Time's up" in reply.edit.await_args.kwargs["content"]
    night.cancel()


async def test_pick_without_confirm_does_not_count(bot):
    lobby = await started(bot, night_seconds=5)
    turn = NightTurn(bot, lobby, Role.MAFIA, "soon")
    mafia, victim = ids(lobby, Role.MAFIA)[0], ids(lobby, Role.CIVILIAN)[0]
    view = turn.picker(mafia)
    await press(view, lobby.name(victim))
    assert lobby.game.mafia_votes == {}


async def test_late_and_wrong_presses_are_refused(bot):
    lobby = await started(bot, night_seconds=5)
    turn = NightTurn(bot, lobby, Role.MAFIA, "soon")
    mafia, civilian = ids(lobby, Role.MAFIA)[0], ids(lobby, Role.CIVILIAN)[0]
    assert "isn't your turn" in turn.refusal(civilian)
    assert "not playing" in turn.refusal(555)
    view = turn.picker(mafia)
    await turn.close()
    late = await press(view, lobby.name(civilian))
    assert "over" in late.response.edit_message.await_args.kwargs["content"]


async def test_dead_roles_still_get_a_turn(bot, monkeypatch):
    monkeypatch.setattr(game_runner, "DEAD_TURN_SECONDS", (0.05, 0.05))
    lobby = await started(bot, night_seconds=30)
    lobby.game.players[ids(lobby, Role.DOCTOR)[0]].alive = False
    lobby.game.players[ids(lobby, Role.DETECTIVE)[0]].alive = False
    night = asyncio.create_task(game_runner.play_night(bot, lobby))
    await settle()
    for actor in ids(lobby, Role.MAFIA):
        await confirm(lobby, actor, ids(lobby, Role.CIVILIAN)[0])
    await asyncio.wait_for(night, 1)  # without waiting the full 30 seconds
    status = lobby.channels.channel.send.return_value
    shown = " ".join(map(text_of, status.edit.await_args_list))
    assert "Doctor is choosing" in shown and "Detective is checking" in shown


async def test_detective_keeps_a_record_of_checks(bot):
    lobby = await started(bot, night_seconds=5)
    detective, mafia = ids(lobby, Role.DETECTIVE)[0], ids(lobby, Role.MAFIA)[0]
    assert "Your checks" not in role_text(lobby, detective)
    lobby.game.night_action(detective, mafia)
    assert f"Night 1: {lobby.name(mafia)} is" in role_text(lobby, detective)
    assert "Your checks" not in role_text(lobby, mafia)


async def test_night_message_offers_my_role(bot):
    lobby = await started(bot, night_seconds=5)
    night = asyncio.create_task(game_runner.play_night(bot, lobby))
    await settle()
    pressed = await press(action_button(lobby), "My role", ids(lobby, Role.DOCTOR)[0])
    assert "You are the Doctor" in pressed.response.send_message.await_args.kwargs["embed"].description
    night.cancel()

async def test_eliminated_doctor_cannot_save(bot):
    lobby = await started(bot, night_seconds=0)
    doctor = ids(lobby, Role.DOCTOR)[0]
    lobby.game.players[doctor].alive = False
    victim = ids(lobby, Role.CIVILIAN)[0]
    for user_id in ids(lobby, Role.MAFIA):
        lobby.game.night_action(user_id, victim)
    turn = NightTurn(bot, lobby, Role.DOCTOR, "soon")
    assert turn.actors() == [] and turn.refusal(doctor) == "You're dead."
    with pytest.raises(GameError):
        lobby.game.night_action(doctor, victim)
    assert (await game_runner.play_night(bot, lobby)).killed == victim


async def test_dead_mafia_leaves_thread(bot):
    lobby = await started(bot, night_seconds=0)
    mafia = ids(lobby, Role.MAFIA)
    lobby.game.mafia_votes = {mafia[1]: mafia[0]}  # not allowed by the grid; forced here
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
        fake_actions(lobby, Role.MAFIA)
        real = [p for p in ids(lobby, Role.MAFIA) if p not in lobby.fakes]
        if not real:
            assert len(set(lobby.game.mafia_votes.values())) == 1
        else:
            assert lobby.game.mafia_votes == {}
            target = lobby.game.night_targets(real[0])[0]
            lobby.game.night_action(real[0], target)
            fake_actions(lobby, Role.MAFIA)
            assert set(lobby.game.mafia_votes.values()) == {target}
        await game_runner.teardown(bot, lobby)
        bot.lobbies.remove(lobby)


async def test_first_night_waits_after_roles(bot):
    lobby = await started(bot, night_seconds=0, first_night_seconds=0.1)
    start = asyncio.get_running_loop().time()
    await game_runner.before_first_night(bot, lobby)
    assert asyncio.get_running_loop().time() - start >= 0.09
    assert "Night falls" in text_of(lobby.channels.channel.send.await_args)
    assert speakers(lobby) == set() == speakers(lobby, "send_messages_in_threads")


async def test_only_the_mafia_learn_the_victims_role(bot):
    lobby = await started(bot, night_seconds=0, reveal_roles=False)
    victim = ids(lobby, Role.DOCTOR)[0]
    for actor in ids(lobby, Role.MAFIA):
        lobby.game.night_action(actor, victim)
    await game_runner.play_night(bot, lobby)

    told = lobby.channels.mafia_thread.send.await_args.args[0]
    assert lobby.name(victim) in told and "**doctor**" in told
    assert "**doctor**" not in " ".join(
        map(text_of, lobby.channels.channel.send.await_args_list))

