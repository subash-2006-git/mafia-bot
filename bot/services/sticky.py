"""Keeps a card with buttons as the last message in a channel, however much people chat."""

import asyncio
import logging
from typing import Callable

import discord

log = logging.getLogger(__name__)

SETTLE_SECONDS = 4  # let a burst of chat pass; also the fastest the card can move


class Sticky:
    def __init__(self, channel, render: Callable[[], dict],
                 buttons: Callable[[], discord.ui.View],
                 moved: Callable[[discord.Message], None] = lambda message: None,
                 follow: bool = True) -> None:
        self.channel = channel
        self.render = render  # a fresh card each time: its picture can only be sent once
        self.buttons = buttons  # fresh too, so the old message's view can be dropped
        self.moved = moved  # told where the card is now
        self.follow = follow  # False: the card stays where it was sent
        self.message = None
        self.view = None
        self._latest = 0  # ID of the newest message seen in the channel
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()  # an edit must not land on a card being replaced
        self._closed = asyncio.Event()

    async def send(self) -> None:
        async with self._lock:
            await self._post()
        if self._latest:  # someone wrote while it was being sent
            self.pushed(self._latest)

    def adopt(self, message, view: discord.ui.View) -> None:
        """Follow a card that has already been sent."""
        self.message, self.view = message, view

    async def _post(self) -> None:
        view = self.buttons()
        self.message = await self.channel.send(**self.render(), view=view)
        self.view = view

    def pushed(self, message_id: int) -> None:
        """A message appeared in the channel. It may be the card itself."""
        self._latest = max(self._latest, message_id)
        if not self.follow or self.message is None or self._closed.is_set():
            return
        if self._latest > self.message.id and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._follow())

    async def _follow(self) -> None:
        while self._latest > self.message.id:
            try:
                await asyncio.wait_for(self._closed.wait(), SETTLE_SECONDS)
                return
            except TimeoutError:
                pass
            async with self._lock:
                old, old_view = self.message, self.view
                try:
                    await self._post()
                except discord.HTTPException as error:
                    log.warning("Could not move the game card: %s", error)
                    return  # try again on the next message
                self.moved(self.message)
                old_view.stop()
                try:
                    await old.delete()
                except discord.HTTPException as error:
                    log.warning("Could not delete the old game card: %s", error)

    async def edit(self, **changes) -> None:
        async with self._lock:
            await self.message.edit(**changes)

    async def catch_up(self, seen_id: int, **changes) -> None:
        """A button on message `seen_id` changed the card: repeat that if it has moved."""
        async with self._lock:
            if self.message.id != seen_id:
                await self.message.edit(**changes)

    async def stop(self, *, keep_buttons: bool = False) -> None:
        """Stop following the chat and, unless asked not to, listening to the buttons."""
        self._closed.set()
        if self._task is not None:
            await self._task
        if self.view is not None and not keep_buttons:
            self.view.stop()

    async def close(self, **changes) -> None:
        """Stop, and take the buttons off the card."""
        await self.stop()
        await self.message.edit(view=None, **changes)
