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

    def test_queue_and_any_member_playback(self):
        rooms.act(self.backend, 2, {"action": "join", "room_id": self.room_id})
        queued = rooms.act(self.backend, 2, {
            "action": "enqueue", "room_id": self.room_id, "track_id": "trackA"
        })
        self.assertEqual(queued["queued"]["title"], "Track A")
        playing = rooms.act(self.backend, 2, {"action": "play", "room_id": self.room_id})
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


    def test_external_links_start_playing_immediately(self):
        cases = [
            ("https://youtu.be/abc123", "youtube"),
            ("https://soundcloud.com/artist/track", "soundcloud"),
        ]
        for url, provider in cases:
            with patch.object(rooms.time, "time", return_value=500.0):
                result = rooms.act(self.backend, 1, {
                    "action": "send_link", "room_id": self.room_id, "url": url,
                })
            self.assertEqual(result["message"]["provider"], provider)
            self.assertEqual(result["room"]["chat"][-1]["url"], url)
            self.assertTrue(result["room"]["playing"])
            self.assertEqual(result["room"]["current_external"]["url"], url)
            self.assertTrue(result["room"]["current_external"]["play_id"])
        # A member who joins later catches up from the server clock.
        rooms.act(self.backend, 2, {"action": "join", "room_id": self.room_id})
        with patch.object(rooms.time, "time", return_value=512.0):
            late = rooms.act(self.backend, 2, {"action": "state", "room_id": self.room_id})
        self.assertTrue(late["room"]["playing"])
        self.assertEqual(late["room"]["position_ms"], 12000)

    def test_external_links_reject_untrusted_urls(self):
        for url in ("http://youtube.com/watch?v=abc", "https://youtube.com.evil.test/x",
                    "javascript:alert(1)", "https://example.com/song"):
            with self.assertRaises(RuleError):
                rooms.act(self.backend, 1, {
                    "action": "send_link", "room_id": self.room_id, "url": url,
                })

    def test_any_member_controls_external_playback(self):
        rooms.act(self.backend, 2, {"action": "join", "room_id": self.room_id})
        rooms.act(self.backend, 2, {
            "action": "send_link", "room_id": self.room_id,
            "url": "https://www.youtube.com/watch?v=abc123", "title": "Shared song",
        })
        paused = rooms.act(self.backend, 2, {"action": "pause_external", "room_id": self.room_id})
        self.assertFalse(paused["room"]["playing"])
        resumed = rooms.act(self.backend, 1, {"action": "resume_external", "room_id": self.room_id})
        self.assertTrue(resumed["room"]["playing"])
        self.assertEqual(resumed["room"]["current_external"]["title"], "Shared song")
        self.assertIsNone(resumed["room"]["current_track"])

    def test_external_ended_is_idempotent_and_advances_queue(self):
        first = rooms.act(self.backend, 1, {
            "action": "send_link", "room_id": self.room_id, "url": "https://youtu.be/aaa111"})
        play_id = first["room"]["current_external"]["play_id"]
        self.backend.data["music_rooms"]["rooms"][self.room_id]["external_queue"].append(
            {"queue_id": "q1", "provider": "youtube", "url": "https://youtu.be/bbb222", "title": "B"})
        once = rooms.act(self.backend, 1, {"action": "external_ended", "room_id": self.room_id, "play_id": play_id})
        self.assertEqual(once["room"]["current_external"]["url"], "https://youtu.be/bbb222")
        twice = rooms.act(self.backend, 1, {"action": "external_ended", "room_id": self.room_id, "play_id": play_id})
        self.assertEqual(twice["room"]["current_external"]["url"], "https://youtu.be/bbb222")
        last = rooms.act(self.backend, 1, {
            "action": "external_ended", "room_id": self.room_id,
            "play_id": twice["room"]["current_external"]["play_id"]})
        self.assertFalse(last["room"]["playing"])

    def test_track_ended_report_only_advances_once(self):
        for track in ("trackA", "trackB"):
            rooms.act(self.backend, 1, {"action": "enqueue", "room_id": self.room_id, "track_id": track})
        rooms.act(self.backend, 1, {"action": "play", "room_id": self.room_id})
        rooms.act(self.backend, 2, {"action": "join", "room_id": self.room_id})
        for uid in (1, 2):
            state = rooms.act(self.backend, uid, {
                "action": "next", "room_id": self.room_id, "ended_track_id": "trackA"})
        self.assertEqual(state["room"]["current_track"]["track_id"], "trackB")
        self.assertEqual(state["room"]["queue"], [])

    def test_music_links_work_in_private_chats(self):
        private_room = rooms.act(self.backend, 1, {"action": "create", "conv_id": "dm1"})["room"]["id"]
        result = rooms.act(self.backend, 1, {
            "action": "send_link", "room_id": private_room, "url": "https://youtu.be/abc123"})
        self.assertTrue(result["room"]["playing"])


if __name__ == "__main__":
    unittest.main()
