"""Bounded decoding for explicitly user-authorized Android screen images."""

import base64
from typing import Any

MAX_SCREEN_IMAGE_BYTES = 180_000
MAX_SCREEN_IMAGE_B64_CHARS = 250_000


def decode_screen_image(encoded: Any) -> tuple[bytes, str] | None:
    """Accept only bounded JPEG/PNG base64 payloads; never persist the decoded bytes."""
    if not isinstance(encoded, str) or not encoded or len(encoded) > MAX_SCREEN_IMAGE_B64_CHARS:
        return None
    try:
        data = base64.b64decode(encoded, validate=True)
    except Exception:
        return None
    if not data or len(data) > MAX_SCREEN_IMAGE_BYTES:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return data, "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return data, "image/png"
    return None
