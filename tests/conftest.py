import asyncio

import numpy as np
import pytest
from PIL import Image

from promptanary import game as game_module
from promptanary.game import Room
from promptanary.library import Library, card_id
from promptanary.scoring import Target


class FakeScorer:
    """Share of the prompt's words in the guess. Enough to test the game around it."""

    def target(self, prompt):
        return Target(prompt, prompt.split(), {}, np.zeros(1))

    def score(self, target, guess):
        words = set(target.prompt.split())
        return round(100 * len(words & set(guess.split())) / len(words))


class FakePainter:
    online = True
    waiting = 0

    def __init__(self):
        self.jobs = []
        self.photos = []

    def paint(self, prompt, seed, done, urgent=False, photo=b""):
        self.photos.append(photo)
        self.jobs.append((prompt, done))


@pytest.fixture
def library(tmp_path):
    decks = tmp_path / "decks"
    decks.mkdir()
    prompts = [f"animal{i} riding thing{i}" for i in range(12)]
    (decks / "a.json").write_text(__import__("json").dumps(prompts))
    library = Library(tmp_path / "data", decks)
    for prompt in prompts:
        Image.new("RGB", (1024, 1024), "teal").save(library.image_path(card_id(prompt)))
        library.update(card_id(prompt), status="approved")
    return library


@pytest.fixture
def room(library, monkeypatch):
    monkeypatch.setattr(game_module, "GUESS_GAP", 0)
    room = Room("TEST", library, FakeScorer(), FakePainter())
    room.settings.rounds, room.settings.bonus, room.settings.teams = 2, 0, True
    return room


@pytest.fixture
def until():
    async def wait(condition, seconds=3):
        for _ in range(int(seconds / 0.01)):
            if condition():
                return
            await asyncio.sleep(0.01)
        raise AssertionError("Timed out waiting for the game")
    return wait
