"""One room: who's in it, what's on screen, and the loop that runs the show.

Nothing here touches sockets. When something changes the room calls `changed()`, and each
connected screen is sent the newest view of the game. Views are complete, so a phone that
drops out only has to reconnect to catch up.
"""
import asyncio
import itertools
import logging
import math
import random
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from .config import MAX_PLAYERS
from .library import STAGES, Library
from .painter import BLOCKED, Painter
from .scoring import NAILED, Scorer, Target, points

log = logging.getLogger("promptanary.game")

SHARP_BY = 0.45  # the picture is fully sharp after this share of the round
GUESS_GAP = 0.7  # seconds between guesses from one player
MAX_GUESS = 90
MAX_PROMPT = 90
MAX_TEAM_NAME = 20
SOLO_ROUNDS = 5
HOST_AWAY = 60  # seconds the host can be gone before someone else gets to run the game
TEAM_NAMES = [
    "Disco Raccoons", "Feral Interns", "Soup Enthusiasts", "Midnight Geese", "Loose Cannons", "Couch Goblins",
    "Snack Cartel", "Velvet Moose", "Rogue Pigeons", "Champagne Problems", "Unpaid Actors", "Spicy Accountants",
    "Glitter Bandits", "Karaoke Lawyers", "Suspicious Llamas", "Tactical Ducks", "Lost Tourists", "Chaos Librarians",
]


def tidy(text: str, limit: int) -> str:
    return " ".join("".join(c for c in str(text) if c.isprintable()).split())[:limit].strip()


class Phase(StrEnum):
    LOBBY = "lobby"
    ROUND = "round"
    REVEAL = "reveal"
    FINAL = "final"


class Refused(Exception):
    """Something the player can be told about."""


@dataclass
class Settings:
    rounds: int = 10
    seconds: int = 45
    bonus: int = 1
    teams: bool = False
    own: bool = False  # only pictures the host added
    team_size: int = 3
    reveal_seconds: int = 12

    LIMITS = {"rounds": (1, 20), "seconds": (15, 120), "bonus": (0, 5), "team_size": (2, 4), "reveal_seconds": (3, 60)}
    SWITCHES = ("teams", "own")

    def change(self, values: dict) -> None:
        for name, (low, high) in self.LIMITS.items():
            if isinstance(values.get(name), int) and not isinstance(values[name], bool):
                setattr(self, name, max(low, min(high, values[name])))
        for name in self.SWITCHES:
            if isinstance(values.get(name), bool):
                setattr(self, name, values[name])


@dataclass
class Player:
    id: str
    name: str
    token: str
    side: str = ""
    screens: int = 0  # open connections
    guesses: list[dict] = field(default_factory=list)  # this round
    last_guess: float = 0.0
    away: float = 0.0  # when their last screen closed
    gone: str | None = None  # why, once they've left or been removed

    @property
    def connected(self) -> bool:
        return self.screens > 0


@dataclass
class Side:
    """A team, or a single player when teams are off. Sides are what score."""
    id: str
    name: str
    color: int
    score: int = 0
    gained: int = 0
    similarity: int = 0


@dataclass
class Submission:
    prompt: str
    ready: bool = False
    failed: bool = False
    used: bool = False
    image: str = ""  # set once it's painted


@dataclass
class Round:
    number: int
    prompt: str
    image: str  # card id, or "guest-..." for a bonus picture
    target: Target
    author: str | None = None  # player id, on bonus rounds
    author_name: str = ""


