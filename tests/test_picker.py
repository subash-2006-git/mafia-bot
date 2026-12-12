from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from fakes import make_lobby_channel, text_of

from bot.client import MafiaBot
from bot.config import Config
from bot.db.repo import Settings
from bot.services import game_runner
from bot.views.picker import Picker

PEOPLE = [100, 101, 102, 103, 104]


def press(view, label):
    mock = AsyncMock()
    button = next(b for b in view.children if b.label == label)
    return button.callback(mock), mock


def picker(count, **kwargs):
    picked = []
    view = Picker([(n, f"Member {n}") for n in range(count)], prompt="Who?",
                  question=lambda name: f"Kill {name}?",
                  commit=lambda choice: picked.append(choice) or "Done",
                  refusal=lambda: None, **kwargs)
    return view, picked


@pytest.mark.parametrize("count, skip, per_row", [
    (4, False, 3), (15, False, 3), (20, False, 4), (4, True, 3), (19, True, 4)])
async def test_grid_fits_discords_limits(count, skip, per_row):
    view, _ = picker(count, skip=skip)
    rows = [item.row for item in view.children]
    assert len(rows) == count + skip <= 25 and max(rows) <= 4
    assert rows.count(0) == per_row
    view.to_components()  # builds a valid payload


async def test_confirm_and_back():
    view, picked = picker(4)
    call, mock = press(view, "Member 2")
    await call
    assert mock.response.edit_message.await_args.kwargs["content"] == "Kill Member 2?"
    assert [b.label for b in view.children] == ["Confirm", "Back"] and picked == []

    call, mock = press(view, "Back")
    await call
    assert len(view.children) == 4 and picked == []

    call, _ = press(view, "Member 3")
    await call
    call, mock = press(view, "Confirm")
    await call
    assert picked == [3] and view.is_finished()
    assert mock.response.edit_message.await_args.kwargs == {"content": "Done", "view": None}


async def test_time_running_out():
    view, _ = picker(4)
    view.message = AsyncMock()
    await view.expire()
    assert "Time's up" in view.message.edit.await_args.kwargs["content"]
    view.message.edit.reset_mock()
    await view.expire()
    view.message.edit.assert_not_awaited()


@pytest.fixture
async def bot():
    bot = MafiaBot(Config(token="x"))
    await bot.setup_hook()
    yield bot
    await bot.close()


async def start(bot, *, closed=()):
    bot.repo.get_settings = AsyncMock(return_value=Settings())
    lobby = bot.lobbies.create(1, 50, PEOPLE[0])
    for user_id in PEOPLE[1:]:
        lobby.join(user_id)
    lobby.begin(PEOPLE[0])
    channel = make_lobby_channel()
    fetch = channel.guild.fetch_member.side_effect

    def member(user_id):
        result = fetch(user_id)
        if user_id in closed:
            result.send.side_effect = discord.Forbidden(MagicMock(status=403), "closed")
        return result

    channel.guild.fetch_member.side_effect = member
    assert await game_runner.start_game(bot, lobby, channel)
    return lobby


async def test_roles_go_by_dm(bot):
    lobby = await start(bot)
    for user_id, member in lobby.members.items():
        card = member.send.await_args.kwargs["embed"]
        assert lobby.game.players[user_id].role.value.title() in card.title
    intro = lobby.channels.channel.send.await_args
    assert intro.kwargs["view"] is None and "DMs" in text_of(intro)


async def test_closed_dms_get_a_button(bot):
    lobby = await start(bot, closed={101})
    intro = lobby.channels.channel.send.await_args
    assert lobby.dm_failed and intro.kwargs["view"] is not None
    assert "My role" in text_of(intro)
