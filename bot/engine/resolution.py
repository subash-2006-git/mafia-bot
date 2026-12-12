"""Pure vote-counting functions."""

from collections import Counter
from enum import Enum
from typing import Iterable


class MafiaRule(Enum):
    UNANIMOUS = "unanimous"
    MAJORITY = "majority"


class TieRule(Enum):
    NO_ELIMINATION = "none"
    REVOTE = "revote"


def majority_choice(choices: Iterable[int | None]) -> int | None:
    """The choice holding more than half of the votes cast, else None.

    A None choice is a "skip" vote: it counts towards the total.
    """
    counts = Counter(choices)
    if not counts:
        return None
    choice, votes = counts.most_common(1)[0]
    return choice if votes * 2 > counts.total() else None


def mafia_target(choices: Iterable[int], rule: MafiaRule) -> int | None:
    """Victim chosen by the mafia members who acted; abstainers are not passed in."""
    choices = list(choices)
    if rule is MafiaRule.UNANIMOUS:
        return choices[0] if len(set(choices)) == 1 else None
    return majority_choice(choices)
