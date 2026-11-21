"""KUMAR OS plan definitions, module catalog, feature matrix, centralized limits."""
from __future__ import annotations

from typing import Any

PRO_PRICE = 1_000_000

PLAN_FREE = "free"
PLAN_PRO = "pro"
PLAN_ULTRA = "ultra"

PLAN_ORDER = {
    PLAN_FREE: 0,
    PLAN_PRO: 1,
    PLAN_ULTRA: 2,
}

PLAN_LABELS = {
    PLAN_FREE: "KUMAR FREE",
    PLAN_PRO: "KUMAR PRO",
    PLAN_ULTRA: "KUMAR ULTRA",
}

PLAN_EMOJI = {
    PLAN_FREE: "FREE",
    PLAN_PRO: "PRO",
    PLAN_ULTRA: "ULTRA",
}

# ---------------------------------------------------------------------------
# Centralized limits — change here, not in handlers
# ---------------------------------------------------------------------------
LIMITS: dict[str, dict[str, Any]] = {
    PLAN_FREE: {
        "max_modules_on": 4,
        "max_automations": 2,
        "model_select": False,
        "backup_model": False,
        "auto_failover": False,
        "memory_depth": "basic",
        "automation_ai_condition": False,
        "account_binding": False,
    },
    PLAN_PRO: {
        "max_modules_on": 8,
        "max_automations": 15,
        "model_select": True,
        "backup_model": True,
        "auto_failover": True,
        "memory_depth": "full",
        "automation_ai_condition": True,
        "account_binding": True,
    },
    PLAN_ULTRA: {
        "max_modules_on": 8,
        "max_automations": 30,
        "model_select": True,
        "backup_model": True,
        "auto_failover": True,
        "memory_depth": "full",
        "automation_ai_condition": True,
        "account_binding": True,
    },
}


def get_limits(plan: str) -> dict[str, Any]:
    return dict(LIMITS.get(str(plan or PLAN_FREE).lower(), LIMITS[PLAN_FREE]))


FEATURES: dict[str, dict[str, Any]] = {
    "basic_settings": {
        "title": "Основные настройки",
        "desc": "Уведомления и компактный режим",
        "min_plan": PLAN_FREE,
    },
    "basic_ai_center": {
        "title": "Базовый ИИ-центр",
        "desc": "Стиль общения и статус моделей",
        "min_plan": PLAN_FREE,
    },
    "basic_stats": {
        "title": "Базовая статистика",
        "desc": "Сводка по OS",
        "min_plan": PLAN_FREE,
    },
    "module_toggle": {
        "title": "Управление модулями",
        "desc": "Включение доступных модулей",
        "min_plan": PLAN_FREE,
    },
    "pro_modules": {
        "title": "PRO-модули",
        "desc": "Расширенный каталог",
        "min_plan": PLAN_PRO,
    },
    "advanced_ai": {
        "title": "Расширенный ИИ",
        "desc": "Модели, failover, память",
        "min_plan": PLAN_PRO,
    },
    "automation_builder": {
        "title": "Конструктор автоматизаций",
        "desc": "Триггер → условие → действие",
        "min_plan": PLAN_PRO,
    },
    "extended_stats": {
        "title": "Расширенная статистика",
        "desc": "История и аналитика",
        "min_plan": PLAN_PRO,
    },
    "ultra_modules": {
        "title": "ULTRA-функции",
        "desc": "Эксклюзив",
        "min_plan": PLAN_ULTRA,
    },
    "priority_support": {
        "title": "Приоритет",
        "desc": "Приоритетный режим",
        "min_plan": PLAN_ULTRA,
    },
}

# status: ready | partial | dev
MODULES: dict[str, dict[str, Any]] = {
    "ai_memory": {
        "title": "AI Memory",
        "desc": "Персональная память ИИ: досье, стиль, архив",
        "min_plan": PLAN_FREE,
        "default": True,
        "status": "ready",
        "backend": "memory",
    },
    "voice_studio": {
        "title": "Voice Studio",
        "desc": "Озвучка текста (Edge TTS / ElevenLabs)",
        "min_plan": PLAN_FREE,
        "default": True,
        "status": "ready",
        "backend": "voice",
    },
    "ai_search": {
        "title": "AI Search",
        "desc": "Интеллектуальный веб-поиск",
        "min_plan": PLAN_PRO,
        "default": True,
        "status": "ready",
        "backend": "search",
    },
    "chat_analytics": {
        "title": "Chat Analytics",
        "desc": "Статистика переписок на подключённом аккаунте",
        "min_plan": PLAN_FREE,
        "default": False,
        "status": "ready",
        "backend": "chat_stats",
    },
    "rp_engine": {
        "title": "RP Engine",
        "desc": "Ролевые действия и сценарии общения",
        "min_plan": PLAN_PRO,
        "default": False,
        "status": "partial",
        "backend": "rp",
    },
    "autopilot": {
        "title": "AutoPilot",
        "desc": "Сценарии по новым сообщениям и ключевым словам; расписание и системные события в разработке",
        "min_plan": PLAN_PRO,
        "default": True,
        "status": "partial",
        "backend": "automation",
    },
    "media_studio": {
        "title": "Media Studio",
        "desc": "Генерация изображений и медиа-команды",
        "min_plan": PLAN_FREE,
        "default": True,
        "status": "ready",
        "backend": "media",
    },
    "account_manager": {
        "title": "Account Manager",
        "desc": "Подключённые Telegram-аккаунты (Telethon)",
        "min_plan": PLAN_PRO,
        "default": False,
        "status": "ready",
        "backend": "accounts",
    },
}

TRIGGERS = {
    "new_message": "Новое сообщение",
    "keyword": "Сообщение с ключевым словом",
    "schedule": "По времени",
    "system_event": "Системное событие",
    "manual": "Вручную",
}

CONDITIONS = {
    "always": "Без условия",
    "text_match": "Совпадение текста",
    "keyword": "Ключевое слово",
    "chat": "Выбранный чат",
    "ai_check": "Проверка через ИИ",
}

ACTIONS = {
    "notify": "Уведомить владельца",
    "draft_reply": "Подготовить ответ",
    "run_command": "Команда (отключена ради безопасности)",
    "ai_process": "ИИ-обработка",
    "log_event": "Записать в журнал",
}


def plan_rank(plan: str) -> int:
    return PLAN_ORDER.get(str(plan or PLAN_FREE).lower(), 0)


def has_feature(plan: str, feature_id: str) -> bool:
    feat = FEATURES.get(feature_id)
    if not feat:
        return False
    return plan_rank(plan) >= plan_rank(feat["min_plan"])


def can_use_module(plan: str, module_id: str) -> bool:
    mod = MODULES.get(module_id)
    if not mod:
        return False
    if mod.get("status") == "dev":
        return False
    return plan_rank(plan) >= plan_rank(mod["min_plan"])


def default_modules_for_plan(plan: str) -> dict[str, bool]:
    result: dict[str, bool] = {}
    for mid, meta in MODULES.items():
        if can_use_module(plan, mid):
            result[mid] = bool(meta.get("default", False))
        else:
            result[mid] = False
    return result


def module_is_toggleable(module_id: str) -> bool:
    meta = MODULES.get(module_id) or {}
    return meta.get("status") in ("ready", "partial")
