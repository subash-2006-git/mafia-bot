"""The spoken narrator: joins the host's voice channel and plays one clip per moment.

A server's own upload wins over the file in assets/voice/. A moment with neither is
silent. Nothing here may stop a game: lines are queued and failures are only logged.
"""

import asyncio
import logging
import tempfile
from pathlib import Path

import discord
import imageio_ffmpeg

from bot.engine import Role

log = logging.getLogger(__name__)

# moment: (name on the dashboard, what the default clip says)
LINES = {
    "get_ready": ("Roles are dealt", "Roles are dealt. Check yours in the game channel."),
    "night": ("Night falls", "Night falls on the town. Everyone, close your eyes."),
    "mafia_turn": ("Mafia's turn", "Mafia, make your choice."),
    "doctor_turn": ("Doctor's turn", "Doctor, choose who to save."),
    "detective_turn": ("Detective's turn", "Detective, choose who to investigate."),
    "morning_death": ("Morning, someone died", "The town wakes, but one of you does not."),
    "morning_saved": ("Morning, someone saved", "The Doctor saved a life last night."),
    "morning_quiet": ("Morning, quiet night", "A quiet night. Nobody died."),
    "discussion": ("Discussion starts", "Discuss, and cast your votes."),
    "revote": ("Tied vote", "The vote is tied. Vote once more."),
    "eliminated": ("Someone is voted out", "The town has spoken."),
    "no_elimination": ("Nobody is voted out", "No one is eliminated today."),
    "town_wins": ("Town wins", "The town wins!"),
    "mafia_wins": ("Mafia wins", "The Mafia wins!"),
}
TURN_LINES = {Role.MAFIA: "mafia_turn", Role.DOCTOR: "doctor_turn",
              Role.DETECTIVE: "detective_turn"}
CLIP_DIR = Path(__file__).resolve().parents[2] / "assets" / "voice"
CLIP_TYPES = ("mp3", "wav", "ogg", "m4a")
MAX_SECONDS = 20  # a longer clip is cut off, so the voice can't fall far behind the game


def default_clip(moment: str) -> Path | None:
    for extension in CLIP_TYPES:
        path = CLIP_DIR / f"{moment}.{extension}"
        if path.is_file():
            return path
    return None


def has_any_clip(own: dict) -> bool:
    return bool(own) or any(default_clip(moment) for moment in LINES)


class Narration:
    """One game's narrator. `say` never waits; a background task plays in order."""

    def __init__(self, channel, own: dict[str, tuple[str, bytes]]) -> None:
        self.channel = channel
        self.own = own  # moment: (filename, data)
        self.queue: asyncio.Queue = asyncio.Queue()
        self.task = asyncio.create_task(self._run())

    def say(self, moment: str) -> None:
        self.queue.put_nowait(moment)

    def finish(self) -> None:
        """Leave after the lines already queued."""
        self.queue.put_nowait(None)

    async def stop(self) -> None:
        """Leave now."""
        self.task.cancel()
        try:
            await self.task
        except asyncio.CancelledError:
            pass

    async def _run(self) -> None:
        voice = None
        try:
            left_over = self.channel.guild.voice_client
            if left_over is not None:
                await left_over.disconnect(force=True)
            voice = await self.channel.connect(self_deaf=True, timeout=15)
            # Windows won't delete a clip that is still being read; leave it to the system.
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                while (moment := await self.queue.get()) is not None:
                    path = self._clip(moment, Path(folder))
                    if path is not None:
                        await self._play(voice, path)
        except Exception as error:
            log.warning("The narrator stopped (%s: %s). Voice needs discord.py[voice] and "
                        "the Connect and Speak permissions.", type(error).__name__, error)
        finally:
            if voice is not None:
                try:
                    await voice.disconnect(force=True)
                except Exception as error:
                    log.warning("Could not leave the voice channel: %s", error)

    def _clip(self, moment: str, folder: Path) -> Path | None:
        if moment not in self.own:
            return default_clip(moment)
        name, data = self.own[moment]
        path = folder / name
        if not path.exists():
            path.write_bytes(data)
        return path

    async def _play(self, voice, path: Path) -> None:
        loop, done = asyncio.get_running_loop(), asyncio.Event()

        def after(error) -> None:  # called from the player's thread
            if error is not None:
                log.warning("Could not play %s: %s", path.name, error)
            loop.call_soon_threadsafe(done.set)

        try:
            voice.play(discord.FFmpegPCMAudio(
                str(path), executable=imageio_ffmpeg.get_ffmpeg_exe(),
                options=f"-vn -t {MAX_SECONDS}"), after=after)
            await asyncio.wait_for(done.wait(), MAX_SECONDS + 5)
        except (discord.DiscordException, TimeoutError) as error:
            log.warning("Could not play %s: %s", path.name, error)
            voice.stop()
        except asyncio.CancelledError:
            voice.stop()
            raise
