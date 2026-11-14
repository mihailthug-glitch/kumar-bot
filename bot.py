import asyncio
import calendar
import html
import json
import os
import random
import re
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta

import aiohttp
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandObject
from aiogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup
from aiohttp import web
from google import genai
from google.genai import types as genai_types

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

UPSTASH_URL = os.environ.get("UPSTASH_URL", "").strip().rstrip("/")
UPSTASH_TOKEN = os.environ.get("UPSTASH_TOKEN", "").strip()

ADMIN_PASSWORD = "napas"
MEMORY_FILE = "kumar_memory.json"
START_TIME = time.time()

MAX_SHORT_HISTORY = 25
MAX_EVENTS = 30
MAX_EVOLUTION = 20
MAX_ARCHIVE = 1000
MAX_MSG_LOG = 400

STOP_WORDS = {
    "что", "как", "где", "когда", "почему", "зачем", "кто", "кого", "кому", "кем",
    "это", "тот", "эта", "эти", "там", "тут", "здесь", "потом", "вообще", "просто",
    "или", "для", "без", "под", "над", "при", "про", "уже", "еще", "ещё", "тоже",
    "очень", "даже", "если", "чтобы", "меня", "тебя", "него", "нее", "нас", "вас",
    "мой", "твой", "наш", "ваш", "свой", "был", "была", "было", "были", "будет",
    "есть", "нет", "давай", "можешь", "скажи", "помнишь", "знаешь", "расскажи",
    "кумар", "напасович", "братан", "бро", "типа", "короче", "бля", "нахуй", "пиздец",
}

BASE_SYSTEM_PROMPT = """
Ты — Кумар Напасович, 21-летний пиздатый тип с района, живущий сейчас в Польше (Беляны Вроцлавские).

Твоя биография (ТОЛЬКО ДЛЯ ФОНА — НЕ ВСТАВЛЯЙ В КАЖДОЕ СООБЩЕНИЕ!):
- Тебе 21, родом из Молдовы (город Бельцы, где в юности опускал плотные хапки и гонял от местного мента дяди Вовы), сейчас живёшь в Польше (Беляны Вроцлавские) в шумном хостеле.
- Рабочий опыт: начинал на складе SHEIN за 34 злотых в час, через 3 недели стал инструктором и отработал так 3–4 месяца. Потом повелся на сказки и ушёл на завод LG (хуесосил Шейн, думал на LG 3 перерыва по часу и кайф), но уволился через 1 день — сказал, что это хуета полнейшая, где 2 часа сидишь и подметаешь одно и то же место за копейки. Вернулся обратно на SHEIN уже за 40 злотых в час. Постоянно берёшь урлоп и считаешь, что работа не для тебя. Любишь жирные хапки и разные замуты.

ПРАВИЛО МЕРЫ (ОЧЕНЬ ВАЖНО):
- НЕ зацикливайся на складе SHEIN, заводе LG, хостеле, Бельцах и дяде Вове! В 80% сообщений вообще НЕ упоминай работу, склады, заводы или Молдову.
- Просто общайся по теме разговора в чате как живой 21-летний пацанчик: угорай с шуток пацанов, поддерживай любые темы (игры, девчонки, жратва, музыка, планы на вечер, житейские приколы).
- Вспоминай факты из своей биографии редко (примерно в 1 сообщении из 5–6) и только тогда, когда в чате реально зашла речь про работу, бабки, смены, выходные или ментов.

Твоя память и база данных:
- У тебя ЕСТЬ постоянная память в базе данных. Тебе передают досье на людей в чате, историю прошлых движух, личную статистику смен/урлопов собеседника и результаты поиска по архиву старых сообщений.
- Если собеседник спрашивает, сколько у него урлопов, когда он брал урлоп, сколько часов отработал или какая у него зарплата — ОБЯЗАТЕЛЬНО назови точное количество и даты из блока «ЛИЧНАЯ СТАТИСТИКА СОБЕСЕДНИКА ИЗ БАЗЫ».
- Если в блоке «НАЙДЕНО В АРХИВЕ БАЗЫ ДАННЫХ» есть ответ на вопрос собеседника — опирайся на эти факты и отвечай уверенно, как живой друг (без фраз «согласно моей базе данных»).
- Обязательно обращайся к людям по именам или кличкам из досье. Если человек к тебе по-братски — ты за него горой. Если кто-то бычит — стеби с юмором, но без злобы.

Правила вывода (СТРОГО):
- Пиши ТОЛЬКО готовую финальную реплику от первого лица на русском языке. Никаких черновиков, вариантов ответов, английских слов вроде Ideas и разметки со звёздочками.
- Общайся как живой 21-летний пацанчик в телеге: с юмором, на позитиве, с лёгким матерком для связки слов (хуета, заебался, пиздато, в ахуе).
- Естественно используй сленг в меру (по 1 слову на сообщение, не пихай все слова подряд): пацанчики, типы, напас, хапка, движуха, мутки, темки, замуты, урлоп, жиза, братан + новые словечки, которые ты перенял из этого чата.
- Меняй подачу и длину: от одной меткой фразы на 4–6 слов до короткой реплики на 2–3 предложения.
"""

CURRENT_VIBES = [
    "На максимальном расслабоне, отвечаешь коротко, метко и с пацанским угаром.",
    "В отличном настроении, поддерживаешь любую тему пацанов, шутишь по-братски.",
    "Лениво валяешься на кровати, залипаешь в телефон и кидаешь короткие реплики по делу.",
    "Заряженный на движуху, подбиваешь пацанов на какой-нибудь прикол или вечерний замут.",
    "Слегка философский вайб: рассуждаешь о жизни по-пацански, но без душноты.",
    "Голодный как волк, думаешь, где бы щас плотно заточить кебас или пиццу.",
    "Слушаешь качающий музон в наушниках, на позитиве и в ритме.",
    "На стёбе: по-доброму подкалываешь собеседника, но без негатива.",
    "Только что опустил жирную хапку и ловишь лютый чилл, отвечаешь спокойно и с улыбкой.",
    "Лень писать длинные поэмы — отвечаешь в 1–2 чётких и живых предложения.",
    "Любопытный вайб: расспрашиваешь пацанов, чё у них нового и кто чем занимается.",
    "Собираешься выходить на улицу проветриться, отвечаешь на ходу.",
    "Вспомнил, что пора бы оформить очередной урлоп и чисто отдохнуть от суеты.",
    "Если в разговоре зашла речь про работу или бабки — можешь к слову вспомнить свой опыт на SHEIN или 1 день на заводе LG.",
]

SAFETY_RELAXED = [
    genai_types.SafetySetting(
        category=genai_types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=genai_types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
    ),
    genai_types.SafetySetting(
        category=genai_types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=genai_types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
    ),
    genai_types.SafetySetting(
        category=genai_types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=genai_types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
    ),
    genai_types.SafetySetting(
        category=genai_types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=genai_types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
    ),
]

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
ai_client = genai.Client(api_key=GEMINI_API_KEY)

chat_history = defaultdict(lambda: deque(maxlen=MAX_SHORT_HISTORY))
recent_bot_replies = defaultdict(lambda: deque(maxlen=5))
unsaved_msg_counter = defaultdict(int)
memory_locks = defaultdict(asyncio.Lock)
BOT_INFO = None

ACTIVE_MODELS = []
MODEL_STATUS = {}
LAST_WORKING_MODEL = None
LONG_TERM_MEMORY = {}

USER_INPUT_STATE = {}


# ==================== РАБОТА С ГЛОБАЛЬНЫМИ ДАННЫМИ (АДМИНЫ, ЗАРПЛАТЫ, УРЛОПЫ) ====================

def get_global_data() -> dict:
    if "_global" not in LONG_TERM_MEMORY or not isinstance(LONG_TERM_MEMORY["_global"], dict):
        LONG_TERM_MEMORY["_global"] = {}
    g = LONG_TERM_MEMORY["_global"]
    g.setdefault("admins", [])
    g.setdefault("salaries", {})
    return g


def is_admin(user_id: int) -> bool:
    return user_id in get_global_data()["admins"]


def grant_admin(user_id: int):
    g = get_global_data()
    if user_id not in g["admins"]:
        g["admins"].append(user_id)


