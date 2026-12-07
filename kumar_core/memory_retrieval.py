"""Dependency-free relevance ranking for Kumar's per-chat conversation archive.

This is lexical BM25-style retrieval with Russian/English normalization and phrase
boosts. It deliberately does not pretend to be embedding-based semantic search.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Iterable


_TOKEN_RE = re.compile(r"[а-яёa-z0-9]{2,}", re.IGNORECASE)
_STOP_WORDS = {
    "это", "как", "что", "когда", "где", "если", "или", "для", "при",
    "про", "его", "она", "они", "оно", "мне", "меня", "тебя", "тут", "на", "по", "из",
    "там", "уже", "ещё", "еще", "так", "вот", "быть", "был", "была",
    "the", "and", "for", "with", "that", "this", "you", "your", "are",
    "was", "were", "from", "have", "has", "had", "как-то",
}
_RU_SUFFIXES = (
    "иями", "ями", "ами", "ского", "скому", "ская", "ские", "ском", "цком", "ого", "ему", "ыми", "ими", "ать", "ять",
    "ить", "еть", "ться", "ится", "ится", "ами", "ией", "иям",
    "ов", "ев", "ей", "ам", "ям", "ах", "ях", "ом", "ем", "ой",
    "ый", "ий", "ая", "яя", "ое", "ее", "ые", "ие", "ую", "юю",
    "ала", "ало", "али", "ала", "или", "ила", "ило", "ил", "ал", "ял", "ла", "ли", "ло",
    "а", "я", "ы", "и", "е", "у", "ю",
)
_EN_SUFFIXES = ("ingly", "edly", "ing", "ed", "ies", "es", "s")


def _normalize_token(token: str) -> str:
    token = token.lower().replace("ё", "е")
    if re.search(r"[а-я]", token):
        for suffix in _RU_SUFFIXES:
            if len(token) - len(suffix) >= 3 and token.endswith(suffix):
                return token[:-len(suffix)]
        return token
    for suffix in _EN_SUFFIXES:
        if len(token) - len(suffix) >= 3 and token.endswith(suffix):
            return token[:-len(suffix)] + ("y" if suffix == "ies" else "")
    return token


def tokenize(text: str) -> list[str]:
    return [
        normalized for raw in _TOKEN_RE.findall(str(text or ""))
        if raw.lower() not in _STOP_WORDS
        for normalized in [_normalize_token(raw)]
        if len(normalized) >= 2
    ]


def rank_memory_entries(
    query: str,
    entries: Iterable[str],
    limit: int = 8,
    excluded: Iterable[str] = (),
) -> list[tuple[float, str]]:
    """Return (score, entry) pairs, highest relevance first."""
    query_tokens = tokenize(query)
    if not query_tokens or limit <= 0:
        return []

    query_counts = Counter(query_tokens)
    query_terms = set(query_counts)
    excluded_set = set(excluded)
    docs = []
    for entry in entries:
        text = str(entry or "").strip()
        if not text or text in excluded_set:
            continue
        tokens = tokenize(text)
        if tokens:
            docs.append((text, tokens, Counter(tokens)))

    if not docs:
        return []

    doc_freq = Counter()
    for _, _, counts in docs:
        doc_freq.update(set(counts))
    avg_len = sum(len(tokens) for _, tokens, _ in docs) / len(docs)
    total_docs = len(docs)
    query_phrase = " ".join(query_tokens)
    scored = []

    for text, tokens, counts in docs:
        doc_len = len(tokens)
        score = 0.0
        matched = 0
        for term, qtf in query_counts.items():
            tf = counts.get(term, 0)
            if not tf:
                continue
            matched += 1
            idf = math.log(1.0 + (total_docs - doc_freq[term] + 0.5) /
                           (doc_freq[term] + 0.5))
            denom = tf + 1.2 * (1.0 - 0.75 + 0.75 * doc_len / max(avg_len, 1.0))
            score += idf * (tf * 2.2 / denom) * (1.0 + math.log(qtf))
        if not matched:
            continue
        coverage = matched / max(len(query_terms), 1)
        score *= 0.65 + 0.35 * coverage
        normalized_doc = " ".join(tokens)
        if len(query_tokens) > 1 and query_phrase in normalized_doc:
            score *= 1.35
        scored.append((score, text))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored[:limit]



def exclude_active_messages(
    active_history: Iterable[str],
    archived_messages: Iterable[str],
) -> list[str]:
    """Drop exact messages already in the short-term window.

    Archive rows have a timestamp prefix; chat-history rows may include a
    Telegram user id. Comparing their extracted bodies avoids substring-based
    false positives and duplicate context injection.
    """
    def body(value: str) -> str:
        text = re.sub(r"^\\[[^]]+\\]\\s*", "", str(value or "").strip())
        if ": " in text:
            text = text.split(": ", 1)[1]
        return " ".join(text.casefold().split())

    active_bodies = {body(item) for item in active_history if body(item)}
    return [
        item for item in archived_messages
        if body(item) and body(item) not in active_bodies
    ]
