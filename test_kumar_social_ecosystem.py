"""Integration smoke tests for Kumar Social ecosystem (stages 2–9).

Run: python -m pytest test_kumar_social_ecosystem.py -q
or:  python test_kumar_social_ecosystem.py
"""
from __future__ import annotations

import time
import unittest


import base64
import sys
import types

# --- Заглушки внешних модулей репозитория: нужны только когда тесты запускают вне полного проекта ---
def _install_stubs() -> None:
    try:
        import kumar_gameplay  # noqa: F401
        import kumar_social  # noqa: F401
        return
    except ImportError:
        pass
    gp = types.ModuleType("kumar_gameplay")

    class RuleError(Exception):
        pass

    gp.RuleError = RuleError
    sys.modules["kumar_gameplay"] = gp

    ks = types.ModuleType("kumar_social")
    ks.ANON_COST = 1000
    ks.text = lambda v, n=500: " ".join(str(v or "").split())[:n]

    class Kumreddit:
        def __init__(self, B):
            self.B = B
            self.data = B.get_global_data()["kumreddit"]
            self.now = time.time()

        def seed(self):
            for k, v in (("posts", []), ("following", {}), ("interactions", {}), ("activity", {}), ("reports", [])):
                self.data.setdefault(k, v)

        def account(self, key):
            return {}

        def throttle(self, uid, kind, secs):
            return self.data["activity"].setdefault(f"p:{uid}", {})

        def trim(self):
            pass

        def mentions(self, *a, **k):
            pass

        def act(self, uid, action, body):
            if action == "follow":
                lst = self.data["following"].setdefault(f"p:{uid}", [])
                t = body["target"]
                if body.get("enabled", True):
                    if t not in lst:
                        lst.append(t)
                elif t in lst:
                    lst.remove(t)
            return {}

    ks.Kumreddit = Kumreddit
    sys.modules["kumar_social"] = ks

    fun = types.ModuleType("kumar_fun")
    fun.image_data = lambda raw: ("image/png", str(raw))
    sys.modules["kumar_fun"] = fun
    aud = types.ModuleType("kumar_os_audit")
    aud.LOG = []
    aud.audit = lambda B, **kw: aud.LOG.append(kw)
    aud.list_audit = lambda B, **kw: list(aud.LOG)
    aud.audit_count = lambda B: len(aud.LOG)
    sys.modules["kumar_os_audit"] = aud


_install_stubs()

# 1x1 PNG
PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


class FakeB:
    def __init__(self):
        self._g = {
            "economy": {},
            "kumreddit": {
                "following": {},
                "virtual": {},
                "posts": [],
                "reports": [],
                "outbox": [],
                "interactions": {},
                "activity": {},
                "statuses": {},
                "vote_budget": {},
                "notification_keys": {},
            },
            "social": {},
            "inbox": {},
            "donations": {"users": {}, "payments": []},
        }

    def get_global_data(self):
        return self._g

    def get_user_economy(self, uid, name=None):
        return self._g["economy"].setdefault(
            str(int(uid)),
            {
                "balance": 100000,
                "authority": 5000,
                "nickname": f"User{uid}",
                "role": "user",
                "created_ts": time.time(),
                "last_active_ts": time.time(),
                "privacy": {
                    "profile_public": True,
                    "allow_messages": True,
                    "allow_friend_requests": True,
                    "personalized_recs": True,
                },
                "social_bio": "",
                "os_username": f"user{uid}",
                "followers_count": 0,
                "friends_count": 0,
                "posts_count": 0,
            },
        )

    def is_admin(self, uid):
        return int(uid) == 1

    def is_owner(self, uid):
        return int(uid) == 1

    def now_local(self):
        from datetime import datetime, timezone

        return datetime.now(timezone.utc)

    def get_title(self, auth):
        return "Житель"

    def get_clan(self, cid):
        return None


