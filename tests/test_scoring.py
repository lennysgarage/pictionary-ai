"""Uses the real scoring model, so it needs scripts/get-models.sh to have run."""
import re

import pytest

from promptanary.app import PRACTICE
from promptanary.config import ROOT
from promptanary.scoring import NAILED, Scorer

# prompt, then guesses from best to worst with the range each should land in
CASES = {
    "a sloth riding a skateboard": [
        ("sloth riding a skateboard", 100, 100), ("sloth on a skateboard", NAILED, 100), ("a slothh on a skatebord", NAILED, 100),
        ("animal on a skateboard", 45, 85), ("sloth", 35, 75), ("a bowl of soup", 0, 20),
    ],
    "an octopus playing the drums": [
        ("octopus playing drums", 100, 100), ("octopuss druming", 80, 100), ("squid playing the drums", 50, 88),
        ("octopus", 30, 75), ("a boat on a river", 0, 20),
    ],
    "a robot chef making sushi": [
        ("robot chef making sushi", 100, 100), ("robot cooking sushi", 75, 99), ("chef making sushi", 55, 89),
        ("robot", 20, 60), ("dog in a park", 0, 20),
    ],
    "a vampire at the dentist": [
        ("vampire at the dentist", 100, 100), ("dracula getting his teeth checked", 35, 85), ("man in a chair", 0, 35),
    ],
}


@pytest.fixture(scope="module")
def scorer():
    return Scorer()


@pytest.mark.parametrize("prompt", CASES)
def test_guesses_land_where_people_expect(scorer, prompt):
    target = scorer.target(prompt)
    found = [(guess, scorer.score(target, guess), low, high) for guess, low, high in CASES[prompt]]
    assert all(low <= score <= high for _, score, low, high in found), found


def test_listing_nouns_loses_to_a_real_guess(scorer):
    target = scorer.target("a robot chef making sushi")
    spam = scorer.score(target, "robot dog cat car chef house sushi tree boat moon king fish")
    assert spam < scorer.score(target, "robot making sushi") - 15


def test_real_words_are_not_corrected(scorer):
    target = scorer.target("a horse in a field")
    assert scorer.repair(target, ["house"]) == ["house"]
    assert scorer.repair(target, ["horsse"]) == ["horse"]


def test_nonsense(scorer):
    target = scorer.target("a cat wearing a monocle")
    for guess in ("", "!!!", "🎉🎉", "the a of", "x" * 90):
        assert scorer.score(target, guess) < 30


def test_the_tutorial_shows_real_scores(scorer):
    """frontend/src/Tutorial.tsx plays these guesses on the TV with these numbers."""
    source = (ROOT / "frontend/src/Tutorial.tsx").read_text()
    assert f"'{PRACTICE}'" in source
    target = scorer.target(PRACTICE)
    shown = re.findall(r"guess: '([^']+)', score: (\d+)", source)
    assert len(shown) == 2
    for guess, score in shown:
        assert scorer.score(target, guess) == int(score)
