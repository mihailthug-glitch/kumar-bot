"""Quality controls for Kumar's text assistant.

This module keeps request classification and model ordering deterministic and
unit-testable. It deliberately does not implement image or code generation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


RUSSIAN_ONLY_INSTRUCTION = """ЯЗЫК ОТВЕТА (ОБЯЗАТЕЛЬНО):\n- Всегда отвечай только на русском языке, независимо от языка входящего сообщения и языка найденных источников.\n- Не переключайся на английский или польский и не добавляй иностранные фразы ради стиля.\n- Имена собственные, названия моделей, брендов, команд и общепринятые технические термины можно оставлять в оригинальном написании.\n- Если пользователь просит перевод, переведи только запрошенный фрагмент на нужный язык, а объяснение и остальной ответ оставь на русском.\n- Цитаты и названия источников сохраняй в оригинале только когда это необходимо для точности."""


_COMPLEX_RE = re.compile(
    r"(?i)(подробн|детальн|объясни|объяснить|разбер|разбор|проанализ|анализ|"
    r"сравни|сравнен|пошаг|по шагам|инструкц|план|стратег|почему|"
    r"причин|плюс\w*|минус\w*|выбрать|помоги с выбором|диагност|"
    r"ошибк|архитектур|оцени|рассчитай|рассчитать|исследован|"
    r"в чём разниц|в чем разниц|как лучше|как работает|что лучше)"
)
_DEEP_RE = re.compile(
    r"(?i)(полный аудит|глубок\w* анализ|максимально подробн|"
    r"комплексн\w* разбор|разложи по полочкам|составь подробн\w* план|"
    r"сделай аудит|сделай полный разбор)"
)
_SIMPLE_RE = re.compile(
    r"(?i)^(?:(?:привет|прив|здаров|здравствуй|ку|хай|йо)"
    r"(?:[, ]+(?:кумар|бро|брат))?|спасибо|спс|понял|понятно|ок|окей|"
    r"ага|да|нет|ясно|бывает)[!.?… ]*$"
)


@dataclass(frozen=True)
class ChatGenerationProfile:
    mode: str
    thinking_level: str
    temperature: float
    max_output_tokens: int
    timeout_seconds: float

    def for_model(self, model_name: str) -> dict[str, int | float | str]:
        """Build only parameters supported by the selected Gemini family."""
        config: dict[str, int | float | str] = {
            "temperature": self.temperature,
            "max_output_tokens": self.max_output_tokens,
        }
        model = str(model_name or "").lower()
        if model.startswith(("gemini-4-", "gemini-3-")):
            level = self.thinking_level
            if level == "xhigh" and ("carbon" in model or "argon" in model):
                level = "high"
            config["thinking_level"] = level
        return config


def classify_chat_request(text: str, *, fast_mode: bool = False) -> ChatGenerationProfile:
    """Allocate reasoning by intent instead of forcing every query into fast mode."""
    value = str(text or "").strip()
    words = re.findall(r"\w+", value, flags=re.UNICODE)
    if _DEEP_RE.search(value):
        return ChatGenerationProfile("deep", "xhigh", 0.4, 16384, 45.0)
    if _COMPLEX_RE.search(value) or len(words) >= 55 or len(value) >= 420:
        return ChatGenerationProfile("reasoning", "high", 0.48, 10240, 35.0)
    if _SIMPLE_RE.fullmatch(value):
        return ChatGenerationProfile("quick", "low", 0.72, 2048, 16.0)
    if fast_mode:
        return ChatGenerationProfile("quick", "low", 0.78, 2048, 16.0)
    return ChatGenerationProfile("standard", "medium", 0.62, 6144, 25.0)


def rank_gemini_models(
    models: list[str] | tuple[str, ...],
    *,
    preferred_model: str = "",
    last_working_model: str = "",
    limit: int = 6,
) -> list[str]:
    """Prefer the configured model; otherwise favour Hydrogen and stable text models.

    Paid-only frontier models are not selected implicitly. Setting
    GEMINI_TEXT_MODEL explicitly is an intentional opt-in to that model/tier.
    """
    clean: list[str] = []
    for item in models:
        name = str(item or "").strip().removeprefix("models/")
        if name and name not in clean:
            clean.append(name)

    preferred = str(preferred_model or "").strip().removeprefix("models/")
    if preferred:
        clean = [preferred] + [name for name in clean if name != preferred]

    premium = {"gemini-4-carbon", "gemini-4-neon", "gemini-4-argon"}
    if not preferred:
        clean = [name for name in clean if name.lower() not in premium]

    def priority(name: str) -> tuple[int, str]:
        low = name.lower()
        order = (
            ("gemini-4-hydrogen", 0),
            ("gemini-3.8-flash", 1),
            ("gemini-3.6-flash", 2),
            ("gemini-3.5-flash", 3),
            ("gemini-3.1-pro", 4),
            ("gemini-3.1-flash", 5),
            ("gemini-2.5-flash", 6),
            ("gemini-2.0-flash", 7),
        )
        for marker, rank in order:
            if marker in low:
                return rank, low
        if "flash" in low and "lite" not in low:
            return 8, low
        if "lite" in low:
            return 9, low
        return 10, low

    if preferred:
        head = clean[0]
        tail = sorted(clean[1:], key=priority)
        ranked = [head] + tail
    else:
        ranked = sorted(clean, key=priority)

    # Reuse a known-good model only when it is already among the top two
    # quality tiers. A stale/weak model must not pin the assistant forever.
    previous = str(last_working_model or "").strip()
    if previous in ranked and ranked.index(previous) <= 1:
        ranked.remove(previous)
        ranked.insert(0, previous)
    return ranked[: max(1, int(limit))]



def append_russian_only_instruction(system_prompt: str) -> str:
    """Apply the Russian-only response rule to every assistant route."""
    base = str(system_prompt or "").strip()
    if RUSSIAN_ONLY_INSTRUCTION in base:
        return base
    return f"{base}\n\n{RUSSIAN_ONLY_INSTRUCTION}" if base else RUSSIAN_ONLY_INSTRUCTION
