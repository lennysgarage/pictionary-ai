"""HTTP and websockets around the rooms. Run with: uvicorn promptanary.app:app"""
import asyncio
import base64
import binascii
import contextlib
import io
import ipaddress
import json
import logging
import random
import secrets
import time

import segno
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import MAX_LOBBIES, WEB, host_key
from .game import MAX_GUESS, Phase, Player, Refused, Room
from .library import STAGES, Library, stage_image
from .painter import BLOCKED_ON_PHOTOS, Painter
from .scoring import Scorer, Target

log = logging.getLogger("promptanary")
CODE_LETTERS = "BCDFGHJKLMNPQRSTVWXZ"  # no vowels, so no accidental words
ROOM_LIFETIME = 8 * 3600
# Anyone can open a lobby, so those are limited (MAX_LOBBIES) and don't hang around once everyone has left.
GENERAL_LIFETIME = 30 * 60
UNUSED_LIFETIME = 60  # nobody ever joined
ABANDONED = 3 * 60  # everyone has left, and someone else needs the slot
MAX_SOLO = 2 * MAX_LOBBIES  # one player each, so they don't take slots from groups
# Per network, because a whole party can share one address. Codes are short enough to guess otherwise.
WRONG_CODES = 30
NEW_LOBBIES = 10
NEW_SOLO = 30
LIMIT_WINDOW = 10 * 60
LEFT = "You're not in that lobby any more. Join again with the code."
SLOW_DOWN = "Too many wrong codes from your network. Wait a few minutes and try again."
SEND_GAP = 0.12  # at most ~8 updates a second to any one screen
PRACTICE = "a duck wearing a top hat"  # the tutorial's picture, frontend/src/duck
PRACTICE_QUEUE = 8  # practice shares the scorer with the real game, so it can't pile up


class Limit:
    """At most so many of something from one network in a while."""

    def __init__(self, most: int, seconds: float = LIMIT_WINDOW) -> None:
        self.most, self.seconds = most, seconds
        self.times: dict[str, list[float]] = {}

    @staticmethod
    def network(host: str) -> str:
        """An IPv6 home gets a whole /64, so count that as one."""
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return host
        return str(ipaddress.ip_network((address, 64), strict=False)) if address.version == 6 else host

    def reached(self, host: str) -> bool:
        since = time.monotonic() - self.seconds
        return sum(t > since for t in self.times.get(self.network(host), ())) >= self.most

    def count(self, host: str) -> None:
        now = time.monotonic()
        if len(self.times) > 5000:
            self.times = {who: times for who, times in self.times.items() if times[-1] > now - self.seconds}
        times = self.times.setdefault(self.network(host), [])
        times.append(now)
        del times[: -self.most]


class Hall:
    """Everything the server holds: the deck, the scorer, the image queue and the rooms."""

    def __init__(self) -> None:
        self.library = Library()
        self.scorer: Scorer | None = None
        self.practice: Target | None = None
        self.practising = 0
        self.painter = Painter()
        self.rooms: dict[str, Room] = {}
        # Kept on disk so the QR code still works if the server restarts mid-party.
        self.url_file = self.library.data / "public-url"
        self.public_url = self.url_file.read_text().strip() if self.url_file.exists() else ""
        self.key = host_key()
        self.wrong_codes = Limit(WRONG_CODES)
        self.new_lobbies, self.new_solo = Limit(NEW_LOBBIES), Limit(NEW_SOLO)

    def find(self, code: str) -> Room | None:
        """The lobby someone typed the code of. Solo games aren't open to anyone else."""
        room = self.rooms.get(code.upper())
        return room if room and not room.solo else None

    def sweep(self) -> None:
        now = time.monotonic()
        for room in list(self.rooms.values()):
            lifetime = (ROOM_LIFETIME if not room.general else UNUSED_LIFETIME if not room.players
                        else ABANDONED if room.solo else GENERAL_LIFETIME)
            if not room.listeners and now - room.touched > lifetime:
                self.close_room(room, "That lobby has closed.")

    def make_space(self, solo: bool = False) -> None:
        """Refuses if there's no slot for another general lobby."""
        now = time.monotonic()
        others = [room for room in self.rooms.values() if room.general and room.solo == solo]
        if len(others) >= (MAX_SOLO if solo else MAX_LOBBIES):
            # Someone's forgotten tab can stay open for days, but not at the cost of a new game.
            idle = [room for room in others if now - room.touched >= (GENERAL_LIFETIME if room.listeners else ABANDONED)]
            if not idle:
                raise Refused("A lot of lobbies are open right now. Try again in a few minutes.")
            self.close_room(min(idle, key=lambda room: room.touched), "This lobby closed because nothing was happening in it.")

    def open_room(self, general: bool = False, solo: bool = False) -> Room:
        self.sweep()
        if general:
            self.make_space(solo)
        while (code := "".join(random.choices(CODE_LETTERS, k=4))) in self.rooms:
            pass
        room = self.rooms[code] = Room(code, self.library, self.scorer, self.painter, general, solo)
        return room

    def close_room(self, room: Room, reason: str) -> None:
        self.rooms.pop(room.code, None)
        room.close(reason)

    def is_host(self, key: str | None) -> bool:
        return bool(key) and secrets.compare_digest(key.encode(), self.key.encode())


