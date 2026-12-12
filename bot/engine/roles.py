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


# (largest player count, mafia, doctors and also detectives)
_ROLES_BY_SIZE = ((9, 1, 1), (15, 2, 1), (20, 3, 2))


def role_counts(players: int) -> tuple[int, int]:
    """How many mafia, and how many each of doctors and detectives."""
    if not MIN_PLAYERS <= players <= MAX_PLAYERS:
        raise ValueError(f"A game needs {MIN_PLAYERS} to {MAX_PLAYERS} players.")
    return next((mafia, special) for limit, mafia, special in _ROLES_BY_SIZE if players <= limit)


def mafia_count(players: int) -> int:
    return role_counts(players)[0]


def deal_roles(player_ids: Sequence[int], rng: random.Random | None = None) -> dict[int, Role]:
    if len(set(player_ids)) != len(player_ids):
        raise ValueError("A player can only join once.")
    mafia, special = role_counts(len(player_ids))
    roles = [Role.MAFIA] * mafia + [Role.DOCTOR] * special + [Role.DETECTIVE] * special
    roles += [Role.CIVILIAN] * (len(player_ids) - len(roles))
    # SystemRandom so role order cannot be predicted from earlier games.
    (rng or random.SystemRandom()).shuffle(roles)
    return dict(zip(player_ids, roles))
