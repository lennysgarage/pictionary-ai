import asyncio
import io
import math

import pytest
from PIL import Image

from promptanary.config import ROOT
from promptanary.game import Phase, Refused, Room
from promptanary.library import STAGES, stage_image
from promptanary.scoring import points


def fill(room, count):
    players = [room.join(f"Guest {i}") for i in range(count)]
    for player in players:
        player.screens = 1
    return players


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 7, 10, 22, 25, 30, 40])
def test_shuffled_teams_are_even(room, count):
    fill(room, count)
    room.shuffle()
    sizes = [len(room.members(s)) for s in room.sides]
    assert sum(sizes) == count and len(sizes) == math.ceil(count / 3)
    assert max(sizes) - min(sizes) <= 1
    assert count <= 1 or count == 1 or min(sizes) >= (2 if count > 4 else 1)
    assert len({s.color for s in room.sides.values()}) == len(sizes)


def test_everyone_plays_for_themselves_until_teams_are_turned_on(library):
    room = Room("TEST", library, None, None)
    players = fill(room, 5)
    assert [s.name for s in room.sides.values()] == [p.name for p in players]
    room.configure({"teams": True, "team_size": 2})
    assert len(room.sides) == 3 and not {s.name for s in room.sides.values()} & {p.name for p in players}
    room.configure({"teams": False})
    assert sorted(s.name for s in room.sides.values()) == [p.name for p in players]


def test_room_holds_forty_and_no_more(room):
    fill(room, 40)
    with pytest.raises(Refused):
        room.join("One too many")


def test_names(room):
    first = room.join("  Jo\n ")
    first.screens = 1
    assert first.name == "Jo"
    with pytest.raises(Refused):
        room.join("jo")
    with pytest.raises(Refused):
        room.join("   ")


async def test_anyone_can_rename_their_own_team_in_the_lobby(room, until):
    a, *rest = fill(room, 6)
    other = next(p for p in rest if p.side != a.side)
    room.rename(a, "  The \n Dream   Team ")
    assert room.sides[a.side].name == "The Dream Team"
    room.rename(a, "The dream team")  # fixing your own capitals isn't a clash
    with pytest.raises(Refused):
        room.rename(other, "the DREAM team")
    with pytest.raises(Refused):
        room.rename(a, "   ")
    room.rename(a, "x" * 50)
    assert room.sides[a.side].name == "x" * 20
    room.start()
    await until(lambda: room.phase is Phase.ROUND)
    room.rename(a, "Too late")
    assert room.sides[a.side].name == "x" * 20
    room.back_to_lobby()


async def test_reconnecting_keeps_score_and_seat(room, until):
    a, b, *_ = fill(room, 4)
    room.start()
    await until(lambda: room.phase is Phase.ROUND)
    await room.guess(a, room.round.prompt)
    score = room.sides[a.side].score
    assert score > 900
    a.screens = 0  # phone locks
    assert room.join("whatever", a.token) is a  # same phone comes back
    a.screens = 0
    again = room.join(a.name.upper())  # new browser, no token
    assert again is a and room.sides[a.side].score == score
    room.back_to_lobby()


async def test_full_game_reaches_a_real_ending(room, until):
    players = fill(room, 6)
    room.start()
    for number in (1, 2):
        await until(lambda: room.phase is Phase.ROUND and room.round.number == number)
        assert room.view(players[0])["round"]["prompt"] is None  # the answer isn't leaked
        await room.guess(players[number], room.round.prompt)
        room.skip()
        await until(lambda: room.phase is Phase.REVEAL)
        assert room.view(players[0])["round"]["prompt"] == room.round.prompt
        room.skip()
    await until(lambda: room.phase is Phase.FINAL)
    titles = {a["title"] for a in room.awards}
    assert "Mind reader" in titles and "Fastest fingers" in titles
    room.back_to_lobby()
    assert room.phase is Phase.LOBBY and all(s.score == 0 for s in room.sides.values())


async def test_no_repeats_until_the_deck_runs_out(library):
    first = {c["id"] for c in library.draw(6)}
    for cid in first:
        library.mark_played(cid)
    assert not first & {c["id"] for c in library.draw(6)}
    assert first & {c["id"] for c in library.draw(12, seen={})}  # a lobby with its own history starts over
    seen = {c["id"]: 1.0 for c in library.draw(6, general=True, seen={})}
    assert not set(seen) & {c["id"] for c in library.draw(6, general=True, seen=seen)}


async def test_teammates_share_the_best_guess(room, until):
    fill(room, 6)
    side = next(iter(room.sides))
    one, two = room.members(side)[:2]
    room.start()
    await until(lambda: room.phase is Phase.ROUND)
    await room.guess(one, room.round.prompt.split()[0] + " riding")
    partial = room.sides[side].score
    await room.guess(two, "nothing like it")
    assert room.sides[side].score == partial  # a worse guess costs nothing
    await room.guess(two, room.round.prompt)
    assert room.sides[side].score > partial
    assert room.sides[side].score <= 1000  # replaced, not added
    assert room.view(one)["me"]["mates"][0]["guess"]
    room.back_to_lobby()


