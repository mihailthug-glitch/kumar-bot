"""Admin 'postcard' audio: pick a Kumar user, upload audio, push to their device.

Works with:
- New APK: plays the file at chosen volume + notification
- Old APK: shows FCM notification only (no MediaPlayer handler in old builds)

Auth: JARVISS_ADMIN_PASSWORD + valid Jarviss Bearer token.
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import os
import secrets
import time
from typing import Any

from aiohttp import web

import jarviss_auth
import jarviss_accounts
from kumar_identity import display_name, public_user

# token -> (bytes, mime, expires_ts)
_AUDIO_BLOBS: dict[str, tuple[bytes, str, float]] = {}
_MAX_AUDIO_BYTES = 4 * 1024 * 1024  # 4 MB
_AUDIO_TTL = 6 * 3600


def _purge_blobs() -> None:
    now = time.time()
    for key in [k for k, (_, _, exp) in _AUDIO_BLOBS.items() if exp <= now]:
        _AUDIO_BLOBS.pop(key, None)


def _check_admin(password: str) -> bool:
    expected = os.environ.get("JARVISS_ADMIN_PASSWORD", "")
    if not expected or not password:
        return False
    return hmac.compare_digest(password.encode("utf-8"), expected.encode("utf-8"))


def _user_tokens(B, uid: int) -> list[str]:
    try:
        econ = B.get_user_economy(int(uid))
    except Exception:
        return []
    raw = econ.get("fcm_tokens") or []
    return [t for t in raw if isinstance(t, str) and t.strip()]


def _all_users_with_push(B) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    economy = B.get_global_data().get("economy") or {}
    for key, econ in economy.items():
        if not isinstance(econ, dict):
            continue
        try:
            uid = int(key)
        except (TypeError, ValueError):
            continue
        tokens = [t for t in (econ.get("fcm_tokens") or []) if isinstance(t, str) and t.strip()]
        if not tokens:
            continue
        try:
            card = public_user(B, uid, viewer_id=uid)
            name = str(card.get("name") or card.get("nickname") or display_name(B, uid) or uid)
        except Exception:
            name = str(uid)
        out.append({
            "id": uid,
            "name": name[:80],
            "username": str(card.get("username") or econ.get("os_username") or "")[:32] if isinstance(card, dict) else "",
            "devices": len(tokens),
        })
    out.sort(key=lambda x: x["name"].lower())
    return out[:500]


def register(app: web.Application, B) -> None:
    async def auth_uid(request) -> int | None:
        try:
            return await jarviss_auth.authenticate_request(request)
        except Exception:
            return None

    def reply(data: dict, status: int = 200):
        import json
        return web.json_response(data, status=status, dumps=lambda v: json.dumps(v, ensure_ascii=False))

    async def list_users(request):
        uid = await auth_uid(request)
        if uid is None:
            return reply({"ok": False, "msg": "Нужен вход в Kumar."}, 401)
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if not _check_admin(str(body.get("password") or body.get("admin_password") or "")):
            return reply({"ok": False, "msg": "Неверный админ-пароль."}, 403)
        users = _all_users_with_push(B)
        # Also include login accounts that may live only in Postgres
        try:
            account_ids = await jarviss_accounts.list_account_ids()
            known = {int(u["id"]) for u in users}
            for aid in account_ids[:300]:
                muid = -int(aid)
                if muid in known:
                    continue
                tokens = _user_tokens(B, muid)
                if not tokens:
                    continue
                try:
                    acc = await jarviss_accounts.get_account(int(aid))
                    uname = str((acc or {}).get("username") or aid)
                except Exception:
                    uname = str(aid)
                users.append({"id": muid, "name": uname, "username": uname, "devices": len(tokens)})
        except Exception as exc:
            print(f"[admin-audio] account list: {type(exc).__name__}")
        users.sort(key=lambda x: str(x.get("name") or "").lower())
        return reply({"ok": True, "users": users[:500]})

    async def send_audio(request):
        uid = await auth_uid(request)
        if uid is None:
            return reply({"ok": False, "msg": "Нужен вход в Kumar."}, 401)
        try:
            body = await request.json()
        except Exception:
            return reply({"ok": False, "msg": "Некорректный JSON."}, 400)
        if not isinstance(body, dict):
            return reply({"ok": False, "msg": "Ожидался JSON-объект."}, 400)
        if not _check_admin(str(body.get("password") or body.get("admin_password") or "")):
            return reply({"ok": False, "msg": "Неверный админ-пароль."}, 403)

        try:
            target = int(body.get("target_uid") or body.get("user_id") or 0)
        except (TypeError, ValueError):
            return reply({"ok": False, "msg": "Не выбран пользователь."}, 400)
        if not target:
            return reply({"ok": False, "msg": "Не выбран пользователь."}, 400)

        tokens = _user_tokens(B, target)
        if not tokens:
            return reply({"ok": False, "msg": "У пользователя нет FCM-токена (приложение не регистрировало push)."}, 400)

        raw_b64 = str(body.get("audio_base64") or body.get("data") or "")
        if not raw_b64:
            return reply({"ok": False, "msg": "Нет аудиофайла."}, 400)
        # strip data-url prefix if present
        if "," in raw_b64 and raw_b64.lower().startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            audio = base64.b64decode(raw_b64, validate=False)
        except Exception:
            return reply({"ok": False, "msg": "Битый base64 аудио."}, 400)
        if not audio or len(audio) > _MAX_AUDIO_BYTES:
            return reply({"ok": False, "msg": f"Аудио должно быть от 1 байта до {_MAX_AUDIO_BYTES // (1024*1024)} МБ."}, 400)

        mime = str(body.get("mime") or "audio/mpeg").split(";")[0].strip().lower()
        if not mime.startswith("audio/"):
            mime = "audio/mpeg"

        try:
            volume = float(body.get("volume") if body.get("volume") is not None else 0.8)
        except (TypeError, ValueError):
            volume = 0.8
        volume = max(0.05, min(1.0, volume))

        _purge_blobs()
        blob_id = secrets.token_urlsafe(24)
        _AUDIO_BLOBS[blob_id] = (audio, mime, time.time() + _AUDIO_TTL)

        # Public HTTPS URL for the device to download (short-lived).
        base = os.environ.get("WEBAPP_URL") or os.environ.get("PUBLIC_BASE_URL") or ""
        base = base.strip().rstrip("/")
        if not base.startswith("https://"):
            # Fall back to request host
            host = request.headers.get("X-Forwarded-Host") or request.host
            scheme = request.headers.get("X-Forwarded-Proto") or "https"
            base = f"{scheme}://{host}".rstrip("/")
        audio_url = f"{base}/jarvis/admin/audio/{blob_id}"

        from kumar_fcm import send_admin_audio
        title = str(body.get("title") or "Вам открытка от администратора!")[:80]
        sent = await asyncio.to_thread(
            send_admin_audio, tokens, audio_url=audio_url, volume=volume, title=title
        )
        print(f"[admin-audio] target={target} devices={len(tokens)} fcm_ok={sent} url={audio_url}")
        return reply({
            "ok": True,
            "sent": sent,
            "devices": len(tokens),
            "msg": f"Отправлено на {sent} из {len(tokens)} устройств. Старые APK покажут только уведомление.",
        })

    async def get_audio(request):
        blob_id = request.match_info.get("blob_id") or ""
        _purge_blobs()
        item = _AUDIO_BLOBS.get(blob_id)
        if not item:
            return web.Response(status=404, text="not found")
        data, mime, _exp = item
        return web.Response(
            body=data,
            headers={
                "Content-Type": mime,
                "Cache-Control": "no-store",
                "Content-Length": str(len(data)),
            },
        )

    app.router.add_post("/jarvis/admin/users", list_users)
    app.router.add_post("/jarvis/admin/send-audio", send_audio)
    app.router.add_get("/jarvis/admin/audio/{blob_id}", get_audio)
    print("[admin-audio] routes registered")
