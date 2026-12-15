"""Authenticated filesystem media storage for Jarviss feed.

Files live outside the Git checkout by default. PostgreSQL stores only metadata
and ownership; feed posts reference media by opaque UUID.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import uuid
from pathlib import Path

from aiohttp import web

import jarviss_accounts
import jarviss_auth

MAX_UPLOAD_BYTES = 30 * 1024 * 1024
MEDIA_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MIME_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/3gpp": ".3gp",
}


def _root() -> Path:
    configured = os.environ.get("JARVISS_MEDIA_DIR", "").strip()
    return Path(configured).expanduser() if configured else (
        Path.home() / ".local" / "share" / "kumar" / "jarviss-media"
    )


def _validate_bytes(mime: str, data: bytes) -> None:
    if mime not in MIME_EXT:
        raise ValueError("Этот формат фото или видео пока не поддерживается.")
    if not data:
        raise ValueError("Файл пустой.")
    valid = False
    if mime == "image/jpeg":
        valid = data.startswith(b"\xff\xd8\xff")
    elif mime == "image/png":
        valid = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif mime == "image/gif":
        valid = data.startswith((b"GIF87a", b"GIF89a"))
    elif mime == "image/webp":
        valid = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    elif mime in ("video/mp4", "video/quicktime", "video/3gpp"):
        valid = len(data) >= 12 and data[4:8] == b"ftyp"
        if valid and mime == "video/quicktime":
            valid = data[8:12] in (b"qt  ", b"qt\x20\x20")
        if valid and mime == "video/3gpp":
            valid = data[8:12].startswith(b"3g")
    elif mime == "video/webm":
        valid = data.startswith(b"\x1a\x45\xdf\xa3")
    if not valid:
        raise ValueError("Содержимое файла не соответствует его формату.")


async def init() -> None:
    pool = jarviss_auth.POOL
    if pool is None or not callable(getattr(pool, "acquire", None)):
        return
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS jarviss_media_objects (
                id TEXT PRIMARY KEY,
                owner_id BIGINT NOT NULL,
                mime TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('image','video')),
                size BIGINT NOT NULL,
                file_name TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS jarviss_media_owner_idx
                ON jarviss_media_objects (owner_id, created_at DESC);
        """)
    await asyncio.to_thread(_root().mkdir, parents=True, exist_ok=True)
    await _migrate_legacy_media()


