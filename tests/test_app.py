import base64
import io
import shutil
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from promptanary import app as app_module
from promptanary.game import Phase
from promptanary.library import STAGES, Library, ready_stage, stage_image
from scripts.pi.export_deck import export
from tests.conftest import FakePainter, FakeScorer


class QuietPainter(FakePainter):
    last_error = ""

    async def watch(self): ...
    async def work(self): ...


@pytest.fixture
def client(library, monkeypatch):
    monkeypatch.setattr(app_module, "Library", lambda: library)
    monkeypatch.setattr(app_module, "Scorer", FakeScorer)
    monkeypatch.setattr(app_module, "Painter", QuietPainter)
    monkeypatch.setattr(app_module, "host_key", lambda: "secret")
    with TestClient(app_module.app) as client:
        yield client


HOST = {"X-Host-Key": "secret"}


def next_state(socket, want=lambda s: True):
    for _ in range(200):
        message = socket.receive_json()
        if message["type"] == "state" and want(message):
            return message
    raise AssertionError("That state never came")


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/deck"), ("POST", "/api/deck"), ("PUT", "/api/public-url"),
    ("POST", "/api/deck/guests/x/keep"), ("DELETE", "/api/deck/guests/x"), ("POST", "/api/deck/photos"), ("POST", "/api/deck/paint-missing"), ("POST", "/api/deck/reset-played"), ("POST", "/api/deck/x/repaint"), ("PUT", "/api/deck/x/words"), ("DELETE", "/api/deck/x"),
])
def test_guests_cannot_reach_the_hosts_pages(client, method, path):
    assert client.request(method, path).status_code == 403
    assert client.request(method, path, headers={"X-Host-Key": "wrong"}).status_code == 403


def add_private_picture(library):
    picture = library.image_path(library.playable()[0]["id"]).read_bytes()
    cid = library.add("our friends at the cottage")
    library.save_image(cid, picture, 1)
    library.update(cid, status="approved")
    return cid


def open_lobby(client, headers=None):
    reply = client.post("/api/rooms", headers=headers)
    assert reply.status_code == 200
    return reply.json()


def test_anyone_can_open_a_lobby_but_only_the_host_gets_private_pictures(client, library):
    private, general = add_private_picture(library), len(library.playable()) - 1
    ours, theirs = open_lobby(client, HOST), open_lobby(client)
    rooms = app_module.hall.rooms
    assert not rooms[ours["code"]].general and rooms[theirs["code"]].general
    assert client.post("/api/rooms", headers={"X-Host-Key": "wrong"}).status_code == 403  # not quietly a general one
    assert private in [c["id"] for c in library.draw(20)]
    assert private not in [c["id"] for c in library.draw(20, general=True)]

    with client.websocket_connect("/ws") as tv, client.websocket_connect("/ws") as guest:
        tv.send_json({"role": "tv", **theirs})
        state = next_state(tv)
        assert state["general"] and state["deck"] == general and state["settings"]["bonus"] == 0
        guest.send_json({"role": "player", "code": theirs["code"], "name": "Ana"})
        guest.receive_json()
        assert next_state(guest)["tv"]
        tv.send_json({"type": "settings", "values": {"bonus": 3, "rounds": 20, "own": True}})
        state = next_state(tv, lambda s: s["settings"]["rounds"] == 20)
        assert state["settings"]["bonus"] == 0  # nobody else gets to use the GPU
        assert not state["settings"]["own"] and state["deck"] == general
        guest.send_json({"type": "prompt", "text": "a free picture please"})
        time.sleep(0.2)
        assert not app_module.hall.painter.jobs
        tv.send_json({"type": "start"})
        for number in range(1, general + 1):
            next_state(tv, lambda s: s["phase"] == "round" and s["round"]["number"] == number)
            assert rooms[theirs["code"]].round.image != private
            tv.send_json({"type": "skip"})
            assert next_state(tv, lambda s: s["phase"] == "reveal")["round"]["total"] == general
            tv.send_json({"type": "skip"})
        next_state(tv, lambda s: s["phase"] == "final")
    assert not any(c["played"] for c in library.cards())  # the host's own games still start fresh


