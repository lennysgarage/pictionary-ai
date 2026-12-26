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
import time
from pathlib import Path

from PIL import Image

from .config import DATA, DECKS

# Width in pixels of each sharpness stage. The last one is the full picture.
STAGES = (9, 16, 28, 56, 1024)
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
    return _encode(path, path.stat().st_mtime_ns, min(STAGES[stage], PHONE_WIDTH) if phone else STAGES[stage])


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
        self.custom_path = data / "custom.json"
        self.state_path = data / "deck-state.json"
        self.custom: list[str] = json.loads(self.custom_path.read_text()) if self.custom_path.exists() else []
        self.state: dict[str, dict] = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        self.tracked: list[str] = []
        for deck in sorted(decks.glob("*.json")):
            self.tracked += json.loads(deck.read_text())

    # -- reading

    def image_path(self, cid: str) -> Path:
        return self.images / f"{cid}.webp"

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
            })
        return cards

    def card(self, cid: str) -> dict | None:
        return next((c for c in self.cards() if c["id"] == cid), None)

    def playable(self) -> list[dict]:
        return [c for c in self.cards() if c["status"] == "approved" and c["has_image"]]

    def draw(self, count: int) -> list[dict]:
        """Least recently played first, so a second game doesn't repeat the first.
        Your own prompts go ahead of the general ones, up to half the game."""
        fresh = self.playable()
        random.shuffle(fresh)
        fresh.sort(key=lambda c: c["played"])
        custom = [c for c in fresh if c["custom"]][: (count + 1) // 2]
        general = [c for c in fresh if c not in custom]
        hand = custom + general[: count - len(custom)]
        random.shuffle(hand)
        return hand

    # -- writing

    def update(self, cid: str, **changes) -> None:
        self.state.setdefault(cid, {}).update(changes)
        write_json(self.state_path, self.state)

    def add(self, prompt: str) -> str:
        prompt = " ".join(prompt.split())
        cid = card_id(prompt)
        if not self.card(cid):
            self.custom.append(prompt)
            write_json(self.custom_path, self.custom)
        return cid

    def remove_custom(self, cid: str) -> None:
        self.custom = [p for p in self.custom if card_id(p) != cid]
        write_json(self.custom_path, self.custom)

    def save_image(self, cid: str, data: bytes, seed: int) -> None:
        temp = self.images / f"{cid}.tmp"
        temp.write_bytes(data)
        os.replace(temp, self.image_path(cid))
        self.update(cid, status="review", seed=seed)

    def mark_played(self, cid: str) -> None:
        self.update(cid, played=int(time.time()))
