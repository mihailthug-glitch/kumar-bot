"""Запрещённые слова и защита Кумара от самоповторов."""
import re
from difflib import SequenceMatcher

# «отжим/отжать/отжал/отжмёт» и «пустые крики» в любых формах
BANNED_RE = re.compile(
    r"\b(?:по)?отж(?:им|а[тлв]|ат|а\b|м[иеёу])\w*|\bпуст\w+\s+крик\w*|\bквас(?:а|у|ом|е|ы|ов|ам|ами|ах|ик\w*|ок|ку)?\b", re.IGNORECASE)

_COMMON = {"это", "что", "как", "так", "если", "или", "для", "уже", "ещё", "еще", "тебя",
           "меня", "тебе", "мне", "его", "она", "они", "там", "тут", "вот", "все", "всё",
           "только", "просто", "когда", "чтобы", "есть", "нет", "будет", "давай", "сам"}


def has_banned(text) -> bool:
    return bool(BANNED_RE.search(str(text or "")))


def strip_banned(text: str) -> str:
    """Выкидывает предложения с запрещёнными словами, остальное оставляет."""
    if not has_banned(text):
        return text
    parts = re.split(r"(?<=[.!?…])\s+|\n+", text)
    return " ".join(p for p in parts if p and not has_banned(p)).strip()


def _words(text: str) -> list[str]:
    return re.findall(r"[а-яёa-z0-9]+", str(text).lower().replace("ё", "е"))


def is_repetitive(reply: str, previous) -> bool:
    """Похож на недавний ответ: то же начало, почти тот же текст или общий кусок из 4 слов."""
    words = _words(reply)
    if len(words) < 3:
        return any(words == _words(old) for old in list(previous)[-8:])
    grams = {tuple(words[i:i + 4]) for i in range(len(words) - 3)}
    for number, old in enumerate(reversed(list(previous))):
        other = _words(old)
        if number < 8 and other[:3] == words[:3]:
            return True
        if SequenceMatcher(None, words, other).ratio() >= 0.6:
            return True
        if grams & {tuple(other[i:i + 4]) for i in range(len(other) - 3)}:
            return True
    return False


def overused_words(previous, limit: int = 12) -> list[str]:
    """Слова, встретившиеся минимум в трёх недавних ответах."""
    counts: dict[str, int] = {}
    for old in previous:
        for word in set(_words(old)):
            if len(word) > 2 and word not in _COMMON:
                counts[word] = counts.get(word, 0) + 1
    return sorted((w for w, c in counts.items() if c >= 3), key=lambda w: (-counts[w], w))[:limit]


def purge_memory(node) -> None:
    """Удаляет из сохранённой памяти строки с запрещёнными словами."""
    if isinstance(node, dict):
        for value in node.values():
            purge_memory(value)
    elif isinstance(node, list):
        node[:] = [x for x in node if not (isinstance(x, str) and has_banned(x))]
        for value in node:
            purge_memory(value)
