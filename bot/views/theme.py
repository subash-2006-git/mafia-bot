"""The look of the game: colours, emojis and optional artwork from assets/."""

import io
import logging
from pathlib import Path
from typing import Mapping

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


MOMENTS = tuple(moment for moment in COLOURS if moment != "info")
# A server's own pictures: moment -> (file name, contents).
Art = Mapping[str, tuple[str, bytes]]


def art_path(moment: str) -> Path | None:
    for extension in EXTENSIONS:
        path = ASSETS / f"{moment}{extension}"
        if path.is_file():
            if path.stat().st_size <= MAX_BYTES:
                return path
            log.warning("%s is over 8 MB, so it is not used", path.name)
    return None


def _picture(moment: str, art: Art | None):
    """(file name, path or bytes) of the picture to show, or None."""
    if art and moment in art:
        return art[moment]
    path = art_path(moment)
    return None if path is None else (path.name, path)


def embed(moment: str, title: str, description: str | None = None,
          art: Art | None = None, small: bool = False) -> discord.Embed:
    """A coloured card. Use this alone when editing a message that already has the art.

    `small` shows the picture as a thumbnail, for the cards that repeat every round.
    """
    result = discord.Embed(title=title, description=description, colour=COLOURS[moment])
    picture = _picture(moment, art)
    if picture is not None:
        show = result.set_thumbnail if small else result.set_image
        show(url=f"attachment://{picture[0]}")
    return result


def card(moment: str, title: str, description: str | None = None,
         art: Art | None = None, small: bool = False) -> dict:
    """Keyword arguments for sending a new card, with its picture if there is one."""
    message = {"embed": embed(moment, title, description, art, small)}
    picture = _picture(moment, art)
    if picture is not None:
        name, source = picture
        message["file"] = discord.File(
            io.BytesIO(source) if isinstance(source, bytes) else source, filename=name)
    return message


def bar(done: int, total: int, width: int = 10) -> str:
    filled = round(width * done / total) if total else 0
    return "▰" * filled + "▱" * (width - filled)
