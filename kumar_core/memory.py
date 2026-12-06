"""Privacy-conscious normalization of model-proposed memory records."""

from typing import Any

_LIMITS = {
    "fact": {"text": 200},
    "project": {"name": 80, "summary": 700, "status": 40},
    "episode": {"title": 100, "detail": 600},
    "knowledge": {"topic": 100, "content": 900},
    "task": {"task": 180, "status": 32, "result": 500},
}
_REQUIRED = {
    "fact": ("text",),
    "project": ("name", "summary"),
    "episode": ("title", "detail"),
    "knowledge": ("topic", "content"),
    "task": ("task", "status"),
}


def sanitize_memory_suggestions(raw: Any) -> list[str | dict[str, str]]:
    """Allow-list short memory suggestions; device-side storage applies privacy filters."""
    if not isinstance(raw, list):
        return []
    safe: list[str | dict[str, str]] = []
    for item in raw[:5]:
        if isinstance(item, str):
            value = item.strip()[:200]
            if value:
                safe.append(value)
            continue
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type", "")).strip().lower()
        schema = _LIMITS.get(kind)
        if schema is None:
            continue
        record: dict[str, str] = {"type": kind}
        for key, limit in schema.items():
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                record[key] = value.strip()[:limit]
        if all(record.get(key) for key in _REQUIRED[kind]):
            safe.append(record)
    return safe
