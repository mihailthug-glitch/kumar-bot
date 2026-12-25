"""PostgreSQL-backed social feed for Jarviss/Kumar."""
from __future__ import annotations

import json
import time
import traceback

import jarviss_media_store
from typing import Any

import jarviss_accounts
import jarviss_auth
from kumar_identity import public_user

OFFICIAL_ID = 0
VERIFY_TEXT = "Синяя галочка означает, что аккаунт верифицирован и подлинность аккаунта подтверждена."
MAX_POST_TEXT = 4000
MAX_MEDIA_JSON = 2_500_000


def _media_value(value):
    # asyncpg returns JSON/JSONB as text unless a custom codec is installed.
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None
    return value


def _pool():
    pool = jarviss_auth.POOL
    if pool is None or not callable(getattr(pool, "acquire", None)):
        raise RuntimeError("Jarviss PostgreSQL is unavailable")
    return pool


async def count_user_posts(user_id: int) -> int:
    """Return the live, non-deleted user publication count from the feed source of truth."""
    pool = _pool()
    async with pool.acquire() as conn:
        value = await conn.fetchval(
            "SELECT count(*) FROM jarviss_feed_posts "
            "WHERE author_id=$1 AND is_official=FALSE AND deleted_at IS NULL",
            int(user_id),
        )
    return max(0, int(value or 0))


