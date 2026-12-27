"""Makes every picture count as unplayed, so test games don't use them up. Works whether or not the game is running.

    uv run python scripts/reset_played.py
"""
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from promptanary.config import GAME_PORT, host_key  # noqa: E402
from promptanary.library import Library  # noqa: E402

try:
    # A running game keeps the history in memory, so it has to do this itself.
    httpx.post(f"http://127.0.0.1:{GAME_PORT}/api/deck/reset-played", headers={"X-Host-Key": host_key()}, timeout=10).raise_for_status()
except httpx.ConnectError:
    Library().reset_played()
except httpx.HTTPError as error:
    sys.exit(f"The running game couldn't do it: {error}")
print("Every picture counts as unplayed again.")
