"""
Общие серверные утилиты social-слоя: валидация медиа, санитайзинг текста, rate limit.

Все пользовательские медиа (аватар, обложка, посты, сообщения, истории, сообщества)
должны проходить через validate_image / validate_attachment — клиенту не доверяем:
проверяются MIME из белого списка, корректность base64, magic bytes и размер.
"""
from __future__ import annotations

import base64
import binascii
import re
import time
from typing import Any

from kumar_gameplay import RuleError

# SVG намеренно запрещён (может содержать скрипты).
IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
VOICE_MIMES = {"audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/wav", "audio/x-wav"}
FILE_MIMES = {
    "application/pdf", "text/plain", "application/zip",
    "application/msword", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
VIDEO_MIMES = {"video/mp4", "video/webm", "video/3gpp"}


# лимиты в БАЙТАХ декодированного файла
MAX_IMAGE_BYTES = 150_000
MAX_AVATAR_BYTES = 300_000
MAX_COVER_BYTES = 600_000
MAX_VOICE_BYTES = 400_000
MAX_FILE_BYTES = 400_000
# Video payload is base64-encoded twice in E2E DMs; keep it under the 1 MB REST body limit.
MAX_VIDEO_BYTES = 450_000

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f‎‏‪-‮⁦-⁩]")


def clean_text(value: Any, limit: int, *, multiline: bool = False) -> str:
    """Убирает управляющие/bidi-символы, схлопывает пробелы, режет по длине."""
    s = _CTRL_RE.sub("", str(value or ""))
    if multiline:
        s = "\n".join(" ".join(line.split()) for line in s.strip().splitlines())
    else:
        s = " ".join(s.split())
    return s[:limit]


def _magic_ok(mime: str, raw: bytes) -> bool:
    if mime == "image/png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/jpeg":
        return raw.startswith(b"\xff\xd8\xff")
    if mime == "image/gif":
        return raw[:6] in (b"GIF87a", b"GIF89a")
    if mime == "image/webp":
        return raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    if mime == "video/mp4":
        return len(raw) >= 12 and raw[4:8] == b"ftyp"
    if mime == "video/webm":
        return raw.startswith(b"\x1a\x45\xdf\xa3")
    if mime == "video/3gpp":
        return len(raw) >= 12 and raw[4:8] == b"ftyp"
    if mime == "application/pdf":
        return raw.startswith(b"%PDF")
    if mime == "application/zip":
        return raw.startswith(b"PK")
    if mime == "audio/ogg":
        return raw.startswith(b"OggS")
    if mime == "audio/webm":
        return raw.startswith(b"\x1a\x45\xdf\xa3")
    if mime in ("audio/wav", "audio/x-wav"):
        return raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
    return True  # остальные — только по whitelist MIME + размеру


def _decode(data: Any) -> bytes:
    s = str(data or "")
    if s.startswith("data:") and "," in s:
        s = s.split(",", 1)[1]
    try:
        return base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise RuleError("Некорректные данные файла (base64).")


def validate_media(raw: Any, *, kinds: set[str], max_bytes: int, name_limit: int = 80) -> dict:
    """Возвращает нормализованный {mime, data, size[, name]} или бросает RuleError."""
    if not isinstance(raw, dict):
        raise RuleError("Некорректное вложение.")
    mime = str(raw.get("mime") or "").strip().lower()[:80]
    if mime not in kinds:
        raise RuleError("Недопустимый тип файла.")
    # base64 раздувает на 4/3 — отсекаем заранее, до декодирования
    data = raw.get("data")
    if not isinstance(data, str) or not data or len(data) > int(max_bytes * 1.4) + 200:
        raise RuleError("Файл слишком большой или пустой.")
    body = _decode(data)
    if not body or len(body) > max_bytes:
        raise RuleError(f"Файл больше {max_bytes // 1000} KB.")
    if not _magic_ok(mime, body):
        raise RuleError("Содержимое файла не соответствует его типу.")
    out = {"mime": mime, "data": base64.b64encode(body).decode("ascii"), "size": len(body)}
    if raw.get("name"):
        out["name"] = clean_text(raw.get("name"), name_limit)
    if raw.get("duration") is not None:
        try:
            out["duration"] = max(0, min(600, int(raw["duration"])))
        except (TypeError, ValueError):
            pass
    return out


def validate_image(raw: Any, *, max_bytes: int = MAX_IMAGE_BYTES) -> dict:
    return validate_media(raw, kinds=IMAGE_MIMES, max_bytes=max_bytes)


def validate_attachment(msg_type: str, raw: Any) -> dict:
    if msg_type == "image":
        return validate_media(raw, kinds=IMAGE_MIMES, max_bytes=MAX_IMAGE_BYTES)
    if msg_type == "voice":
        return validate_media(raw, kinds=VOICE_MIMES, max_bytes=MAX_VOICE_BYTES)
    if msg_type == "file":
        if isinstance(raw, dict) and str(raw.get("mime") or "").strip().lower() in VIDEO_MIMES:
            return validate_media(raw, kinds=VIDEO_MIMES, max_bytes=MAX_VIDEO_BYTES)
        return validate_media(raw, kinds=FILE_MIMES, max_bytes=MAX_FILE_BYTES)
    raise RuleError("Неизвестный тип вложения.")


def rate_limit(B, uid: int, bucket: str, limit: int, window: float = 60.0) -> None:
    """Скользящее окно в economy[uid]["_rl"]; бросает RuleError при превышении."""
    econ = B.get_user_economy(int(uid))
    rl = econ.setdefault("_rl", {})
    now = time.time()
    hits = [t for t in (rl.get(bucket) or []) if now - float(t) < window]
    if len(hits) >= limit:
        rl[bucket] = hits
        raise RuleError("Слишком часто. Подожди немного.")
    hits.append(now)
    rl[bucket] = hits[-limit:]


def safe_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))
