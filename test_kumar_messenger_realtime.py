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

    def get_user_economy(self, uid):
        users = self.data.setdefault("users", {})
        return users.setdefault(str(int(uid)), {})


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

    def test_multiple_messages_can_be_pinned_and_listed(self):
        backend = FakeBackend()
        with patch.object(kumar_messenger, "_pack_message",
                          side_effect=lambda _b, msg, _viewer, *_args: {
                              "id": msg["id"], "created": msg["created"]
                          }):
            kumar_messenger.pin_message(backend, 1, "group-1", "text-1", True)
            kumar_messenger.pin_message(backend, 1, "group-1", "poll-1", True)
            result = kumar_messenger.KumarMessenger(backend).view(
                1, {"section": "pinned", "conv_id": "group-1"}
            )
            self.assertEqual(result["total"], 2)
            self.assertEqual({item["id"] for item in result["messages"]}, {"text-1", "poll-1"})

            kumar_messenger.pin_message(backend, 1, "group-1", "text-1", False)
            result = kumar_messenger.KumarMessenger(backend).view(
                1, {"section": "pinned", "conv_id": "group-1"}
            )
            self.assertEqual([item["id"] for item in result["messages"]], ["poll-1"])

    def test_get_messages_can_load_a_page_around_a_pinned_message(self):
        backend = FakeBackend()
        with patch.object(kumar_messenger, "_pack_message",
                          side_effect=lambda _b, msg, _viewer, *_args: {"id": msg["id"]}):
            result = kumar_messenger.get_messages(
                backend, 1, "group-1", around_id="poll-1", limit=2
            )
        self.assertEqual([item["id"] for item in result["messages"]], ["text-1", "poll-1"])

    def test_muting_individual_group_sender_is_member_scoped_and_realtime(self):
        backend = FakeBackend()
        members = kumar_messenger.root(backend)["members"]["group-1"]
        members["2"] = {"role": "member", "left": False}
        events = []
        previous_sink = kumar_messenger.EVENT_SINK
        kumar_messenger.EVENT_SINK = lambda _backend, cid, event: events.append((cid, event))
        self.addCleanup(setattr, kumar_messenger, "EVENT_SINK", previous_sink)

        result = kumar_messenger.set_sender_mute(backend, 1, "group-1", 2, True)
        self.assertTrue(result["muted"])
        self.assertEqual(members["1"]["muted_senders"], ["2"])
        self.assertEqual(events[-1][1]["t"], "conversation")

        kumar_messenger.set_sender_mute(backend, 1, "group-1", 2, False)
        self.assertEqual(members["1"]["muted_senders"], [])
        with self.assertRaises(kumar_messenger.RuleError):
            kumar_messenger.set_sender_mute(backend, 1, "group-1", 1, True)

    def test_owner_can_promote_demote_and_remove_group_members(self):
        backend = FakeBackend()
        members = kumar_messenger.root(backend)["members"]["group-1"]
        members["2"] = {"role": "member", "left": False}
        members["3"] = {"role": "admin", "left": False}
        kumar_messenger.root(backend)["user_index"].update({"2": ["group-1"], "3": ["group-1"]})

        promoted = kumar_messenger.manage_group_member(backend, 1, "group-1", 2, "promote")
        self.assertEqual(promoted["role"], "admin")
        demoted = kumar_messenger.manage_group_member(backend, 1, "group-1", 3, "demote")
        self.assertEqual(demoted["role"], "member")
        removed = kumar_messenger.manage_group_member(backend, 1, "group-1", 2, "remove")
        self.assertEqual(removed["operation"], "remove")
        self.assertTrue(members["2"]["left"])
        self.assertNotIn("group-1", kumar_messenger.root(backend)["user_index"]["2"])

    def test_admin_cannot_promote_or_remove_other_admins(self):
        backend = FakeBackend()
        members = kumar_messenger.root(backend)["members"]["group-1"]
        members["1"]["role"] = "admin"
        members["2"] = {"role": "admin", "left": False}
        with self.assertRaises(kumar_messenger.RuleError):
            kumar_messenger.manage_group_member(backend, 1, "group-1", 2, "remove")
        with self.assertRaises(kumar_messenger.RuleError):
            kumar_messenger.manage_group_member(backend, 1, "group-1", 2, "promote")

    def test_group_owner_cannot_be_removed_or_demoted(self):
        backend = FakeBackend()
        with self.assertRaises(kumar_messenger.RuleError):
            kumar_messenger.manage_group_member(backend, 1, "group-1", 1, "remove")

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


    def test_e2ee_payload_is_accepted_only_for_direct_messages(self):
        backend = FakeBackend()
        root = kumar_messenger.root(backend)
        root["conversations"]["dm-1"] = {"id": "dm-1", "type": "dm"}
        root["members"]["dm-1"] = {
            "1": {"role": "member", "left": False},
            "2": {"role": "member", "left": False},
        }
        root["messages"]["dm-1"] = []
        root["user_index"]["1"].append("dm-1")
        envelope = "e2e1:" + __import__("base64").b64encode(b"n" * 12 + b"t" * 16).decode("ascii")

        with patch.object(kumar_messenger, "can_social", return_value=True), \
             patch.object(kumar_messenger, "_rate_check"), \
             patch.object(kumar_messenger, "_pack_message", side_effect=lambda _b, msg, *_a: {"id": msg["id"]}):
            result = kumar_messenger.send_message(
                backend, 1, "dm-1",
                {"type": "e2e", "text": envelope, "idempotency_key": "e2ee-test"},
            )
        self.assertTrue(result["ok"])
        self.assertEqual(root["messages"]["dm-1"][-1]["type"], "e2e")
        self.assertEqual(root["messages"]["dm-1"][-1]["text"], envelope)

        with self.assertRaises(kumar_messenger.RuleError):
            kumar_messenger.send_message(
                backend, 1, "group-1",
                {"type": "e2e", "text": envelope, "idempotency_key": "e2ee-group"},
            )

    def test_dm_rejects_plaintext_after_an_e2ee_key_is_published(self):
        backend = FakeBackend()
        root = kumar_messenger.root(backend)
        root["conversations"]["dm-1"] = {"id": "dm-1", "type": "dm"}
        root["members"]["dm-1"] = {
            "1": {"role": "member", "left": False},
            "2": {"role": "member", "left": False},
        }
        root["messages"]["dm-1"] = []
        backend.get_user_economy(1)["e2ee_pub"] = {"key": "published-public-key"}

        with patch.object(kumar_messenger, "can_social", return_value=True), \
             patch.object(kumar_messenger, "_rate_check"):
            with self.assertRaisesRegex(kumar_messenger.RuleError, "сквозное шифрование"):
                kumar_messenger.send_message(
                    backend, 2, "dm-1",
                    {"type": "text", "text": "plain text from an old client"},
                )

    def test_e2ee_payload_rejects_malformed_ciphertext(self):
        backend = FakeBackend()
        root = kumar_messenger.root(backend)
        root["conversations"]["dm-1"] = {"id": "dm-1", "type": "dm"}
        root["members"]["dm-1"] = {
            "1": {"role": "member", "left": False},
            "2": {"role": "member", "left": False},
        }
        root["messages"]["dm-1"] = []
        with patch.object(kumar_messenger, "can_social", return_value=True), \
             patch.object(kumar_messenger, "_rate_check"):
            with self.assertRaises(kumar_messenger.RuleError):
                kumar_messenger.send_message(
                    backend, 1, "dm-1",
                    {"type": "e2e", "text": "e2e1:not-base64"},
                )

    def test_server_search_never_indexes_e2ee_ciphertext(self):
        backend = FakeBackend()
        root = kumar_messenger.root(backend)
        root["messages"]["group-1"].append({
            "id": "secret-1", "conv_id": "group-1", "author": 1,
            "type": "e2e", "text": "e2e1:c2VjcmV0LXRleHQ=", "created": 3,
            "deleted": False, "pinned": False,
        })
        result = kumar_messenger.search_messages(backend, 1, "c2VjcmV0")
        self.assertEqual(result["total"], 0)


if __name__ == "__main__":
    unittest.main()
