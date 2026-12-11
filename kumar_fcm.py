"""Optional Firebase Cloud Messaging delivery for Kumar incoming calls.

Configure FIREBASE_SERVICE_ACCOUNT_JSON as a hosting secret containing the
Firebase service-account JSON. No credential material belongs in source control.
"""
from __future__ import annotations

import json
import os
import threading

_lock = threading.Lock()
_app = None


def _firebase_app():
    global _app
    if _app is not None:
        return _app
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        return None
    with _lock:
        if _app is not None:
            return _app
        try:
            import firebase_admin
            from firebase_admin import credentials
            info = json.loads(raw)
            try:
                _app = firebase_admin.get_app("kumar-fcm")
            except ValueError:
                _app = firebase_admin.initialize_app(
                    credentials.Certificate(info), name="kumar-fcm"
                )
            return _app
        except Exception as exc:
            print(f"[Kumar FCM] initialization failed: {type(exc).__name__}")
            return None


def send_incoming_call(tokens: list[str], *, call_id: str, conv_id: str,
                       caller_name: str, video: bool) -> int:
    """Send high-priority data messages; return number accepted by FCM."""
    if not tokens:
        return 0
    app = _firebase_app()
    if app is None:
        return 0
    try:
        from firebase_admin import messaging
        message = messaging.MulticastMessage(
            tokens=list(dict.fromkeys(tokens))[:500],
            data={
                "type": "incoming_call",
                "call_id": str(call_id)[:80],
                "conv_id": str(conv_id)[:80],
                "caller_name": str(caller_name)[:80],
                "video": "true" if video else "false",
                "body": "Входящий видеозвонок" if video else "Входящий голосовой звонок",
            },
            android=messaging.AndroidConfig(priority="high", ttl=60 * 1000),
        )
        result = messaging.send_each_for_multicast(message, app=app)
        return int(result.success_count)
    except Exception as exc:
        print(f"[Kumar FCM] send failed: {type(exc).__name__}")
        return 0


def send_missed_call(tokens: list[str], *, call_id: str, conv_id: str,
                     caller_name: str, video: bool) -> int:
    """Tell the callee's devices the call is over unanswered: clear the ringing notification, show a missed-call one."""
    if not tokens:
        return 0
    app = _firebase_app()
    if app is None:
        return 0
    try:
        from firebase_admin import messaging
        message = messaging.MulticastMessage(
            tokens=list(dict.fromkeys(tokens))[:500],
            data={
                "type": "missed_call",
                "call_id": str(call_id)[:80],
                "conv_id": str(conv_id)[:80],
                "caller_name": str(caller_name)[:80],
                "video": "true" if video else "false",
            },
            android=messaging.AndroidConfig(priority="high", ttl=3600 * 1000),
        )
        result = messaging.send_each_for_multicast(message, app=app)
        return int(result.success_count)
    except Exception as exc:
        print(f"[Kumar FCM] missed-call send failed: {type(exc).__name__}")
        return 0


def send_message_notification(tokens: list[str], *, conv_id: str, sender_name: str,
                              preview: str, sound: bool = True) -> int:
    """Send a data-only chat notification; per-chat mute/preview/sound are decided by the caller."""
    if not tokens:
        return 0
    app = _firebase_app()
    if app is None:
        return 0
    try:
        from firebase_admin import messaging
        message = messaging.MulticastMessage(
            tokens=list(dict.fromkeys(tokens))[:500],
            data={
                "type": "message",
                "conv_id": str(conv_id)[:80],
                "sender_name": str(sender_name)[:80],
                "preview": str(preview or "Новое сообщение")[:180],
                "sound": "true" if sound else "false",
            },
            android=messaging.AndroidConfig(priority="high", ttl=24 * 3600 * 1000),
        )
        return int(messaging.send_each_for_multicast(message, app=app).success_count)
    except Exception as exc:
        print(f"[Kumar FCM] message send failed: {type(exc).__name__}")
        return 0


