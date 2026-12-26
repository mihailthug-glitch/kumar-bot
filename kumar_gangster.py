"""Kumar's Telegram-only gangster persona and in-chat extortion events.

This module deliberately does not expose anything to the Mini App. All extortion
uses the existing in-game napas balance and the shared transaction ledger.
"""
from __future__ import annotations

import random
import re

from kumar_tx import credit, debit

# Per-player protection and per-chat activity are stored in the existing game snapshot.
PLAYER_COOLDOWN = 3 * 60 * 60
CHAT_COOLDOWN = 15 * 60
MIN_BALANCE = 1_000
MAX_LOOT = 500

OPENERS = [
    "Так, кто тут опять устроил цирк без лицензии?",
    "Я на минуту отошёл, а вы уже потеряли нить разговора.",
    "У кого есть аргумент посильнее этого унылого представления?",
    "Собрались, значит. Надеюсь, хоть мысли с собой захватили.",
    "Так, прекращаем этот фестиваль сомнительных решений.",
    "Кто сегодня отвечает за здравый смысл? Судя по чату, вакансия свободна.",
    "Я вижу движ, но пока не вижу ни одного убедительного человека.",
    "Тишина подозрительная. Кто-нибудь скажет что-то стоящее?",
    "Так, народ, у кого сегодня режим главного героя сломался?",
    "Кто тут самый смелый на клавиатуре? Выходи, разберёмся словами.",
    "Я вернулся. Надеюсь, вы успели придумать что-нибудь умнее прошлого раза.",
    "Чат, соберитесь. Даже случайный генератор идей сейчас полезнее.",
    "Кто запустил этот парад нелепых решений? Хочу поговорить с организатором.",
    "Так, мне уже скучно от вашей скромности. Кто начнёт спор?",
    "Есть тут кто-нибудь с характером, или все на энергосбережении?",
    "Я гляжу, здравый смысл опять взял выходной.",
    "Ну что, мыслители районного масштаба, чем удивите?",
    "Кто-нибудь рискнёт возразить мне по существу?",
]

TAUNTS = [
    "Ты эту мысль долго собирал или она сама так неудачно получилась?",
    "Уверенность у тебя чемпионская. Осталось подтянуть содержание.",
    "Аргумент звучит громко, но внутри подозрительно пусто.",
    "Ты сейчас так красиво промахнулся, что почти хочется аплодировать.",
    "С такой логикой даже навигатор попросит выйти и подумать.",
    "Не торопись, мысль ещё не успела догнать твои пальцы.",
    "Это была попытка убедить нас или просто проверка связи?",
    "Тебе бы иногда делать паузу перед отправкой. Хотя бы ради окружающих.",
    "Ты споришь так, будто победа выдаётся за количество сообщений.",
    "Смелое заявление. Жаль, доказательства решили не приходить.",
    "Я бы назвал это планом, но не хочу оскорблять слово «план».",
    "Ты сейчас сам себе подножку поставил и ещё требуешь реванш.",
    "Не путай громкость с правотой, чемпион.",
    "У тебя талант превращать простой вопрос в чрезвычайное происшествие.",
    "Вот это поворот. Даже сюжетные дыры покраснели.",
    "Ты так уверенно несёшь эту чушь, что я почти поверил в твою подготовку.",
    "Попробуй ещё раз, но на этот раз подключи голову к разговору.",
    "Я не придираюсь. Ты просто оставил слишком много поводов.",
    "В этой версии событий логика явно уволилась первой.",
    "Ты сейчас не проиграл спор. Ты устроил ему несчастный случай.",
]


def chat_state(bot):
    root = bot.get_global_data().setdefault("gameplay", {})
    state = root.setdefault("kumar_gangster", {})
    state.setdefault("players", {})
    state.setdefault("chats", {})
    state.setdefault("vault", {"balance": 0, "authority": 0})
    return state


# Признаки спора или вопроса ко всем: тут влезть уместно.
HOT_RE = re.compile(
    r"не согласен|не согласна|ты не прав|неправ|гонишь|бред|чушь|спорим|да ну|нифига|нихера|"
    r"докажи|кто прав|рассудите|как думаете|что думаете|пацаны|народ|кто-нибудь", re.IGNORECASE)


def should_interject(bot, chat_id: int, now: float, *, text: str, speakers: int) -> bool:
    """Стоит ли вообще предложить модели влезть в чужой разговор (она ещё может промолчать)."""
    if speakers < 2 or len(text.split()) < 3:
        return False
    chats = chat_state(bot)["chats"]
    key = str(chat_id)
    if now - float(chats.get(key, 0) or 0) < CHAT_COOLDOWN:
        return False
    if random.random() >= (0.5 if HOT_RE.search(text) else 0.07):
        return False
    chats[key] = now
    if len(chats) > 500:
        state = chat_state(bot)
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
    amount = min(MAX_LOOT, max(50, balance // 10), available)
    if amount <= 0:
        return None

    vault = state["vault"]
    debit(econ, amount, reason="Дань Кумару (игровое событие)", now=now)
    credit(vault, amount, reason="Дань Кумару (игровое событие)", now=now)
    return {"success": True, "amount": amount, "vault": int(vault.get("balance", 0))}
