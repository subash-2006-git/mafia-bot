"""The card that stays at the bottom of the game channel."""

import asyncio
from itertools import count
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.services import sticky as module
from bot.services.sticky import Sticky


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(module, "SETTLE_SECONDS", 0.01)


def make():
    sent, ids = [], count(10, 10)

    async def send(**_):
        message = AsyncMock()
        message.id = next(ids)
        sent.append(message)
        return message

    channel = MagicMock()
    channel.send = send
    return Sticky(channel, lambda: {}, MagicMock), sent


async def test_chat_brings_the_card_back_once():
    card, sent = make()
    await card.send()
    first_view = card.view
    for message_id in (11, 12, 13):  # a burst of chat
        card.pushed(message_id)
    await asyncio.sleep(0.05)
    assert len(sent) == 2
    sent[0].delete.assert_awaited_once()
    first_view.stop.assert_called_once()


async def test_the_card_does_not_chase_itself():
    card, sent = make()
    await card.send()
    card.pushed(sent[0].id)
    await asyncio.sleep(0.05)
    assert len(sent) == 1


async def test_closing_stops_it_and_removes_the_buttons():
    card, sent = make()
    await card.send()
    card.pushed(11)
    await card.close()
    card.pushed(99)
    await asyncio.sleep(0.05)
    assert len(sent) == 1
    sent[0].edit.assert_awaited_once_with(view=None)


async def test_an_adopted_card_reports_where_it_moved():
    card, sent = make()
    seen, first = [], AsyncMock()
    first.id = 5
    card.moved = seen.append
    card.adopt(first, MagicMock())
    card.pushed(7)
    await asyncio.sleep(0.05)
    assert seen == sent and len(sent) == 1
    first.delete.assert_awaited_once()
    await card.catch_up(5, content="new")  # pressed on the card before it moved
    sent[0].edit.assert_awaited_once_with(content="new")


async def test_a_card_that_should_not_follow_stays_put():
    card, sent = make()
    card.follow = False
    await card.send()
    card.pushed(11)
    await asyncio.sleep(0.05)
    assert len(sent) == 1
