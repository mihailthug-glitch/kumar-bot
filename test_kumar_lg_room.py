import random

import pytest  # noqa: F401  (тесты также запускаются без pytest через раннер)

from kumar_lg_room import LGRoom, LGRoomError, OPEN_SPOTS, COOLDOWN


def test_room_opens_with_spots_in_distinct_locations():
    r = LGRoom(random.Random(1))
    assert len(r.spots) == OPEN_SPOTS
    assert len({s["loc"] for s in r.spots}) == OPEN_SPOTS


def test_first_claim_wins_second_player_gets_error():
    r = LGRoom(random.Random(2))
    spot = r.spots[0]["id"]
    r.claim(1, spot, now=100.0)
    with pytest.raises(LGRoomError):
        r.claim(2, spot, now=100.0)
    assert r.scores == {1: 1}


def test_claim_refills_and_keeps_open_count():
    r = LGRoom(random.Random(3))
    before = {s["id"] for s in r.spots}
    spot = r.spots[0]["id"]
    r.claim(1, spot, now=10.0)
    assert len(r.spots) == OPEN_SPOTS
    assert spot not in {s["id"] for s in r.spots}
    assert len({s["id"] for s in r.spots} - before) == 1


def test_cooldown_is_per_player():
    r = LGRoom(random.Random(4))
    a, b = r.spots[0]["id"], r.spots[1]["id"]
    r.claim(1, a, now=50.0)
    with pytest.raises(LGRoomError):
        r.claim(1, r.spots[0]["id"], now=50.0 + COOLDOWN - 0.1)
    r.claim(2, b, now=50.0)           # у второго игрока свой кулдаун
    assert r.scores == {1: 1, 2: 1}


def test_state_is_json_friendly():
    r = LGRoom(random.Random(5))
    r.claim(7, r.spots[0]["id"], now=1.0)
    st = r.state()
    assert st["scores"] == {"7": 1}
    assert all({"id", "x", "y", "name"} <= set(s) for s in st["spots"])