hall: Hall


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    global hall
    hall = Hall()
    hall.scorer = await asyncio.to_thread(Scorer)
    hall.practice = await asyncio.to_thread(hall.scorer.target, PRACTICE)
    tasks = [asyncio.create_task(hall.painter.watch()), asyncio.create_task(hall.painter.work())]
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def host_only(x_host_key: str | None = Header(None)) -> None:
    if not hall.is_host(x_host_key):
        raise HTTPException(403, "This page needs the host key.")


# -- pages for guests


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/rooms/{code}")
async def room_exists(code: str, request: Request) -> dict:
    who = request.client.host if request.client else ""
    if hall.wrong_codes.reached(who):
        raise HTTPException(429, SLOW_DOWN)
    if not hall.find(code):
        hall.wrong_codes.count(who)
        raise HTTPException(404, "No room with that code.")
    return {"code": code.upper()}


def room_inside(code: str, ticket: str) -> Room | None:
    """The room, for someone who's in it. Otherwise these pages would give away which codes are real."""
    room = hall.rooms.get(code)
    return room if room and secrets.compare_digest(ticket.encode(), room.ticket.encode()) else None


@app.get("/api/rooms/{code}/picture/{number}/{stage}")
def picture(code: str, number: int, stage: int, phone: bool = False, ticket: str = "") -> Response:
    room = room_inside(code, ticket)
    current = room.round if room else None
    # Only what the TV is showing right now, so the sharp picture can't be fetched early.
    if not current or current.number != number or not 0 <= stage <= min(room.stage, len(STAGES) - 1):
        raise HTTPException(404)
    path = room.library.image_path(current.image)
    if not path.exists():
        raise HTTPException(404)
    return Response(stage_image(path, stage, phone), media_type="image/webp", headers={"Cache-Control": "private, max-age=600"})


class PracticeGuess(BaseModel):
    text: str = Field(max_length=MAX_GUESS)


@app.post("/api/practice")
async def practice(body: PracticeGuess) -> dict:
    """Scores a guess in the tutorial, which works before anyone has joined a room."""
    if hall.practising >= PRACTICE_QUEUE:
        raise HTTPException(429, "Too many practice guesses at once.")
    hall.practising += 1
    try:
        return {"similarity": await asyncio.to_thread(hall.scorer.score, hall.practice, body.text)}
    finally:
        hall.practising -= 1


@app.post("/api/rooms")
async def create_room(request: Request, solo: bool = False, x_host_key: str | None = Header(None)) -> dict:
    """Anyone can open a lobby with the general deck. The host key adds the host's own pictures.
    The key that comes back runs this lobby and nothing else. A solo game never uses the host's
    pictures, so trying the game out doesn't spoil them or use them up."""
    general = solo or not x_host_key
    if not general:
        host_only(x_host_key)  # an old key gets an error, so the host doesn't lose their pictures without noticing
    who = request.client.host if request.client else ""
    recent = hall.new_solo if solo else hall.new_lobbies
    if general and recent.reached(who):
        raise HTTPException(503, "You've opened a lot of lobbies. Wait a few minutes and try again.")
    try:
        room = hall.open_room(general, solo)
        if general:
            recent.count(who)
    except Refused as error:
        raise HTTPException(503, str(error)) from None
    return {"code": room.code, "key": room.key}