class SocialEcosystemTests(unittest.TestCase):
    def setUp(self):
        self.B = FakeB()
        for i in range(1, 6):
            self.B.get_user_economy(i)

    def test_identity_username_and_profile(self):
        from kumar_identity import (
            ensure_social_profile,
            public_user,
            set_username,
            update_profile_fields,
            find_by_username,
        )

        e = self.B.get_user_economy(2)
        ensure_social_profile(e, 2)
        ok, msg = set_username(self.B, 2, "rayon_boss")
        self.assertTrue(ok, msg)
        self.assertEqual(find_by_username(self.B, "rayon_boss"), 2)
        ok, msg, card = update_profile_fields(self.B, 2, bio="Живу на районе")
        self.assertTrue(ok)
        self.assertIn("районе", card.get("bio", ""))
        card = public_user(self.B, 2, viewer_id=1)
        self.assertEqual(card.get("username"), "rayon_boss")
        self.assertFalse(card.get("hidden"))

    def test_graph_friends_block(self):
        from kumar_graph import (
            follow,
            send_friend_request,
            accept_friend_request,
            is_friend,
            block_user,
            is_blocked,
            is_following,
            social_root,
        )

        follow(self.B, 2, 3, True)
        self.assertTrue(is_following(self.B, 2, 3))
        r = send_friend_request(self.B, 2, 3)
        self.assertEqual(r["status"], "pending")
        rid = r["request_id"]
        accept_friend_request(self.B, 3, rid)
        self.assertTrue(is_friend(self.B, 2, 3))
        block_user(self.B, 2, 3, True)
        self.assertTrue(is_blocked(self.B, 2, 3))
        self.assertFalse(is_friend(self.B, 2, 3))
        self.assertFalse(is_following(self.B, 2, 3))

    def test_feed_create_react_save(self):
        from kumar_feed import create_post, get_feed, react, save_post, list_saved, delete_post

        p = create_post(self.B, 2, {"text": "Интеграционный пост ленты", "title": "Test"})
        self.assertTrue(p.get("id"))
        feed = get_feed(self.B, 2, mode="for_you", limit=10)
        self.assertTrue(any(x["id"] == p["id"] for x in feed["posts"]))
        react(self.B, 3, p["id"], "fire", True)
        save_post(self.B, 3, p["id"], True)
        saved = list_saved(self.B, 3)
        self.assertTrue(any(x["id"] == p["id"] for x in saved["posts"]))
        delete_post(self.B, 2, p["id"])

    def test_messenger_dm_idempotent(self):
        from kumar_messenger import open_dm, send_message, get_messages, list_conversations

        conv = open_dm(self.B, 2, 4)
        cid = conv["id"]
        r1 = send_message(self.B, 2, cid, {"text": "ping", "idempotency_key": "k1"})
        r2 = send_message(self.B, 2, cid, {"text": "ping", "idempotency_key": "k1"})
        self.assertTrue(r2.get("duplicate"))
        send_message(self.B, 4, cid, {"text": "pong"})
        msgs = get_messages(self.B, 2, cid)
        self.assertEqual(len(msgs["messages"]), 2)
        lst = list_conversations(self.B, 2)
        self.assertTrue(lst["conversations"])

    def test_communities_and_discover(self):
        from kumar_communities import create_community, join_community, list_communities, discover

        c = create_community(self.B, 2, {"title": "Тест Район", "slug": "test_rayon"})
        cid = c["id"]
        join_community(self.B, 3, cid)
        mine = list_communities(self.B, 2, section="mine")
        self.assertTrue(any(x["id"] == cid for x in mine["communities"]))
        d = discover(self.B, 2, {"section": "search", "q": "user3"})
        self.assertTrue(d.get("users") is not None)

    def test_moments_ttl_fields(self):
        from kumar_moments import create_story, list_feed, view_story, delete_story

        st = create_story(self.B, 2, {"type": "text", "text": "story test", "privacy": "public"})
        self.assertGreater(st["expires_ts"], st["created_ts"])
        feed = list_feed(self.B, 3)
        self.assertTrue(feed.get("groups") is not None)
        view_story(self.B, 3, st["id"])
        delete_story(self.B, 2, st["id"])

    def test_reputation_caps(self):
        from kumar_reputation import grant_xp, snapshot

        r = grant_xp(self.B, 2, "post_create")
        self.assertGreater(r["granted"], 0)
        r2 = grant_xp(self.B, 2, "post_create")
        self.assertEqual(r2["granted"], 0)  # cooldown
        snap = snapshot(self.B, 2)
        self.assertGreaterEqual(snap["level"], 1)
        self.assertTrue(any(a["id"] == "first_post" and a["unlocked"] for a in snap["achievements"]))

    def test_admin_social_overview(self):
        from kumar_admin_hub import social_overview, social_reports
        from kumar_feed import create_post

        create_post(self.B, 2, {"text": "for admin stats"})
        ov = social_overview(self.B, 1)
        self.assertGreaterEqual(ov["users"], 5)
        self.assertGreaterEqual(ov["posts"], 1)
        rep = social_reports(self.B, 1)
        self.assertIn("reports", rep)

    def test_roles_can_social(self):
        from kumar_os_roles import can_social

        self.assertTrue(can_social(2, "post_create", econ=self.B.get_user_economy(2), app=self.B))
        self.assertTrue(can_social(1, "moderate_post", econ=self.B.get_user_economy(1), app=self.B))
        self.assertFalse(can_social(2, "platform_ban", econ=self.B.get_user_economy(2), app=self.B))





