"""How close is a guess to the prompt, from 0 to 100?

Most of the score is meaning (sentence embeddings). The rest rewards naming the actual
things in the prompt. Typos are repaired first, but only for words that aren't real
words, so "horse" is never quietly turned into "house".
"""
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from rapidfuzz.distance import JaroWinkler

from .config import SCORER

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
    """all-MiniLM-L6-v2 on ONNX Runtime, which is light enough for a Raspberry Pi."""

    def __init__(self, folder: Path = SCORER) -> None:
        import onnxruntime
        from tokenizers import Tokenizer

        if not (folder / "model.onnx").exists():
            raise FileNotFoundError(f"There's no scoring model in {folder}. Run ./scripts/get-models.sh first.")
        # One core per guess, so several players' guesses are scored side by side.
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        self.model = onnxruntime.InferenceSession(folder / "model.onnx", options, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.model.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.vocab = set(self.tokenizer.get_vocab())

    def embed(self, text: str) -> np.ndarray:
        ids = np.array([self.tokenizer.encode(text).ids], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)}
        words = self.model.run(None, {name: value for name, value in feed.items() if name in self.inputs})[0][0]
        mean = words.mean(axis=0)
        return mean / np.linalg.norm(mean)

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
