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


# The player-count bands, and (mafia, doctors, detectives) for each.
BANDS = ((5, 9), (10, 15), (16, 20))
DEFAULT_ROLE_BANDS = ((1, 1, 1), (2, 1, 1), (3, 2, 2))
MAX_SPECIALS = 3  # doctors, and separately detectives
RoleBands = tuple[tuple[int, int, int], ...]


def check_role_bands(bands: RoleBands) -> None:
    """Refuse a table that would break a game. The message is shown to the admin."""
    if len(bands) != len(BANDS):
        raise ValueError("There must be one row for each player-count band.")
    for (low, high), (mafia, doctors, detectives) in zip(BANDS, bands):
        label = f"{low} to {high} players"
        most = (low - 1) // 2  # any more and the Mafia win before the first night
        if not 1 <= mafia <= most:
            raise ValueError(f"{label}: Mafia must be 1 to {most}.")
        if not (0 <= doctors <= MAX_SPECIALS and 0 <= detectives <= MAX_SPECIALS):
            raise ValueError(f"{label}: Doctors and Detectives must be 0 to {MAX_SPECIALS}.")
        if mafia + doctors + detectives > low:
            raise ValueError(f"{label}: more special roles than players.")


def role_counts(players: int, bands: RoleBands | None = None) -> tuple[int, int, int]:
    """How many mafia, doctors and detectives."""
    if not MIN_PLAYERS <= players <= MAX_PLAYERS:
        raise ValueError(f"A game needs {MIN_PLAYERS} to {MAX_PLAYERS} players.")
    return next(counts for (_, high), counts in zip(BANDS, bands or DEFAULT_ROLE_BANDS)
                if players <= high)


def deal_roles(player_ids: Sequence[int], rng: random.Random | None = None,
               bands: RoleBands | None = None) -> dict[int, Role]:
    if len(set(player_ids)) != len(player_ids):
        raise ValueError("A player can only join once.")
    mafia, doctors, detectives = role_counts(len(player_ids), bands)
    roles = [Role.MAFIA] * mafia + [Role.DOCTOR] * doctors + [Role.DETECTIVE] * detectives
    roles += [Role.CIVILIAN] * (len(player_ids) - len(roles))
    # SystemRandom so role order cannot be predicted from earlier games.
    (rng or random.SystemRandom()).shuffle(roles)
    return dict(zip(player_ids, roles))
