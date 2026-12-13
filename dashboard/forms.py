"""Turn a submitted form into Settings, refusing anything the bot couldn't play with."""

from typing import Mapping

from bot.db.repo import Settings
from bot.engine import (BANDS, DEFAULT_ROLE_BANDS, MafiaRule, SaveNotice, TieRule,
                        check_role_bands)

# name: (label, lowest, highest, hint). The limits match the database's.
NUMBERS = {
    "first_night_seconds": ("Get ready", 5, 60, "Before the first night"),
    "night_seconds": ("Night turn", 15, 300, "Each role's time to choose"),
    "discussion_seconds": ("Discussion", 30, 900, "With five players alive"),
    "extra_player_seconds": ("Extra per player", 0, 60, "Added for each player over five"),
    "vote_seconds": ("Voting", 15, 300, "Added to the discussion"),
}


MAX_SLOWMODE = 120


def parse(data: Mapping[str, str]) -> Settings:
    """Raise ValueError with a message for the admin."""
    values: dict = {}
    for name, (label, low, high, _) in NUMBERS.items():
        values[name] = _number(data, name, label)
        if not low <= values[name] <= high:
            raise ValueError(f"{label} must be {low} to {high} seconds.")
    slowmode = _number(data, "slowmode_seconds", "Slow mode")
    if slowmode > MAX_SLOWMODE:
        raise ValueError(f"Slow mode must be 0 to {MAX_SLOWMODE} seconds.")
    bands = tuple(
        tuple(_number(data, f"role_{row}_{column}", "Role counts") for column in range(3))
        for row in range(len(BANDS)))
    check_role_bands(bands)
    try:
        tie, mafia = TieRule(data.get("tie_rule")), MafiaRule(data.get("mafia_rule"))
        saves = SaveNotice(data.get("announce_saves"))
    except ValueError:
        raise ValueError("Choose one of the listed rules.") from None
    return Settings(
        **values, slowmode_seconds=slowmode, tie_rule=tie, mafia_rule=mafia,
        reveal_roles="reveal_roles" in data, voice="voice" in data,
        role_bands=None if bands == DEFAULT_ROLE_BANDS else bands, announce_saves=saves,
        **{name: name in data for name in (
            "doctor_self_save", "doctor_repeat_save", "anonymous_votes", "first_night_kill",
            "narrator", "sticky_cards")})


def _number(data: Mapping[str, str], name: str, label: str) -> int:
    text = str(data.get(name, "")).strip()
    if not (text.isascii() and text.isdigit() and len(text) < 6):
        raise ValueError(f"{label}: enter a whole number.")
    return int(text)