async def init() -> None:
    # Some lightweight API tests inject a sentinel auth pool. Leave unrelated routes
    # testable, while feed requests still fail closed until a real PostgreSQL pool exists.
    pool = jarviss_auth.POOL
    if pool is None or not callable(getattr(pool, "acquire", None)):
        return
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS jarviss_feed_posts (
                id BIGSERIAL PRIMARY KEY,
                author_id BIGINT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                media JSONB,
                is_official BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                edited_at TIMESTAMPTZ,
                deleted_at TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS jarviss_feed_posts_cursor_idx
                ON jarviss_feed_posts (created_at DESC, id DESC)
                WHERE deleted_at IS NULL;
            CREATE INDEX IF NOT EXISTS jarviss_feed_posts_author_idx
                ON jarviss_feed_posts (author_id, created_at DESC)
                WHERE deleted_at IS NULL AND is_official = FALSE;
            CREATE TABLE IF NOT EXISTS jarviss_feed_likes (
                post_id BIGINT NOT NULL REFERENCES jarviss_feed_posts(id) ON DELETE CASCADE,
                user_id BIGINT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (post_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS jarviss_feed_comments (
                id BIGSERIAL PRIMARY KEY,
                post_id BIGINT NOT NULL REFERENCES jarviss_feed_posts(id) ON DELETE CASCADE,
                author_id BIGINT NOT NULL,
                body TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                deleted_at TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS jarviss_feed_comments_post_idx
                ON jarviss_feed_comments (post_id, created_at ASC)
                WHERE deleted_at IS NULL;
            CREATE TABLE IF NOT EXISTS jarviss_feed_activity (
                id BIGSERIAL PRIMARY KEY,
                actor_id BIGINT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('like', 'comment')),
                post_id BIGINT NOT NULL REFERENCES jarviss_feed_posts(id) ON DELETE CASCADE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS jarviss_feed_activity_user_idx
                ON jarviss_feed_activity (actor_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS jarviss_feed_verified (
                user_id BIGINT PRIMARY KEY,
                granted_by BIGINT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS jarviss_feed_reports (
                id BIGSERIAL PRIMARY KEY,
                post_id BIGINT NOT NULL REFERENCES jarviss_feed_posts(id) ON DELETE CASCADE,
                reporter_id BIGINT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (post_id, reporter_id)
            );
        """)
        await conn.execute("""
            INSERT INTO jarviss_feed_posts (author_id, body, is_official)
            SELECT 0, 'Добро пожаловать в Главную Kumar! Здесь будут новости проекта и публикации сообщества.', TRUE
            WHERE NOT EXISTS (
                SELECT 1 FROM jarviss_feed_posts WHERE is_official = TRUE AND deleted_at IS NULL
            )
        """)


def _linked_telegram_id(B, uid: int) -> int | None:
    if int(uid) > 0:
        return int(uid)
    market = (B.get_global_data() or {}).get("market") or {}
    links = market.get("links") or {}
    raw = links.get(str(int(uid)))
    try:
        value = int(raw)
        return value if value > 0 else None
    except (TypeError, ValueError):
        return None


def _is_admin(B, uid: int) -> bool:
    tg_id = _linked_telegram_id(B, uid)
    if not tg_id:
        return False
    try:
        if B.is_admin(tg_id) or B.is_owner(tg_id):
            return True
    except Exception:
        pass
    # Kumar OS ADMIN grants are stored in the unified OS role system.
    # Read that role as a fallback so the feed follows admin-panel changes immediately.
    try:
        from kumar_os_roles import resolve_os_role, ROLE_ADMIN, ROLE_OWNER
        economy = B.get_user_economy(tg_id)
        return resolve_os_role(tg_id, economy, app=None) in (ROLE_ADMIN, ROLE_OWNER)
    except Exception:
        return False


def can_delete_post(B, requester_id: int, author_id: int) -> bool:
    return int(requester_id) == int(author_id) or _is_admin(B, int(requester_id))


def _user_card(B, uid: int, verified: set[int] | None = None) -> dict[str, Any]:
    if int(uid) == OFFICIAL_ID:
        return {
            "id": OFFICIAL_ID, "username": "Kumar-Redaction",
            "name": "Kumar-Redaction", "avatar": "K",
            "verified": True, "official": True,
        }
    econ = B.get_user_economy(int(uid))
    card = public_user(B, int(uid), econ=econ)
    card["verified"] = int(uid) in (verified or set())
    card["official"] = False
    return card


async def set_verified(B, actor_uid: int, username: str, verified: bool = True) -> dict:
    if not _is_admin(B, int(actor_uid)):
        return {"ok": False, "status": 403, "msg": "Недостаточно прав."}
    username = str(username or "").strip().lstrip("@").lower()
    if not username or len(username) > 64:
        return {"ok": False, "status": 400, "msg": "Укажи username."}
    target_id = None
    economy = (B.get_global_data() or {}).get("economy") or {}
    for raw_id, data in economy.items():
        if isinstance(data, dict) and str(data.get("os_username") or "").strip().lstrip("@").lower() == username:
            try:
                target_id = int(raw_id)
                break
            except ValueError:
                continue
    account_id = None
    async with _pool().acquire() as conn:
        # App accounts (login/password) use negative IDs and may not have an
        # os_username in economy until someone searches for them.
        row = await conn.fetchrow("SELECT id FROM jarviss_accounts WHERE username=$1", username)
    if row is not None:
        account_id = -int(row["id"])
        if target_id is None:
            target_id = account_id
    if target_id is None:
        return {"ok": False, "status": 404, "msg": "Пользователь не найден."}
    # One person can appear under several IDs: the app account and the linked
    # Telegram profile. The badge must follow all of them.
    targets = {target_id}
    if account_id is not None:
        targets.add(account_id)
    links = ((B.get_global_data() or {}).get("market") or {}).get("links") or {}
    for raw_account, raw_tg in links.items():
        try:
            pair = {int(raw_account), int(raw_tg)}
        except (TypeError, ValueError):
            continue
        if pair & targets:
            targets |= pair
    async with _pool().acquire() as conn:
        for uid in sorted(targets):
            if verified:
                await conn.execute("""
                    INSERT INTO jarviss_feed_verified (user_id,granted_by) VALUES ($1,$2)
                    ON CONFLICT (user_id) DO UPDATE SET granted_by=EXCLUDED.granted_by,created_at=now()
                """, uid, int(actor_uid))
            else:
                await conn.execute("DELETE FROM jarviss_feed_verified WHERE user_id=$1", uid)
    for uid in targets:
        B.get_user_economy(uid)["feed_verified"] = bool(verified)
    saver = getattr(B, "save_memory_to_storage", None)
    if callable(saver):
        await saver(reason="Изменение статуса верификации Kumar")
    return {"ok": True, "user_id": target_id, "verified": bool(verified)}


def register(app, B, authenticate, reply) -> None:
    async def on_startup(_app):
        await init()
        await jarviss_media_store.init()
    app.on_startup.append(on_startup)
    jarviss_media_store.register(app, authenticate)

    async def handler(request):
        uid = await authenticate(request)
        if uid is None:
            return reply({"ok": False, "msg": "Войди в Kumar, чтобы открыть ленту."}, 401)
        if request.content_length and request.content_length > MAX_MEDIA_JSON + 16000:
            return reply({"ok": False, "msg": "Публикация слишком большая."}, 413)
        try:
            body = await request.json()
        except Exception:
            return reply({"ok": False, "msg": "Некорректный JSON."}, 400)
        if not isinstance(body, dict):
            return reply({"ok": False, "msg": "Ожидался JSON-объект."}, 400)

        action = str(body.get("action") or "feed").strip().lower()
        pool = _pool()

        if action == "snapshot":
            tg_id = _linked_telegram_id(B, int(uid))
            econ = B.get_user_economy(tg_id) if tg_id else {}
            return reply({
                "ok": True,
                "linked": bool(tg_id),
                "telegram_id": tg_id,
                "admin": _is_admin(B, int(uid)),
                "owner": bool(tg_id and B.is_owner(tg_id)),
                "role": str(econ.get("role") or "user") if econ else "user",
                "donor_tier": int(econ.get("donor_tier") or econ.get("support_tier") or 0) if econ else 0,
                "prefix": str(econ.get("custom_title") or econ.get("prefix") or "")[:64] if econ else "",
            })

        if action == "post":
            try:
                post_id = int(body.get("post_id") or 0)
            except (TypeError, ValueError):
                post_id = 0
            async with pool.acquire() as conn:
                row = await conn.fetchrow("""
                    SELECT p.id, p.author_id, p.body, p.media, p.is_official,
                           extract(epoch from p.created_at)::bigint AS created_ts,
                           (SELECT count(*) FROM jarviss_feed_likes l WHERE l.post_id=p.id) AS likes,
                           (SELECT count(*) FROM jarviss_feed_comments c WHERE c.post_id=p.id AND c.deleted_at IS NULL) AS comments,
                           EXISTS(SELECT 1 FROM jarviss_feed_likes l WHERE l.post_id=p.id AND l.user_id=$2) AS liked
                    FROM jarviss_feed_posts p
                    WHERE p.id=$1 AND p.deleted_at IS NULL
                """, post_id, int(uid))
                verified_rows = await conn.fetch("SELECT user_id FROM jarviss_feed_verified")
            if row is None:
                return reply({"ok": False, "msg": "Публикация не найдена."}, 404)
            verified = {int(r["user_id"]) for r in verified_rows}
            author_id = int(row["author_id"])
            post = {
                "id": int(row["id"]), "author": _user_card(B, author_id, verified),
                "body": str(row["body"] or ""), "media": _media_value(row["media"]),
                "official": bool(row["is_official"]), "created_ts": int(row["created_ts"]),
                "likes": int(row["likes"]), "comments": int(row["comments"]),
                "liked": bool(row["liked"]),
                "can_delete": can_delete_post(B, int(uid), author_id),
            }
            return reply({"ok": True, "post": post})

        if action == "delete":
            try:
                post_id = int(body.get("post_id") or 0)
            except (TypeError, ValueError):
                post_id = 0
            if post_id <= 0:
                return reply({"ok": False, "msg": "Публикация не найдена."}, 404)
            async with pool.acquire() as conn:
                async with conn.transaction():
                    row = await conn.fetchrow(
                        "SELECT author_id FROM jarviss_feed_posts WHERE id=$1 AND deleted_at IS NULL FOR UPDATE",
                        post_id,
                    )
                    if row is None:
                        return reply({"ok": False, "msg": "Публикация уже удалена или не найдена."}, 404)
                    author_id = int(row["author_id"])
                    if not can_delete_post(B, int(uid), author_id):
                        return reply({"ok": False, "msg": "Удалять можно только свои публикации."}, 403)
                    await conn.execute(
                        "UPDATE jarviss_feed_posts SET deleted_at=now() WHERE id=$1 AND deleted_at IS NULL",
                        post_id,
                    )
                    await conn.execute(
                        "UPDATE jarviss_feed_comments SET deleted_at=now() WHERE post_id=$1 AND deleted_at IS NULL",
                        post_id,
                    )
            return reply({"ok": True, "deleted": True, "post_id": post_id})

        if action == "profile_posts":
            try:
                target_uid = int(body.get("user_id") or uid)
                limit = max(1, min(30, int(body.get("limit") or 20)))
            except (TypeError, ValueError):
                return reply({"ok": False, "msg": "Некорректный профиль."}, 400)
            async with pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT p.id, p.author_id, p.body, p.media, p.is_official,
                           extract(epoch from p.created_at)::bigint AS created_ts,
                           (SELECT count(*) FROM jarviss_feed_likes l WHERE l.post_id=p.id) AS likes,
                           (SELECT count(*) FROM jarviss_feed_comments c WHERE c.post_id=p.id AND c.deleted_at IS NULL) AS comments,
                           EXISTS(SELECT 1 FROM jarviss_feed_likes l WHERE l.post_id=p.id AND l.user_id=$2) AS liked
                    FROM jarviss_feed_posts p
                    WHERE p.author_id=$1 AND p.is_official=FALSE AND p.deleted_at IS NULL
                    ORDER BY p.id DESC LIMIT $3
                """, target_uid, int(uid), limit)
                verified_rows = await conn.fetch("SELECT user_id FROM jarviss_feed_verified")
            verified = {int(r["user_id"]) for r in verified_rows}
            posts = [{
                "id": int(row["id"]), "author": _user_card(B, int(row["author_id"]), verified),
                "body": str(row["body"] or ""), "media": _media_value(row["media"]),
                "official": bool(row["is_official"]), "created_ts": int(row["created_ts"]),
                "likes": int(row["likes"]), "comments": int(row["comments"]),
                "liked": bool(row["liked"]),
                "can_delete": can_delete_post(B, int(uid), int(row["author_id"])),
            } for row in rows]
            return reply({"ok": True, "posts": posts})

        if action == "feed":
            try:
                before = int(body.get("before") or 0)
                limit = max(1, min(30, int(body.get("limit") or 20)))
            except (TypeError, ValueError):
                return reply({"ok": False, "msg": "Некорректная пагинация."}, 400)
            async with pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT p.id, p.author_id, p.body, p.media, p.is_official,
                           extract(epoch from p.created_at)::bigint AS created_ts,
                           (SELECT count(*) FROM jarviss_feed_likes l WHERE l.post_id=p.id) AS likes,
                           (SELECT count(*) FROM jarviss_feed_comments c WHERE c.post_id=p.id AND c.deleted_at IS NULL) AS comments,
                           EXISTS(SELECT 1 FROM jarviss_feed_likes l WHERE l.post_id=p.id AND l.user_id=$1) AS liked
                    FROM jarviss_feed_posts p
                    WHERE p.deleted_at IS NULL AND ($2=0 OR p.id<$2)
                    ORDER BY p.id DESC LIMIT $3
                """, int(uid), before, limit)
                verified_rows = await conn.fetch("SELECT user_id FROM jarviss_feed_verified")
            verified = {int(r["user_id"]) for r in verified_rows}
            posts = []
            for row in rows:
                author_id = int(row["author_id"])
                posts.append({
                    "id": int(row["id"]), "author": _user_card(B, author_id, verified),
                    "body": str(row["body"] or ""), "media": _media_value(row["media"]),
                    "official": bool(row["is_official"]),
                    "created_ts": int(row["created_ts"]), "likes": int(row["likes"]),
                    "comments": int(row["comments"]), "liked": bool(row["liked"]),
                    "can_delete": can_delete_post(B, int(uid), author_id),
                })
            return reply({"ok": True, "posts": posts, "next_before": int(rows[-1]["id"]) if rows else 0})

        if action == "create":
            if not jarviss_accounts.rate_ok("feed-create:" + str(int(uid)), 5, 600):
                return reply({"ok": False, "msg": "Слишком много публикаций. Попробуй позже."}, 429)
            text = str(body.get("text") or "").strip()
            media = body.get("media")
            if not text and not media:
                return reply({"ok": False, "msg": "Добавь текст или медиа."}, 400)
            if len(text) > MAX_POST_TEXT:
                return reply({"ok": False, "msg": "Максимум 4000 символов."}, 400)
            if media is not None:
                if isinstance(media, dict) and media.get("id"):
                    try:
                        media = await jarviss_media_store.validate_attachment(int(uid), media)
                    except ValueError as exc:
                        return reply({"ok": False, "msg": str(exc)}, 400)
                    except Exception:
                        return reply({"ok": False, "msg": "Файловое хранилище временно недоступно."}, 503)
                elif len(json.dumps(media, ensure_ascii=False)) > MAX_MEDIA_JSON:
                    return reply({"ok": False, "msg": "Старый формат медиа слишком большой."}, 413)
            official = bool(body.get("as_kumar"))
            if official and not _is_admin(B, int(uid)):
                return reply({"ok": False, "msg": "Публиковать от имени Kumar могут только администраторы."}, 403)
            author_id = OFFICIAL_ID if official else int(uid)
            async with pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO jarviss_feed_posts (author_id, body, media, is_official)
                    VALUES ($1, $2, $3::jsonb, $4) RETURNING id,
                    extract(epoch from created_at)::bigint AS created_ts
                """, author_id, text, json.dumps(media, ensure_ascii=False) if media is not None else None, official)
            verified = {OFFICIAL_ID} if official else set()
            return reply({"ok": True, "id": int(row["id"]), "created_ts": int(row["created_ts"]),
                          "author": _user_card(B, author_id, verified), "body": text,
                          "media": media, "official": official, "likes": 0, "comments": 0, "liked": False})

        if action in ("like", "comment", "report"):
            try:
                post_id = int(body.get("post_id") or 0)
            except (TypeError, ValueError):
                post_id = 0
            if post_id <= 0:
                return reply({"ok": False, "msg": "Публикация не найдена."}, 404)
            async with pool.acquire() as conn:
                exists = await conn.fetchval(
                    "SELECT 1 FROM jarviss_feed_posts WHERE id=$1 AND deleted_at IS NULL", post_id
                )
                if not exists:
                    return reply({"ok": False, "msg": "Публикация не найдена."}, 404)
                if action == "like":
                    async with conn.transaction():
                        removed = await conn.fetchval(
                            "DELETE FROM jarviss_feed_likes WHERE post_id=$1 AND user_id=$2 RETURNING post_id",
                            post_id, int(uid)
                        )
                        if not removed:
                            await conn.execute(
                                "INSERT INTO jarviss_feed_likes (post_id,user_id) VALUES ($1,$2) ON CONFLICT DO NOTHING",
                                post_id, int(uid)
                            )
                            await conn.execute(
                                "INSERT INTO jarviss_feed_activity (actor_id,kind,post_id) VALUES ($1,'like',$2)",
                                int(uid), post_id
                            )
                    liked = not bool(removed)
                    return reply({"ok": True, "liked": liked})
                if action == "comment":
                    if not jarviss_accounts.rate_ok("feed-comment:" + str(int(uid)), 30, 60):
                        return reply({"ok": False, "msg": "Слишком много комментариев. Подожди минуту."}, 429)
                    comment = str(body.get("text") or "").strip()
                    if not comment or len(comment) > 1000:
                        return reply({"ok": False, "msg": "Комментарий: от 1 до 1000 символов."}, 400)
                    async with conn.transaction():
                        row = await conn.fetchrow("""
                            INSERT INTO jarviss_feed_comments (post_id,author_id,body)
                            VALUES ($1,$2,$3) RETURNING id, extract(epoch from created_at)::bigint AS created_ts
                        """, post_id, int(uid), comment)
                        await conn.execute(
                            "INSERT INTO jarviss_feed_activity (actor_id,kind,post_id) VALUES ($1,'comment',$2)",
                            int(uid), post_id
                        )
                    return reply({"ok": True, "comment": {"id": int(row["id"]), "text": comment,
                                  "created_ts": int(row["created_ts"]), "author": _user_card(B, int(uid))}})
                reason = str(body.get("reason") or "").strip()[:500]
                await conn.execute("""
                    INSERT INTO jarviss_feed_reports (post_id,reporter_id,reason)
                    VALUES ($1,$2,$3) ON CONFLICT (post_id,reporter_id) DO NOTHING
                """, post_id, int(uid), reason)
                return reply({"ok": True, "msg": "Жалоба отправлена модераторам."})

        if action == "comments":
            try:
                post_id = int(body.get("post_id") or 0)
            except (TypeError, ValueError):
                post_id = 0
            async with pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT id,author_id,body,extract(epoch from created_at)::bigint AS created_ts
                    FROM jarviss_feed_comments WHERE post_id=$1 AND deleted_at IS NULL
                    ORDER BY id ASC LIMIT 100
                """, post_id)
            return reply({"ok": True, "comments": [
                {"id": int(r["id"]), "author": _user_card(B, int(r["author_id"])),
                 "text": str(r["body"]), "created_ts": int(r["created_ts"])} for r in rows
            ]})

        if action == "activity":
            async with pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT a.id,a.kind,a.post_id,extract(epoch from a.created_at)::bigint AS created_ts,
                           p.body,p.author_id
                    FROM jarviss_feed_activity a
                    JOIN jarviss_feed_posts p ON p.id=a.post_id
                    WHERE a.actor_id=$1 AND p.deleted_at IS NULL
                    ORDER BY a.id DESC LIMIT 50
                """, int(uid))
            return reply({"ok": True, "activity": [
                {"id": int(r["id"]), "kind": str(r["kind"]), "post_id": int(r["post_id"]),
                 "post_preview": str(r["body"] or "")[:180], "created_ts": int(r["created_ts"])}
                for r in rows
            ]})

        if action == "verify_user":
            username = str(body.get("username") or "").strip().lstrip("@").lower()
            result = await set_verified(B, int(uid), username, bool(body.get("verified", True)))
            status = int(result.pop("status", 200))
            return reply(result, status)

        return reply({"ok": False, "msg": "Неизвестное действие."}, 400)

    async def safe_handler(request):
        try:
            return await handler(request)
        except Exception as exc:
            # Without this the app only sees an HTML 500 page and cannot say what broke.
            print(f"[Jarviss feed] {exc!r}")
            traceback.print_exc()
            return reply({"ok": False, "msg": f"Ошибка сервера ленты: {type(exc).__name__}"}, 500)

    app.router.add_post("/jarvis/feed", safe_handler)
