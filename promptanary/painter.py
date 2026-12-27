"""Queue in front of the image service. Guests' bonus prompts jump ahead of deck work."""
import asyncio
import base64
import itertools
import logging
import re
from collections.abc import Awaitable, Callable

import httpx

from .config import IMAGE_URL

log = logging.getLogger("promptanary.painter")

# Guests type prompts straight to a TV in a room full of people. This only catches the obvious.
BLOCKED = re.compile(
    r"\b(nude|nudes|naked|nsfw|porn\w*|sex|sexy|sexual\w*|boob\w*|breast\w*|tit|tits|topless|penis\w*|dick|cock|"
    r"vagina\w*|pussy|genital\w*|orgasm\w*|orgy|hentai|erotic\w*|lingerie|undress\w*|fetish\w*|bdsm|rape\w*|"
    r"gore|gory|beheading|suicide|lynch\w*|nazi\w*|swastika\w*)\b", re.I)

# The deck page also edits photos of real people, so be stricter there.
BLOCKED_ON_PHOTOS = re.compile(BLOCKED.pattern + r"|\b(bikini\w*|underwear|panties|thong\w*|shirtless|undies|stripper\w*|bulge)\b", re.I)

Done = Callable[[bytes | None], Awaitable[None]]


class Painter:
    def __init__(self, url: str = IMAGE_URL) -> None:
        self.url = url
        self.queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
        self.order = itertools.count()
        self.online = False
        self.busy = False
        self.last_error = ""

    @property
    def waiting(self) -> int:
        return self.queue.qsize() + self.busy

    def paint(self, prompt: str, seed: int, done: Done, urgent: bool = False, photo: bytes = b"") -> None:
        """With a photo, the prompt says what to change in it."""
        job = {"prompt": prompt, "seed": seed, "photo": base64.b64encode(photo).decode()}
        self.queue.put_nowait((0 if urgent else 1, next(self.order), job, done))

    async def watch(self) -> None:
        if not self.url:
            return
        async with httpx.AsyncClient(timeout=3) as http:
            while True:
                try:
                    self.online = (await http.get(f"{self.url}/health")).json().get("ready", False)
                except (httpx.HTTPError, ValueError):
                    self.online = self.busy  # a busy service can miss a health check
                await asyncio.sleep(3)

    async def work(self) -> None:
        async with httpx.AsyncClient(timeout=120) as http:
            while True:
                _, _, job, done = await self.queue.get()
                prompt = job["prompt"]
                self.busy = True
                image = None
                try:
                    reply = await http.post(f"{self.url}/generate", json=job)
                    reply.raise_for_status()
                    image = reply.content
                    self.last_error = ""
                except httpx.HTTPError as error:
                    self.last_error = f"{type(error).__name__}: {error}"
                    log.warning("Couldn't paint %r: %s", prompt, self.last_error)
                finally:
                    self.busy = False
                try:
                    await done(image)
                except Exception:
                    log.exception("Couldn't save the picture for %r", prompt)