# -- the host's pages


class PublicUrl(BaseModel):
    url: str = Field(pattern=r"^https?://[^\s\"'<>]+$", max_length=200)


@app.put("/api/public-url", dependencies=[Depends(host_only)])
def set_public_url(body: PublicUrl) -> dict:
    hall.public_url = body.url.rstrip("/")
    hall.url_file.write_text(hall.public_url)
    for room in hall.rooms.values():
        room.changed()
    return {"url": hall.public_url}


@app.get("/api/qr/{code}")
def qr(code: str, request: Request, ticket: str = "") -> Response:
    if not room_inside(code, ticket):
        raise HTTPException(404)
    svg = io.BytesIO()
    segno.make(f"{join_base(request)}/{code}", error="m").save(svg, kind="svg", border=2, dark="#17130f", light="#fff6e6", omitsize=True)
    return Response(svg.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


def join_base(request: Request) -> str:
    return hall.public_url or str(request.base_url).rstrip("/")


def deck_view() -> dict:
    return {"cards": hall.library.cards(), "guests": hall.library.guests(), "online": hall.painter.online, "waiting": hall.painter.waiting,
            "error": hall.painter.last_error}


@app.get("/api/deck", dependencies=[Depends(host_only)])
def deck() -> dict:
    return deck_view()


@app.get("/api/deck/{cid}/picture")
def deck_picture(cid: str, key: str = "") -> FileResponse:
    if not hall.is_host(key):
        raise HTTPException(403)
    card = hall.library.card(cid)
    if not (card and card["has_image"]) and not hall.library.guest(cid):
        raise HTTPException(404)
    return FileResponse(hall.library.image_path(cid), media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})


class NewPrompts(BaseModel):
    prompts: list[str] = Field(max_length=200)


class CardStatus(BaseModel):
    status: str = Field(pattern="^(approved|rejected|review)$")


class NewPhoto(BaseModel):
    caption: str = Field(min_length=3, max_length=90)
    change: str = Field("", max_length=300)  # empty plays the picture as it is
    photo: str = Field(max_length=20_000_000)  # base64


class Repaint(BaseModel):
    change: str = Field("", max_length=300)


class PhotoWords(BaseModel):
    caption: str = Field(min_length=3, max_length=90)
    change: str = Field("", max_length=300)  # empty plays the picture as it is


def check_photo_words(*texts: str) -> None:
    if any(BLOCKED_ON_PHOTOS.search(text) for text in texts):
        raise HTTPException(422, "That's a photo of real people, so keep it something they'd laugh at too.")


def paint_card(cid: str, prompt: str, seed: int) -> None:
    async def done(image: bytes | None) -> None:
        if not hall.library.card(cid):
            return  # deleted while it was being painted
        if image:
            await asyncio.to_thread(hall.library.save_image, cid, image, seed)
        else:
            hall.library.update(cid, status="failed")

    card = hall.library.card(cid)
    hall.library.update(cid, status="painting")
    if card["photo"]:
        change = f"{card['change'].rstrip('. ')}. Keep everyone's face the same and easy to recognize."
        hall.painter.paint(change, seed, done, photo=hall.library.photo_path(cid).read_bytes())
    else:
        hall.painter.paint(prompt, seed, done)


@app.post("/api/deck", dependencies=[Depends(host_only)])
async def add_prompts(body: NewPrompts) -> dict:
    for prompt in body.prompts:
        if len(prompt.split()) >= 1 and len(prompt) <= 200:
            cid = hall.library.add(prompt)
            card = hall.library.card(cid)
            if not card["has_image"] and card["status"] != "painting":
                paint_card(cid, card["prompt"], random.randrange(2**31))
    return deck_view()


@app.post("/api/deck/photos", dependencies=[Depends(host_only)])
async def add_photo(body: NewPhoto) -> dict:
    check_photo_words(body.caption, body.change)
    try:
        photo = base64.b64decode(body.photo, validate=True)
        cid = await asyncio.to_thread(hall.library.add_photo, body.caption, body.change.strip(), photo)
    except binascii.Error:
        raise HTTPException(422, "That photo didn't arrive in one piece. Try again.") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if body.change.strip():
        paint_card(cid, body.caption, random.randrange(2**31))
    return deck_view()


