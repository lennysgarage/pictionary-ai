"""Plays whole games with fake guests, including ones whose phones keep dropping out.

    uv run python scripts/simulate.py http://127.0.0.1:8010 --players 30
    uv run python scripts/simulate.py https://party.example.com --open --lobbies 3 --players 8
"""
import argparse
import asyncio
import json
import random
import statistics
import sys
import time
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from promptanary.config import host_key  # noqa: E402


def call(url, method="GET", key=""):
    request = urllib.request.Request(url, method=method, headers={"User-Agent": "promptanary-sim", **({"X-Host-Key": key} if key else {})})
    with urllib.request.urlopen(request, timeout=15) as reply:
        return reply.read(), reply.headers


class Guest:
    def __init__(self, sim, number):
        self.sim, self.name, self.flaky = sim, f"Guest {number}", number % 5 == 0
        self.token, self.state, self.drops, self.lag, self.score_lost, self.bytes = "", None, 0, [], 0, 0

    async def run(self):
        while not self.sim.over:
            try:
                async with websockets.connect(self.sim.ws, open_timeout=15) as ws:
                    await ws.send(json.dumps({"role": "player", "code": self.sim.code, "name": self.name, **({"token": self.token} if self.token else {})}))
                    typing = asyncio.create_task(self.play(ws))
                    try:
                        await self.listen(ws)
                    finally:
                        typing.cancel()
            except (websockets.ConnectionClosed, OSError, TimeoutError) as error:
                if not self.sim.over and not isinstance(error, websockets.ConnectionClosedOK):
                    self.sim.errors.append(f"{self.name}: {type(error).__name__} {error}")
            await asyncio.sleep(random.uniform(0.3, 1.5))

    async def listen(self, ws):
        before = self.mine()
        drop_at = time.monotonic() + random.uniform(4, 10) if self.flaky else float("inf")
        async for raw in ws:
            message = json.loads(raw)
            self.bytes += len(raw)
            if message["type"] == "welcome":
                self.token = message["token"]
            elif message["type"] == "gone":
                self.sim.errors.append(f"{self.name} was dropped: {message['message']}")
                return
            elif message["type"] == "state":
                if message["phase"] == "round" and message["round"]["prompt"]:
                    self.sim.errors.append("The answer leaked during a round")
                self.state = message
                self.sim.look(message, self)
                if before and self.mine() < before:
                    self.score_lost += 1
                before = 0
                pending = getattr(self, "sent", None)
                if pending and any(g["text"] == pending[0] for g in message["me"]["guesses"]):
                    self.lag.append(time.monotonic() - pending[1])
                    self.sent = None
                if message["phase"] == "final":
                    return
            if time.monotonic() > drop_at:
                self.drops += 1
                return

    def mine(self):
        me = (self.state or {}).get("me")
        return next((s["score"] for s in self.state["sides"] if s["id"] == me["side"]), 0) if me else 0

    async def play(self, ws):
        words = "cat dog robot riding a the pizza on moon wizard dinosaur in car playing eating goose".split()
        while True:
            await asyncio.sleep(random.uniform(1.5, 5))
            if self.state and self.state["phase"] == "round":
                text = " ".join(random.sample(words, 4)) + f" {random.randrange(999)}"
                self.sent = (text, time.monotonic())
                await ws.send(json.dumps({"type": "guess", "text": text}))


class Sim:
    def __init__(self, base, players, rounds, seconds, key):
        self.base, self.ws = base, base.replace("http", "ws", 1) + "/ws"
        self.lobby = json.loads(call(f"{base}/api/rooms", "POST", key)[0])
        self.code, self.seen = self.lobby["code"], set()
        self.guests = [Guest(self, i + 1) for i in range(players)]
        self.rounds, self.seconds, self.over = rounds, seconds, False
        self.errors, self.pictures, self.retries = [], [], []

    async def tv(self):
        async with websockets.connect(self.ws) as ws:
            await ws.send(json.dumps({"role": "tv", **self.lobby}))
            started = False
            async for raw in ws:
                state = json.loads(raw)
                if state["type"] != "state":
                    self.errors.append(str(state))
                    continue
                if state["phase"] == "lobby" and not started and len(state["players"]) == len(self.guests):
                    started = True
                    await ws.send(json.dumps({"type": "settings", "values": {"rounds": self.rounds, "seconds": self.seconds, "bonus": 0, "reveal_seconds": 3}}))
                    await ws.send(json.dumps({"type": "start"}))
                self.look(state, None)
                if state["phase"] == "final":
                    return state

    def look(self, state, guest):
        """Every screen downloads each stage of the picture once."""
        if state["round"] and (spot := (state["round"]["number"], state["round"]["stage"], guest)) not in self.seen:
            self.seen.add(spot)
            asyncio.create_task(self.fetch(spot, f"ticket={state['ticket']}{'&phone=1' if guest else ''}"))

    async def fetch(self, spot, query):
        """Five tries, like the page itself."""
        begun = time.monotonic()
        for _ in range(5):
            try:
                body, _headers = await asyncio.to_thread(call, f"{self.base}/api/rooms/{self.code}/picture/{spot[0]}/{spot[1]}?{query}")
                self.pictures.append((spot[1], len(body), time.monotonic() - begun))
                return
            except OSError as error:
                self.retries.append(str(error))
                await asyncio.sleep(0.4)
        self.errors.append(f"Picture {spot[:2]} never arrived: {self.retries[-1]}")

    async def run(self):
        crowd = [asyncio.create_task(g.run()) for g in self.guests]
        final = await asyncio.wait_for(self.tv(), 150)
        await asyncio.sleep(2)
        self.over = True
        for task in crowd:
            task.cancel()
        lag = sorted(x for g in self.guests for x in g.lag)
        print(f"{len(self.guests)} players, {len(final['sides'])} teams, {sum(g.drops for g in self.guests)} dropped phones")
        print(f"guesses answered: {len(lag)}, typical {statistics.median(lag) * 1000:.0f} ms, slowest 5% {lag[int(len(lag) * .95)] * 1000:.0f} ms")
        print(f"pictures: {len(self.pictures)}, typical {statistics.median(p[2] for p in self.pictures) * 1000:.0f} ms, slowest {max(p[2] for p in self.pictures) * 1000:.0f} ms, biggest {max(p[1] for p in self.pictures) // 1024} KB, retries: {len(self.retries)} {set(self.retries) or ''}")
        print(f"live data per phone: {statistics.mean(g.bytes for g in self.guests) / 1024:.0f} KB for the whole game")
        missing = [g.name for g in self.guests if not g.state or g.state["phase"] != "final"]
        lost = sum(g.score_lost for g in self.guests)
        print(f"saw the ending: {len(self.guests) - len(missing)}/{len(self.guests)}, scores lost on reconnect: {lost}, errors: {len(self.errors)}")
        for error in self.errors[:8]:
            print("  ", error)
        return not (missing or lost or self.errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("url", nargs="?", default="http://127.0.0.1:8010")
    parser.add_argument("--players", type=int, default=30)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--seconds", type=int, default=15)
    parser.add_argument("--lobbies", type=int, default=1)
    parser.add_argument("--open", action="store_true", help="create the lobbies like a visitor, without the host key")
    args = parser.parse_args()

    async def main():
        key = "" if args.open else host_key()
        sims = [Sim(args.url.rstrip("/"), args.players, args.rounds, args.seconds, key) for _ in range(args.lobbies)]
        return all(await asyncio.gather(*(sim.run() for sim in sims)))

    sys.exit(0 if asyncio.run(main()) else 1)