def test_the_host_can_play_only_their_own_pictures(client, library):
    ours = open_lobby(client, HOST)
    room = app_module.hall.rooms[ours["code"]]
    with client.websocket_connect("/ws") as tv, client.websocket_connect("/ws") as guest:
        tv.send_json({"role": "tv", **ours})
        everything = next_state(tv)["deck"]
        guest.send_json({"role": "player", "code": ours["code"], "name": "Ana"})
        tv.send_json({"type": "settings", "values": {"own": True, "bonus": 0}})
        assert next_state(tv, lambda s: s["settings"]["own"] and s["count"] == 1)["deck"] == 0
        tv.send_json({"type": "start"})  # nothing to play yet, so it says so
        time.sleep(0.2)
        assert room.phase == "lobby"

        private = {add_private_picture(library)}
        for i in range(2):
            cid = library.add(f"inside joke number {i}")
            shutil.copyfile(library.image_path(next(iter(private))), library.image_path(cid))
            library.update(cid, status="approved")
            private.add(cid)
        tv.send_json({"type": "settings", "values": {"own": False}})
        assert next_state(tv, lambda s: not s["settings"]["own"])["deck"] == everything + 3
        tv.send_json({"type": "settings", "values": {"own": True}})
        assert next_state(tv, lambda s: s["settings"]["own"] and s["deck"])["deck"] == 3

        tv.send_json({"type": "start"})
        shown = set()
        for number in range(1, 4):  # ten rounds were asked for, but there are only three pictures
            state = next_state(tv, lambda s: s["phase"] == "round" and s["round"]["number"] == number)
            assert state["round"]["total"] == 3
            shown.add(room.round.image)
            tv.send_json({"type": "skip"})
            next_state(tv, lambda s: s["phase"] == "reveal")
            tv.send_json({"type": "skip"})
        next_state(tv, lambda s: s["phase"] == "final")
        assert shown == private
        tv.send_json({"type": "again"})
        assert next_state(tv, lambda s: s["phase"] == "lobby")["settings"]["own"]  # still on for the next game


def test_a_lobby_key_only_runs_its_own_lobby(client):
    ours, theirs = open_lobby(client, HOST), open_lobby(client)
    assert client.get("/api/deck", headers={"X-Host-Key": theirs["key"]}).status_code == 403
    for code, key, allowed in [(ours["code"], theirs["key"], False), (theirs["code"], "", False), (theirs["code"], "é", False),
                               (theirs["code"], theirs["key"], True), (theirs["code"], "secret", True)]:
        with client.websocket_connect("/ws") as tv:
            tv.send_json({"role": "tv", "code": code, "key": key})
            assert tv.receive_json()["type"] == ("state" if allowed else "gone")


def test_closing_a_lobby_tells_everyone(client):
    lobby = open_lobby(client)
    with client.websocket_connect("/ws") as tv, client.websocket_connect("/ws") as guest:
        tv.send_json({"role": "tv", **lobby})
        guest.send_json({"role": "player", "code": lobby["code"], "name": "Ana"})
        next_state(tv, lambda s: s["count"] == 1)
        guest.send_json({"type": "close"})  # the first player runs the game, but can't end it for everyone
        tv.send_json({"type": "start"})
        next_state(tv, lambda s: s["phase"] == "round")
        tv.send_json({"type": "close"})
        while (message := guest.receive_json())["type"] != "gone":
            pass
        assert "new code" in message["message"]
    assert client.get(f"/api/rooms/{lobby['code']}").status_code == 404


def test_open_lobbies_are_limited_and_empty_ones_close(client):
    rooms, app_module.hall.new_lobbies.most = app_module.hall.rooms, 100
    lobbies = [open_lobby(client)["code"] for _ in range(app_module.MAX_LOBBIES)]
    full = client.post("/api/rooms")
    assert full.status_code == 503 and "Try again" in full.json()["detail"]
    ours = open_lobby(client, HOST)["code"]  # strangers can't lock the host out

    rooms[lobbies[0]].join("Ana")
    for room in rooms.values():
        room.touched -= 120
    fresh = open_lobby(client)["code"]
    assert set(rooms) == {lobbies[0], ours, fresh}  # nobody had joined the others
    rooms[lobbies[0]].touched -= app_module.GENERAL_LIFETIME
    open_lobby(client)
    assert lobbies[0] not in rooms and ours in rooms