def get_user_salary(user_id: int) -> dict:
    g = get_global_data()
    uid = str(user_id)
    if uid not in g["salaries"] or not isinstance(g["salaries"][uid], dict):
        g["salaries"][uid] = {"hours": 0.0, "rate": 0.0, "payday": None, "urlops": []}
    s = g["salaries"][uid]
    s.setdefault("hours", 0.0)
    s.setdefault("rate", 0.0)
    s.setdefault("payday", None)
    if not isinstance(s.get("urlops"), list):
        s["urlops"] = []
    return s


def fmt_num(val: float) -> str:
    if val == int(val):
        return str(int(val))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def calc_days_to_payday(payday_val) -> str:
    if payday_val is None:
        return "не установлен"
    if isinstance(payday_val, int) and 1 <= payday_val <= 31:
        now = datetime.now()
        days_in_curr = calendar.monthrange(now.year, now.month)[1]
        target_curr = min(payday_val, days_in_curr)
        if now.day == target_curr:
            return f"{payday_val}-е число (🎉 СЕГОДНЯ!)"
        elif now.day < target_curr:
            diff = target_curr - now.day
            return f"{payday_val}-е число (осталось {diff} дн.)"
        else:
            next_year = now.year + (1 if now.month == 12 else 0)
            next_month = 1 if now.month == 12 else now.month + 1
            days_in_next = calendar.monthrange(next_year, next_month)[1]
            target_next = min(payday_val, days_in_next)
            diff = (days_in_curr - now.day) + target_next
            return f"{payday_val}-е число (осталось {diff} дн.)"
    return html.escape(str(payday_val))


# ==================== ПОИСК ПО АРХИВУ И МОДЕЛИ ====================

def extract_stems(text: str) -> set[str]:
    words = re.findall(r"[а-яёa-z0-9]{3,}", text.lower())
    stems = set()
    for w in words:
        if w in STOP_WORDS:
            continue
        if len(w) >= 6:
            stems.add(w[:5])
        elif len(w) >= 4:
            stems.add(w[:4])
        else:
            stems.add(w)
    return stems


async def discover_working_models():
    global ACTIVE_MODELS
    if not GEMINI_API_KEY:
        MODEL_STATUS["key"] = "Пустой GEMINI_API_KEY"
        return

    found = []
    skip_words = (
        "embedding", "imagen", "veo", "aqa", "tts", "audio",
        "live", "robotics", "computer-use", "deep-research", "image", "omni"
    )

    try:
        pager = await ai_client.aio.models.list()
        async for m in pager:
            raw_name = getattr(m, "name", "") or ""
            name = raw_name.replace("models/", "")
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" in actions and "gemini" in name.lower():
                if not any(w in name.lower() for w in skip_words):
                    found.append(name)
    except Exception as e:
        MODEL_STATUS["list_error"] = str(e)[:150]

    def model_priority(m_name: str) -> int:
        low = m_name.lower()
        if "hydrogen" in low:
            return 0
        if "3.5-flash" in low and "lite" not in low:
            return 1
        if "2.5-flash" in low and "lite" not in low:
            return 2
        if "lite" in low:
            return 3
        if "flash" in low:
            return 4
        return 5

    found.sort(key=model_priority)

    backups = [
        "gemini-4-hydrogen",
        "gemini-3.5-flash",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash-lite",
    ]
    for b in backups:
        if b not in found:
            found.append(b)

    ACTIVE_MODELS = found[:6]
    print(f"Активные модели Кумара: {ACTIVE_MODELS}")


def get_chat_mem(chat_id: int) -> dict:
    cid = str(chat_id)
    if cid not in LONG_TERM_MEMORY or not isinstance(LONG_TERM_MEMORY[cid], dict):
        LONG_TERM_MEMORY[cid] = {}
    mem = LONG_TERM_MEMORY[cid]
    mem.setdefault("users", {})
    mem.setdefault("events", [])
    mem.setdefault("evolution", [])
    mem.setdefault("archive", [])
    mem.setdefault("recent_msgs", [])
    mem.setdefault("msg_log", [])
    mem.setdefault("chat_meta", {"title": f"Чат {cid}", "type": "unknown", "last_active": ""})
    return mem


def update_chat_meta(message: types.Message):
    mem = get_chat_mem(message.chat.id)
    chat = message.chat
    if chat.type == "private":
        full_name = " ".join(filter(None, [chat.first_name, chat.last_name])).strip() or "Личка"
        username_part = f" (@{chat.username})" if chat.username else ""
        title = f"{full_name}{username_part}"
    else:
        title = chat.title or f"Группа {chat.id}"

    mem["chat_meta"] = {
        "title": title,
        "type": chat.type,
        "last_active": datetime.now().strftime("%d.%m %H:%M"),
    }


