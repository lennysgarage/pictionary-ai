"""The deck: every prompt, its picture, and whether the host has approved it.

Tracked prompts live in decks/*.json. Prompts added on the admin page, approvals and
pictures live in data/, which git ignores, because inside jokes shouldn't end up on GitHub.
"""
import functools
import hashlib
import io
import json
import os
import random
import secrets
import shutil
import time
from pathlib import Path

from PIL import Image, ImageOps

from .config import DATA, DECKS

# Width in pixels of each sharpness stage. The last one is the full picture.
STAGES = (24, 36, 56, 96, 1024)
PHOTO_AREA = 1024 * 1024  # the most the image model works at
PHONE_WIDTH = 640  # thirty phones fetch the sharp picture at once over home internet


def card_id(prompt: str) -> str:
    return hashlib.sha1(prompt.strip().lower().encode()).hexdigest()[:12]


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=1, ensure_ascii=False))
    os.replace(temp, path)


def stage_image(path: Path, stage: int, phone: bool = False) -> bytes:
    """A mosaic of the picture. Early stages are tiny, so they can't leak detail."""
    width = min(STAGES[stage], PHONE_WIDTH) if phone else STAGES[stage]
    ready = ready_stage(path, width)
    return ready.read_bytes() if ready.exists() else _encode(path, path.stat().st_mtime_ns, width)


def ready_stage(path: Path, width: int) -> Path:
    """Made ahead of time by scripts/pi.sh, since a Raspberry Pi is slow at it."""
    return path.parent.parent / "stages" / f"{path.stem}-{width}.webp"


@functools.lru_cache(maxsize=32)
def _encode(path: Path, _version: int, width: int) -> bytes:
    with Image.open(path) as image:
        image = image.convert("RGB")
        if width < image.width:
            image = image.resize((width, max(1, round(width * image.height / image.width))), Image.Resampling.BOX)
        out = io.BytesIO()
        lossless = width < 100
        image.save(out, "WEBP", lossless=lossless, quality=82)
        return out.getvalue()