def test_a_forgotten_lobby_makes_way_for_a_new_one(client, monkeypatch):
    monkeypatch.setattr(app_module, "MAX_LOBBIES", 1)
    lobby = open_lobby(client)
    with client.websocket_connect("/ws") as tv:
        tv.send_json({"role": "tv", **lobby})
        next_state(tv)
        assert client.post("/api/rooms").status_code == 503
        app_module.hall.rooms[lobby["code"]].touched -= app_module.GENERAL_LIFETIME
        fresh = open_lobby(client)["code"]
        assert tv.receive_json()["type"] == "gone"
    app_module.hall.rooms[fresh].join("Ana")  # played, and then everyone went home
    assert client.post("/api/rooms").status_code == 503
    app_module.hall.rooms[fresh].touched -= app_module.ABANDONED
    app_module.hall.rooms[fresh].changed()  # their game is still going, with nobody watching
    open_lobby(client)
    assert fresh not in app_module.hall.rooms


def test_one_network_cannot_open_lobbies_forever(client):
    for _ in range(app_module.NEW_LOBBIES):
        open_lobby(client)
    assert client.post("/api/rooms").status_code == 503
    open_lobby(client, HOST)


def say_hello(client, **hello):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"role": "player", **hello})
        return socket.receive_json()


def test_codes_cannot_be_guessed_one_after_another(client):
    code = open_lobby(client, HOST)["code"]
    with client.websocket_connect("/ws") as seated:
        seated.send_json({"role": "player", "code": code, "name": "Ana"})
        token = seated.receive_json()["token"]
    for n in range(app_module.WRONG_CODES):
        assert (say_hello(client, code="AAAA", name="x")["type"] == "gone") if n % 2 else client.get("/api/rooms/AAAA").status_code == 404
    # Now even the right code says nothing, but people who are already in can still come back.
    assert client.get(f"/api/rooms/{code}").status_code == 429
    assert say_hello(client, code=code, name="Theo") == {"type": "gone", "message": app_module.SLOW_DOWN}
    assert say_hello(client, code=code, name="Ana", token=token)["type"] == "welcome"


def test_a_bad_seat_or_key_does_not_reveal_which_codes_are_real(client):
    code = open_lobby(client)["code"]
    for hello in ({"token": "old"}, {"token": "old", "name": "x"}, {"token": "é"}, {}, {"role": "tv", "key": "wrong"}):
        assert say_hello(client, code=code, **hello) == say_hello(client, code="AAAA", **hello)
    assert not app_module.hall.wrong_codes.times  # so phones coming back after a restart don't use up the limit


def test_limits_count_a_whole_ipv6_home_as_one():
    limit = app_module.Limit(2)
    limit.count("2001:db8:1:2::1"), limit.count("2001:db8:1:2:ffff::9")
    assert limit.reached("2001:db8:1:2::5") and not limit.reached("2001:db8:1:3::5") and not limit.reached("203.0.113.5")


def test_only_general_pictures_are_exported_for_the_pi(library, tmp_path):
    private, general = add_private_picture(library), {c["id"] for c in library.playable(general=True)}
    guest = library.save_guest("TEST", library.image_path(private).read_bytes(), "a guest's idea", "Ana")
    out = tmp_path / "pi"
    export(library, out)
    files = " ".join(str(path) for path in out.rglob("*")) + (out / "deck-state.json").read_text()
    assert private not in files and guest not in files
    copy = Library(out, tmp_path / "decks")
    assert {c["id"] for c in copy.playable()} == general
    path = copy.image_path(next(iter(general)))
    for stage, width in enumerate(STAGES):
        assert ready_stage(path, width).exists()
        assert Image.open(io.BytesIO(stage_image(path, stage))).width == width


def test_host_can_reset_what_has_been_played(client, library):
    before = library.cards()
    library.mark_played(before[0]["id"])
    assert any(c["played"] for c in client.get("/api/deck", headers=HOST).json()["cards"])
    assert client.post("/api/deck/reset-played", headers=HOST).json()["cards"] == before
    assert Library(library.data, library.data.parent / "decks").cards() == before  # and it's saved


