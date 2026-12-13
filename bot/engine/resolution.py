"""Pure vote-counting functions."""

from collections import Counter
from enum import Enum
from typing import Iterable


class MafiaRule(Enum):
    UNANIMOUS = "unanimous"
    MAJORITY = "majority"


class SaveNotice(Enum):
    """What the town is told when the Doctor saves someone."""

    NAMED = "named"
    UNNAMED = "unnamed"
    SILENT = "silent"


class TieRule(Enum):
    NO_ELIMINATION = "none"
    REVOTE = "revote"


def leaders(choices: Iterable[int | None]) -> list[int | None]:
    """The choices picked most often: one, several when tied, none if nobody chose."""
    counts = Counter(choices)
    best = max(counts.values(), default=0)
    return [choice for choice, votes in counts.items() if votes == best]


def top_choice(choices: Iterable[int | None]) -> int | None:
    """The single most picked choice, or None when the lead is tied."""
    top = leaders(choices)
    return top[0] if len(top) == 1 else None


def mafia_target(choices: Iterable[int], rule: MafiaRule) -> int | None:
    """Victim chosen by the mafia members who acted; abstainers are not passed in."""
    choices = list(choices)
    if rule is MafiaRule.UNANIMOUS:
        return choices[0] if len(set(choices)) == 1 else None
    return top_choice(choices)
