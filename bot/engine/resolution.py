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


def top_choice(choices: Iterable[int | None]) -> int | None:
    """The single most picked choice, or None when the lead is tied."""
    ranked = Counter(choices).most_common(2)
    if not ranked or (len(ranked) == 2 and ranked[0][1] == ranked[1][1]):
        return None
    return ranked[0][0]


def mafia_target(choices: Iterable[int], rule: MafiaRule) -> int | None:
    """Victim chosen by the mafia members who acted; abstainers are not passed in."""
    choices = list(choices)
    if rule is MafiaRule.UNANIMOUS:
        return choices[0] if len(set(choices)) == 1 else None
    return top_choice(choices)