def test_deck_pictures_need_the_key(client, library):
    cid = library.playable()[0]["id"]
    assert client.get(f"/api/deck/{cid}/picture").status_code == 403
    assert client.get(f"/api/deck/{cid}/picture?key=secret").status_code == 200


def test_host_can_keep_or_delete_guest_pictures(client, library):
    picture = library.image_path(library.playable()[0]["id"]).read_bytes()
    keep, drop = (library.save_guest("TEST", picture, prompt, "Ana") for prompt in ("a goose at a wedding", "a boring rock"))
    old = "guest-OLDR-p1"  # made before prompts were recorded
    library.image_path(old).write_bytes(picture)

    def guests(reply):
        return {g["id"]: g for g in reply.json()["guests"]}

    seen = guests(client.get("/api/deck", headers=HOST))
    assert set(seen) == {keep, drop, old} and seen[keep]["author"] == "Ana" and not seen[old]["prompt"]
    assert client.get(f"/api/deck/{keep}/picture?key=secret").content == picture
    assert client.get(f"/api/deck/{keep}/picture").status_code == 403
    assert client.get("/api/deck/guest-nope/picture?key=secret").status_code == 404

    seen = guests(client.post(f"/api/deck/guests/{keep}/keep", headers=HOST))
    assert seen[keep]["in_deck"] and not seen[drop]["in_deck"]
    assert "a goose at a wedding" in [c["prompt"] for c in library.playable()]
    count = len(library.playable())
    client.post(f"/api/deck/guests/{old}/keep", headers=HOST)  # no prompt, so nobody could guess it
    assert len(library.playable()) == count

    assert set(guests(client.delete(f"/api/deck/guests/{drop}", headers=HOST))) == {keep, old}
    assert client.get(f"/api/deck/{drop}/picture?key=secret").status_code == 404


def test_host_can_add_a_photo_to_edit(client, library):
    out, exif = io.BytesIO(), Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "SecretCamera"  # taken sideways
    Image.new("RGB", (1200, 800), "teal").save(out, "JPEG", exif=exif)
    photo = base64.b64encode(out.getvalue()).decode()

    def add(caption, change="Swap the poker table for a mahjong table.", photo=photo):
        return client.post("/api/deck/photos", headers=HOST, json={"caption": caption, "change": change, "photo": photo})

    card = next(c for c in add("the boys playing mahjong").json()["cards"] if c["photo"])
    assert card["prompt"] == "the boys playing mahjong" and card["status"] == "painting"
    jobs, photos = app_module.hall.painter.jobs, app_module.hall.painter.photos
    assert jobs[-1][0].startswith("Swap the poker table for a mahjong table. Keep everyone")  # not the caption
    sent = Image.open(io.BytesIO(photos[-1]))
    assert sent.height > sent.width and sent.width % 16 == sent.height % 16 == 0 and sent.width * sent.height <= 1024 * 1024
    assert b"SecretCamera" not in photos[-1]

    client.post(f"/api/deck/{card['id']}/repaint", headers=HOST, json={"change": "Add a lego castle"})
    assert jobs[-1][0].startswith("Add a lego castle.") and photos[-1] == photos[-2]

    assert "already" in add("The boys playing  mahjong").json()["detail"]
    assert add("the boys", change="make them naked").status_code == 422
    assert add("the boys at the beach", photo="bm90IGEgcGhvdG8=").status_code == 422  # not a photo
    assert add("the boys at the beach", photo="???").status_code == 422
    assert len([c for c in library.cards() if c["custom"]]) == 1

    client.delete(f"/api/deck/{card['id']}", headers=HOST)
    assert not library.photo_path(card["id"]).exists() and not library.card(card["id"])


