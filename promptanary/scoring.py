"""How close is a guess to the prompt, from 0 to 100?

Most of the score is meaning (sentence embeddings). The rest rewards naming the actual
things in the prompt. Typos are repaired first, but only for words that aren't real
words, so "horse" is never quietly turned into "house".
"""
import re
import threading
from dataclasses import dataclass

import numpy as np
from rapidfuzz.distance import JaroWinkler

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
NAILED = 90  # at or above this, the guess counts as solved
MEANING, WORDS = 0.7, 0.3

STOPWORDS = set(
    "a an the of on in at by to with and or its it is are was from for into over under as "
    "his her their my your some very that this near inside".split()
)
# Words that say little about the picture on their own.
MINOR = set(
    "playing play riding ride wearing wear holding hold making make doing sitting sit standing stand "
    "eating eat driving drive having photo picture image painting drawing big small little old giant tiny".split()
)


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))


def stem(word: str) -> str:
    for suffix in ("ing", "ies", "es", "ed", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word.rstrip("e") if len(word) > 3 else word


@dataclass
class Target:
    prompt: str
    words: list[str]
    weights: dict[str, float]  # stem -> weight
    vector: np.ndarray


class Scorer:
    def __init__(self) -> None:
        from sentence_transformers import SentenceTransformer

        # CPU is plenty for one short sentence, and leaves the GPU to the image model.
        self.model = SentenceTransformer(MODEL, device="cpu")
        self.vocab = set(self.model.tokenizer.get_vocab())
        self.lock = threading.Lock()

    def embed(self, text: str) -> np.ndarray:
        with self.lock:
            return self.model.encode(text, normalize_embeddings=True, show_progress_bar=False)

    def target(self, prompt: str) -> Target:
        words = tokens(prompt)
        weights = {stem(w): (0.4 if w in MINOR else 1.0) for w in words if w not in STOPWORDS}
        return Target(prompt, words, weights, self.embed(" ".join(words)))

    def repair(self, target: Target, words: list[str]) -> list[str]:
        fixed = []
        for word in words:
            if word not in self.vocab and len(word) >= 4:
                near = max(target.words, key=lambda w: JaroWinkler.similarity(word, w), default=word)
                if len(near) >= 4 and JaroWinkler.similarity(word, near) >= 0.86:
                    word = near
            fixed.append(word)
        return fixed

    def score(self, target: Target, guess: str) -> int:
        words = self.repair(target, tokens(guess))
        if not words:
            return 0
        said = {stem(w) for w in words if w not in STOPWORDS}
        if said == set(target.weights):
            return 100
        meaning = max(0.0, float(self.embed(" ".join(words)) @ target.vector))
        found = sum(weight for word, weight in target.weights.items() if word in said)
        named = found / (sum(target.weights.values()) or 1)
        # Listing every noun you can think of shouldn't pay.
        extra = max(0, len(said) - len(target.weights) - 2)
        named /= 1 + 0.25 * extra
        return min(99, round(100 * (MEANING * meaning + WORDS * named)))


def points(similarity: int, progress: float) -> int:
    """Up to 1000. Vague guesses earn little, and the last second is worth 70% of the first."""
    if similarity < 20:
        return 0
    quality = ((similarity - 20) / 80) ** 1.3
    return round(1000 * quality * (1 - 0.3 * min(1.0, max(0.0, progress))))
