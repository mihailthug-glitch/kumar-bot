"""Realtime invalidation coverage for mutating Kumar Messenger actions."""
import unittest
from unittest.mock import patch

import kumar_messenger


class FakeBackend:
    def __init__(self):
        self.data = {
            "social": {
                "messenger": {
                    "conversations": {"group-1": {"id": "group-1", "type": "group"}},
                    "members": {"group-1": {"1": {"role": "owner", "left": False}}},
                    "messages": {
                        "group-1": [
                            {"id": "text-1", "conv_id": "group-1", "author": 1,
                             "type": "text", "text": "before", "reactions": {},
                             "created": 1, "deleted": False, "pinned": False},
                            {"id": "poll-1", "conv_id": "group-1", "author": 1,
                             "type": "poll", "text": "Choose", "poll": {
                                 "question": "Choose", "options": ["A", "B"], "votes": {}
                             }, "reactions": {}, "created": 2, "deleted": False,
                             "pinned": False},
                        ]
                    },
                    "user_index": {"1": ["group-1"]},
                }
            }
        }

    def get_global_data(self):
        return self.data


class MessengerRealtimeTests(unittest.TestCase):
    def test_conversation_preferences_are_member_scoped_and_realtime(self):
        backend = FakeBackend()
        events = []
        previous_sink = kumar_messenger.EVENT_SINK
        kumar_messenger.EVENT_SINK = lambda _backend, cid, event: events.append((cid, event))
        self.addCleanup(setattr, kumar_messenger, "EVENT_SINK", previous_sink)

        kumar_messenger.pin_conversation(backend, 1, "group-1", True)
        kumar_messenger.favorite_conversation(backend, 1, "group-1", True)
        kumar_messenger.archive_conv(backend, 1, "group-1", True)

        info = kumar_messenger.root(backend)["members"]["group-1"]["1"]
        self.assertTrue(info["pinned"])
        self.assertTrue(info["favorite"])
        self.assertTrue(info["archived"])
        self.assertEqual(len(events), 3)
        self.assertTrue(all(event.get("t") == "conversation" for _cid, event in events))

    def test_notification_settings_are_member_scoped_and_synced(self):
        backend = FakeBackend()
        events = []
        previous_sink = kumar_messenger.EVENT_SINK
        kumar_messenger.EVENT_SINK = lambda _backend, cid, event: events.append((cid, event))
        self.addCleanup(setattr, kumar_messenger, "EVENT_SINK", previous_sink)

        result = kumar_messenger.set_notification_settings(
            backend, 1, "group-1", mode="mentions", sound=False, preview=False
        )
        info = kumar_messenger.root(backend)["members"]["group-1"]["1"]
        self.assertEqual(result["notification_mode"], "mentions")
        self.assertFalse(info["muted"])
        self.assertFalse(info["notification_sound"])
        self.assertFalse(info["notification_preview"])
        self.assertEqual(events[-1][1]["t"], "conversation")

        muted = kumar_messenger.set_notification_settings(
            backend, 1, "group-1", mode="none", sound=False, preview=False
        )
        self.assertTrue(muted["muted"])
        self.assertTrue(info["muted"])

    def test_mentions_mode_matches_exact_username(self):
        backend = FakeBackend()
        with patch.object(kumar_messenger, "public_user",
                          return_value={"username": "misha"}):
            self.assertTrue(kumar_messenger._message_mentions_user(backend, 1, "Привет, @misha!"))
            self.assertFalse(kumar_messenger._message_mentions_user(backend, 1, "Привет, @mishap!"))
            self.assertFalse(kumar_messenger._message_mentions_user(backend, 1, "Привет без тега"))

    def test_message_mutations_publish_invalidation(self):
        backend = FakeBackend()
        events = []
        previous_sink = kumar_messenger.EVENT_SINK
        kumar_messenger.EVENT_SINK = lambda _backend, cid, event: events.append((cid, event))
        self.addCleanup(setattr, kumar_messenger, "EVENT_SINK", previous_sink)

        with patch.object(kumar_messenger, "_pack_message",
                          side_effect=lambda _b, msg, _viewer, *_args: {"id": msg["id"]}):
            kumar_messenger.edit_message(backend, 1, "group-1", "text-1", "after")
            kumar_messenger.react_message(backend, 1, "group-1", "text-1", "🔥")
            kumar_messenger.pin_message(backend, 1, "group-1", "text-1", True)
            kumar_messenger.vote_poll(backend, 1, "group-1", "poll-1", 1)
            kumar_messenger.delete_message(backend, 1, "group-1", "text-1")

        reasons = [event.get("reason") for cid, event in events]
        self.assertEqual(
            reasons,
            ["message_edit", "message_reaction", "message_pin", "poll_vote", "message_delete"],
        )
        self.assertTrue(all(cid == "group-1" for cid, _event in events))
        self.assertTrue(all(event.get("t") == "invalidate" for _cid, event in events))


if __name__ == "__main__":
    unittest.main()
