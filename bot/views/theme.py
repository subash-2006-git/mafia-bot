"""The look of the game: colours, emojis and optional artwork from assets/."""

import logging
from pathlib import Path

import discord

from bot.engine import Role

log = logging.getLogger(__name__)

ASSETS = Path(__file__).resolve().parents[2] / "assets"
EXTENSIONS = (".gif", ".png", ".jpg", ".jpeg", ".webp")
MAX_BYTES = 8 * 1024 * 1024  # safely under Discord's upload limit

# Each moment has a colour, and may have a picture: assets/<moment>.gif (or .png ...)
COLOURS = {
    "lobby": 0x8B5CF6,
    "night": 0x1E1B4B,
    "day": 0xF59E0B,
    "morning_death": 0x991B1B,
    "morning_safe": 0x10B981,
    "vote": 0xEA580C,
    "eliminated": 0x6B7280,
    "town_wins": 0x22C55E,
    "mafia_wins": 0xDC2626,
    "mafia": 0xDC2626,
    "doctor": 0x14B8A6,
    "detective": 0x3B82F6,
    "civilian": 0xEAB308,
    "info": 0x8B5CF6,
}

ROLE_EMOJI = {
    Role.MAFIA: "🔪",
    Role.DOCTOR: "💉",
    Role.DETECTIVE: "🔍",
    Role.CIVILIAN: "🧑‍🌾",
}


def art_path(moment: str) -> Path | None:
    for extension in EXTENSIONS:
        path = ASSETS / f"{moment}{extension}"
        if path.is_file():
            if path.stat().st_size <= MAX_BYTES:
                return path
            log.warning("%s is over 8 MB, so it is not used", path.name)
    return None


def embed(moment: str, title: str, description: str | None = None) -> discord.Embed:
    """A coloured card. Use this alone when editing a message that already has the art."""
    result = discord.Embed(title=title, description=description, colour=COLOURS[moment])
    path = art_path(moment)
    if path is not None:
        result.set_image(url=f"attachment://{path.name}")
    return result


def card(moment: str, title: str, description: str | None = None) -> dict:
    """Keyword arguments for sending a new card, with its picture if there is one."""
    message = {"embed": embed(moment, title, description)}
    path = art_path(moment)
    if path is not None:
        message["file"] = discord.File(path, filename=path.name)
    return message
