"""What the town learns about an eliminated player."""

from types import SimpleNamespace

import pytest

from bot.engine import Role
from bot.services.game_runner import revealed_role


@pytest.mark.parametrize("role, reveal, told", [
    (Role.MAFIA, False, "**Mafia**!"),
    (Role.MAFIA, True, "**Mafia**!"),
    (Role.DOCTOR, False, ""),
    (Role.DOCTOR, True, "doctor"),
])
def test_a_caught_mafioso_is_always_announced(role, reveal, told):
    lobby = SimpleNamespace(game=SimpleNamespace(players={1: SimpleNamespace(role=role)}),
                            settings=SimpleNamespace(reveal_roles=reveal))
    said = revealed_role(lobby, 1)
    assert told in said if told else said == ""
