"""Lightweight Firebase Cloud Messaging client using the FCM HTTP v1 API.

The Firebase Admin SDK pulls in grpcio, Firestore and Cloud Storage even when
only push delivery is needed. This module uses a service-account credential
and the official HTTPS endpoint instead, keeping the bot's runtime smaller.
Configure FIREBASE_SERVICE_ACCOUNT_JSON as a hosting secret containing the
Firebase service-account JSON. Never commit credential material.
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any

_lock = threading.Lock()
_session = None
_project_id = ""


def _firebase_session():
    """Create and cache an authorized HTTP session from the service account."""
    global _session, _project_id
    if _session is not None:
        return _session, _project_id

    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        return None, ""

    with _lock:
        if _session is not None:
            return _session, _project_id
        try:
            from google.auth.transport.requests import AuthorizedSession
            from google.oauth2 import service_account

            info = json.loads(raw)
            _project_id = str(info.get("project_id", "")).strip()
            if not _project_id:
                raise ValueError("service account JSON has no project_id")
            credentials = service_account.Credentials.from_service_account_info(
                info,
                scopes=["https://www.googleapis.com/auth/firebase.messaging"],
            )
            _session = AuthorizedSession(credentials)
            return _session, _project_id
        except Exception as exc:
            print(f"[Kumar FCM] initialization failed: {type(exc).__name__}: {exc}")
            return None, ""


def _send_one(session: Any, project_id: str, token: str,
              data: dict[str, str], *, android: dict[str, Any] | None = None,
              notification: dict[str, str] | None = None) -> bool:
    message: dict[str, Any] = {"token": token, "data": data}
    if android:
        message["android"] = android
    if notification:
        message["notification"] = notification
    url = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
    try:
        response = session.post(url, json={"message": message}, timeout=15)
        if response.status_code == 200:
            return True
        try:
            detail = response.json()
        except Exception:
            detail = response.text[:300]
        print(f"[Kumar FCM] send rejected: HTTP {response.status_code}: {str(detail)[:300]}")
    except Exception as exc:
        print(f"[Kumar FCM] send failed: {type(exc).__name__}: {exc}")
    return False


def _send_many(tokens: list[str], data: dict[str, str], *,
               android: dict[str, Any] | None = None,
               notification: dict[str, str] | None = None) -> int:
    unique = list(dict.fromkeys(str(token).strip() for token in tokens if str(token).strip()))
    if not unique:
        return 0
    session, project_id = _firebase_session()
    if session is None:
        return 0

    accepted = 0
    for token in unique:
        if _send_one(session, project_id, token, data, android=android,
                     notification=notification):
            accepted += 1
    print(f"[Kumar FCM] accepted={accepted}, token_count={len(unique)}")
    return accepted


def send_incoming_call(tokens: list[str], *, call_id: str, conv_id: str,
                       caller_name: str, video: bool) -> int:
    return _send_many(
        tokens,
        {
            "type": "incoming_call",
            "call_id": str(call_id)[:80],
            "conv_id": str(conv_id)[:80],
            "caller_name": str(caller_name)[:80],
            "video": "true" if video else "false",
            "body": "Входящий видеозвонок" if video else "Входящий голосовой звонок",
        },
        android={"priority": "HIGH", "ttl": "60s"},
    )


def send_missed_call(tokens: list[str], *, call_id: str, conv_id: str,
                     caller_name: str, video: bool) -> int:
    return _send_many(
        tokens,
        {
            "type": "missed_call",
            "call_id": str(call_id)[:80],
            "conv_id": str(conv_id)[:80],
            "caller_name": str(caller_name)[:80],
            "video": "true" if video else "false",
        },
        android={"priority": "HIGH", "ttl": "3600s"},
    )


def send_message_notification(tokens: list[str], *, conv_id: str, sender_name: str,
                              preview: str, sound: bool = True) -> int:
    return _send_many(
        tokens,
        {
            "type": "message",
            "conv_id": str(conv_id)[:80],
            "sender_name": str(sender_name)[:80],
            "preview": str(preview or "Новое сообщение")[:180],
            "sound": "true" if sound else "false",
        },
        android={"priority": "HIGH", "ttl": "86400s"},
    )


def send_app_update(tokens: list[str], *, build: int, apk_url: str, page_url: str) -> int:
    return _send_many(
        tokens,
        {
            "type": "app_update",
            "build": str(int(build)),
            "apk_url": str(apk_url)[:400],
            "page_url": str(page_url)[:400],
        },
        android={"priority": "NORMAL", "ttl": "604800s"},
    )


def send_admin_audio(tokens: list[str], *, audio_url: str, volume: float,
                     title: str = "Вам открытка от администратора!") -> int:
    vol = max(0.0, min(1.0, float(volume)))
    url = str(audio_url or "")[:500]
    if not url.startswith("https://"):
        return 0
    return _send_many(
        tokens,
        {
            "type": "admin_audio",
            "audio_url": url,
            "volume": f"{vol:.3f}",
            "title": str(title)[:80],
        },
        android={
            "priority": "HIGH",
            "ttl": "21600s",
            "notification": {
                "channel_id": "kumar_admin_audio",
                "sound": "default",
                "visibility": "PUBLIC",
            },
        },
        notification={
            "title": str(title)[:80],
            "body": "Открой Kumar, чтобы услышать открытку."[:120],
        },
    )


def send_app_announcement(tokens: list[str], *, build: int, title: str, body: str,
                          apk_url: str, page_url: str, campaign_id: str) -> int:
    return _send_many(
        tokens,
        {
            "type": "app_update",
            "build": str(int(build)),
            "campaign_id": str(campaign_id)[:80],
            "notification_title": str(title)[:80],
            "notification_body": str(body)[:180],
            "apk_url": str(apk_url)[:400],
            "page_url": str(page_url)[:400],
        },
        android={"priority": "HIGH", "ttl": "604800s"},
    )
