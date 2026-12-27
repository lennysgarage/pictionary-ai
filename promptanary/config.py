"""Paths, ports and the secret that guards the TV and admin pages."""
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("PROMPTANARY_DATA", ROOT / "data"))
DECKS = ROOT / "decks"
WEB = ROOT / "frontend" / "dist"
SCORER = Path(os.environ.get("PROMPTANARY_SCORER", ROOT / "models" / "scorer"))  # model.onnx and tokenizer.json

GAME_PORT = int(os.environ.get("PROMPTANARY_PORT", 8010))
IMAGE_PORT = int(os.environ.get("PROMPTANARY_IMAGE_PORT", 8011))
# Empty means there's no image service, so the game only plays pictures it already has.
IMAGE_URL = os.environ.get("PROMPTANARY_IMAGE_URL", f"http://127.0.0.1:{IMAGE_PORT}")

MAX_PLAYERS = int(os.environ.get("PROMPTANARY_PLAYERS", 40))  # in one lobby
MAX_LOBBIES = int(os.environ.get("PROMPTANARY_LOBBIES", 20))  # opened without the host key


def host_key() -> str:
    """The site is public once the tunnel is up, so hosting needs a key guests don't have."""
    path = DATA / "host.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(18))
    return path.read_text().strip()