@app.post("/api/deck/reset-played", dependencies=[Depends(host_only)])
async def reset_played() -> dict:
    hall.library.reset_played()
    return deck_view()


@app.post("/api/deck/paint-missing", dependencies=[Depends(host_only)])
async def paint_missing() -> dict:
    for card in hall.library.cards():
        if not card["has_image"] and card["status"] in ("new", "failed", "painting") and hall.painter.waiting < 500:
            paint_card(card["id"], card["prompt"], random.randrange(2**31))
    return deck_view()


@app.put("/api/deck/{cid}/words", dependencies=[Depends(host_only)])
async def set_photo_words(cid: str, body: PhotoWords) -> dict:
    """What people guess and what the AI changes, saved without painting again."""
    if not (card := hall.library.card(cid)) or not card["photo"]:
        raise HTTPException(404)
    check_photo_words(body.caption, body.change)
    if len(body.caption.strip()) < 3:
        raise HTTPException(422, "Write a few more letters first.")
    try:
        cid = hall.library.rename_photo(cid, body.caption)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    hall.library.update(cid, change=body.change.strip())
    return deck_view()


@app.post("/api/deck/{cid}/repaint", dependencies=[Depends(host_only)])
async def repaint(cid: str, body: Repaint | None = None) -> dict:
    if not (card := hall.library.card(cid)):
        raise HTTPException(404)
    if card["photo"] and body and body.change.strip():
        check_photo_words(body.change)
        hall.library.update(cid, change=body.change.strip())
    elif card["photo"] and not card["change"]:
        raise HTTPException(422, "Say what the AI should change first.")
    paint_card(cid, card["prompt"], random.randrange(2**31))
    return deck_view()


@app.put("/api/deck/{cid}", dependencies=[Depends(host_only)])
def set_status(cid: str, body: CardStatus) -> dict:
    if not hall.library.card(cid):
        raise HTTPException(404)
    hall.library.update(cid, status=body.status)
    return deck_view()


@app.delete("/api/deck/{cid}", dependencies=[Depends(host_only)])
def delete_custom(cid: str) -> dict:
    hall.library.remove_custom(cid)
    return deck_view()


@app.post("/api/deck/guests/{gid}/keep", dependencies=[Depends(host_only)])
def keep_guest(gid: str) -> dict:
    hall.library.keep_guest(gid)
    return deck_view()


@app.delete("/api/deck/guests/{gid}", dependencies=[Depends(host_only)])
def delete_guest(gid: str) -> dict:
    hall.library.remove_guest(gid)
    return deck_view()


# -- the live connection


class Screen:
    """One open page. It's always sent the newest view, so a slow phone skips updates
    instead of falling behind or holding up the room."""

    def __init__(self, socket: WebSocket, room: Room, player: Player | None, control: bool) -> None:
        self.socket, self.room, self.player, self.control = socket, room, player, control
        self.dirty = asyncio.Event()
        self.dirty.set()

    async def pump(self) -> None:
        last = None
        while True:
            await self.dirty.wait()
            self.dirty.clear()
            if self.player and self.player.gone is not None:  # left or removed
                await self.socket.send_json({"type": "gone", "message": self.player.gone})
                return
            if self.room.closed:
                await self.socket.send_json({"type": "gone", "message": self.room.closed})
                return
            view = self.room.view(self.player)
            view["joinUrl"] = f"{hall.public_url or str(self.socket.base_url).replace('ws', 'http', 1).rstrip('/')}/{self.room.code}"
            view["control"] = self.control
            # The clock always differs. If nothing else does, this screen has nothing to learn.
            if (content := {**view, "remaining": 0}) == last:
                continue
            last = content
            await asyncio.wait_for(self.socket.send_json(view), 10)
            await asyncio.sleep(SEND_GAP)