async def test_round_ends_early_when_everyone_has_it(room, until):
    players = fill(room, 6)
    room.start()
    await until(lambda: room.phase is Phase.ROUND)
    for side in room.sides:
        await room.guess(room.members(side)[0], room.round.prompt)
    await until(lambda: room.phase is Phase.REVEAL, 1)
    room.back_to_lobby()


async def test_pause_stops_the_clock_and_guesses(room, until):
    player, *_ = fill(room, 3)
    room.start()
    await until(lambda: room.phase is Phase.ROUND)
    room.pause(True)
    left = room.remaining()
    await asyncio.sleep(0.3)
    assert room.remaining() == left
    await room.guess(player, room.round.prompt)
    assert not player.guesses
    room.pause(False)
    await asyncio.sleep(0.1)
    assert room.remaining() < left
    room.back_to_lobby()


async def test_late_joiner_can_play(room, until):
    fill(room, 3)
    room.start()
    await until(lambda: room.phase is Phase.ROUND)
    late = room.join("Latecomer")
    late.screens = 1
    assert late.side in room.sides
    await room.guess(late, room.round.prompt)
    assert room.sides[late.side].score > 0
    room.back_to_lobby()


async def test_bonus_round_pays_the_author_and_benches_their_team(room, until):
    room.settings.rounds, room.settings.bonus = 1, 1
    players = fill(room, 6)
    author = players[0]
    room.submit_prompt(author, "raccoon hosting karaoke")
    prompt, done = room.painter.jobs[0]
    assert not room.library.guests()
    picture = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(picture, "WEBP")
    await done(picture.getvalue())
    [guest] = room.library.guests()
    assert (guest["prompt"], guest["author"], guest["played"]) == (prompt, author.name, 0)
    room.start()
    await until(lambda: room.phase is Phase.ROUND)
    assert (room.round.number, room.total) == (1, 1)  # "Round 1 of 1", without the bonus round
    room.skip()
    await until(lambda: room.phase is Phase.REVEAL)
    room.skip()
    await until(lambda: room.phase is Phase.ROUND and room.round.author == author.id)
    assert room.library.guest(guest["id"])["played"]
    await room.guess(author, prompt)
    assert room.sides[author.side].score == 0  # the author can't guess their own
    other = next(p for p in players if p.side != author.side)
    await room.guess(other, prompt)
    earned = room.sides[other.side].score
    assert earned > 1000  # double points
    room.skip()
    await until(lambda: room.phase is Phase.REVEAL)
    assert room.sides[author.side].score == earned / (len(room.sides) - 1)
    room.back_to_lobby()


async def test_guest_pictures_are_kept_unless_the_guest_changes_their_mind(room):
    room.settings.bonus = 1
    guest = fill(room, 4)[0]
    for n, prompt in enumerate(("first idea", "better idea", "next game's idea")):
        room.submit_prompt(guest, prompt)
        await room.painter.jobs[n][1](b"picture %d" % n)
        if n == 1:
            room.submissions[guest.id].used = True  # it was played, and they write another
    assert {g["prompt"] for g in room.library.guests()} == {"better idea", "next game's idea"}
    room.library.remove_guest(room.submissions[guest.id].image)
    assert room.pick_author() is None  # the host deleted it, so there's nothing to show


async def test_game_carries_on_without_the_image_service(room, until):
    room.settings.rounds, room.settings.bonus = 1, 2
    players = fill(room, 4)
    room.submit_prompt(players[0], "a doomed prompt")
    await room.painter.jobs[0][1](None)
    room.painter.online = False
    room.start()
    for _ in range(2):
        await until(lambda: room.phase in (Phase.ROUND, Phase.REVEAL))
        phase = room.phase
        room.skip()
        await until(lambda: room.phase is not phase)
    assert room.phase is Phase.FINAL


@pytest.mark.parametrize("text", ["nude beach party", "one", "", "SEXY dog"])
def test_unwelcome_prompts(room, text):
    player, *_ = fill(room, 2)
    with pytest.raises(Refused):
        room.submit_prompt(player, text)


def test_the_tutorial_picture_sharpens_like_the_game():
    for stage, width in enumerate(STAGES[:-1]):
        assert Image.open(ROOT / f"frontend/src/duck/{stage}.webp").width == width


def test_early_stages_are_tiny(library):
    path = library.image_path(library.playable()[0]["id"])
    for stage, width in enumerate(STAGES):
        assert Image.open(io.BytesIO(stage_image(path, stage))).width == width


def test_points():
    assert points(10, 0) == 0 and points(100, 0) == 1000 and points(100, 1) == 700
    assert points(60, 0) < 600  # half right isn't half marks


@pytest.mark.parametrize("size", [2, 3, 4])
@pytest.mark.parametrize("count", [2, 3, 4, 7, 9, 22, 25])
async def test_nobody_starts_alone(room, count, size):
    room.settings.team_size = size
    fill(room, count)  # seated in the order they arrived
    room.start()
    sizes = [len(room.members(s)) for s in room.sides]
    assert sum(sizes) == count and min(sizes) >= 2
    room.back_to_lobby()