def test_host_can_add_a_finished_picture(client, library):
    out = io.BytesIO()
    Image.new("RGB", (900, 600), "teal").save(out, "PNG")
    jobs = app_module.hall.painter.jobs
    count = len(jobs)
    body = {"caption": "the boys on the moon", "change": " ", "photo": base64.b64encode(out.getvalue()).decode()}
    card = next(c for c in client.post("/api/deck/photos", headers=HOST, json=body).json()["cards"] if c["photo"])
    assert card["status"] == "approved" and len(jobs) == count  # in the game, and never painted
    assert card["id"] in [c["id"] for c in library.playable()]
    assert client.get(f"/api/deck/{card['id']}/picture?key=secret").content == library.photo_path(card["id"]).read_bytes()

    path = f"/api/deck/{card['id']}"
    assert client.post(f"{path}/repaint", headers=HOST).status_code == 422 and len(jobs) == count  # nothing to change
    assert client.put(f"{path}/words", headers=HOST, json={"caption": "the boys on Mars", "change": ""}).status_code == 200
    assert library.card(card["id"])["prompt"] == "the boys on Mars" and library.card(card["id"])["status"] == "approved"
    client.post(f"{path}/repaint", headers=HOST, json={"change": "Add a rover."})
    assert jobs[-1][0].startswith("Add a rover.")
    client.delete(path, headers=HOST)
    assert not library.image_path(card["id"]).exists() and not library.photo_path(card["id"]).exists()


def test_host_can_reword_a_photo_while_it_paints(client, library):
    out = io.BytesIO()
    Image.new("RGB", (640, 640), "teal").save(out, "PNG")
    body = {"caption": "the boys playing poker", "change": "Add hats.", "photo": base64.b64encode(out.getvalue()).decode()}
    client.post("/api/deck/photos", headers=HOST, json=body)
    old = next(c for c in library.cards() if c["photo"])["id"]
    painted = library.image_path(library.playable()[0]["id"]).read_bytes()
    jobs = app_module.hall.painter.jobs

    def reword(cid, caption, change="Add crowns."):
        return client.put(f"/api/deck/{cid}/words", headers=HOST, json={"caption": caption, "change": change})

    count = len(jobs)
    card = next(c for c in reword(old, " the kings  playing poker ").json()["cards"] if c["photo"])
    assert (card["prompt"], card["change"], card["status"]) == ("the kings playing poker", "Add crowns.", "painting")
    assert card["id"] != old and len(jobs) == count  # saving doesn't paint
    assert not (library.photos / f"{old}.webp").exists()

    library.save_image(old, painted, 7)  # the job that started under the old caption
    assert library.card(card["id"])["has_image"] and library.card(card["id"])["status"] == "review"
    client.put(f"/api/deck/{card['id']}", headers=HOST, json={"status": "approved"})
    reword(card["id"], "The Kings playing poker")  # only the capitals
    reword(card["id"], "royalty at the poker table")
    final = library.card(old)
    assert final["prompt"] == "royalty at the poker table" and final["status"] == "approved"
    assert library.image_path(old).read_bytes() == painted  # a game that already drew it still finds it
    client.post(f"/api/deck/{old}/repaint", headers=HOST)
    assert jobs[-1][0].startswith("Add crowns.")

    taken = next(c["prompt"] for c in library.cards() if not c["photo"])
    assert "already" in reword(old, taken).json()["detail"]
    assert reword(old, "the boys naked").status_code == 422 and reword(old, "     ").status_code == 422
    assert reword(next(c["id"] for c in library.cards() if not c["photo"]), "something else").status_code == 404

    client.post("/api/deck/photos", headers=HOST, json=body)  # the first caption is free again
    assert len([c for c in library.cards() if c["photo"]]) == 2 and library.card(old)["prompt"] == "the boys playing poker"
    assert reword(old, "the boys playing chess").status_code == 200
    assert reword(library.current(old), "the boys playing poker").status_code == 200  # and back again
    assert library.card(old)["prompt"] == "the boys playing poker"
    client.delete(f"/api/deck/{final['id']}", headers=HOST)
    client.delete(f"/api/deck/{old}", headers=HOST)
    assert not list(library.photos.iterdir())


def test_qr_code_stands_alone_as_an_image(client):
    code = client.post("/api/rooms", headers=HOST).json()["code"]
    client.put("/api/public-url", headers=HOST, json={"url": "https://party.example"})
    assert client.get(f"/api/qr/{code}").status_code == 404  # would tell strangers which codes are real
    reply = client.get(f"/api/qr/{code}?ticket={app_module.hall.rooms[code].ticket}")
    assert reply.headers["content-type"] == "image/svg+xml"
    assert 'xmlns="http://www.w3.org/2000/svg"' in reply.text  # browsers refuse it in <img> otherwise