class SocialHardeningTests(unittest.TestCase):
    """Регрессии по найденным багам и безопасности."""

    def setUp(self):
        self.B = FakeB()
        for i in range(1, 8):
            self.B.get_user_economy(i)

    # ---- media / identity ----
    def test_media_validation(self):
        from kumar_gameplay import RuleError
        from kumar_social_util import validate_image

        ok = validate_image({"mime": "image/png", "data": PNG_B64})
        self.assertEqual(ok["mime"], "image/png")
        with self.assertRaises(RuleError):
            validate_image({"mime": "image/svg+xml", "data": PNG_B64})       # SVG запрещён
        with self.assertRaises(RuleError):
            validate_image({"mime": "image/png", "data": "!!!not base64!!!"})
        with self.assertRaises(RuleError):
            validate_image({"mime": "image/jpeg", "data": PNG_B64})          # magic bytes не совпали
        with self.assertRaises(RuleError):
            validate_image({"mime": "image/png", "data": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 200_000).decode()})

    def test_identity_hardening(self):
        from kumar_identity import update_profile_fields, set_username, public_user

        ok, msg, _ = update_profile_fields(self.B, 2, avatar={"mime": "image/svg+xml", "data": PNG_B64})
        self.assertFalse(ok)
        ok, _, card = update_profile_fields(self.B, 2, avatar={"mime": "image/png", "data": PNG_B64})
        self.assertTrue(ok)
        self.assertEqual(card["avatar_photo"]["mime"], "image/png")
        self.assertFalse(set_username(self.B, 2, "admin")[0])
        ok, _, _ = update_profile_fields(self.B, 2, custom_title="ADMIN")
        self.assertFalse(ok)
        ok, _, card = update_profile_fields(self.B, 2, interests=["Music", "music", "#Games"])
        self.assertEqual(card["interests"], ["music", "games"])

    def test_profile_complete_xp_actually_granted(self):
        from kumar_identity import update_profile_fields
        from kumar_reputation import snapshot

        update_profile_fields(self.B, 2, bio="hi", username="complete_me")
        update_profile_fields(self.B, 2, avatar={"mime": "image/png", "data": PNG_B64})
        snap = snapshot(self.B, 2)
        self.assertTrue(any(a["id"] == "profile_pro" and a["unlocked"] for a in snap["achievements"]))

    # ---- roles ----
    def test_moderator_and_ban(self):
        from kumar_os_roles import can_social, has_permission, resolve_os_role
        from kumar_admin_hub import social_ban_user, social_unban_user, social_set_moderator, AdminError

        OWNER = 8647510533
        self.B.get_user_economy(OWNER)
        self.B.is_admin = lambda u: int(u) in (1, OWNER)
        self.B.is_owner = lambda u: int(u) == OWNER
        social_set_moderator(self.B, OWNER, 3, True)
        e3 = self.B.get_user_economy(3)
        self.assertEqual(resolve_os_role(3, e3, self.B), "moderator")
        self.assertTrue(can_social(3, "hide_post", econ=e3, app=self.B))
        self.assertFalse(can_social(3, "platform_ban", econ=e3, app=self.B))
        self.assertFalse(has_permission(3, e3, "users_manage", self.B))
        with self.assertRaises(AdminError):
            social_set_moderator(self.B, 1, 4, True)          # обычный админ роли не раздаёт
        social_ban_user(self.B, OWNER, 5, hours=1, reason="spam")
        e5 = self.B.get_user_economy(5)
        self.assertFalse(can_social(5, "post_create", econ=e5, app=self.B))
        with self.assertRaises(AdminError):
            social_ban_user(self.B, OWNER, 1)                  # админа банить нельзя
        social_unban_user(self.B, OWNER, 5)
        self.assertTrue(can_social(5, "post_create", econ=e5, app=self.B))

    # ---- graph ----
    def test_follow_xp_not_farmable_and_private_profile(self):
        from kumar_gameplay import RuleError
        from kumar_graph import follow
        from kumar_reputation import social_stats

        for _ in range(4):
            follow(self.B, 2, 3, True)
            follow(self.B, 2, 3, False)
        xp_log = social_stats(self.B.get_user_economy(3))["xp_log"]
        self.assertEqual(sum(1 for x in xp_log if x["action"] == "follow_gained"), 1)
        self.B.get_user_economy(4)["privacy"]["profile_public"] = False
        with self.assertRaises(RuleError):
            follow(self.B, 2, 4, True)

    # ---- feed ----
    def test_feed_blocks_private_and_pagination(self):
        from kumar_feed import create_post, get_feed, react, delete_post, KumarFeed
        from kumar_graph import block_user

        ids = []
        for i in range(8):
            ids.append(create_post(self.B, 2, {"text": f"post number {i}"})["id"])
            self.B.get_global_data()["kumreddit"]["activity"]["p:2"] = {}  # сброс throttle заглушки
        seen, cursor = [], None
        for _ in range(10):
            page = get_feed(self.B, 3, mode="for_you", cursor=cursor, limit=3)
            seen += [p["id"] for p in page["posts"]]
            cursor = page["next_cursor"]
            if not cursor:
                break
        self.assertEqual(sorted(seen), sorted(ids))          # без дублей и пропусков
        self.assertEqual(len(seen), len(set(seen)))
        # удалённый курсорный пост не перезапускает ленту
        page = get_feed(self.B, 3, mode="mixed", limit=3)
        delete_post(self.B, 2, page["posts"][-1]["id"])
        nxt = get_feed(self.B, 3, mode="mixed", cursor=page["next_cursor"], limit=3)
        self.assertFalse({p["id"] for p in nxt["posts"]} & {p["id"] for p in page["posts"]})
        # блок
        block_user(self.B, 3, 2, True)
        self.assertEqual(get_feed(self.B, 3, mode="mixed", limit=30)["posts"], [])
        # приватный профиль скрыт от чужих
        block_user(self.B, 3, 2, False)
        self.B.get_user_economy(2)["privacy"]["profile_public"] = False
        self.assertEqual(get_feed(self.B, 3, mode="mixed", limit=30)["posts"], [])
        self.assertTrue(get_feed(self.B, 2, mode="mixed", limit=30)["posts"])

    def test_reaction_switch_and_repost(self):
        from kumar_gameplay import RuleError
        from kumar_feed import create_post, react, KumarFeed

        pid = create_post(self.B, 2, {"text": "original"})["id"]
        p = react(self.B, 3, pid, "like", True)
        self.assertEqual(p["likes"], 1)
        p = react(self.B, 3, pid, "fire", True)
        self.assertEqual(p["likes"], 0)                       # раньше legacy-лайк «залипал»
        self.assertEqual(p["reactions"].get("fire"), 1)
        self.B.get_global_data()["kumreddit"]["activity"]["p:3"] = {}
        rp = KumarFeed(self.B).act(3, {"action": "repost", "id": pid, "text": "согласен"})["post"]
        self.assertEqual(rp["repost_of"]["id"], pid)
        with self.assertRaises(RuleError):
            KumarFeed(self.B).act(3, {"action": "repost", "id": pid})   # дубль репоста

    def test_edit_foreign_post_forbidden_even_for_admin(self):
        from kumar_gameplay import RuleError
        from kumar_feed import create_post, edit_post, delete_post

        pid = create_post(self.B, 2, {"text": "mine"})["id"]
        with self.assertRaises(RuleError):
            edit_post(self.B, 1, pid, {"text": "hacked"})
        delete_post(self.B, 1, pid)                           # админ удалять может (с audit)

    # ---- messenger ----
    def test_messenger_security_status_unread_search(self):
        from kumar_gameplay import RuleError
        from kumar_messenger import (open_dm, send_message, get_messages, mark_read, list_conversations,
                                     search_messages, root)

        cid = open_dm(self.B, 2, 4)["id"]
        # system-сообщение подделать нельзя
        r = send_message(self.B, 2, cid, {"text": "я система", "type": "system"})
        self.assertEqual(r["message"]["type"], "text")
        # вложения валидируются
        with self.assertRaises(RuleError):
            send_message(self.B, 2, cid, {"type": "image", "media": {"mime": "image/svg+xml", "data": PNG_B64}})
        ok = send_message(self.B, 2, cid, {"type": "image", "media": {"mime": "image/png", "data": PNG_B64}})
        self.assertEqual(ok["message"]["media"]["mime"], "image/png")
        # статусы: sent -> delivered -> read
        mid = send_message(self.B, 2, cid, {"text": "hello\nworld"})["message"]["id"]
        self.assertIn("\n", get_messages(self.B, 2, cid)["messages"][-1]["text"])   # переносы строк сохраняются
        self.assertEqual(get_messages(self.B, 2, cid)["statuses"][mid], "sent")
        list_conversations(self.B, 4)
        self.assertEqual(get_messages(self.B, 2, cid)["statuses"][mid], "delivered")
        self.assertEqual(list_conversations(self.B, 4)["unread_total"], 3)
        mark_read(self.B, 4, cid)
        self.assertEqual(get_messages(self.B, 2, cid)["statuses"][mid], "read")
        self.assertEqual(list_conversations(self.B, 4)["unread_total"], 0)
        # обрезка истории не ломает непрочитанные
        m = root(self.B)
        send_message(self.B, 2, cid, {"text": "new one"})
        del m["messages"][cid][:-1]
        self.assertEqual(list_conversations(self.B, 4)["unread_total"], 1)
        # поиск только по своим диалогам
        self.assertEqual(len(search_messages(self.B, 4, "new one")["results"]), 1)
        self.assertEqual(search_messages(self.B, 5, "new one")["results"], [])
        with self.assertRaises(RuleError):
            search_messages(self.B, 5, "new one", cid=cid)

    def test_messenger_retry_does_not_burn_rate_limit(self):
        from kumar_messenger import open_dm, send_message

        cid = open_dm(self.B, 2, 4)["id"]
        send_message(self.B, 2, cid, {"text": "x", "idempotency_key": "same"})
        before = self.B.get_user_economy(2)["_msg_rate"]["n"]
        for _ in range(10):
            send_message(self.B, 2, cid, {"text": "x", "idempotency_key": "same"})
        self.assertEqual(self.B.get_user_economy(2)["_msg_rate"]["n"], before)

    def test_group_respects_privacy_and_blocks(self):
        from kumar_messenger import create_group
        from kumar_graph import block_user

        self.B.get_user_economy(4)["privacy"]["allow_messages"] = False
        block_user(self.B, 2, 5, True)
        g = create_group(self.B, 2, "Клуб", [3, 4, 5])
        self.assertEqual(g["members_count"], 2)                # я + 3; 4 закрыл ЛС, 5 в блоке

    # ---- notifications ----
    def test_notifications_dedup_unread_only_and_blocked(self):
        from kumar_notify import push, mark_read, list_inbox
        from kumar_graph import block_user

        a = push(self.B, 2, kind="message", title="Bob", ref="c1")
        self.assertIsNone(push(self.B, 2, kind="message", title="Bob", ref="c1"))     # дубль подавлен
        mark_read(self.B, 2, ids=[a["id"]])
        self.assertIsNotNone(push(self.B, 2, kind="message", title="Bob", ref="c1"))  # после прочтения — снова
        block_user(self.B, 2, 6, True)
        self.assertIsNone(push(self.B, 2, kind="like", title="x", ref="p", meta={"actor": 6}))
        self.assertTrue(all("route" in i for i in list_inbox(self.B, 2)["items"]))

    # ---- moments ----
    def test_moments_archive_expiry_reply_validation(self):
        from kumar_gameplay import RuleError
        from kumar_moments import create_story, view_story, list_archive, cleanup, reply_story, root as mroot
        from kumar_messenger import list_conversations

        with self.assertRaises(RuleError):
            create_story(self.B, 2, {"type": "image", "media": {"mime": "image/svg+xml", "data": PNG_B64}})
        with self.assertRaises(RuleError):
            create_story(self.B, 2, {"type": "video", "media": {"mime": "video/mp4", "data": "AAAA"}})
        st = create_story(self.B, 2, {"type": "image", "media": {"mime": "image/png", "data": PNG_B64}, "privacy": "public"})
        r = reply_story(self.B, 3, st["id"], "круто!")
        self.assertTrue(r["conv_id"])
        self.assertTrue(list_conversations(self.B, 2)["conversations"])
        mroot(self.B)["items"][st["id"]]["expires_ts"] = time.time() - 10        # история истекла
        with self.assertRaises(RuleError):
            view_story(self.B, 3, st["id"])                                      # чужим недоступна
        arch = list_archive(self.B, 2)["stories"]
        self.assertEqual([x["id"] for x in arch], [st["id"]])                    # у автора — в архиве
        self.assertTrue(arch[0]["expired"])
        mroot(self.B)["items"][st["id"]]["expires_ts"] = time.time() - 31 * 86400
        self.assertEqual(cleanup(self.B, force=True), 1)                         # через 30 дней удаляется совсем

    # ---- communities / discover ----
    def test_community_posts_privacy_kick_ban_and_recs(self):
        from kumar_gameplay import RuleError
        from kumar_communities import (create_community, join_community, create_community_post, list_community_posts,
                                       pin_announcement, kick_member, recommend_users, common_with, update_community)
        from kumar_feed import get_feed
        from kumar_identity import update_profile_fields

        c = create_community(self.B, 2, {"title": "Закрытый клуб", "slug": "closed_club", "public": False})
        cid = c["id"]
        from kumar_communities import invite_member
        invite_member(self.B, 2, cid, 3)
        join_community(self.B, 3, cid)
        pid = create_community_post(self.B, 3, cid, {"text": "секретный пост"})["post"]["id"]
        self.B.get_global_data()["kumreddit"]["activity"]["p:3"] = {}
        self.assertTrue(any(p["id"] == pid for p in list_community_posts(self.B, 2, cid)["posts"]))
        with self.assertRaises(RuleError):
            list_community_posts(self.B, 5, cid)                                  # посторонний не читает
        self.assertFalse(any(p["id"] == pid for p in get_feed(self.B, 5, mode="mixed", limit=30)["posts"]))  # и в общей ленте нет
        pin_announcement(self.B, 2, cid, pid, True)
        self.assertEqual(list_community_posts(self.B, 3, cid)["pinned"][0]["id"], pid)
        with self.assertRaises(RuleError):
            create_community_post(self.B, 5, cid, {"text": "я не участник"})
        # кик = бан
        update_community(self.B, 2, cid, {"public": True})
        kick_member(self.B, 2, cid, 3)
        with self.assertRaises(RuleError):
            join_community(self.B, 3, cid)
        # рекомендации: интересы + причины + opt-out
        update_profile_fields(self.B, 2, interests=["music"])
        update_profile_fields(self.B, 6, interests=["music"])
        recs = recommend_users(self.B, 2, limit=10)
        r6 = next(u for u in recs if u["id"] == 6)
        self.assertIn("interests", r6["reasons"])
        self.B.get_user_economy(2)["privacy"]["personalized_recs"] = False
        self.assertEqual(recommend_users(self.B, 2), [])

    def test_discover_hides_blocked(self):
        from kumar_communities import discover
        from kumar_graph import block_user

        block_user(self.B, 2, 3, True)
        for sec in ("popular", "new", "active"):
            ids = [u["id"] for u in discover(self.B, 2, {"section": sec})["users"]]
            self.assertNotIn(3, ids)

    # ---- reputation ----
    def test_reputation_view_privacy_and_grant_audit(self):
        from kumar_gameplay import RuleError
        from kumar_reputation import KumarReputation

        self.B.get_user_economy(3)["privacy"]["profile_public"] = False
        with self.assertRaises(RuleError):
            KumarReputation(self.B).view(2, {"target": 3})
        with self.assertRaises(RuleError):
            KumarReputation(self.B).act(2, {"action": "grant", "target": 2, "amount": 999})  # обычный юзер не может


if __name__ == "__main__":
    unittest.main()
