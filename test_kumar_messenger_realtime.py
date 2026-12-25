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


if __name__ == "__main__":
    unittest.main()


class FakeCommunityBackend:
    def __init__(self):
        self.data = {"social": {}}
        self.users = {}

    def get_global_data(self):
        return self.data

    def get_user_economy(self, uid):
        return self.users.setdefault(str(int(uid)), {})

    def is_admin(self, _uid):
        return False


class MessengerCommunityTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeCommunityBackend()
        self.can_social = patch.object(kumar_messenger, "can_social", return_value=True)
        self.can_social.start()
        self.addCleanup(self.can_social.stop)

    def test_create_and_list_public_community(self):
        with patch.object(kumar_messenger, "public_user", return_value={"id": 1, "name": "Founder"}):
            created = kumar_messenger.KumarMessenger(self.backend).act(1, {
                "action": "create_community", "title": "Kumar Creators",
                "description": "Общение разработчиков",
            })
            cid = created["conversation"]["id"]
            self.assertTrue(created["conversation"]["is_community"])
            self.assertEqual(created["conversation"]["description"], "Общение разработчиков")
            listed = kumar_messenger.KumarMessenger(self.backend).view(1, {
                "section": "communities", "q": "creators",
            })
        self.assertEqual(len(listed["communities"]), 1)
        self.assertEqual(listed["communities"][0]["id"], cid)
        self.assertTrue(listed["communities"][0]["joined"])

    def test_public_community_join_is_member_scoped_and_idempotent(self):
        with patch.object(kumar_messenger, "public_user", return_value={"id": 1, "name": "Founder"}):
            created = kumar_messenger.create_community(self.backend, 1, "Open Group", "For everyone")
            cid = created["id"]
            with patch.object(kumar_messenger, "is_blocked", return_value=False):
                joined = kumar_messenger.KumarMessenger(self.backend).act(
                    2, {"action": "join_community", "conv_id": cid}
                )
                repeated = kumar_messenger.KumarMessenger(self.backend).act(
                    2, {"action": "join_community", "conv_id": cid}
                )
        self.assertTrue(joined["joined"])
        self.assertFalse(joined["already_joined"])
        self.assertTrue(repeated["already_joined"])
        self.assertIn(cid, kumar_messenger.root(self.backend)["user_index"]["2"])
        self.assertEqual(joined["conversation"]["members_count"], 2)

    def test_private_group_is_not_discoverable_or_joinable_as_community(self):
        private_group = kumar_messenger.create_group(self.backend, 1, "Private", [])
        cid = private_group["id"]
        listed = kumar_messenger.list_communities(self.backend, 2)
        self.assertEqual(listed["communities"], [])
        with self.assertRaises(kumar_messenger.RuleError):
            kumar_messenger.join_community(self.backend, 2, cid)