def test_public_address_survives_a_restart(client):
    client.put("/api/public-url", headers=HOST, json={"url": "https://party.example/"})
    assert app_module.Hall().public_url == "https://party.example"
    app_module.hall.url_file.write_text("https://party.example\n")  # as a shell script or an editor would leave it
    assert app_module.Hall().public_url == "https://party.example"


def test_tv_needs_the_key_and_guests_cannot_run_the_game(client):
    code = client.post("/api/rooms", headers=HOST).json()["code"]
    with client.websocket_connect("/ws") as fake:
        fake.send_json({"role": "tv", "code": code, "key": "wrong"})
        assert fake.receive_json()["type"] == "gone"
    with client.websocket_connect("/ws") as first, client.websocket_connect("/ws") as second:
        first.send_json({"role": "player", "code": code, "name": "Ana"})
        assert first.receive_json()["type"] == "welcome"
        assert next_state(first)["me"]["captain"]
        second.send_json({"role": "player", "code": code, "name": "Theo"})
        assert second.receive_json()["type"] == "welcome"
        assert not next_state(second)["me"]["captain"]
        second.send_json({"type": "start"})
        second.send_json({"type": "kick", "id": "p1"})
        time.sleep(0.3)
        room = app_module.hall.rooms[code]
        assert room.phase is Phase.LOBBY and len(room.players) == 2


def sit(socket, lobby, name, **extra):
    socket.send_json({"role": "player", "code": lobby["code"], "name": name, **extra})
    message = socket.receive_json()
    assert message["type"] == "welcome", message
    return message["token"]


def wait_for(condition):
    for _ in range(100):
        if condition():
            return
        time.sleep(0.02)
    raise AssertionError("That never happened")


def test_whoever_creates_a_lobby_plays_in_it_and_runs_it(client, monkeypatch):
    lobby = open_lobby(client)
    room = app_module.hall.rooms[lobby["code"]]
    with client.websocket_connect("/ws") as early, client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as guest:
        sit(early, lobby, "Theo")  # quicker than the host, which changes nothing
        sit(host, lobby, "Ana", key=lobby["key"])
        sit(guest, lobby, "Kim", key="wrong")
        state = next_state(host, lambda s: s["count"] == 3)
        assert state["me"]["captain"] and state["me"]["host"] and not state["tv"]
        assert sorted(p["name"] for p in state["players"]) == ["Ana", "Kim", "Theo"]
        for socket in (early, guest):
            state = next_state(socket, lambda s: s["count"] == 3)
            assert not state["me"]["captain"] and not state["me"]["host"] and not state["players"]
            assert sorted(sum((s["members"] for s in state["sides"]), [])) == ["Ana", "Kim", "Theo"]  # no TV to look at
        for socket in (early, guest):
            socket.send_json({"type": "settings", "values": {"rounds": 3}})
            socket.send_json({"type": "kick", "id": room.host})
        host.send_json({"type": "settings", "values": {"seconds": 30}})
        assert next_state(host, lambda s: s["settings"]["seconds"] == 30)["settings"]["rounds"] == 10
        host.send_json({"type": "kick", "id": next(p.id for p in room.players.values() if p.name == "Kim")})
        while (message := guest.receive_json())["type"] != "gone":  # right away, without Kim touching anything
            pass
        assert "removed you" in message["message"] and len(room.players) == 2
        assert next_state(early, lambda s: s["count"] == 2)["me"]["captain"] is False

        host.send_json({"type": "leave"})
        while (message := host.receive_json())["type"] != "gone":
            pass
        assert message["message"] == ""
        assert next_state(early, lambda s: s["count"] == 1)["me"]["host"]  # the next one takes over
        early.send_json({"type": "leave"})
        wait_for(lambda: lobby["code"] not in app_module.hall.rooms)  # nobody's left