async def _migrate_legacy_media() -> None:
    """Move old Base64 feed attachments to disk without dropping unsupported records."""
    pool = jarviss_auth.POOL
    if pool is None:
        return
    root = _root()
    migrated = 0
    last_id = 0
    while True:
        async with pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT id,author_id,media
                FROM jarviss_feed_posts
                WHERE id>$1 AND media IS NOT NULL AND media ? 'data'
                ORDER BY id LIMIT 20
            """, last_id)
        if not rows:
            break
        for row in rows:
            last_id = int(row["id"])
            raw_media = row["media"]
            try:
                media = json.loads(raw_media) if isinstance(raw_media, str) else raw_media
                mime = str(media.get("mime") or "").lower()
                encoded = str(media.get("data") or "")
                data = base64.b64decode(encoded, validate=True)
                _validate_bytes(mime, data)
            except Exception:
                continue

            media_id = uuid.uuid4().hex
            file_name = media_id + MIME_EXT[mime]
            target = root / file_name
            temp = root / (file_name + ".tmp")
            metadata = {
                "id": media_id, "kind": "video" if mime.startswith("video/") else "image",
                "mime": mime, "size": len(data),
            }
            try:
                await asyncio.to_thread(temp.write_bytes, data)
                await asyncio.to_thread(os.replace, temp, target)
                async with pool.acquire() as conn:
                    async with conn.transaction():
                        await conn.execute("""
                            INSERT INTO jarviss_media_objects (id,owner_id,mime,kind,size,file_name)
                            VALUES ($1,$2,$3,$4,$5,$6)
                        """, media_id, int(row["author_id"]), mime, metadata["kind"], len(data), file_name)
                        status = await conn.execute("""
                            UPDATE jarviss_feed_posts SET media=$2::jsonb
                            WHERE id=$1 AND media->>'data'=$3
                        """, int(row["id"]), json.dumps(metadata), encoded)
                        if not status.endswith("1"):
                            raise RuntimeError("legacy post changed during migration")
                migrated += 1
            except Exception as exc:
                try:
                    await asyncio.to_thread(target.unlink, missing_ok=True)
                    await asyncio.to_thread(temp.unlink, missing_ok=True)
                except Exception:
                    pass
                print(f"[Jarviss media] legacy migration skipped post={int(row['id'])}: {type(exc).__name__}")
    if migrated:
        print(f"[Jarviss media] migrated legacy feed attachments: {migrated}")


async def validate_attachment(uid: int, media: dict) -> dict:
    media_id = str(media.get("id") or "")
    if not MEDIA_ID_RE.fullmatch(media_id):
        raise ValueError("Некорректный идентификатор файла.")
    pool = jarviss_auth.POOL
    if pool is None:
        raise RuntimeError("PostgreSQL unavailable")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, mime, kind, size FROM jarviss_media_objects WHERE id=$1 AND owner_id=$2",
            media_id, int(uid),
        )
    if row is None:
        raise ValueError("Файл не найден или загружен другим аккаунтом.")
    result = {
        "id": str(row["id"]), "mime": str(row["mime"]),
        "kind": str(row["kind"]), "size": int(row["size"]),
    }
    thumbnail_id = str(media.get("thumbnail_id") or "")
    if thumbnail_id:
        if result["kind"] != "video" or not MEDIA_ID_RE.fullmatch(thumbnail_id):
            raise ValueError("Некорректная миниатюра видео.")
        async with pool.acquire() as conn:
            thumb = await conn.fetchrow(
                "SELECT id,mime,kind,size FROM jarviss_media_objects WHERE id=$1 AND owner_id=$2",
                thumbnail_id, int(uid),
            )
        if thumb is None or str(thumb["kind"]) != "image":
            raise ValueError("Миниатюра не найдена или принадлежит другому аккаунту.")
        result["thumbnail_id"] = str(thumb["id"])
    return result


def register(app: web.Application, authenticate) -> None:
    async def upload(request: web.Request):
        uid = await authenticate(request)
        if uid is None:
            return web.json_response({"ok": False, "msg": "Требуется авторизация."}, status=401)
        if not jarviss_accounts.rate_ok(f"media-upload:{int(uid)}", 6, 600):
            return web.json_response({"ok": False, "msg": "Слишком много загрузок. Попробуй позже."}, status=429)
        if request.content_length is not None and request.content_length > MAX_UPLOAD_BYTES:
            return web.json_response({"ok": False, "msg": "Максимальный размер файла 30 МБ."}, status=413)
        pool = jarviss_auth.POOL
        if pool is None:
            return web.json_response({"ok": False, "msg": "Файловое хранилище недоступно."}, status=503)
        async with pool.acquire() as conn:
            used = await conn.fetchval(
                "SELECT COALESCE(SUM(size),0) FROM jarviss_media_objects WHERE owner_id=$1",
                int(uid),
            )
        if int(used or 0) >= 500 * 1024 * 1024:
            return web.json_response({"ok": False, "msg": "Лимит хранилища аккаунта 500 МБ."}, status=413)
        mime = request.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if mime not in MIME_EXT:
            return web.json_response({"ok": False, "msg": "Неподдерживаемый формат файла."}, status=415)
        chunks = bytearray()
        while True:
            chunk = await request.content.read(64 * 1024)
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > MAX_UPLOAD_BYTES:
                return web.json_response({"ok": False, "msg": "Максимальный размер файла 30 МБ."}, status=413)
        data = bytes(chunks)
        if int(used or 0) + len(data) > 500 * 1024 * 1024:
            return web.json_response({"ok": False, "msg": "Лимит хранилища аккаунта 500 МБ."}, status=413)
        try:
            _validate_bytes(mime, data)
        except ValueError as exc:
            return web.json_response({"ok": False, "msg": str(exc)}, status=415)

        media_id = uuid.uuid4().hex
        file_name = media_id + MIME_EXT[mime]
        root = _root()
        target = root / file_name
        temp = root / (file_name + ".tmp")
        try:
            await asyncio.to_thread(root.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(temp.write_bytes, data)
            await asyncio.to_thread(os.replace, temp, target)
            pool = jarviss_auth.POOL
            if pool is None:
                raise RuntimeError("PostgreSQL unavailable")
            async with pool.acquire() as conn:
                await conn.execute("""
                    INSERT INTO jarviss_media_objects (id,owner_id,mime,kind,size,file_name)
                    VALUES ($1,$2,$3,$4,$5,$6)
                """, media_id, int(uid), mime, "video" if mime.startswith("video/") else "image",
                     len(data), file_name)
        except Exception as exc:
            try:
                await asyncio.to_thread(target.unlink, missing_ok=True)
                await asyncio.to_thread(temp.unlink, missing_ok=True)
            except Exception:
                pass
            print(f"[Jarviss media] upload failed: {type(exc).__name__}")
            return web.json_response({"ok": False, "msg": "Не удалось сохранить файл на сервере."}, status=503)

        return web.json_response({"ok": True, "media": {
            "id": media_id, "kind": "video" if mime.startswith("video/") else "image",
            "mime": mime, "size": len(data),
        }})

    async def download(request: web.Request):
        uid = await authenticate(request)
        if uid is None:
            return web.Response(status=401, text="auth required")
        media_id = str(request.match_info.get("media_id") or "")
        if not MEDIA_ID_RE.fullmatch(media_id):
            return web.Response(status=404, text="not found")
        pool = jarviss_auth.POOL
        if pool is None:
            return web.Response(status=503, text="storage unavailable")
        async with pool.acquire() as conn:
            row = await conn.fetchrow("""
                SELECT m.file_name,m.mime
                FROM jarviss_media_objects m
                WHERE m.id=$1 AND (
                    m.owner_id=$2 OR EXISTS (
                        SELECT 1 FROM jarviss_feed_posts p
                        WHERE p.deleted_at IS NULL AND (p.media->>'id'=m.id OR p.media->>'thumbnail_id'=m.id)
                    )
                )
            """, media_id, int(uid))
        if row is None:
            return web.Response(status=404, text="not found")
        path = _root() / str(row["file_name"])
        if not path.is_file():
            return web.Response(status=404, text="file missing")
        # aiohttp FileResponse implements byte-range requests (206 + Content-Range),
        # which lets Media3 seek and buffer only the requested video segments.
        response = web.FileResponse(path, headers={
            "Content-Type": str(row["mime"]),
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        })
        return response

    app.router.add_post("/jarvis/media/upload", upload)
    app.router.add_get("/jarvis/media/{media_id}", download)