class Room:
    def __init__(self, code: str, library: Library, scorer: Scorer, painter: Painter,
                 general: bool = False, solo: bool = False) -> None:
        """A `general` room is one anyone can open: only the general deck, and nothing gets painted.
        A `solo` one is a short game for one player, until they ask for company."""
        self.code = code
        self.key = secrets.token_urlsafe(16)  # for the screen that opened it
        self.ticket = secrets.token_urlsafe(9)  # everyone inside gets it, and pictures need it
        self.general, self.solo = general, solo
        self.host = ""  # the player who created it, or whoever they left it to
        self.hosted = False  # by a player. Otherwise the TV that opened it is in charge
        self.seen: dict[str, float] = {}  # a general room's own play history
        self.screens = 0  # open TVs
        self.games = 0
        self.closed = ""  # why, once it is
        self.library, self.scorer, self.painter = library, scorer, painter
        self.settings = Settings(rounds=SOLO_ROUNDS, bonus=0) if solo else Settings(bonus=0) if general else Settings()
        self.players: dict[str, Player] = {}
        self.sides: dict[str, Side] = {}
        self.submissions: dict[str, Submission] = {}
        self.phase = Phase.LOBBY
        self.round: Round | None = None
        self.total = 0
        self.stage = 0
        self.awards: list[dict] = []
        self.highlights: list[dict] = []
        self.history: list[dict] = []  # every guess this game, for the awards
        self.listeners: set[Callable[[], None]] = set()
        self.touched = time.monotonic()
        self._ids = itertools.count(1)
        self._game: asyncio.Task | None = None
        # Clock for the current phase. While paused, `left` is what remains.
        self.duration = 0.0
        self.left = 0.0
        self.resumed = 0.0
        self.paused = False
        self._wake = asyncio.Event()
        self._skip = False

    # -- players

    def changed(self) -> None:
        if self.listeners:  # a game nobody's watching plays on, but that doesn't make it busy
            self.touched = time.monotonic()
        for listener in self.listeners:
            listener()

    def by_token(self, token: str) -> Player | None:
        return next((p for p in self.players.values() if token and secrets.compare_digest(p.token.encode(), token.encode())), None)

    def join(self, name: str, token: str = "") -> Player:
        if player := self.by_token(token):
            return player
        name = tidy(name, 16)
        if not name:
            raise Refused("Type your name first.")
        same = next((p for p in self.players.values() if p.name.casefold() == name.casefold()), None)
        if same and same.connected:
            raise Refused(f"{same.name} is already playing. Add an initial?")
        if same:  # their phone lost its token: new browser, private tab, borrowed phone
            same.token = secrets.token_urlsafe(16)
            return same
        if len(self.players) >= MAX_PLAYERS:
            raise Refused("This room is full.")
        player = Player(f"p{next(self._ids)}", name, secrets.token_urlsafe(16))
        self.players[player.id] = player
        self.seat(player)
        self.changed()
        return player

    def appoint(self, player: Player) -> None:
        self.host, self.hosted = player.id, True
        self.changed()

    def disconnected(self, player: Player) -> None:
        player.screens -= 1
        player.away = time.monotonic()
        if player.id == self.host and not player.connected:
            asyncio.get_running_loop().call_later(HOST_AWAY + 0.1, self.changed)  # someone else may be in charge by then
        self.changed()

    def remove(self, pid: str, reason: str = "The host removed you from this game.") -> None:
        if player := self.players.pop(pid, None):
            player.gone = reason
            if pid == self.host:
                self.host = self.captain or ""
            self.submissions.pop(pid, None)
            if not self.members(player.side):
                self.sides.pop(player.side, None)
            self.changed()

    def members(self, side: str) -> list[Player]:
        return [p for p in self.players.values() if p.side == side]

    @property
    def captain(self) -> str | None:
        """Who can run the game: the host, or while they're away or there isn't one, the first player here."""
        host = self.players.get(self.host)
        if host and (host.connected or time.monotonic() - host.away < HOST_AWAY):
            return host.id
        return next((p.id for p in self.players.values() if p.connected), None)

    def new_side(self, name: str) -> Side:
        used = {s.color for s in self.sides.values()}
        color = next((c for c in itertools.count() if c not in used), 0)
        side = Side(f"s{next(self._ids)}", name, color)
        self.sides[side.id] = side
        return side

    def team_name(self) -> str:
        used = {s.name for s in self.sides.values()}
        return random.choice([n for n in TEAM_NAMES if n not in used] or [f"Team {len(used) + 1}"])

    def rename(self, player: Player, text: str) -> None:
        """Anyone can rename their own team in the lobby. Shuffling deals new teams, so it resets names."""
        side, name = self.sides.get(player.side), tidy(text, MAX_TEAM_NAME)
        if not side or not self.settings.teams or self.phase is not Phase.LOBBY:
            return
        if not name:
            raise Refused("Type a team name first.")
        if any(s is not side and s.name.casefold() == name.casefold() for s in self.sides.values()):
            raise Refused(f"There's already a team called {name}.")
        side.name = name
        self.changed()

    def seat(self, player: Player) -> None:
        """Put someone on the smallest team with space, or on a new one."""
        if not self.settings.teams:
            player.side = self.new_side(player.name).id
            return
        open_sides = [s for s in self.sides.values() if len(self.members(s.id)) < self.settings.team_size]
        if open_sides:
            player.side = min(open_sides, key=lambda s: len(self.members(s.id))).id
        else:
            player.side = self.new_side(self.team_name()).id

    def shuffle(self) -> None:
        """Deal everyone into teams as evenly as possible, so nobody ends up alone."""
        if self.phase is not Phase.LOBBY:
            return
        self.sides.clear()
        players = list(self.players.values())
        random.shuffle(players)
        if self.settings.teams and players:
            sides = [self.new_side(self.team_name()) for _ in range(math.ceil(len(players) / self.settings.team_size))]
            for i, player in enumerate(players):
                player.side = sides[i % len(sides)].id
        else:
            for player in players:
                player.side = self.new_side(player.name).id
        self.changed()

    def pair_up(self) -> None:
        """Nobody plays alone just because they arrived last: someone from the biggest team
        moves over, or if every team is a pair, they join one."""
        if not self.settings.teams:
            return
        for side in list(self.sides.values()):
            alone = self.members(side.id)
            others = [s for s in self.sides.values() if s is not side]
            if len(alone) != 1 or not others:
                continue
            biggest = max(others, key=lambda s: len(self.members(s.id)))
            if len(self.members(biggest.id)) > 2:
                self.members(biggest.id)[-1].side = side.id
            else:
                alone[0].side = min(others, key=lambda s: len(self.members(s.id))).id
                del self.sides[side.id]

    def configure(self, values: dict) -> None:
        if self.phase is not Phase.LOBBY:
            return
        before = (self.settings.teams, self.settings.team_size)
        self.settings.change(values)
        if self.general:
            self.settings.bonus = 0  # bonus prompts use the host's GPU
            self.settings.own = False  # and the host's pictures are private
        if before != (self.settings.teams, self.settings.team_size):
            self.shuffle()
        self.changed()

    def invite(self) -> None:
        """Turns a solo game into a normal lobby, with the same player in it."""
        if self.solo:
            self.solo, self.settings = False, Settings(bonus=0)
            self.back_to_lobby()
            self.shuffle()

    # -- the guests' own prompts

    @property
    def taking_prompts(self) -> bool:
        if not self.settings.bonus or not self.painter.online or self.phase is Phase.FINAL:
            return False
        # Leave the image service a round or two to paint them.
        return self.phase is Phase.LOBBY or bool(self.round and self.round.number < self.settings.rounds - 1)

    def submit_prompt(self, player: Player, text: str) -> None:
        text = " ".join(str(text).split())[:MAX_PROMPT]
        if not self.taking_prompts:
            raise Refused("Too late for this game's bonus round.")
        if len(text.split()) < 2:
            raise Refused("Give us at least two words.")
        if BLOCKED.search(text):
            raise Refused("Keep it something you'd show everyone's parents.")
        if (old := self.submissions.get(player.id)) and old.image and not old.used:
            self.library.remove_guest(old.image)  # they changed their mind before anyone saw it
        entry = Submission(text)
        self.submissions[player.id] = entry

        async def done(image: bytes | None) -> None:
            if self.submissions.get(player.id) is not entry:
                return  # they wrote a different one since
            if image:
                entry.image = self.library.save_guest(self.code, image, text, player.name)
                entry.ready = True
            else:
                entry.failed = True
            self.changed()

        self.painter.paint(text, random.randrange(2**31), done, urgent=True)
        self.changed()

    # -- guessing

    def sitting_out(self, player: Player) -> bool:
        author = self.players.get(self.round.author) if self.round and self.round.author else None
        return bool(author and author.side == player.side)

    async def guess(self, player: Player, text: str) -> None:
        text = " ".join(str(text).split())[:MAX_GUESS]
        current, now = self.round, time.monotonic()
        if not text or self.phase is not Phase.ROUND or not current or self.paused or self.sitting_out(player):
            return
        if now - player.last_guess < GUESS_GAP:
            return
        player.last_guess = now
        progress = self.progress()
        similarity = await asyncio.to_thread(self.scorer.score, current.target, text)
        if self.round is not current or self.phase is not Phase.ROUND:
            return  # the round ended while we were scoring
        guess = {"text": text, "similarity": similarity, "points": points(similarity, progress),
                 "player": player.name, "side": player.side, "round": current.number,
                 "at": round(progress * self.duration, 1)}
        player.guesses.append(guess)
        self.history.append(guess)
        if side := self.sides.get(player.side):
            worth = guess["points"] * (2 if current.author else 1)
            side.similarity = max(side.similarity, similarity)
            if worth > side.gained:
                side.score += worth - side.gained
                side.gained = worth
        if all(s.similarity >= NAILED for s in self.guessing_sides()):
            self.skip()
        self.changed()

    def guessing_sides(self) -> list[Side]:
        author = self.players.get(self.round.author) if self.round and self.round.author else None
        return [s for s in self.sides.values()
                if any(p.connected for p in self.members(s.id)) and not (author and author.side == s.id)]

    # -- the clock

    def progress(self) -> float:
        return 1 - self.remaining() / self.duration if self.duration else 0.0

    def remaining(self) -> float:
        return max(0.0, self.left if self.paused else self.left - (time.monotonic() - self.resumed))

    def pause(self, on: bool) -> None:
        if self.phase in (Phase.ROUND, Phase.REVEAL) and on != self.paused:
            self.left = self.remaining()
            self.resumed = time.monotonic()
            self.paused = on
            self._wake.set()
            self.changed()

    def skip(self) -> None:
        if self.phase in (Phase.ROUND, Phase.REVEAL):
            self._skip = True
            self.paused = False
            self._wake.set()

    async def run_phase(self, phase: Phase, seconds: float) -> None:
        self.phase, self.duration, self.left = phase, seconds, seconds
        self.resumed, self.paused, self._skip = time.monotonic(), False, False
        self._wake.clear()
        self.stage = 0 if phase is Phase.ROUND else len(STAGES) - 1
        self.changed()
        while not self._skip and (self.paused or self.remaining() > 0):
            if phase is Phase.ROUND and not self.paused:
                stage = min(len(STAGES) - 1, int(self.progress() / SHARP_BY * (len(STAGES) - 1)))
                if stage != self.stage:
                    self.stage = stage
                    self.changed()
            wait = None if self.paused else min(0.25, self.remaining())
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
                self._wake.clear()
            except TimeoutError:
                pass

    # -- the show

    def start(self) -> None:
        if self.phase is not Phase.LOBBY:
            return
        if not self.players:
            raise Refused("Nobody has joined yet.")
        if not self.library.playable(self.general, self.settings.own):
            raise Refused("None of your own pictures are approved yet. Add some on the deck page, or play all of them."
                          if self.settings.own else "No pictures are approved yet. Open the deck page first.")
        self.pair_up()
        self._game = asyncio.create_task(self.run_game())
        self._game.add_done_callback(self._crashed)

    def _crashed(self, task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception():
            log.error("The game in %s crashed", self.code, exc_info=task.exception())
            self.back_to_lobby()

    async def run_game(self) -> None:
        self.history, self.highlights, self.awards = [], [], []
        for side in self.sides.values():
            side.score = side.gained = side.similarity = 0
        self.games += 1
        hand = self.library.draw(self.settings.rounds, self.general, self.seen if self.general else None, self.settings.own)
        self.total = len(hand)  # bonus rounds are named, not counted, and may not happen
        for number, card in enumerate(hand, 1):
            target = await asyncio.to_thread(self.scorer.target, card["prompt"])
            if self.general:
                self.seen[card["id"]] = time.time()
            else:
                self.library.mark_played(card["id"])
            await self.play(Round(number, card["prompt"], card["id"], target))
        number = len(hand)
        for _ in range(self.settings.bonus):
            if not (pid := self.pick_author()):
                break
            number += 1
            entry = self.submissions[pid]
            entry.used = True
            target = await asyncio.to_thread(self.scorer.target, entry.prompt)
            self.library.guest_played(entry.image)
            await self.play(Round(number, entry.prompt, entry.image, target, pid, self.players[pid].name))
        self.awards = self.give_awards()
        self.phase, self.duration = Phase.FINAL, 0
        self.changed()

    def pick_author(self) -> str | None:
        ready = [pid for pid, s in self.submissions.items() if s.ready and not s.used and pid in self.players
                 and self.library.image_path(s.image).exists()]  # the host can delete them on the deck page
        # Someone else has to be left to guess it.
        ready = [pid for pid in ready if any(p.side != self.players[pid].side for p in self.players.values() if p.connected)]
        return random.choice(ready) if ready else None

    async def play(self, current: Round) -> None:
        self.round = current
        self.highlights = []
        for player in self.players.values():
            player.guesses = []
        for side in self.sides.values():
            side.gained = side.similarity = 0
        await self.run_phase(Phase.ROUND, self.settings.seconds)
        self.pay_author()
        self.highlights = self.pick_highlights()
        await self.run_phase(Phase.REVEAL, self.settings.reveal_seconds)

    def pay_author(self) -> None:
        """A bonus prompt pays its team the average of what everyone else made from it."""
        author = self.players.get(self.round.author) if self.round and self.round.author else None
        if author and (side := self.sides.get(author.side)):
            others = [s.gained for s in self.guessing_sides()]
            side.gained = round(sum(others) / len(others)) if others else 0
            side.score += side.gained

    def pick_highlights(self) -> list[dict]:
        guesses = [g for g in self.history if self.round and g["round"] == self.round.number]
        if not guesses:
            return []
        best = max(guesses, key=lambda g: (g["similarity"], -g["at"]))
        found = [{"label": "Closest", **best}]
        # The wrongest guess that was at least a real attempt.
        wild = [g for g in guesses if g["player"] != best["player"] and len(g["text"]) > 3]
        if wild:
            found.append({"label": "Furthest off", **min(wild, key=lambda g: g["similarity"])})
        return found

    def give_awards(self) -> list[dict]:
        if not self.history:
            return []
        awards = []
        best = max(self.history, key=lambda g: (g["similarity"], -g["at"]))
        awards.append({"title": "Mind reader", "player": best["player"], "detail": f"“{best['text']}” ({best['similarity']}%)"})
        nailed = [g for g in self.history if g["similarity"] >= NAILED]
        if nailed:
            quick = min(nailed, key=lambda g: g["at"])
            awards.append({"title": "Fastest fingers", "player": quick["player"], "detail": f"Got it in {quick['at']:.0f} seconds"})
        wild = min((g for g in self.history if len(g["text"]) > 3), key=lambda g: g["similarity"], default=None)
        if wild:
            awards.append({"title": "Different planet", "player": wild["player"], "detail": f"“{wild['text']}” ({wild['similarity']}%)"})
        counts: dict[str, int] = {}
        for g in self.history:
            counts[g["player"]] = counts.get(g["player"], 0) + 1
        busy = max(counts, key=counts.__getitem__)
        awards.append({"title": "Never stopped typing", "player": busy, "detail": f"{counts[busy]} {'guess' if counts[busy] == 1 else 'guesses'}"})
        return awards

    def close(self, reason: str) -> None:
        """Every open page hears about it from its own connection."""
        self.closed = reason
        if self._game:
            self._game.cancel()
        self.changed()

    def back_to_lobby(self) -> None:
        if self._game and not self._game.done():
            self._game.cancel()
        self.phase, self.round, self.paused = Phase.LOBBY, None, False
        for pid in [pid for pid, s in self.submissions.items() if s.used or s.failed]:
            del self.submissions[pid]
        for side in self.sides.values():
            side.score = side.gained = side.similarity = 0
        self.changed()

    # -- what each screen sees

    def view(self, player: Player | None = None) -> dict:
        """The whole game as one screen should show it. The answer appears only at the reveal."""
        reveal = self.phase in (Phase.REVEAL, Phase.FINAL)
        sides = sorted(self.sides.values(), key=lambda s: -s.score)
        captain = self.captain
        in_charge = self.hosted and bool(player) and captain == player.id
        if player and self.phase is Phase.ROUND:
            # Players don't see other teams during a round. Leaving them out means a guess is
            # sent to one team's phones instead of everyone's.
            sides = [s for s in sides if s.id == player.side]
        view = {
            "type": "state", "code": self.code, "ticket": self.ticket, "phase": self.phase, "paused": self.paused,
            "remaining": round(self.remaining() * 1000), "duration": round(self.duration * 1000),
            "settings": {k: getattr(self.settings, k) for k in (*Settings.LIMITS, *Settings.SWITCHES)},
            "general": self.general, "solo": self.solo, "tv": self.screens > 0, "count": len(self.players),
            "deck": len(self.library.playable(self.general, self.settings.own)) if self.phase is Phase.LOBBY and not player else 0,
            "takingPrompts": self.taking_prompts,
            "bonusReady": 0 if player else sum(s.ready and not s.used for s in self.submissions.values()),
            "sides": [{
                "id": s.id, "name": s.name, "color": s.color, "score": s.score, "gained": s.gained,
                "similarity": s.similarity, "members": [p.name for p in self.members(s.id)],
                "online": any(p.connected for p in self.members(s.id)),
            } for s in sides],
            "players": [{"id": p.id, "name": p.name, "side": p.side, "connected": p.connected} for p in self.players.values()
                        if not player or (in_charge and self.phase is Phase.LOBBY)],
            "round": None, "awards": self.awards if self.phase is Phase.FINAL else [],
        }
        if self.round and self.phase in (Phase.ROUND, Phase.REVEAL):
            r = self.round
            view["round"] = {
                "game": self.games, "number": r.number, "total": self.total, "stage": self.stage, "stages": len(STAGES),
                "words": len(r.prompt.split()), "bonus": bool(r.author), "author": r.author_name,
                "prompt": r.prompt if reveal else None, "highlights": self.highlights if reveal else [],
            }
        if player:
            mine = self.submissions.get(player.id)
            view["me"] = {
                "id": player.id, "name": player.name, "side": player.side, "captain": captain == player.id, "host": in_charge,
                "guesses": player.guesses[-6:], "best": max((g["similarity"] for g in player.guesses), default=0),
                "sittingOut": self.sitting_out(player),
                "mates": [{"name": p.name, "guess": max(p.guesses, key=lambda g: g["similarity"], default=None)}
                          for p in self.members(player.side) if p.id != player.id],
                "prompt": {"text": mine.prompt, "ready": mine.ready, "failed": mine.failed, "used": mine.used} if mine else None,
            }
        return view