def test_the_host_keeps_control_through_a_short_absence(client, monkeypatch):
    monkeypatch.setattr("promptanary.game.HOST_AWAY", 0.5)
    lobby = open_lobby(client)
    with client.websocket_connect("/ws") as guest:
        with client.websocket_connect("/ws") as host:
            token = sit(host, lobby, "Ana", key=lobby["key"])
            sit(guest, lobby, "Theo")
            next_state(guest, lambda s: s["count"] == 2)
        room = app_module.hall.rooms[lobby["code"]]
        wait_for(lambda: not room.players[room.host].connected)
        assert room.captain == room.host
        assert next_state(guest, lambda s: s["me"]["captain"])["me"]["host"]  # gone too long, and Theo is told without asking
        with client.websocket_connect("/ws") as host:
            sit(host, lobby, "", token=token)
            assert next_state(host)["me"]["host"]
            assert not next_state(guest, lambda s: not s["me"]["captain"])["me"]["host"]


def test_a_tv_can_show_a_lobby_with_only_the_code(client):
    lobby = open_lobby(client)
    room = app_module.hall.rooms[lobby["code"]]
    with client.websocket_connect("/ws") as host, client.websocket_connect("/ws") as tv:
        sit(host, lobby, "Ana", key=lobby["key"])
        tv.send_json({"role": "watch", "code": lobby["code"].lower()})
        state = next_state(tv)
        assert not state["control"] and "me" not in state and state["joinUrl"].endswith(lobby["code"])
        assert next_state(host, lambda s: s["tv"])["me"]["host"]
        for message in ({"type": "start"}, {"type": "kick", "id": room.host}, {"type": "settings", "values": {"rounds": 3}}, {"type": "leave"}, {"type": "close"}):
            tv.send_json(message)
        time.sleep(0.3)
        assert room.phase is Phase.LOBBY and len(room.players) == 1 and room.settings.rounds == 10 and not room.closed
        host.send_json({"type": "start"})
        state = next_state(tv, lambda s: s["phase"] == "round")
        assert state["round"]["prompt"] is None
        tv.send_json({"type": "skip"})
        time.sleep(0.2)
        assert room.phase is Phase.ROUND
    with client.websocket_connect("/ws") as tv:
        for _ in range(app_module.WRONG_CODES):  # watching is no way around the limit on guessing codes
            app_module.hall.wrong_codes.count("testclient")
        tv.send_json({"role": "watch", "code": lobby["code"]})
        assert tv.receive_json() == {"type": "gone", "message": app_module.SLOW_DOWN}


def test_solo_starts_right_away_and_can_become_a_lobby(client, library, monkeypatch):
    private = add_private_picture(library)
    reply = client.post("/api/rooms?solo=true", headers=HOST)
    lobby, room = reply.json(), app_module.hall.rooms[reply.json()["code"]]
    assert room.general and room.solo  # even for the host, so it doesn't spoil the party's pictures
    with client.websocket_connect("/ws") as me:
        sit(me, lobby, "Ana", key=lobby["key"])
        for game in (1, 2):
            for number in range(1, 6):
                state = next_state(me, lambda s: s["phase"] == "round" and s["round"]["game"] == game and s["round"]["number"] == number)
                assert state["solo"] and state["round"]["total"] == 5 and room.round.image != private
                me.send_json({"type": "skip"})
                next_state(me, lambda s: s["phase"] == "reveal")
                me.send_json({"type": "skip"})
            next_state(me, lambda s: s["phase"] == "final")
            if game == 1:
                # It isn't open to anyone else, and looks like any code that doesn't exist.
                assert client.get(f"/api/rooms/{lobby['code']}").status_code == 404
                for hello in ({"name": "Theo"}, {"role": "watch"}):
                    assert say_hello(client, code=lobby["code"], **hello) == say_hello(client, code="AAAA", **hello)
                me.send_json({"type": "again"})
        assert not any(c["played"] for c in library.cards())

        monkeypatch.setattr(app_module, "MAX_LOBBIES", 0)  # no room for another lobby just now
        me.send_json({"type": "invite"})
        while (message := me.receive_json())["type"] != "refused":
            pass
        assert "Try again" in message["message"] and room.solo
        monkeypatch.setattr(app_module, "MAX_LOBBIES", 4)
        me.send_json({"type": "invite"})
        state = next_state(me, lambda s: s["phase"] == "lobby" and not s["solo"])
        assert not state["settings"]["teams"] and state["settings"]["rounds"] == 10 and state["settings"]["bonus"] == 0
        assert state["me"]["host"] and state["sides"][0]["members"] == ["Ana"] and state["sides"][0]["score"] == 0
        with client.websocket_connect("/ws") as friend:
            sit(friend, lobby, "Theo")
            next_state(me, lambda s: s["count"] == 2)


