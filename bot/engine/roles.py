"""Roles, teams and dealing."""

import random
from enum import Enum
from typing import Sequence

MIN_PLAYERS = 5
MAX_PLAYERS = 20


class Team(Enum):
    TOWN = "town"
    MAFIA = "mafia"


class Role(Enum):
    MAFIA = "mafia"
    DOCTOR = "doctor"
    DETECTIVE = "detective"
    CIVILIAN = "civilian"

    @property
    def team(self) -> Team:
        return Team.MAFIA if self is Role.MAFIA else Team.TOWN


# (largest player count, number of mafia)
_MAFIA_BY_SIZE = ((6, 1), (9, 2), (13, 3), (17, 4), (20, 5))


def mafia_count(players: int) -> int:
    if not MIN_PLAYERS <= players <= MAX_PLAYERS:
        raise ValueError(f"A game needs {MIN_PLAYERS} to {MAX_PLAYERS} players.")
    return next(count for limit, count in _MAFIA_BY_SIZE if players <= limit)


def deal_roles(player_ids: Sequence[int], rng: random.Random | None = None) -> dict[int, Role]:
    if len(set(player_ids)) != len(player_ids):
        raise ValueError("A player can only join once.")
    mafia = mafia_count(len(player_ids))
    roles = [Role.MAFIA] * mafia + [Role.DOCTOR, Role.DETECTIVE]
    roles += [Role.CIVILIAN] * (len(player_ids) - len(roles))
    # SystemRandom so role order cannot be predicted from earlier games.
    (rng or random.SystemRandom()).shuffle(roles)
    return dict(zip(player_ids, roles))
