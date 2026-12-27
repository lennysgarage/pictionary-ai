"""Copies the approved general pictures into a folder for the Raspberry Pi, with every sharpness
stage made ahead of time. Your own prompts, photos and guest pictures are never included.

    uv run python scripts/pi/export_deck.py OUT
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from promptanary.library import PHONE_WIDTH, STAGES, Library, ready_stage, stage_image, write_json  # noqa: E402


def export(library: Library, out: Path) -> list[dict]:
    cards = library.playable(general=True)
    (out / "images").mkdir(parents=True)
    (out / "stages").mkdir()
    for card in cards:
        source, copy = library.image_path(card["id"]), out / "images" / f"{card['id']}.webp"
        shutil.copyfile(source, copy)
        for stage, width in enumerate(STAGES):
            ready_stage(copy, width).write_bytes(stage_image(source, stage))
        ready_stage(copy, PHONE_WIDTH).write_bytes(stage_image(source, len(STAGES) - 1, phone=True))
    write_json(out / "deck-state.json", {card["id"]: {"status": "approved", "seed": card["seed"]} for card in cards})
    return cards


if __name__ == "__main__":
    print(f"{len(export(Library(), Path(sys.argv[1])))} general pictures")