def test_solo_games_do_not_take_slots_from_lobbies(client, monkeypatch):
    monkeypatch.setattr(app_module, "MAX_LOBBIES", 1)
    monkeypatch.setattr(app_module, "MAX_SOLO", 2)
    solos = [client.post("/api/rooms?solo=true").json()["code"] for _ in range(2)]
    assert client.post("/api/rooms?solo=true").status_code == 503
    open_lobby(client)
    assert client.post("/api/rooms").status_code == 503
    rooms = app_module.hall.rooms
    rooms[solos[0]].join("Ana")
    for code in solos:
        rooms[code].touched -= app_module.UNUSED_LIFETIME + 1
    assert client.post("/api/rooms?solo=true").status_code == 200
    assert solos[0] in rooms and solos[1] not in rooms  # Ana may only have locked her phone
    rooms[solos[0]].touched -= app_module.ABANDONED
    assert client.post("/api/rooms?solo=true").status_code == 200
    assert solos[0] not in rooms


def test_sharp_picture_is_locked_until_its_time(client):
    code = client.post("/api/rooms", headers=HOST).json()["code"]
    with client.websocket_connect("/ws") as tv, client.websocket_connect("/ws") as guest:
        tv.send_json({"role": "tv", "code": code, "key": "secret"})
        guest.send_json({"role": "player", "code": code, "name": "Ana"})
        guest.receive_json()
        next_state(tv, lambda s: s["players"])
        tv.send_json({"type": "start"})
        state = next_state(guest, lambda s: s["phase"] == "round")
        assert state["round"]["prompt"] is None
        ticket = f"?ticket={state['ticket']}"
        assert client.get(f"/api/rooms/{code}/picture/1/0{ticket}").status_code == 200
        assert client.get(f"/api/rooms/{code}/picture/1/0").status_code == 404  # only for people in the lobby
        assert client.get(f"/api/rooms/{code}/picture/1/4{ticket}").status_code == 404
        assert client.get(f"/api/rooms/{code}/picture/2/0{ticket}").status_code == 404
        tv.send_json({"type": "skip"})
        assert next_state(guest, lambda s: s["phase"] == "reveal")["round"]["prompt"]
        assert client.get(f"/api/rooms/{code}/picture/1/4{ticket}").status_code == 200


def test_broken_messages_do_not_break_the_server(client):
    code = client.post("/api/rooms", headers=HOST).json()["code"]
    for junk in ("not json", "[]", "5", '{"code": 5}', '{"role":"player","code":"%s"}' % code):
        with client.websocket_connect("/ws") as socket:
            socket.send_text(junk)
    assert client.get("/api/health").json() == {"ok": True}


def test_a_taken_name_sends_the_guest_back_with_the_reason(client):
    code = client.post("/api/rooms", headers=HOST).json()["code"]
    with client.websocket_connect("/ws") as first, client.websocket_connect("/ws") as second:
        first.send_json({"role": "player", "code": code, "name": "Ana"})
        assert first.receive_json()["type"] == "welcome"
        second.send_json({"role": "player", "code": code, "name": "ana"})
        reply = second.receive_json()
        # "refused" would leave the phone reconnecting forever with nothing on screen.
        assert reply["type"] == "gone" and "already playing" in reply["message"]


def test_practice_works_without_a_room(client):
    def guess(text):
        return client.post("/api/practice", json={"text": text})
    assert guess(app_module.PRACTICE).json() == {"similarity": 100}
    assert guess("").json() == {"similarity": 0}
    assert guess("x" * 91).status_code == 422
    app_module.hall.practising = app_module.PRACTICE_QUEUE
    assert guess("a duck").status_code == 429


def test_unknown_files_do_not_escape_the_site(client):
    assert client.get("/api/nothing").status_code == 404
    assert "secret" not in client.get("/..%2f..%2fdata%2fhost.key").text