def send_app_update(tokens: list[str], *, build: int, apk_url: str, page_url: str) -> int:
    """Announce a new app build; the app shows a notification with a download link."""
    if not tokens:
        return 0
    app = _firebase_app()
    if app is None:
        return 0
    try:
        from firebase_admin import messaging
        message = messaging.MulticastMessage(
            tokens=list(dict.fromkeys(tokens))[:500],
            data={"type": "app_update", "build": str(int(build)), "apk_url": str(apk_url)[:400], "page_url": str(page_url)[:400]},
            android=messaging.AndroidConfig(priority="normal", ttl=7 * 24 * 3600 * 1000),
        )
        return int(messaging.send_each_for_multicast(message, app=app).success_count)
    except Exception as exc:
        print(f"[Kumar FCM] app-update send failed: {type(exc).__name__}")
        return 0


def send_admin_audio(tokens: list[str], *, audio_url: str, volume: float,
                     title: str = "Вам открытка от администратора!") -> int:
    """Admin postcard: system notification for every client + data payload for new APKs that play the file.

    Old APK builds cannot play custom audio (no handler). They still show the notification
    title/body via the FCM notification payload.
    """
    if not tokens:
        return 0
    app = _firebase_app()
    if app is None:
        return 0
    vol = max(0.0, min(1.0, float(volume)))
    url = str(audio_url or "")[:500]
    if not url.startswith("https://"):
        return 0
    try:
        from firebase_admin import messaging
        message = messaging.MulticastMessage(
            tokens=list(dict.fromkeys(tokens))[:500],
            # Notification payload: shown by Android even when the app is killed / old build.
            notification=messaging.Notification(
                title=str(title)[:80],
                body="Открой Kumar, чтобы услышать открытку."[:120],
            ),
            data={
                "type": "admin_audio",
                "audio_url": url,
                "volume": f"{vol:.3f}",
                "title": str(title)[:80],
            },
            android=messaging.AndroidConfig(
                priority="high",
                ttl=6 * 3600 * 1000,
                notification=messaging.AndroidNotification(
                    channel_id="kumar_admin_audio",
                    sound="default",
                    priority="high",
                    visibility="public",
                ),
            ),
        )
        return int(messaging.send_each_for_multicast(message, app=app).success_count)
    except Exception as exc:
        print(f"[Kumar FCM] admin-audio send failed: {type(exc).__name__}: {exc}")
        return 0


def send_app_announcement(tokens: list[str], *, build: int, title: str, body: str,
                          apk_url: str, page_url: str, campaign_id: str) -> int:
    """Broadcast a visible app-update notification, including to older Android clients."""
    unique = list(dict.fromkeys(str(t).strip() for t in tokens if str(t).strip()))
    if not unique:
        return 0
    app = _firebase_app()
    if app is None:
        return 0
    try:
        from firebase_admin import messaging
        sent = 0
        # FCM multicast accepts at most 500 registration tokens per request.
        for offset in range(0, len(unique), 500):
            chunk = unique[offset:offset + 500]
            # Data-only + high priority is intentional: it always reaches
            # KumarFirebaseMessagingService, which creates the channel and a
            # notification with a working APK deep link in foreground and background.
            message = messaging.MulticastMessage(
                tokens=chunk,
                data={
                    "type": "app_update",
                    "build": str(int(build)),
                    "campaign_id": str(campaign_id)[:80],
                    "notification_title": str(title)[:80],
                    "notification_body": str(body)[:180],
                    "apk_url": str(apk_url)[:400],
                    "page_url": str(page_url)[:400],
                },
                android=messaging.AndroidConfig(
                    priority="high",
                    ttl=7 * 24 * 3600 * 1000,
                ),
            )
            result = messaging.send_each_for_multicast(message, app=app)
            sent += int(result.success_count)
            if result.failure_count:
                reasons = []
                for item in result.responses:
                    if not item.success and item.exception:
                        reason = f"{type(item.exception).__name__}: {item.exception}"
                        if reason not in reasons:
                            reasons.append(reason[:180])
                        if len(reasons) >= 3:
                            break
                print(f"[Kumar FCM] app-announcement chunk: success={result.success_count}, failed={result.failure_count}, reasons={reasons}")
        print(f"[Kumar FCM] app-announcement accepted={sent}, token_count={len(unique)}")
        return sent
    except Exception as exc:
        print(f"[Kumar FCM] app-announcement send failed: {type(exc).__name__}: {exc}")
        return 0