class Library:
    def __init__(self, data: Path = DATA, decks: Path = DECKS) -> None:
        self.data = data
        self.images = data / "images"
        self.images.mkdir(parents=True, exist_ok=True)
        self.photos = data / "photos"
        self.custom_path = data / "custom.json"
        self.state_path = data / "deck-state.json"
        self.custom: list[str] = json.loads(self.custom_path.read_text()) if self.custom_path.exists() else []
        self.state: dict[str, dict] = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        self.guest_path = data / "guests.json"
        self.guest_log: dict[str, dict] = json.loads(self.guest_path.read_text()) if self.guest_path.exists() else {}
        self.renamed: dict[str, str] = {}  # old id to new, for paint jobs and games that still hold the old one
        self.tracked: list[str] = []
        for deck in sorted(decks.glob("*.json")):
            self.tracked += json.loads(deck.read_text())

    # -- reading

    def current(self, cid: str) -> str:
        while cid in self.renamed:
            cid = self.renamed[cid]
        return cid

    def image_path(self, cid: str) -> Path:
        return self.images / f"{self.current(cid)}.webp"

    def photo_path(self, cid: str) -> Path:
        return self.photos / f"{self.current(cid)}.webp"

    def cards(self) -> list[dict]:
        seen, cards = set(), []
        for prompt, custom in [(p, True) for p in self.custom] + [(p, False) for p in self.tracked]:
            cid = card_id(prompt)
            if cid in seen:
                continue
            seen.add(cid)
            state = self.state.get(cid, {})
            cards.append({
                "id": cid, "prompt": prompt, "custom": custom,
                "status": state.get("status", "new"), "seed": state.get("seed", 0),
                "played": state.get("played", 0), "has_image": self.image_path(cid).exists(),
                "photo": custom and self.photo_path(cid).exists(), "change": state.get("change", ""),
            })
        return cards

    def card(self, cid: str) -> dict | None:
        cid = self.current(cid)
        return next((c for c in self.cards() if c["id"] == cid), None)

    def playable(self, general: bool = False, own: bool = False) -> list[dict]:
        """With `general`, only the tracked decks. The host's own prompts and photos are private.
        With `own`, only what the host added."""
        return [c for c in self.cards() if c["status"] == "approved" and c["has_image"]
                and not (general and c["custom"]) and not (own and not c["custom"])]

    def draw(self, count: int, general: bool = False, seen: dict[str, float] | None = None, own: bool = False) -> list[dict]:
        """Least recently played first, so a second game doesn't repeat the first.
        Your own prompts go ahead of the general ones, up to half the game.
        `seen` replaces the saved history, for lobbies that shouldn't use up the host's pictures."""
        fresh = self.playable(general, own)
        random.shuffle(fresh)
        fresh.sort(key=lambda c: c["played"] if seen is None else seen.get(c["id"], 0))
        custom = [c for c in fresh if c["custom"]][: (count + 1) // 2]
        general = [c for c in fresh if c not in custom]
        hand = custom + general[: count - len(custom)]
        random.shuffle(hand)
        return hand

    # -- writing

    def update(self, cid: str, **changes) -> None:
        self.state.setdefault(self.current(cid), {}).update(changes)
        write_json(self.state_path, self.state)

    def add(self, prompt: str) -> str:
        prompt = " ".join(prompt.split())
        cid = card_id(prompt)
        self.renamed.pop(cid, None)
        if not self.card(cid):
            self.custom.append(prompt)
            write_json(self.custom_path, self.custom)
        return cid

    def taken(self, cid: str) -> bool:
        return any(c["id"] == cid for c in self.cards())

    def rename_photo(self, cid: str, caption: str) -> str:
        """Changes what everyone guesses. The id comes from the caption, so the files move too."""
        old, caption = self.current(cid), " ".join(caption.split())
        new = card_id(caption)
        if new != old:
            if self.taken(new):
                raise ValueError("There's already a picture with that caption.")
            photo, image = self.photo_path(old), self.image_path(old)
            self.renamed.pop(new, None)
            os.replace(photo, self.photo_path(new))
            self.image_path(new).unlink(missing_ok=True)  # left by a deleted prompt with the same words
            if image.exists():
                os.replace(image, self.image_path(new))
            self.state[new] = self.state.pop(old, {})
            write_json(self.state_path, self.state)
            self.renamed[old] = new
        self.custom = [caption if card_id(p) == old else p for p in self.custom]
        write_json(self.custom_path, self.custom)
        return new

    def add_photo(self, caption: str, change: str, photo: bytes) -> str:
        """A photo for the image model to edit, or with no change, a picture to play as it is.
        The caption is what everyone guesses."""
        if self.taken(card_id(" ".join(caption.split()))):
            raise ValueError("There's already a picture with that caption.")
        try:
            with Image.open(io.BytesIO(photo)) as image:
                image = ImageOps.exif_transpose(image).convert("RGB")
        except (OSError, Image.DecompressionBombError):
            raise ValueError("That file isn't a photo this can read. Try a JPG or PNG.") from None
        scale = (PHOTO_AREA / (image.width * image.height)) ** 0.5
        size = [max(16, int(side * scale) // 16 * 16) for side in image.size]
        cid = self.add(caption)
        self.photos.mkdir(exist_ok=True)
        # Saved fresh, which leaves out where and when it was taken.
        ImageOps.fit(image, size).save(self.photo_path(cid), "WEBP", quality=92)
        self.update(cid, change=change)
        if not change:
            self.save_image(cid, self.photo_path(cid).read_bytes(), random.randrange(2**31))
            self.update(cid, status="approved")  # the host has already seen it
        return cid

    def remove_custom(self, cid: str) -> None:
        cid = self.current(cid)
        if (card := self.card(cid)) and card["photo"]:  # it's of real people, so leave nothing behind
            self.photo_path(cid).unlink()
            self.image_path(cid).unlink(missing_ok=True)
            self.state.pop(cid, None)
            write_json(self.state_path, self.state)
        self.custom = [p for p in self.custom if card_id(p) != cid]
        write_json(self.custom_path, self.custom)

    def save_image(self, cid: str, data: bytes, seed: int) -> None:
        temp = self.images / f"{cid}.tmp"
        temp.write_bytes(data)
        os.replace(temp, self.image_path(cid))
        self.update(cid, status="review", seed=seed)

    def mark_played(self, cid: str) -> None:
        self.update(cid, played=int(time.time()))

    def reset_played(self) -> None:
        """Approvals, captions and pictures stay as they are."""
        for state in self.state.values():
            state.pop("played", None)
        write_json(self.state_path, self.state)

    # -- pictures guests asked for

    def guests(self) -> list[dict]:
        """Newest first. Pictures from before prompts were recorded have an empty prompt."""
        in_deck = {c["id"] for c in self.playable()}
        found = []
        for path in self.images.glob("guest-*.webp"):
            made = int(path.stat().st_mtime)
            entry = {"prompt": "", "author": "", "at": made, "played": made, **self.guest_log.get(path.stem, {})}
            found.append({"id": path.stem, **entry, "in_deck": bool(entry["prompt"]) and card_id(entry["prompt"]) in in_deck})
        return sorted(found, key=lambda g: -g["at"])

    def guest(self, gid: str) -> dict | None:
        return next((g for g in self.guests() if g["id"] == gid), None)

    def save_guest(self, room: str, image: bytes, prompt: str, author: str) -> str:
        gid = f"guest-{room}-{secrets.token_hex(4)}"
        self.guest_log[gid] = {"prompt": prompt, "author": author, "at": int(time.time()), "played": 0}
        write_json(self.guest_path, self.guest_log)
        self.image_path(gid).write_bytes(image)
        return gid

    def guest_played(self, gid: str) -> None:
        if gid in self.guest_log:
            self.guest_log[gid]["played"] = int(time.time())
            write_json(self.guest_path, self.guest_log)

    def remove_guest(self, gid: str) -> None:
        if self.guest(gid):
            self.image_path(gid).unlink()
            self.guest_log.pop(gid, None)
            write_json(self.guest_path, self.guest_log)

    def keep_guest(self, gid: str) -> None:
        """Copy a guest's picture into the deck, so it can come up in later games."""
        if not (guest := self.guest(gid)) or not guest["prompt"]:
            return
        cid = self.add(guest["prompt"])
        if not self.image_path(cid).exists():
            shutil.copyfile(self.image_path(gid), self.image_path(cid))
        self.update(cid, status="approved", played=guest["played"])
