from unittest.mock import AsyncMock

import pytest

from bot.views.picker import Picker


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