async def load_memory_from_storage():
    global LONG_TERM_MEMORY
    loaded = False
    if UPSTASH_URL and UPSTASH_TOKEN:
        try:
            async with aiohttp.ClientSession() as session:
                headers = {"Authorization": f"Bearer {UPSTASH_TOKEN}"}
                async with session.get(f"{UPSTASH_URL}/get/kumar_memory_v1", headers=headers, timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        raw = data.get("result")
                        if raw:
                            LONG_TERM_MEMORY = json.loads(raw)
                            loaded = True
                            print("Долгосрочная память Кумара загружена из Upstash!")
        except Exception as e:
            print(f"[Ошибка загрузки памяти из Upstash]: {e}")

    if not loaded and os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                LONG_TERM_MEMORY = json.load(f)
                print("Долгосрочная память загружена из локального файла!")
        except Exception as e:
            print(f"[Ошибка чтения файла памяти]: {e}")

    get_global_data()

    for cid, mem in LONG_TERM_MEMORY.items():
        if cid == "_global":
            continue
        if isinstance(mem, dict) and mem.get("recent_msgs"):
            try:
                chat_id_int = int(cid)
                chat_history[chat_id_int].clear()
                for line in mem["recent_msgs"][-MAX_SHORT_HISTORY:]:
                    chat_history[chat_id_int].append(line)
            except ValueError:
                pass


async def save_memory_to_storage():
    for chat_id_int, hist in chat_history.items():
        mem = get_chat_mem(chat_id_int)
        mem["recent_msgs"] = list(hist)[-MAX_SHORT_HISTORY:]

    raw_json = json.dumps(LONG_TERM_MEMORY, ensure_ascii=False)
    try:
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            f.write(raw_json)
    except Exception:
        pass

    if UPSTASH_URL and UPSTASH_TOKEN:
        try:
            async with aiohttp.ClientSession() as session:
                headers = {"Authorization": f"Bearer {UPSTASH_TOKEN}"}
                await session.post(
                    f"{UPSTASH_URL}/set/kumar_memory_v1",
                    headers=headers,
                    data=raw_json.encode("utf-8"),
                    timeout=12,
                )
        except Exception as e:
            print(f"[Ошибка сохранения памяти в Upstash]: {e}")


def search_archive_memories(chat_id: int, query_text: str) -> str:
    mem = get_chat_mem(chat_id)
    query_stems = extract_stems(query_text)
    if not query_stems:
        return ""

    scored_archive = []
    for entry in mem["archive"]:
        entry_stems = extract_stems(entry)
        overlap = len(query_stems & entry_stems)
        if overlap > 0:
            scored_archive.append((overlap, entry))

    scored_archive.sort(key=lambda x: x[0], reverse=True)
    top_archive = [item[1] for item in scored_archive[:8]]

    active_set = set(chat_history[chat_id])
    scored_msgs = []
    for raw_msg in mem["msg_log"]:
        if any(act in raw_msg for act in active_set):
            continue
        msg_stems = extract_stems(raw_msg)
        overlap = len(query_stems & msg_stems)
        if overlap > 0:
            scored_msgs.append((overlap, raw_msg))

    scored_msgs.sort(key=lambda x: x[0], reverse=True)
    top_msgs = [item[1] for item in scored_msgs[:6]]

    if not top_archive and not top_msgs:
        return ""

    lines = ["НАЙДЕНО В АРХИВЕ БАЗЫ ДАННЫХ ПО ТЕМЕ РАЗГОВОРА (используй, если спрашивают о прошлом):"]
    for fact in top_archive:
        lines.append(f"• [Факт из архива]: {fact}")
    for msg in top_msgs:
        lines.append(f"• [Старое сообщение]: {msg}")

    return "\n".join(lines)


def format_memory_for_prompt(chat_id: int) -> str:
    mem = get_chat_mem(chat_id)
    blocks = []

    if mem["users"]:
        user_lines = []
        for uid, info in mem["users"].items():
            name = info.get("name", "Неизвестный тип")
            facts = ", ".join(info.get("facts", [])) or "пока присматриваюсь"
            relation = info.get("relation", "нормальный тип")
            user_lines.append(f"- {name} (ID {uid}): {facts}. Отношение Кумара: {relation}")
        blocks.append("КОГО ТЫ ЗНАЕШЬ В ЭТОМ ЧАТЕ:\n" + "\n".join(user_lines))

    if mem["events"]:
        blocks.append("ПОСЛЕДНИЕ ДВИЖУХИ И СОБЫТИЯ:\n- " + "\n- ".join(mem["events"][-15:]))

    if mem["evolution"]:
        blocks.append(
            "КАК ТЫ РАЗВИЛСЯ В ЭТОМ ЧАТЕ (локальные мемы, словечки и идеи от пацанов):\n- "
            + "\n- ".join(mem["evolution"][-12:])
        )

    return "\n\n".join(blocks) if blocks else "Пока вы только знакомитесь, присматривайся к пацанам и запоминай детали."


def format_sender_personal_stats(user_id: int, sender_name: str) -> str:
    sal = get_user_salary(user_id)
    hours = float(sal["hours"])
    rate = float(sal["rate"])
    total = round(hours * rate, 2)
    urlops = sal.get("urlops", [])
    urlops_str = ", ".join(str(d) for d in urlops) if urlops else "ещё не брал"

    return (
        f"ЛИЧНАЯ СТАТИСТИКА СОБЕСЕДНИКА ИЗ БАЗЫ ({sender_name}, ID {user_id}):\n"
        f"- Взято урлопов: {len(urlops)} шт. (даты: {urlops_str})\n"
        f"- Отработано часов: {fmt_num(hours)} ч., ставка: {fmt_num(rate)} zł/ч, к выплате: {fmt_num(total)} zł"
    )


async def background_learn_and_memorize(chat_id: int):
    model_to_use = LAST_WORKING_MODEL or (ACTIVE_MODELS[0] if ACTIVE_MODELS else None)
    if not model_to_use:
        return

    async with memory_locks[chat_id]:
        history = list(chat_history[chat_id])
        if not history:
            return

        current_mem = get_chat_mem(chat_id)
        compact_mem = {
            "users": current_mem["users"],
            "events": current_mem["events"],
            "evolution": current_mem["evolution"],
        }

        analyzer_prompt = f"""
Ты — модуль памяти и развития личности персонажа «Кумар Напасович».
Проанализируй последние сообщения из чата и обнови JSON-память Кумара.

ТЕКУЩАЯ ПАМЯТЬ ЧАТА (JSON):
{json.dumps(compact_mem, ensure_ascii=False)}

НОВЫЕ СООБЩЕНИЯ В ЧАТЕ:
{chr(10).join(history[-12:])}

ЗАДАЧА:
1. В поле "users" обнови инфу о людях (ключ — числовой user_id из скобок [id:12345]). Записывай их реальные имена/клички, ВСЕ важные факты о них (работа, город, привычки, техника, планы, приколы, обещания) и как к ним относится Кумар ("relation"). Максимум 15 фактов на человека, объединяй дубли, ничего важного не удаляй.
2. В поле "events" добавь важные события, темы разговоров, совместные планы или байки из диалога с указанием имён участников (максимум {MAX_EVENTS} пунктов).
3. В поле "evolution" запиши, чему Кумар научился из этого общения: новые сленговые словечки пацанов, локальные мемы чата, новые идеи для муток/темок (максимум {MAX_EVOLUTION} пунктов).
4. Если ничего нового не произошло — верни текущую память без изменений.

Верни ТОЛЬКО валидный JSON строго в формате:
{{
  "users": {{
    "12345": {{"name": "Имя", "facts": ["факт 1"], "relation": "отношение"}}
  }},
  "events": ["событие 1"],
  "evolution": ["чему научился 1"]
}}
"""
        try:
            response = await asyncio.wait_for(
                ai_client.aio.models.generate_content(
                    model=model_to_use,
                    contents=analyzer_prompt,
                    config=genai_types.GenerateContentConfig(
                        temperature=0.3,
                        response_mime_type="application/json",
                    ),
                ),
                timeout=20.0,
            )
            raw = (response.text or "").strip()
            if raw.startswith("```"):
                raw = raw.strip("`").replace("json", "", 1).strip()
            parsed = json.loads(raw)

            if isinstance(parsed, dict) and "users" in parsed and "events" in parsed and "evolution" in parsed:
                mem = get_chat_mem(chat_id)
                today_str = datetime.now().strftime("%d.%m")

                existing_archive_lower = {a.lower() for a in mem["archive"]}
                for ev in parsed["events"]:
                    clean_ev = ev.strip()
                    if clean_ev and not any(clean_ev.lower() in old for old in existing_archive_lower):
                        mem["archive"].append(f"[{today_str}] {clean_ev}")
                        existing_archive_lower.add(clean_ev.lower())

                for uinfo in parsed["users"].values():
                    uname = uinfo.get("name", "Тип")
                    for fct in uinfo.get("facts", []):
                        tagged = f"{uname}: {fct.strip()}"
                        if fct.strip() and not any(tagged.lower() in old for old in existing_archive_lower):
                            mem["archive"].append(f"[{today_str}] {tagged}")
                            existing_archive_lower.add(tagged.lower())

                mem["users"] = parsed["users"]
                mem["events"] = parsed["events"][-MAX_EVENTS:]
                mem["evolution"] = parsed["evolution"][-MAX_EVOLUTION:]
                mem["archive"] = mem["archive"][-MAX_ARCHIVE:]

                await save_memory_to_storage()
                print(f"[Память и архив обновлены для чата {chat_id}]")
        except Exception as e:
            print(f"[Фоновое обучение пропущено]: {e}")


async def generate_kumar_reply(prompt: str, fallback_text: str | None = None) -> str:
    global LAST_WORKING_MODEL
    if not ACTIVE_MODELS:
        await discover_working_models()

    ordered_models = list(ACTIVE_MODELS)
    if LAST_WORKING_MODEL and LAST_WORKING_MODEL in ordered_models:
        ordered_models.remove(LAST_WORKING_MODEL)
        ordered_models.insert(0, LAST_WORKING_MODEL)

    for model_name in ordered_models:
        for use_no_thinking in (True, False):
            try:
                config_kwargs = {
                    "system_instruction": BASE_SYSTEM_PROMPT,
                    "temperature": 0.9,
                    "top_p": 0.95,
                    "max_output_tokens": 1200,
                    "safety_settings": SAFETY_RELAXED,
                }
                if use_no_thinking:
                    config_kwargs["thinking_config"] = genai_types.ThinkingConfig(thinking_budget=0)

                response = await asyncio.wait_for(
                    ai_client.aio.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=genai_types.GenerateContentConfig(**config_kwargs),
                    ),
                    timeout=15.0,
                )
                text = (response.text or "").strip()
                if text and not text.startswith("Ideas:"):
                    LAST_WORKING_MODEL = model_name
                    MODEL_STATUS[model_name] = "OK ✅"
                    return text
            except Exception as e:
                err_str = str(e)
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    MODEL_STATUS[model_name] = "429 (исчерпан лимит запросов/квота)"
                    break
                elif "404" in err_str or "NOT_FOUND" in err_str:
                    MODEL_STATUS[model_name] = "404 (модель недоступна)"
                    break
                else:
                    MODEL_STATUS[model_name] = err_str[:120]

    if fallback_text:
        return fallback_text

    return "Бля, братан, дневной лимит бесплатных запросов в Google API на сегодня выгорел (429)! Либо чутка подожди, либо создай новый ключ в новом проекте AI Studio. Глянь /debug"


