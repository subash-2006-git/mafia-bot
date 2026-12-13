"""Talk out of turn is removed, even from people Discord's permissions don't stop."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.client import MafiaBot
from bot.engine import Phase
from bot.services.game_runner import may_write


def lobby_in(phase):
    game = SimpleNamespace(phase=phase, players={1: SimpleNamespace(alive=True),
                                                 2: SimpleNamespace(alive=False)})
    channels = SimpleNamespace(channel=SimpleNamespace(id=500))
    return SimpleNamespace(game=game, channels=channels, sticky=MagicMock())


@pytest.mark.parametrize("phase, alive, dead, onlooker", [
    (Phase.NIGHT, False, False, False),
    (Phase.DAY, True, False, True),
    (Phase.ENDED, True, True, True),
])
def test_who_may_write(phase, alive, dead, onlooker):
    lobby = lobby_in(phase)
    assert [may_write(lobby, n) for n in (1, 2, 3)] == [alive, dead, onlooker]


@pytest.mark.parametrize("phase, channel_id, from_bot, deleted", [
    (Phase.NIGHT, 500, False, True),
    (Phase.NIGHT, 500, True, False),   # the game's own cards
    (Phase.NIGHT, 77, False, False),   # the mafia thread and other channels
    (Phase.DAY, 500, False, False),
])
async def test_only_talk_out_of_turn_is_deleted(phase, channel_id, from_bot, deleted):
    lobby = lobby_in(phase)
    bot = SimpleNamespace(lobbies=SimpleNamespace(get=lambda _: lobby))
    message = SimpleNamespace(
        id=900, guild=SimpleNamespace(id=1), channel=SimpleNamespace(id=channel_id),
        author=SimpleNamespace(id=1, bot=from_bot), flags=SimpleNamespace(ephemeral=False),
        delete=AsyncMock())
    await MafiaBot.on_message(bot, message)
    assert message.delete.await_count == int(deleted)
