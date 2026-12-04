"""Security and state-transition tests for shared Kumar Music rooms."""
import unittest
from unittest.mock import patch

import kumar_music_rooms as rooms
from kumar_gameplay import RuleError


class FakeBackend:
    def __init__(self):
        self.data = {
            "social": {"messenger": {
                "conversations": {
                    "group1": {"id": "group1", "type": "group", "title": "Test group"},
                    "dm1": {"id": "dm1", "type": "dm", "title": "Private"},
                },
                "members": {
                    "group1": {"1": {"left": False}, "2": {"left": False}, "3": {"left": False}},
                    "dm1": {"1": {"left": False}, "2": {"left": False}},
                },
            }},
            "music": {"tracks": [
                {"id": "trackA", "title": "Track A", "by": "DJ", "file": "a.mp3"},
                {"id": "trackB", "title": "Track B", "by": "DJ", "file": "b.mp3"},
            ]},
        }

    def get_global_data(self):
        return self.data


class MusicRoomTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.room_id = rooms.act(self.backend, 1, {
            "action": "create", "conv_id": "group1", "title": "Night Drive"
        })["room"]["id"]

    def test_chat_participants_open_the_same_room(self):
        opened = rooms.act(self.backend, 2, {"action": "create", "conv_id": "group1"})
        self.assertEqual(opened["room"]["id"], self.room_id)
        self.assertIn(2, opened["room"]["members"])

    def test_only_chat_members_can_join(self):
        with self.assertRaises(RuleError):
            rooms.act(self.backend, 99, {"action": "join", "room_id": self.room_id})

    def test_queue_and_host_only_playback(self):
        rooms.act(self.backend, 2, {"action": "join", "room_id": self.room_id})
        queued = rooms.act(self.backend, 2, {
            "action": "enqueue", "room_id": self.room_id, "track_id": "trackA"
        })
        self.assertEqual(queued["queued"]["title"], "Track A")
        with self.assertRaises(RuleError):
            rooms.act(self.backend, 2, {"action": "play", "room_id": self.room_id})
        playing = rooms.act(self.backend, 1, {"action": "play", "room_id": self.room_id})
        self.assertTrue(playing["room"]["playing"])
        self.assertEqual(playing["room"]["current_track"]["track_id"], "trackA")

    def test_playback_position_uses_server_clock_and_seek(self):
        rooms.act(self.backend, 1, {"action": "enqueue", "room_id": self.room_id, "track_id": "trackA"})
        with patch.object(rooms.time, "time", return_value=1000.0):
            rooms.act(self.backend, 1, {"action": "play", "room_id": self.room_id})
        with patch.object(rooms.time, "time", return_value=1007.5):
            state = rooms.act(self.backend, 1, {"action": "state", "room_id": self.room_id})
            self.assertEqual(state["room"]["position_ms"], 7500)
            seek = rooms.act(self.backend, 1, {
                "action": "seek", "room_id": self.room_id, "position_ms": 12000
            })
            self.assertEqual(seek["room"]["position_ms"], 12000)
            paused = rooms.act(self.backend, 1, {"action": "pause", "room_id": self.room_id})
            self.assertFalse(paused["room"]["playing"])
            self.assertEqual(paused["room"]["position_ms"], 12000)

    def test_leave_transfers_host_and_last_member_closes_room(self):
        rooms.act(self.backend, 2, {"action": "join", "room_id": self.room_id})
        rooms.act(self.backend, 1, {"action": "leave", "room_id": self.room_id})
        state = rooms.act(self.backend, 2, {"action": "state", "room_id": self.room_id})
        self.assertTrue(state["room"]["is_host"])
        rooms.act(self.backend, 2, {"action": "leave", "room_id": self.room_id})
        with self.assertRaises(RuleError):
            rooms.act(self.backend, 2, {"action": "state", "room_id": self.room_id})

    def test_removed_host_is_pruned_and_host_role_transfers(self):
        rooms.act(self.backend, 2, {"action": "join", "room_id": self.room_id})
        self.backend.data["social"]["messenger"]["members"]["group1"]["1"]["left"] = True
        state = rooms.act(self.backend, 2, {"action": "state", "room_id": self.room_id})
        self.assertEqual(state["room"]["members"], [2])
        self.assertTrue(state["room"]["is_host"])
        self.assertEqual(state["room"]["owner"], 2)

    def test_music_fragment_is_blocked_in_private_chats_to_preserve_e2ee(self):
        private_room = rooms.act(self.backend, 1, {
            "action": "create", "conv_id": "dm1", "title": "Private listening"
        })["room"]["id"]
        with self.assertRaises(RuleError):
            rooms.act(self.backend, 1, {
                "action": "share_fragment", "room_id": private_room,
                "track_id": "trackA", "start_ms": 0, "duration_ms": 5000,
            })


if __name__ == "__main__":
    unittest.main()