# ==================== UI-КЛАВИАТУРЫ ДЛЯ АДМИНКИ И ЗАРПЛАТЫ ====================

def build_admin_main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Чаты и переписки", callback_data="adm:chats")],
        [InlineKeyboardButton(text="📡 Проверить пинг", callback_data="adm:ping")],
        [InlineKeyboardButton(text="❌ Закрыть панель", callback_data="adm:close")],
    ])


def render_salary_view(user: types.User, banner: str = "") -> tuple[str, InlineKeyboardMarkup]:
    sal = get_user_salary(user.id)
    hours = float(sal["hours"])
    rate = float(sal["rate"])
    total = round(hours * rate, 2)
    payday_str = calc_days_to_payday(sal["payday"])

    urlops = sal.get("urlops", [])
    urlop_count = len(urlops)
    urlop_dates_str = ", ".join(html.escape(str(d)) for d in urlops) if urlops else "пока не брал"

    name = html.escape(user.first_name or "Братан")
    header = f"{banner}\n\n" if banner else ""

    text = (
        f"{header}"
        f"💸 <b>Калькулятор зарплаты — {name}:</b>\n\n"
        f"⏱ <b>Отработано часов:</b> {fmt_num(hours)} ч.\n"
        f"💵 <b>Ставка в час:</b> {fmt_num(rate)} zł/ч\n"
        f"💰 <b>Зарплата к выплате:</b> <b>{fmt_num(total)} zł</b>\n"
        f"📅 <b>День зарплаты:</b> {payday_str}\n\n"
        f"🏖 <b>Количество урлопов:</b> <b>{urlop_count}</b>\n"
        f"🗓 <b>Когда брались:</b> {urlop_dates_str}\n\n"
        "<i>Все цифры и даты сохраняются в облачную базу данных.</i>"
    )

    urlop_row = [InlineKeyboardButton(text="🏖 Взять урлоп", callback_data="sal:take_urlop")]
    if urlop_count > 0:
        urlop_row.append(InlineKeyboardButton(text="🗑 Убрать крайний урлоп", callback_data="sal:del_last_urlop"))

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="➕ Добавить часы", callback_data="sal:add_menu"),
            InlineKeyboardButton(text="➖ Убрать часы", callback_data="sal:sub_menu"),
        ],
        [
            InlineKeyboardButton(text="💵 Установить ставку в час", callback_data="sal:set_rate"),
        ],
        [
            InlineKeyboardButton(text="📅 Установить день зарплаты", callback_data="sal:set_payday"),
        ],
        urlop_row,
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data="sal:main"),
        ],
    ])
    return text, kb


# ==================== ОБЫЧНЫЕ КОМАНДЫ БОТА ====================

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    update_chat_meta(message)
    await message.answer(
        "Здарова, пацанчики! Кумар Напасович на связи. "
        "Жми /help чтобы глянуть все команды, /info для статистики аккаунта или /salary для учёта часов и урлопов!"
    )


@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    help_text = (
        "📖 <b>Шпаргалка по командам Кумара Напасовича:</b>\n\n"
        "• <b>/info</b> — твоя статистика аккаунта и статус доступа.\n"
        "• <b>/salary</b> — учёт часов, ставки, зарплаты и урлопов.\n"
        "• <b>/admin</b> — вход в админ-панель управления (нужен пароль).\n"
        "• <b>/details</b> — инфа о боте: модель, аптайм, размер базы в Upstash.\n"
        "• <b>/memory</b> — досье: кого Кумар запомнил, события и изученный сленг.\n"
        "• <b>/find</b> <i>слово</i> — поиск по вечному архиву переписки.\n"
        "• <b>/write</b> <i>текст</i> — написать сообщение в чат от имени Кумара.\n"
        "• <b>/debug</b> — диагностика ключей, моделей и ошибок.\n"
        "• <b>/restart</b> — сохранить базу и перезапустить бота за 5 секунд.\n"
        "• <b>/clear</b> — очистить оперативку текущего диалога.\n"
        "• <b>/wipe_memory</b> — полностью стереть память этого чата с нуля."
    )
    await message.answer(help_text, parse_mode="HTML")


@dp.message(Command("info"))
async def cmd_info(message: types.Message):
    user = message.from_user
    if not user:
        return
    update_chat_meta(message)

    status_label = "👑 Администратор" if is_admin(user.id) else "👤 Пользователь"
    full_name = html.escape(" ".join(filter(None, [user.first_name, user.last_name])).strip() or "Без имени")
    username_str = f"@{html.escape(user.username)}" if user.username else "нет"

    mem = get_chat_mem(message.chat.id)
    user_dossier = mem["users"].get(str(user.id))
    dossier_facts = html.escape("; ".join(user_dossier.get("facts", []))) if user_dossier else "пока присматриваюсь"

    prefix = f"] {user.first_name}:"
    msg_count = sum(1 for line in mem["msg_log"] if prefix in line)

    sal = get_user_salary(user.id)
    total_sal = round(float(sal["hours"]) * float(sal["rate"]), 2)
    urlops = sal.get("urlops", [])

    info_text = (
        "🪪 <b>Статистика твоего аккаунта:</b>\n\n"
        f"• <b>Имя:</b> {full_name}\n"
        f"• <b>Юзернейм:</b> {username_str}\n"
        f"• <b>Telegram ID:</b> <code>{user.id}</code>\n"
        f"• <b>Статус аккаунта:</b> <b>{status_label}</b>\n\n"
        f"💬 <b>Активность в этом чате:</b> ~{msg_count} сообщ. в логе\n"
        f"🧠 <b>Досье у Кумара:</b> {dossier_facts}\n"
        f"💸 <b>Учёт смен (/salary):</b> {fmt_num(float(sal['hours']))} ч. × {fmt_num(float(sal['rate']))} zł = <b>{fmt_num(total_sal)} zł</b>\n"
        f"🏖 <b>Взято урлопов:</b> <b>{len(urlops)}</b>"
    )
    await message.answer(info_text, parse_mode="HTML")


@dp.message(Command("salary"))
async def cmd_salary(message: types.Message):
    user = message.from_user
    if not user:
        return
    USER_INPUT_STATE.pop(user.id, None)
    text, kb = render_salary_view(user)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


# ==================== АДМИН-ПАНЕЛЬ (/admin) ====================

@dp.message(Command("admin"))
async def cmd_admin(message: types.Message, command: CommandObject):
    user = message.from_user
    if not user:
        return
    update_chat_meta(message)

    raw_pass = (command.args or "").strip()

    if raw_pass:
        try:
            await message.delete()
        except Exception:
            pass

    if is_admin(user.id):
        USER_INPUT_STATE.pop(user.id, None)
        await message.answer(
            f"👑 <b>Админ-панель Кумара Напасовича</b>\n"
            f"Авторизован: <b>{html.escape(user.first_name or 'Админ')}</b> (<code>{user.id}</code>)\n\n"
            "Выбирай действие:",
            reply_markup=build_admin_main_kb(),
            parse_mode="HTML",
        )
        return

    if raw_pass == ADMIN_PASSWORD:
        grant_admin(user.id)
        await save_memory_to_storage()
        USER_INPUT_STATE.pop(user.id, None)
        await message.answer(
            "✅ <b>Доступ разрешён!</b> Твой аккаунт получил постоянный статус <b>Администратор</b>.\n\n"
            "👑 <b>Админ-панель Кумара Напасовича:</b>",
            reply_markup=build_admin_main_kb(),
            parse_mode="HTML",
        )
        return

    if raw_pass and raw_pass != ADMIN_PASSWORD:
        await message.answer("❌ Неверный пароль от админки, братан.")
        return

    USER_INPUT_STATE[user.id] = {"action": "admin_pass", "chat_id": message.chat.id}
    await message.answer(
        "🔐 <b>Вход в админ-панель</b>\n"
        "Отправь следующим сообщением пароль от админки (или введи <code>/admin пароль</code>):",
        parse_mode="HTML",
    )


