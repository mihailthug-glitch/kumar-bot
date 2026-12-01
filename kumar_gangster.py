"""Kumar's Telegram-only gangster persona and in-chat extortion events.

This module deliberately does not expose anything to the Mini App. All extortion
uses the existing in-game napas balance and the shared transaction ledger.
"""
from __future__ import annotations

import random

from kumar_tx import credit, debit

# Per-player protection and per-chat activity are stored in the existing game snapshot.
PLAYER_COOLDOWN = 3 * 60 * 60
CHAT_COOLDOWN = 12 * 60
MIN_BALANCE = 1_000
MAX_LOOT = 250

OPENERS = [
    "Так, район, кто тут самый разговорчивый? Есть вопросы к вашей финансовой дисциплине.",
    "Чё за собрание без главного по беспределу? Кумар на линии.",
    "Я смотрю, вы тут расслабились. Исправляю атмосферу.",
    "Тихо, граждане дивана. Сейчас будет проверка карманов… игровых.",
    "Кто разрешил вам тут жить без налога на наглость?",
    "У кого сегодня баланс толще языка? Сейчас проверим.",
    "Районный комитет по охреневшим лицам начинает заседание.",
    "Вы там не заскучали без моего тяжёлого мнения?",
    "Так, кто последний дерзил? У меня память хорошая, а настроение ещё лучше.",
    "Слишком спокойно. Подозрительно спокойно. Сейчас наведу движ.",
]

TAUNTS = [
    "Ты так уверенно пишешь, будто у тебя баланс не плачет по ночам.",
    "Слова громкие, а финансовая подушка, похоже, из салфетки.",
    "Не кипятись, легенда подъезда. Тебе ещё игровую экономику поднимать.",
    "Я бы поспорил, но у тебя аргументы явно в рассрочку.",
    "У тебя язык работает быстрее калькулятора. Это опасное сочетание.",
    "Не делай такое лицо, я даже через экран вижу, как баланс напрягся.",
    "Смелость засчитана. Адекватность пока ищем.",
    "Ты сейчас на серьёзных щах выдал такую хрень, что даже калькулятор завис.",
    "Полегче, гроза клавиатуры. Тут район, а не конкурс громких заявлений.",
    "Твои понты приняты. Возврату не подлежат.",
]


def chat_state(bot):
    root = bot.get_global_data().setdefault("gameplay", {})
    state = root.setdefault("kumar_gangster", {})
    state.setdefault("players", {})
    state.setdefault("chats", {})
    state.setdefault("vault", {"balance": 0, "authority": 0})
    return state


def should_interject(bot, chat_id: int, now: float, *, mentioned: bool) -> bool:
    """Occasional autonomous group interjection; direct calls always pass through."""
    state = chat_state(bot)
    chats = state["chats"]
    key = str(chat_id)
    last = float(chats.get(key, 0) or 0)
    if now - last < CHAT_COOLDOWN:
        return False
    # A direct call does not consume a proactive slot.
    if mentioned:
        return True
    if random.random() >= 0.085:
        return False
    chats[key] = now
    if len(chats) > 500:
        state["chats"] = dict(list(chats.items())[-350:])
    return True


def maybe_extort(bot, user_id: int, now: float) -> dict | None:
    """Small, capped, optional in-game NPC levy. Never touches real money."""
    state = chat_state(bot)
    players = state["players"]
    key = str(int(user_id))
    last = float(players.get(key, 0) or 0)
    if now - last < PLAYER_COOLDOWN:
        return None

    econ = bot.get_user_economy(int(user_id))
    balance = max(0, int(econ.get("balance", 0) or 0))
    if balance < MIN_BALANCE:
        return None

    # A failed shake-down is still an attempt, preventing repeated targeting.
    players[key] = now
    if len(players) > 5000:
        state["players"] = dict(list(players.items())[-3500:])
    if random.random() >= 0.42:
        return {"success": False, "amount": 0}

    available = max(0, balance - MIN_BALANCE)
    amount = min(MAX_LOOT, max(50, balance // 30), available)
    if amount <= 0:
        return None

    vault = state["vault"]
    debit(econ, amount, reason="Дань Кумару (игровое событие)", now=now)
    credit(vault, amount, reason="Дань Кумару (игровое событие)", now=now)
    return {"success": True, "amount": amount, "vault": int(vault.get("balance", 0))}
