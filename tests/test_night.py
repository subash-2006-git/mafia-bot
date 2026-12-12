import asyncio
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from fakes import make_lobby_channel, text_of

from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import Settings
from bot.engine import GameError, NightResult, Phase, Role
from bot.services import game_runner
from bot.services.fake_players import fake_actions
from bot.views.night import NightTurn

PEOPLE = [100, 101, 102, 103, 104, 105, 106]  # 7 players: 2 mafia


@pytest.fixture
async def bot(monkeypatch):
    monkeypatch.setattr(game_runner, "DEAD_TURN_SECONDS", (0, 0))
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
    for member in lobby.members.values():
        member.send.reset_mock()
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


async def confirm(lobby, actor, target):
    """Pick the target in the actor's DM and confirm it."""
    view = [c.kwargs["view"] for c in lobby.members[actor].send.await_args_list
            if "view" in c.kwargs][-1]
    await press(view, lobby.name(target))
    return await press(view, "Confirm")


async def settle():
    await asyncio.sleep(0.02)


def speakers(lobby, permission="send_messages"):
    return {uid for uid, member in lobby.members.items()
            if getattr(lobby.channels.overwrites[member], permission)}


def dmed(lobby):
    return {uid for uid, member in lobby.members.items() if member.send.await_count}


def morning(lobby):
    return text_of(lobby.channels.channel.send.await_args)


async def test_turns_go_mafia_doctor_detective(bot):
    lobby = await started(bot, night_seconds=5)
    mafia, civilians = ids(lobby, Role.MAFIA), ids(lobby, Role.CIVILIAN)
    doctor, detective = ids(lobby, Role.DOCTOR)[0], ids(lobby, Role.DETECTIVE)[0]
    victim = civilians[0]
    night = asyncio.create_task(game_runner.play_night(bot, lobby))
    await settle()

    assert dmed(lobby) == set(mafia)
    assert speakers(lobby) == set()
    await confirm(lobby, mafia[0], victim)
    assert lobby.turn.role is Role.MAFIA  # waits for the other one
    await confirm(lobby, mafia[1], victim)
    assert any("chose" in str(c) for c in lobby.members[mafia[0]].send.await_args_list)
    await settle()

    assert lobby.turn.role is Role.DOCTOR and doctor in dmed(lobby)
    await confirm(lobby, doctor, civilians[1])
    await settle()

    assert lobby.turn.role is Role.DETECTIVE
    answer = await confirm(lobby, detective, mafia[0])
    assert "is the **Mafia**" in answer.response.edit_message.await_args.kwargs["content"]

    assert (await asyncio.wait_for(night, 2)).killed == victim
    assert f"The Mafia killed <@{victim}>" in morning(lobby)
    assert speakers(lobby) == set(PEOPLE) - {victim}
    assert "all roles" in lobby.members[victim].send.await_args.kwargs["content"]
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
    await lobby.turn.close()
    lobby.turn.done.set()

    assert await asyncio.wait_for(night, 2) == NightResult(saved=doctor)
    assert f"the Doctor saved <@{doctor}>" in morning(lobby)


async def test_silent_night(bot):
    lobby = await started(bot, night_seconds=0)
    assert (await game_runner.play_night(bot, lobby)) == NightResult()
    assert "Nobody died" in morning(lobby) and lobby.game.phase is Phase.DAY
    for user_id in ids(lobby, Role.MAFIA):
        message = lobby.members[user_id].send.return_value
        assert "Time's up" in message.edit.await_args.kwargs["content"]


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


async def test_dead_doctor_still_gets_a_turn(bot, monkeypatch):
    monkeypatch.setattr(game_runner, "DEAD_TURN_SECONDS", (0.1, 0.1))
    lobby = await started(bot, night_seconds=1)
    lobby.game.players[ids(lobby, Role.DOCTOR)[0]].alive = False
    lobby.game.players[ids(lobby, Role.DETECTIVE)[0]].alive = False
    for user_id in ids(lobby, Role.MAFIA):
        lobby.game.night_action(user_id, ids(lobby, Role.CIVILIAN)[0])
    start = asyncio.get_running_loop().time()
    await game_runner.play_night(bot, lobby)
    assert asyncio.get_running_loop().time() - start >= 0.18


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
    lobby.members[doctor].send.assert_not_awaited()


async def test_closed_dms_use_the_channel_button(bot):
    lobby = await started(bot, night_seconds=5)
    mafia, victim = ids(lobby, Role.MAFIA), ids(lobby, Role.CIVILIAN)[0]
    for actor in mafia:
        lobby.members[actor].send.side_effect = discord.Forbidden(MagicMock(status=403), "no")
    status = AsyncMock()
    lobby.channels.channel.send.return_value = status
    night = asyncio.create_task(game_runner.play_night(bot, lobby))
    for _ in range(200):
        if status.edit.await_count:
            break
        await settle()
    button = status.edit.await_args.kwargs["view"]

    for actor in mafia:
        pressed = await press(button, "Night action", actor)
        view = pressed.response.send_message.await_args.kwargs["view"]
        assert pressed.response.send_message.await_args.kwargs["ephemeral"]
        await press(view, lobby.name(victim))
        await press(view, "Confirm")
    night.cancel()
    assert set(lobby.game.mafia_votes.values()) == {victim}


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