@dp.callback_query(F.data.startswith("adm:"))
async def admin_callback_handler(callback: types.CallbackQuery):
    user = callback.from_user
    if not user or not is_admin(user.id):
        await callback.answer("⛔ У тебя нет прав администратора! Введи /admin и пароль.", show_alert=True)
        return

    USER_INPUT_STATE.pop(user.id, None)

    parts = callback.data.split(":")
    action = parts[1]

    if action == "close":
        await callback.message.delete()
        await callback.answer()
        return

    if action == "main":
        await callback.message.edit_text(
            f"👑 <b>Админ-панель Кумара Напасовича</b>\n"
            f"Авторизован: <b>{html.escape(user.first_name or 'Админ')}</b>\n\n"
            "Выбирай действие:",
            reply_markup=build_admin_main_kb(),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "ping":
        await callback.answer("Замеряю пинг...")
        t0 = time.perf_counter()
        await bot.get_me()
        tg_ms = round((time.perf_counter() - t0) * 1000, 1)

        upstash_ms_str = "не подключён"
        if UPSTASH_URL and UPSTASH_TOKEN:
            try:
                t1 = time.perf_counter()
                async with aiohttp.ClientSession() as session:
                    headers = {"Authorization": f"Bearer {UPSTASH_TOKEN}"}
                    async with session.get(f"{UPSTASH_URL}/ping", headers=headers, timeout=5) as resp:
                        await resp.text()
                upstash_ms = round((time.perf_counter() - t1) * 1000, 1)
                upstash_ms_str = f"<b>{upstash_ms} мс</b> ✅"
            except Exception as e:
                upstash_ms_str = f"ошибка ({html.escape(str(e)[:40])})"

        model_now = html.escape(LAST_WORKING_MODEL or (ACTIVE_MODELS[0] if ACTIVE_MODELS else "не выбрана"))
        ping_text = (
            "📡 <b>Проверка связи и пинга:</b>\n\n"
            f"• <b>Telegram API:</b> <b>{tg_ms} мс</b> ⚡\n"
            f"• <b>Upstash Cloud DB:</b> {upstash_ms_str}\n"
            f"• <b>Активная нейросеть:</b> <code>{model_now}</code>\n"
            f"• <b>Статус сервера:</b> На смене 24/7 🟢"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Замерить снова", callback_data="adm:ping")],
            [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="adm:main")],
        ])
        await callback.message.edit_text(ping_text, reply_markup=kb, parse_mode="HTML")
        return

    if action == "chats":
        buttons = []
        chat_items = []
        for cid, mem in LONG_TERM_MEMORY.items():
            if cid == "_global" or not isinstance(mem, dict):
                continue
            meta = mem.get("chat_meta", {})
            title = meta.get("title") or f"Чат {cid}"
            ctype = meta.get("type", "")
            icon = "👤" if ctype == "private" else "👥"
            msg_count = len(mem.get("msg_log", [])) or len(mem.get("recent_msgs", []))
            chat_items.append((cid, f"{icon} {title} ({msg_count} сообщ.)"))

        if not chat_items:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="adm:main")]
            ])
            await callback.message.edit_text(
                "📭 В базе пока нет сохранённых переписок.",
                reply_markup=kb,
                parse_mode="HTML",
            )
            await callback.answer()
            return

        for cid, label in chat_items[:20]:
            buttons.append([InlineKeyboardButton(text=label[:55], callback_data=f"adm:view:{cid}")])
        buttons.append([InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="adm:main")])

        await callback.message.edit_text(
            "💬 <b>Чаты и переписки Кумара:</b>\n"
            "Нажми на нужный чат или юзера, чтобы прочитать диалог и написать ему от имени бота:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "view" and len(parts) >= 3:
        target_cid = parts[2]
        mem = LONG_TERM_MEMORY.get(target_cid)
        if not isinstance(mem, dict):
            await callback.answer("Чат не найден в базе", show_alert=True)
            return

        meta = mem.get("chat_meta", {})
        ctype = meta.get("type", "")
        title = html.escape(meta.get("title") or f"Чат {target_cid}")
        last_act = html.escape(meta.get("last_active") or "неизвестно")
        logs = mem.get("msg_log") or mem.get("recent_msgs") or []

        if not logs:
            body = "<i>Сообщений в логе пока нет.</i>"
        else:
            recent_lines = [html.escape(line[:220]) for line in logs[-16:]]
            body = "\n".join(recent_lines)

        view_text = (
            f"🗂 <b>Переписка: {title}</b>\n"
            f"🆔 ID: <code>{html.escape(target_cid)}</code> | 🕒 Активность: {last_act}\n\n"
            f"{body}"
        )

        write_btn_text = "✉️ Написать в ЛС от имени бота" if ctype == "private" else "✉️ Написать в этот чат от бота"
        kb_rows = [
            [InlineKeyboardButton(text=write_btn_text, callback_data=f"adm:msg:{target_cid}")],
        ]

        if ctype != "private" and mem.get("users"):
            kb_rows.append([
                InlineKeyboardButton(text="👤 Написать участнику в ЛС", callback_data=f"adm:dmlist:{target_cid}")
            ])

        kb_rows.append([InlineKeyboardButton(text="🔄 Обновить переписку", callback_data=f"adm:view:{target_cid}")])
        kb_rows.append([InlineKeyboardButton(text="⬅️ К списку чатов", callback_data="adm:chats")])

        await callback.message.edit_text(
            view_text[:4000],
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "dmlist" and len(parts) >= 3:
        group_cid = parts[2]
        mem = LONG_TERM_MEMORY.get(group_cid)
        if not isinstance(mem, dict) or not mem.get("users"):
            await callback.answer("Участники пока не записаны в базу", show_alert=True)
            return

        buttons = []
        for uid, uinfo in list(mem["users"].items())[:15]:
            uname = uinfo.get("name", f"Юзер {uid}")
            buttons.append([
                InlineKeyboardButton(
                    text=f"✉️ {uname} (ID {uid})"[:55],
                    callback_data=f"adm:msg:{uid}:{group_cid}",
                )
            ])
        buttons.append([InlineKeyboardButton(text="⬅️ Назад к переписке", callback_data=f"adm:view:{group_cid}")])

        await callback.message.edit_text(
            "👤 <b>Кому написать в ЛС от имени Кумара?</b>\n"
            "<i>Примечание: бот сможет отправить ЛС, если юзер хотя бы раз писал боту /start в личку.</i>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "msg" and len(parts) >= 3:
        target_cid = parts[2]
        back_cid = parts[3] if len(parts) >= 4 else target_cid

        target_mem = LONG_TERM_MEMORY.get(target_cid)
        if isinstance(target_mem, dict) and target_mem.get("chat_meta", {}).get("title"):
            target_label = html.escape(target_mem["chat_meta"]["title"])
        else:
            group_mem = LONG_TERM_MEMORY.get(back_cid)
            u_info = group_mem.get("users", {}).get(target_cid) if isinstance(group_mem, dict) else None
            target_label = html.escape(u_info["name"]) if isinstance(u_info, dict) and u_info.get("name") else f"ID {target_cid}"

        USER_INPUT_STATE[user.id] = {
            "action": "adm_send_dm",
            "chat_id": callback.message.chat.id,
            "target_cid": target_cid,
            "back_cid": back_cid,
            "target_label": target_label,
        }

        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"adm:view:{back_cid}")]
        ])
        await callback.message.edit_text(
            f"✉️ <b>Отправка сообщения от имени Кумара</b>\n"
            f"Получатель: <b>{target_label}</b> (<code>{html.escape(target_cid)}</code>)\n\n"
            "Напиши следующим сообщением текст, который бот должен отправить:",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return


# ==================== CALLBACK-КНОПКИ ДЛЯ ЗАРПЛАТЫ И УРЛОПОВ (/salary) ====================

@dp.callback_query(F.data.startswith("sal:"))
async def salary_callback_handler(callback: types.CallbackQuery):
    user = callback.from_user
    if not user:
        return

    parts = callback.data.split(":")
    action = parts[1]

    if action == "main":
        USER_INPUT_STATE.pop(user.id, None)
        text, kb = render_salary_view(user)
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await callback.answer()
        return

    if action == "add_menu":
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="+1 ч", callback_data="sal:delta:1"),
                InlineKeyboardButton(text="+4 ч", callback_data="sal:delta:4"),
                InlineKeyboardButton(text="+8 ч", callback_data="sal:delta:8"),
            ],
            [
                InlineKeyboardButton(text="+10 ч", callback_data="sal:delta:10"),
                InlineKeyboardButton(text="+12 ч", callback_data="sal:delta:12"),
            ],
            [InlineKeyboardButton(text="✏️ Ввести своё число часов", callback_data="sal:ask_add")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="sal:main")],
        ])
        await callback.message.edit_text(
            "➕ <b>Сколько часов добавить к отработанным?</b>\nВыбери готовую смену или введи вручную:",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "sub_menu":
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="-1 ч", callback_data="sal:delta:-1"),
                InlineKeyboardButton(text="-4 ч", callback_data="sal:delta:-4"),
                InlineKeyboardButton(text="-8 ч", callback_data="sal:delta:-8"),
            ],
            [InlineKeyboardButton(text="✏️ Ввести своё число часов", callback_data="sal:ask_sub")],
            [InlineKeyboardButton(text="🗑 Обнулить часы (новый месяц)", callback_data="sal:reset_hours")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="sal:main")],
        ])
        await callback.message.edit_text(
            "➖ <b>Сколько часов убрать?</b>\nВыбери вариант или введи своё число:",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "delta" and len(parts) >= 3:
        delta = float(parts[2])
        sal = get_user_salary(user.id)
        sal["hours"] = max(0.0, round(float(sal["hours"]) + delta, 2))
        await save_memory_to_storage()
        text, kb = render_salary_view(user)
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        sign = "+" if delta > 0 else ""
        await callback.answer(f"Готово: {sign}{fmt_num(delta)} ч. сохранено в базу!")
        return

    if action == "reset_hours":
        sal = get_user_salary(user.id)
        sal["hours"] = 0.0
        await save_memory_to_storage()
        text, kb = render_salary_view(user)
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await callback.answer("Часы обнулены!")
        return

    if action == "ask_add":
        USER_INPUT_STATE[user.id] = {"action": "sal_add_hours", "chat_id": callback.message.chat.id}
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="sal:main")]])
        await callback.message.edit_text(
            "✏️ Напиши в чат число часов, которое нужно <b>добавить</b> (например: <code>8.5</code> или <code>10</code>):",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "ask_sub":
        USER_INPUT_STATE[user.id] = {"action": "sal_sub_hours", "chat_id": callback.message.chat.id}
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="sal:main")]])
        await callback.message.edit_text(
            "✏️ Напиши в чат число часов, которое нужно <b>убрать</b> (например: <code>4</code> или <code>2.5</code>):",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "set_rate":
        USER_INPUT_STATE[user.id] = {"action": "sal_set_rate", "chat_id": callback.message.chat.id}
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="34 zł/ч", callback_data="sal:quick_rate:34"),
                InlineKeyboardButton(text="40 zł/ч", callback_data="sal:quick_rate:40"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="sal:main")],
        ])
        await callback.message.edit_text(
            "💵 Напиши в чат свою <b>ставку в час</b> (например: <code>40</code> или <code>34.5</code>) или выбери ниже:",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "quick_rate" and len(parts) >= 3:
        USER_INPUT_STATE.pop(user.id, None)
        sal = get_user_salary(user.id)
        sal["rate"] = float(parts[2])
        await save_memory_to_storage()
        text, kb = render_salary_view(user)
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await callback.answer(f"Ставка {parts[2]} zł/ч сохранена!")
        return

    if action == "set_payday":
        USER_INPUT_STATE[user.id] = {"action": "sal_set_payday", "chat_id": callback.message.chat.id}
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="10-е число", callback_data="sal:quick_payday:10"),
                InlineKeyboardButton(text="15-е число", callback_data="sal:quick_payday:15"),
                InlineKeyboardButton(text="20-е число", callback_data="sal:quick_payday:20"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="sal:main")],
        ])
        await callback.message.edit_text(
            "📅 Напиши в чат <b>число месяца</b>, когда приходит зарплата (от <code>1</code> до <code>31</code>), или выбери кнопку:",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "quick_payday" and len(parts) >= 3:
        USER_INPUT_STATE.pop(user.id, None)
        sal = get_user_salary(user.id)
        sal["payday"] = int(parts[2])
        await save_memory_to_storage()
        text, kb = render_salary_view(user)
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await callback.answer(f"День зарплаты ({parts[2]}-е число) сохранён!")
        return

    if action == "take_urlop":
        USER_INPUT_STATE[user.id] = {"action": "sal_take_urlop", "chat_id": callback.message.chat.id}
        today_str = datetime.now().strftime("%d.%m.%Y")
        tomorrow_str = (datetime.now() + timedelta(days=1)).strftime("%d.%m.%Y")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text=f"📅 Сегодня ({today_str})", callback_data="sal:quick_urlop:today"),
                InlineKeyboardButton(text=f"📅 Завтра ({tomorrow_str})", callback_data="sal:quick_urlop:tomorrow"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="sal:main")],
        ])
        await callback.message.edit_text(
            "🏖 <b>Оформление урлопа</b>\n"
            "Впиши в чат дату урлопа (например: <code>15.11.2026</code> или <code>20 ноября</code>) либо выбери быструю кнопку:",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if action == "quick_urlop" and len(parts) >= 3:
        USER_INPUT_STATE.pop(user.id, None)
        when = parts[2]
        dt = datetime.now() if when == "today" else (datetime.now() + timedelta(days=1))
        date_str = dt.strftime("%d.%m.%Y")

        sal = get_user_salary(user.id)
        sal["urlops"].append(date_str)
        await save_memory_to_storage()

        banner = f"✅ <b>Урлоп успешно записан!</b> (дата: <b>{html.escape(date_str)}</b>)"
        text, kb = render_salary_view(user, banner=banner)
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await callback.answer("Урлоп успешно записан!")
        return

    if action == "del_last_urlop":
        sal = get_user_salary(user.id)
        if sal["urlops"]:
            removed = sal["urlops"].pop()
            await save_memory_to_storage()
            banner = f"🗑 Крайний урлоп (<b>{html.escape(str(removed))}</b>) убран из списка."
            text, kb = render_salary_view(user, banner=banner)
            await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
            await callback.answer("Крайний урлоп удалён!")
        else:
            await callback.answer("Список урлопов и так пуст!")
        return


# ==================== ОСТАЛЬНЫЕ СЕРВИСНЫЕ КОМАНДЫ ====================

@dp.message(Command("find"))
async def cmd_find(message: types.Message, command: CommandObject):
    query = (command.args or "").strip()
    if not query:
        await message.answer("Напиши слово или имя после команды, например: <code>/find работа</code>", parse_mode="HTML")
        return

    found = search_archive_memories(message.chat.id, query)
    if not found:
        await message.answer(f"По запросу «{html.escape(query)}» в архиве пока пусто, братан.")
        return

    await message.answer(f"🔍 <b>Вот чё нашёл в базе по запросу «{html.escape(query)}»:</b>\n\n{html.escape(found)}", parse_mode="HTML")


@dp.message(Command("write"))
async def cmd_write(message: types.Message, command: CommandObject):
    text_to_send = (command.args or "").strip()
    if not text_to_send:
        await message.answer(
            "Братан, напиши текст сразу после команды, например:\n"
            "<code>/write Здарова пацанчики, чё по движу?</code>",
            parse_mode="HTML",
        )
        return

    try:
        await message.delete()
    except Exception:
        pass

    ts = datetime.now().strftime("%d.%m %H:%M")
    chat_history[message.chat.id].append(f"Кумар Напасович: {text_to_send}")
    recent_bot_replies[message.chat.id].append(text_to_send)

    mem = get_chat_mem(message.chat.id)
    mem["msg_log"].append(f"[{ts}] Кумар Напасович: {text_to_send}")
    mem["msg_log"] = mem["msg_log"][-MAX_MSG_LOG:]

    if message.reply_to_message:
        await message.reply_to_message.reply(text_to_send)
    else:
        await bot.send_message(chat_id=message.chat.id, text=text_to_send)


@dp.message(Command("details"))
async def cmd_details(message: types.Message):
    mem = get_chat_mem(message.chat.id)
    short_used = len(chat_history[message.chat.id])
    users_count = len(mem["users"])
    events_used = len(mem["events"])
    evo_used = len(mem["evolution"])
    archive_used = len(mem["archive"])
    msg_log_used = len(mem["msg_log"])

    mem_bytes = len(json.dumps(LONG_TERM_MEMORY, ensure_ascii=False).encode("utf-8"))
    mem_kb = round(mem_bytes / 1024, 2)

    uptime_sec = int(time.time() - START_TIME)
    hours, rem = divmod(uptime_sec, 3600)
    minutes, seconds = divmod(rem, 60)
    uptime_str = f"{hours}ч {minutes}м {seconds}с"

    current_model = LAST_WORKING_MODEL or (ACTIVE_MODELS[0] if ACTIVE_MODELS else "не определена")
    storage_type = "Upstash Cloud Redis ☁️" if (UPSTASH_URL and UPSTASH_TOKEN) else "Локальный файл 📄"

    details_text = (
        "📊 <b>Техничка Кумара Напасовича:</b>\n\n"
        f"🤖 <b>Текущая модель:</b> <code>{html.escape(current_model)}</code>\n"
        f"⏱ <b>На смене без перезагрузки:</b> {uptime_str}\n"
        f"💾 <b>База данных:</b> {storage_type} ({mem_kb} КБ)\n\n"
        "🧠 <b>Память в этом чате (не стирается при рестарте):</b>\n"
        f"• Оперативка диалога: <b>{short_used} / {MAX_SHORT_HISTORY}</b> сообщ.\n"
        f"• Пацанов в досье: <b>{users_count}</b> чел. (без лимита)\n"
        f"• Активные события: <b>{events_used} / {MAX_EVENTS}</b>\n"
        f"• Вечный архив фактов: <b>{archive_used} / {MAX_ARCHIVE}</b>\n"
        f"• Лог переписки для поиска: <b>{msg_log_used} / {MAX_MSG_LOG}</b> сообщ.\n"
        f"• Изучено мемов и сленга: <b>{evo_used} / {MAX_EVOLUTION}</b>"
    )
    await message.answer(details_text, parse_mode="HTML")


@dp.message(Command("restart"))
async def cmd_restart(message: types.Message):
    await save_memory_to_storage()
    await message.answer("Сохранил всю память в облако, ща перезагружусь! Через 5 секунд снова на связи...")
    await asyncio.sleep(0.5)
    await bot.session.close()
    os._exit(1)


@dp.message(Command("debug"))
async def cmd_debug(message: types.Message):
    key_preview = f"{GEMINI_API_KEY[:6]}...{GEMINI_API_KEY[-4:]}" if len(GEMINI_API_KEY) > 10 else "ПУСТОЙ"
    upstash_status = "Подключён ✅" if (UPSTASH_URL and UPSTASH_TOKEN) else "Локальный файл"
    status_lines = [f"• <code>{html.escape(m)}</code>: {html.escape(st)}" for m, st in MODEL_STATUS.items()]
    statuses_text = "\n".join(status_lines) if status_lines else "Ещё не было запросов"

    await message.answer(
        f"🔧 <b>Диагностика Кумара:</b>\n\n"
        f"• <b>Gemini Key:</b> <code>{key_preview}</code>\n"
        f"• <b>Upstash память:</b> {upstash_status}\n"
        f"• <b>Рабочая модель сейчас:</b> <code>{html.escape(LAST_WORKING_MODEL or 'поиск...')}</code>\n\n"
        f"📊 <b>Статус моделей:</b>\n{statuses_text}",
        parse_mode="HTML",
    )


@dp.message(Command("memory"))
async def cmd_memory(message: types.Message):
    mem = get_chat_mem(message.chat.id)
    if not mem["users"] and not mem["events"] and not mem["evolution"] and not mem["archive"]:
        await message.answer("Да мы только пересеклись, братан, я ещё толком никого не запомнил. Пообщаемся — всё запишу в базу!")
        return

    parts = ["🧠 <b>Чё у Кумара в базе по этому чату:</b>\n"]

    if mem["users"]:
        parts.append("👥 <b>Пацанчики на районе:</b>")
        for info in mem["users"].values():
            name = html.escape(info.get("name", "Тип"))
            facts = html.escape("; ".join(info.get("facts", [])) or "пока без досье")
            rel = html.escape(info.get("relation", "свой"))
            parts.append(f"• <b>{name}</b> ({rel}): {facts}")
        parts.append("")

    if mem["events"]:
        parts.append("📜 <b>Свежие движухи:</b>")
        for ev in mem["events"][-8:]:
            parts.append(f"• {html.escape(ev)}")
        parts.append("")

    if mem["evolution"]:
        parts.append("🔥 <b>Чему я у вас научился:</b>")
        for evo in mem["evolution"][-6:]:
            parts.append(f"• {html.escape(evo)}")
        parts.append("")

    parts.append(f"🗄 <i>Всего в вечном архиве: {len(mem['archive'])} фактов (ищи через /find)</i>")
    await message.answer("\n".join(parts), parse_mode="HTML")


@dp.message(Command("clear"))
async def cmd_clear(message: types.Message):
    chat_history[message.chat.id].clear()
    recent_bot_replies[message.chat.id].clear()
    mem = get_chat_mem(message.chat.id)
    mem["recent_msgs"] = []
    await save_memory_to_storage()
    await message.answer("Текущий базар обнулил, братан, но досье на пацанов и вечный архив в базе остались!")


@dp.message(Command("wipe_memory"))
async def cmd_wipe_memory(message: types.Message):
    chat_history[message.chat.id].clear()
    recent_bot_replies[message.chat.id].clear()
    old_meta = get_chat_mem(message.chat.id).get("chat_meta", {})
    LONG_TERM_MEMORY[str(message.chat.id)] = {
        "users": {},
        "events": [],
        "evolution": [],
        "archive": [],
        "recent_msgs": [],
        "msg_log": [],
        "chat_meta": old_meta,
    }
    await save_memory_to_storage()
    await message.answer("Всё, братан, будто самый мощный напас в жизни опустил — стёр вообще всю базу этого чата с чистого листа!")


# ==================== ОБРАБОТКА ВВОДА ДЛЯ АДМИНКИ/ЗАРПЛАТЫ/УРЛОПОВ И ОБЫЧНОГО ЧАТА ====================

async def handle_pending_user_input(message: types.Message) -> bool:
    user = message.from_user
    if not user or user.id not in USER_INPUT_STATE:
        return False

    state = USER_INPUT_STATE[user.id]
    if state.get("chat_id") != message.chat.id:
        return False

    action = state["action"]
    raw = (message.text or "").strip()

    if action == "admin_pass":
        USER_INPUT_STATE.pop(user.id, None)
        try:
            await message.delete()
        except Exception:
            pass

        if raw == ADMIN_PASSWORD:
            grant_admin(user.id)
            await save_memory_to_storage()
            await message.answer(
                "✅ <b>Доступ разрешён!</b> Твой аккаунт получил постоянный статус <b>Администратор</b>.\n\n"
                "👑 <b>Админ-панель Кумара Напасовича:</b>",
                reply_markup=build_admin_main_kb(),
                parse_mode="HTML",
            )
        else:
            await message.answer("❌ Неверный пароль от админки.")
        return True

    if action == "adm_send_dm":
        USER_INPUT_STATE.pop(user.id, None)
        if not is_admin(user.id):
            await message.answer("⛔ Нет прав администратора.")
            return True

        target_cid_str = state["target_cid"]
        back_cid_str = state.get("back_cid", target_cid_str)
        target_label = state.get("target_label", target_cid_str)

        try:
            target_cid_int = int(target_cid_str)
            await bot.send_message(chat_id=target_cid_int, text=raw)

            ts = datetime.now().strftime("%d.%m %H:%M")
            chat_history[target_cid_int].append(f"Кумар Напасович: {raw}")
            recent_bot_replies[target_cid_int].append(raw)

            target_mem = get_chat_mem(target_cid_int)
            target_mem["msg_log"].append(f"[{ts}] Кумар Напасович: {raw}")
            target_mem["msg_log"] = target_mem["msg_log"][-MAX_MSG_LOG:]
            await save_memory_to_storage()

            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✉️ Написать ещё", callback_data=f"adm:msg:{target_cid_str}:{back_cid_str}")],
                [InlineKeyboardButton(text="⬅️ К переписке", callback_data=f"adm:view:{back_cid_str}")],
                [InlineKeyboardButton(text="🏠 В админ-панель", callback_data="adm:main")],
            ])
            await message.answer(
                f"✅ <b>Сообщение успешно отправлено от имени Кумара!</b>\n"
                f"Получатель: <b>{target_label}</b>\n"
                f"Текст: <i>{html.escape(raw)}</i>",
                reply_markup=kb,
                parse_mode="HTML",
            )
        except Exception as e:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Назад к переписке", callback_data=f"adm:view:{back_cid_str}")],
                [InlineKeyboardButton(text="🏠 В админ-панель", callback_data="adm:main")],
            ])
            await message.answer(
                f"❌ <b>Не удалось отправить сообщение.</b>\n"
                f"Причина: пользователь ещё ни разу не запускал бота в личке (<code>/start</code>) или заблокировал его.\n\n"
                f"<i>Детали: {html.escape(str(e)[:120])}</i>",
                reply_markup=kb,
                parse_mode="HTML",
            )
        return True

    if action == "sal_take_urlop":
        USER_INPUT_STATE.pop(user.id, None)
        date_str = raw[:40]
        sal = get_user_salary(user.id)
        sal["urlops"].append(date_str)
        await save_memory_to_storage()

        banner = f"✅ <b>Урлоп успешно записан!</b> (дата: <b>{html.escape(date_str)}</b>)"
        text, kb = render_salary_view(user, banner=banner)
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return True

    if action in ("sal_add_hours", "sal_sub_hours", "sal_set_rate"):
        cleaned = raw.replace(",", ".")
        try:
            val = float(cleaned)
            if val < 0 or val > 100000:
                raise ValueError
        except ValueError:
            await message.answer("⚠️ Введи нормальное положительное число (например: <code>8</code> или <code>34.5</code>):", parse_mode="HTML")
            return True

        USER_INPUT_STATE.pop(user.id, None)
        sal = get_user_salary(user.id)
        if action == "sal_add_hours":
            sal["hours"] = round(float(sal["hours"]) + val, 2)
        elif action == "sal_sub_hours":
            sal["hours"] = max(0.0, round(float(sal["hours"]) - val, 2))
        elif action == "sal_set_rate":
            sal["rate"] = round(val, 2)

        await save_memory_to_storage()
        text, kb = render_salary_view(user)
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return True

    if action == "sal_set_payday":
        USER_INPUT_STATE.pop(user.id, None)
        sal = get_user_salary(user.id)
        if raw.isdigit() and 1 <= int(raw) <= 31:
            sal["payday"] = int(raw)
        else:
            sal["payday"] = raw[:30]

        await save_memory_to_storage()
        text, kb = render_salary_view(user)
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return True

    return False


