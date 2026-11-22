import random
import pytest

from kumar_rooms import RoomManager, RoomError, INVITE_TTL, ROOM_IDLE_TTL


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def mgr():
    clock = Clock()
    return RoomManager(now=clock, rng=random.Random(1)), clock


def test_create_gives_six_digit_code_and_host():
    m, _ = mgr()
    room = m.create(1, "lg")
    assert len(room.code) == 6 and room.code.isdigit()
    assert room.host_id == 1 and room.players == [1]
    assert m.current(1) is room


def test_unknown_game_rejected():
    m, _ = mgr()
    with pytest.raises(RoomError):
        m.create(1, "roulette")


def test_invite_accept_flow_and_room_full():
    m, _ = mgr()
    room = m.create(1, "warehouse")
    m.invite(1, 2)
    assert m.invites_for(2)[0]["from"] == 1
    m.accept(2, room.code)
    assert room.players == [1, 2]
    assert m.invites_for(2) == []
    with pytest.raises(RoomError):
        m.join(3, room.code)


def test_only_members_can_invite_and_not_self():
    m, _ = mgr()
    room = m.create(1, "lg")
    with pytest.raises(RoomError):
        m.invite(1, 1)
    with pytest.raises(RoomError):
        m.invite(9, 2)  # not in any room


def test_join_by_code_and_wrong_code():
    m, _ = mgr()
    room = m.create(1, "lg")
    m.join(2, room.code)
    assert room.players == [1, 2]
    with pytest.raises(RoomError):
        m.join(3, "000000" if room.code != "000000" else "111111")


def test_invite_expires():
    m, clock = mgr()
    room = m.create(1, "lg")
    m.invite(1, 2)
    clock.t += INVITE_TTL + 1
    assert m.invites_for(2) == []
    with pytest.raises(RoomError):
        m.accept(2, room.code)


def test_host_leave_transfers_host_and_empty_room_is_dropped():
    m, _ = mgr()
    room = m.create(1, "lg")
    m.join(2, room.code)
    m.leave(1)
    assert room.host_id == 2 and room.players == [2]
    m.leave(2)
    assert room.code not in m.rooms and m.current(2) is None


def test_idle_room_is_garbage_collected():
    m, clock = mgr()
    room = m.create(1, "nards")
    clock.t += ROOM_IDLE_TTL + 1
    assert m.current(1) is None
    assert room.code not in m.rooms


def test_joining_another_room_leaves_old_one():
    m, _ = mgr()
    a = m.create(1, "lg")
    b = m.create(2, "lg")
    m.join(1, b.code)
    assert a.code not in m.rooms
    assert b.players == [2, 1]