@app.websocket("/ws")
async def live(socket: WebSocket) -> None:
    await socket.accept()
    room = player = screen = pump = None
    control = False  # a TV that can run the game
    try:
        hello = await asyncio.wait_for(socket.receive_json(), 10)
        room = hall.rooms.get(str(hello.get("code", "")).upper())
        # A wrong key or seat gets the same answer whether or not the lobby exists, so only
        # joining by code can find one, and that's limited.
        role, key = hello.get("role"), str(hello.get("key", ""))
        own = bool(room) and secrets.compare_digest(key.encode(), room.key.encode())
        if role == "tv":
            if not room or not (own or hall.is_host(key)):
                raise Refused("That lobby has closed.")
            control = True
        elif role != "watch" and ((token := str(hello.get("token", ""))) or not hello.get("name")):
            if not room or not (player := room.by_token(token)):
                raise Refused(LEFT)
        else:
            who = socket.client.host if socket.client else ""
            if not own and hall.wrong_codes.reached(who):
                raise Refused(SLOW_DOWN)
            if not room or (room.solo and not own):
                hall.wrong_codes.count(who)
                raise Refused("That lobby has closed.")
            if role != "watch":
                player = room.join(str(hello["name"]))
                if own:  # they created it
                    room.appoint(player)
                    if room.solo:
                        room.start()
        if player:
            player.screens += 1
            await socket.send_json({"type": "welcome", "token": player.token, "name": player.name, "code": room.code})
        screen = Screen(socket, room, player, control)
        room.listeners.add(screen.dirty.set)
        room.screens += not player
        room.changed()
        pump = asyncio.create_task(screen.pump())
        reader = asyncio.create_task(listen(screen))
        done, pending = await asyncio.wait({pump, reader}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in done:
            if (error := task.exception()) and not isinstance(error, (WebSocketDisconnect, RuntimeError, TimeoutError)):
                log.error("Connection failed", exc_info=error)
    except Refused as error:  # no seat, so back to the join page with the reason
        with contextlib.suppress(Exception):
            await socket.send_json({"type": "gone", "message": str(error)})
    except (WebSocketDisconnect, TimeoutError, json.JSONDecodeError, RuntimeError, AttributeError):
        pass
    finally:
        if pump:
            pump.cancel()
        if screen:
            room.touched = time.monotonic()
            room.listeners.discard(screen.dirty.set)
            room.screens -= not player
            if player:
                room.disconnected(player)
            else:
                room.changed()
        with contextlib.suppress(Exception):
            await socket.close()


async def listen(screen: Screen) -> None:
    while True:
        message = await screen.socket.receive_json()
        if not isinstance(message, dict) or not (screen.control or (screen.player and screen.player.gone is None)):
            continue
        try:
            await act(screen.room, screen.player, message)
        except Refused as error:
            await screen.socket.send_json({"type": "refused", "message": str(error)})


async def act(room: Room, player: Player | None, message: dict) -> None:
    kind = message.get("type")
    if player:
        if kind == "guess":
            return await room.guess(player, message.get("text", ""))
        if kind == "prompt":
            return room.submit_prompt(player, message.get("text", ""))
        if kind == "rename":
            return room.rename(player, message.get("text", ""))
        if kind == "leave":
            room.remove(player.id, "")
            if not room.players and not room.screens:
                hall.close_room(room, "Everyone left.")
            return
        if room.captain != player.id:
            return
    # The TV and the host can run the game. Without a host that's the first player to join.
    if kind == "start":
        room.start()
    elif kind == "skip":
        room.skip()
    elif kind == "pause":
        room.pause(bool(message.get("on")))
    elif kind == "shuffle":
        room.shuffle()
    elif kind == "again" and (room.phase is Phase.FINAL or not player):
        room.back_to_lobby()
        if room.solo:
            room.start()
    elif kind == "invite" and room.solo:
        hall.sweep()
        hall.make_space()
        room.invite()
    elif kind == "settings" and isinstance(message.get("values"), dict):
        room.configure(message["values"])
    elif kind == "kick" and (not player or room.hosted):
        room.remove(str(message.get("id", "")))
    elif kind == "close" and not player:
        hall.close_room(room, "The host closed this lobby. Ask them for the new code.")


# -- the built frontend


if (WEB / "assets").exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


@app.get("/{path:path}")
def page(path: str) -> FileResponse:
    if path.startswith("api/") or not (WEB / "index.html").exists():
        raise HTTPException(404)
    file = (WEB / path).resolve()
    if path and file.is_file() and file.is_relative_to(WEB.resolve()):
        return FileResponse(file)
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})