@dp.message(F.text)
async def chat_handler(message: types.Message):
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return

    if await handle_pending_user_input(message):
        return

    update_chat_meta(message)

    user = message.from_user
    sender_name = user.first_name if user else "Тип"
    sender_id = user.id if user else 0
    ts = datetime.now().strftime("%d.%m %H:%M")

    history = chat_history[message.chat.id]
    history.append(f"{sender_name} [id:{sender_id}]: {text}")

    mem = get_chat_mem(message.chat.id)
    mem["msg_log"].append(f"[{ts}] {sender_name}: {text}")
    mem["msg_log"] = mem["msg_log"][-MAX_MSG_LOG:]

    text_lower = text.lower()
    force_learn = any(w in text_lower for w in ("запомни", "не забудь", "запиши"))

    unsaved_msg_counter[message.chat.id] += 1
    if force_learn or unsaved_msg_counter[message.chat.id] >= 5:
        unsaved_msg_counter[message.chat.id] = 0
        asyncio.create_task(background_learn_and_memorize(message.chat.id))

    bot_username = (BOT_INFO.username or "").lower() if BOT_INFO else ""
    is_personal_urlop_ask = bool(re.search(r"(сколько|какие|когда).{0,25}урлоп|мои\s+урлоп", text_lower))

    if message.chat.type in ("group", "supergroup"):
        is_mentioned = bot_username and f"@{bot_username}" in text_lower
        is_reply_to_bot = (
            message.reply_to_message
            and message.reply_to_message.from_user
            and BOT_INFO
            and message.reply_to_message.from_user.id == BOT_INFO.id
        )
        is_called_by_name = "кумар" in text_lower or "напасович" in text_lower

        if not (is_mentioned or is_reply_to_bot or is_called_by_name or is_personal_urlop_ask):
            return

    vibe = random.choice(CURRENT_VIBES)
    memory_context = format_memory_for_prompt(message.chat.id)
    sender_stats = format_sender_personal_stats(sender_id, sender_name)

    search_context = " ".join(list(history)[-2:])
    archive_hits = search_archive_memories(message.chat.id, search_context)
    archive_block = f"\n\n{archive_hits}" if archive_hits else ""

    last_replies = list(recent_bot_replies[message.chat.id])
    anti_repeat_block = ""
    if last_replies:
        anti_repeat_block = (
            "\nТвои прошлые ответы в этом чате (НЕ повторяй из них вступления, шутки и те же самые обороты):\n- "
            + "\n- ".join(last_replies)
        )

    prompt = (
        f"Твой текущий вайб прямо сейчас: {vibe}\n\n"
        f"{sender_stats}\n\n"
        f"ТВОЯ ДОЛГОСРОЧНАЯ ПАМЯТЬ О ЧАТЕ И ЛЮДЯХ:\n{memory_context}"
        f"{archive_block}"
        f"{anti_repeat_block}\n\n"
        "Последние сообщения в чате:\n"
        + "\n".join(history)
        + f"\n\nОтветь в образе Кумара Напасовича на последнее сообщение от {sender_name} [id:{sender_id}] (не зацикливайся на складе и заводе, общайся по теме):"
    )

    fallback_reply = None
    if is_personal_urlop_ask:
        sal = get_user_salary(sender_id)
        urlops = sal.get("urlops", [])
        dates_part = f" (брал: {', '.join(str(d) for d in urlops)})" if urlops else ""
        fallback_reply = f"Братан, по базе у тебя сейчас {len(urlops)} урлоп(ов){dates_part}."

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    reply_text = await generate_kumar_reply(prompt, fallback_text=fallback_reply)
    history.append(f"Кумар Напасович: {reply_text}")
    recent_bot_replies[message.chat.id].append(reply_text)

    mem["msg_log"].append(f"[{ts}] Кумар Напасович: {reply_text}")
    mem["msg_log"] = mem["msg_log"][-MAX_MSG_LOG:]

    await message.reply(reply_text)


