"""Плеер района: хранение треков, проверка файлов, квоты и случайные обложки.

Чистая логика без aiohttp и Telegram, тестируется отдельно.

Что хранится:
- Сами файлы лежат на диске в папке треков (MUSIC_DIR или music_files рядом с ботом): база не раздувается.
- В общей памяти бота (global_data["music"]["tracks"]) лежит только метаданные: id, название, файл, размер, автор, обложка.

Права: загружать может любой игрок (с суточным лимитом), удалять только админы.
"""
from __future__ import annotations

import os
import random
import tempfile
import time
import uuid

MAX_BYTES = 10 * 1024 * 1024        # один трек
MAX_TRACKS = 100                     # всего в библиотеке
MAX_TOTAL_BYTES = 400 * 1024 * 1024  # всего на диске
USER_DAILY_LIMIT = 5                 # загрузок в сутки на обычного игрока (у админов без лимита)
TITLE_MAX = 80
DAY = 86400
COVER_PALETTES = 12                  # сколько цветовых схем знает клиент
COVER_GLYPHS = 12                    # сколько значков знает клиент


class MusicError(Exception):
    """Понятная пользователю ошибка (текст уходит в интерфейс)."""


# ----- папка и файлы -----------------------------------------------------------

def music_dir(base_dir: str) -> str:
    """Папка для треков. Переживает мусор: если на её месте лежит обычный файл, убираем его.

    Порядок: MUSIC_DIR из окружения, иначе base_dir/music_files, иначе временная папка системы.
    """
    wanted = (os.environ.get("MUSIC_DIR") or "").strip() or os.path.join(base_dir, "music_files")
    for path in (wanted, os.path.join(tempfile.gettempdir(), "kumar_music")):
        try:
            if os.path.exists(path) and not os.path.isdir(path):
                os.remove(path)          # пустой файл-«заглушка» из архива мешает создать папку
            os.makedirs(path, exist_ok=True)
            if os.access(path, os.W_OK):
                return path
        except OSError:
            continue
    raise MusicError("На сервере нет места для треков.")


def sniff(head: bytes):
    """Определяет аудио по первым байтам. Возвращает (расширение, mime) или None.

    Верим содержимому, а не имени и не заголовку от клиента: браузер часто даёт пустой mime.
    """
    h = bytes(head[:16])
    if len(h) < 4:
        return None
    if h[:3] == b"ID3":
        return ".mp3", "audio/mpeg"
    if h[0] == 0xFF and (h[1] & 0xF6) == 0xF0:
        return ".aac", "audio/aac"                   # ADTS
    if h[0] == 0xFF and (h[1] & 0xE0) == 0xE0:
        return ".mp3", "audio/mpeg"                  # кадр MPEG без ID3
    if h[4:8] == b"ftyp":
        return ".m4a", "audio/mp4"
    if h[:4] == b"OggS":
        return ".ogg", "audio/ogg"
    if h[:4] == b"RIFF" and h[8:12] == b"WAVE":
        return ".wav", "audio/wav"
    if h[:4] == b"fLaC":
        return ".flac", "audio/flac"
    if h[:4] == b"\x1aE\xdf\xa3":
        return ".webm", "audio/webm"
    return None


def clean_title(raw, fallback="Без названия") -> str:
    text = "".join(ch for ch in str(raw or "") if ch.isprintable()).strip()
    return text[:TITLE_MAX] or fallback


def random_cover(rng: random.Random | None = None) -> dict:
    """Случайная обложка: схема + значок. Рисует клиент (CSS), картинок на сервере нет."""
    r = rng or random
    return {"p": r.randrange(COVER_PALETTES), "g": r.randrange(COVER_GLYPHS), "a": r.randrange(8) * 45}


# ----- библиотека --------------------------------------------------------------

def store_of(global_data: dict) -> dict:
    store = global_data.setdefault("music", {"tracks": []})
    if not isinstance(store.get("tracks"), list):
        store["tracks"] = []
    return store


def total_bytes(store: dict) -> int:
    return sum(int(t.get("size") or 0) for t in store["tracks"])


def check_can_upload(store: dict, uid: int, is_admin: bool, now: float | None = None) -> None:
    """Проверки до приёма файла, чтобы не качать зря."""
    now = time.time() if now is None else now
    tracks = store["tracks"]
    if len(tracks) >= MAX_TRACKS:
        raise MusicError("Библиотека заполнена. Пусть админ удалит ненужные треки.")
    if total_bytes(store) >= MAX_TOTAL_BYTES:
        raise MusicError("Место под треки закончилось. Пусть админ удалит ненужные.")
    if not is_admin:
        today = sum(1 for t in tracks if int(t.get("by_id") or 0) == int(uid)
                    and now - float(t.get("ts") or 0) < DAY)
        if today >= USER_DAILY_LIMIT:
            raise MusicError(f"Лимит: {USER_DAILY_LIMIT} треков в сутки. Попробуй позже.")


def add_track(store: dict, *, uid: int, author: str, title: str, file: str, mime: str, size: int,
              now: float | None = None, rng: random.Random | None = None) -> dict:
    track = {
        "id": uuid.uuid4().hex[:12], "title": clean_title(title), "mime": mime, "file": file,
        "size": int(size), "ts": time.time() if now is None else now, "by": str(author)[:40],
        "by_id": int(uid), "cover": random_cover(rng),
    }
    store["tracks"].append(track)
    return track


def public_list(store: dict, directory: str) -> list[dict]:
    """Список для клиента. Заодно убираем записи, чей файл пропал (хостинг мог очистить диск)."""
    alive = []
    for t in store["tracks"]:
        name = str(t.get("file") or "")
        if name and os.path.isfile(os.path.join(directory, os.path.basename(name))):
            alive.append(t)
    if len(alive) != len(store["tracks"]):
        store["tracks"][:] = alive
    out = []
    for t in alive:
        cover = t.get("cover")
        if not isinstance(cover, dict):          # старые треки без обложки получают её один раз
            cover = random_cover()
            t["cover"] = cover
        out.append({
            "id": t.get("id"), "title": t.get("title") or "Без названия", "mime": t.get("mime") or "audio/mpeg",
            "ts": float(t.get("ts") or 0), "by": t.get("by") or "", "size": int(t.get("size") or 0),
            "cover": cover, "url": f"/music/{t.get('id')}",
        })
    out.sort(key=lambda x: -x["ts"])
    return out


def find_track(store: dict, tid: str) -> dict | None:
    tid = str(tid or "")
    return next((t for t in store["tracks"] if str(t.get("id")) == tid), None)


def delete_track(store: dict, directory: str, tid: str) -> dict:
    t = find_track(store, tid)
    if not t:
        raise MusicError("Трек не найден.")
    store["tracks"] = [x for x in store["tracks"] if x is not t]
    name = os.path.basename(str(t.get("file") or ""))
    try:
        if name:
            os.remove(os.path.join(directory, name))
    except OSError:
        pass
    return t
