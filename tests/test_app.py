import time

import pytest
from fastapi.testclient import TestClient

from promptanary import app as app_module
from promptanary.game import Phase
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
    ("POST", "/api/rooms"), ("GET", "/api/deck"), ("POST", "/api/deck"), ("PUT", "/api/public-url"),
    ("POST", "/api/deck/paint-missing"), ("POST", "/api/deck/x/repaint"), ("DELETE", "/api/deck/x"),
])
def test_guests_cannot_reach_the_hosts_pages(client, method, path):
    assert client.request(method, path).status_code == 403
    assert client.request(method, path, headers={"X-Host-Key": "wrong"}).status_code == 403


def test_deck_pictures_need_the_key(client, library):
    cid = library.playable()[0]["id"]
    assert client.get(f"/api/deck/{cid}/picture").status_code == 403
    assert client.get(f"/api/deck/{cid}/picture?key=secret").status_code == 200


def test_qr_code_stands_alone_as_an_image(client):
    code = client.post("/api/rooms", headers=HOST).json()["code"]
    client.put("/api/public-url", headers=HOST, json={"url": "https://party.example"})
    reply = client.get(f"/api/qr/{code}")
    assert reply.headers["content-type"] == "image/svg+xml"
    assert 'xmlns="http://www.w3.org/2000/svg"' in reply.text  # browsers refuse it in <img> otherwise


def test_public_address_survives_a_restart(client):
    client.put("/api/public-url", headers=HOST, json={"url": "https://party.example/"})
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
        assert client.get(f"/api/rooms/{code}/picture/1/0").status_code == 200
        assert client.get(f"/api/rooms/{code}/picture/1/4").status_code == 404
        assert client.get(f"/api/rooms/{code}/picture/2/0").status_code == 404
        tv.send_json({"type": "skip"})
        assert next_state(guest, lambda s: s["phase"] == "reveal")["round"]["prompt"]
        assert client.get(f"/api/rooms/{code}/picture/1/4").status_code == 200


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