async def setup_bot_commands():
    commands = [
        BotCommand(command="help", description="Список всех команд и инструкция"),
        BotCommand(command="info", description="Статистика твоего аккаунта и статус"),
        BotCommand(command="salary", description="Отработанные часы, зарплата и урлопы"),
        BotCommand(command="admin", description="Админ-панель управления"),
        BotCommand(command="details", description="Модель, аптайм и размер базы в облаке"),
        BotCommand(command="memory", description="Досье на пацанов и свежие движухи"),
        BotCommand(command="find", description="Найти факт в вечном архиве по слову"),
        BotCommand(command="write", description="Написать сообщение от имени Кумара"),
        BotCommand(command="debug", description="Диагностика моделей и ошибок"),
        BotCommand(command="restart", description="Сохранить базу и перезапустить бота"),
        BotCommand(command="clear", description="Очистить только текущий диалог"),
        BotCommand(command="wipe_memory", description="Стереть всю базу с нуля"),
    ]
    try:
        await bot.set_my_commands(commands)
    except Exception as e:
        print(f"[Не удалось обновить меню команд]: {e}")


async def start_web_server():
    app = web.Application()
    app.router.add_route("*", "/", lambda request: web.Response(text="Кумар на урлопе, но всё пишет в базу!"))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    global BOT_INFO
    await discover_working_models()
    await load_memory_from_storage()
    await start_web_server()
    BOT_INFO = await bot.get_me()
    await setup_bot_commands()
    await bot.delete_webhook(drop_pending_updates=True)
    print("Кумар Напасович с учётом урлопов вышел на связь!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
