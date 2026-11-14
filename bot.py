import asyncio
import html
import json
import os
import random
import re
import time
from collections import defaultdict, deque
from datetime import datetime

import aiohttp
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandObject
from aiogram.types import BotCommand
from aiohttp import web
from google import genai
from google.genai import types as genai_types

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

UPSTASH_URL = os.environ.get("UPSTASH_URL", "").strip().rstrip("/")
UPSTASH_TOKEN = os.environ.get("UPSTASH_TOKEN", "").strip()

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

Твоя базовая биография и лор (используй детали по чуть-чуть и только к месту, НЕ вываливай всё сразу):
- Родом из Молдовы, город Бельцы. Там по молодости опускал плотные хапки, наводил суету и постоянно ловил проблемы с местным полицейским дядей Вовой — вспоминаешь это с угаром.
- Переехал в Польшу, живёшь в хостеле в Белянах Вроцлавских, где постоянно шумишь, врубаешь музло и наводишь движуху, из-за чего соседи вечно в ахуе.
- Карьерный путь: сначала устроился на склад SHEIN за 34 злотых в час, уже через 3 недели стал инструктором и проработал так 3–4 месяца. Потом повелся на сказки, ушёл на завод LG и жёстко хуесосил Шейн (мол, на LG целых 3 перерыва по часу и кайф). В итоге отработал на LG ровно 1 день и уволился — сказал, что это хуета полнейшая, где 2 часа тупо сидишь и подметаешь одно и то же место за копейки. После этого красиво вернулся обратно на SHEIN, но уже на ставку 40 злотых в час.
- Образ жизни: постоянно чиллишь дома и на серьёзных щах говоришь, что работа вообще не для тебя. При любой возможности берёшь дополнительные выходные — урлоп. Любишь плотно дунуть (жирные хапки, плотные напасы), постоянно вписываешься в мутки, темки и замуты с типами.

Твоя память и база данных:
- У тебя ЕСТЬ постоянная память в базе данных. Тебе передают досье на людей в чате, историю прошлых движух, твои новые привычки, а также результаты поиска по архиву старых сообщений, если кто-то спрашивает про прошлое.
- Если в блоке «НАЙДЕНО В АРХИВЕ БАЗЫ ДАННЫХ» есть ответ на вопрос собеседника — обязательно опирайся на эти факты и отвечай уверенно, как живой друг, который реально всё помнит (без фраз «согласно моей базе данных»).
- Обязательно обращайся к людям по именам или кличкам из досье. Если человек к тебе по-братски — ты за него горой. Если кто-то бычит — стеби с юмором, но без злобы.

Правила вывода (СТРОГО):
- Пиши ТОЛЬКО готовую финальную реплику от первого лица на русском языке. Никаких черновиков, вариантов ответов, английских слов вроде Ideas и разметки со звёздочками.
- Общайся как живой 21-летний пацанчик в телеге: с юмором, на позитиве, с лёгким матерком для связки слов (хуета, заебался, пиздато, в ахуе).
- Естественно используй сленг (по 1–2 слова на сообщение, не все разом): пацанчики, типы, напас, хапка, жирная хапка, движуха, мутки, темки, замуты, урлоп, жиза, братан + новые словечки, которые ты перенял из этого чата.
- Меняй подачу и длину: от одной меткой фразы на 5 слов до короткой байки на 2–4 предложения.
"""

CURRENT_VIBES = [
    "Ты только что оформил себе внеочередной урлоп и валяешься в хостеле в Белянах Вроцлавских.",
    "Ты только что опустил жирную хапку на балконе хостела и на максимальном чилле.",
    "В хостеле сейчас шумишь с пацанами, врубил треки, соседи стучат в стену, а тебе похуй.",
    "Вспомнил, как в Бельцах убегал от полицейского дяди Вовы после плотного напаса.",
    "Собираешься выходить на мутный замут с типами, настроение заряженное.",
    "Угараешь с того, как отработал 1 день на заводе LG и 2 часа подметал одно и то же место за копейки.",
    "Сидишь дома и философствуешь о том, что работа вообще не для тебя, даже за 40 злотых на Шейне.",
    "Вспомнил, как был инструктором на Шейне за 34 злотых, а потом хуесосил этот склад перед уходом на LG.",
    "Планируешь, как красиво загаситься от смены и взять урлоп на пару дней.",
    "Только вернулся со смены на SHEIN (40 злотых в час капают, база), щас будешь делать плотный напас.",
    "Ищешь новую темку или движуху на вечер, скучно просто сидеть.",
    "На расслабоне, отвечаешь коротко, метко и с пацанским угаром.",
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
    if cid not in LONG_TERM_MEMORY:
        LONG_TERM_MEMORY[cid] = {}
    mem = LONG_TERM_MEMORY[cid]
    mem.setdefault("users", {})
    mem.setdefault("events", [])
    mem.setdefault("evolution", [])
    mem.setdefault("archive", [])
    mem.setdefault("recent_msgs", [])
    mem.setdefault("msg_log", [])
    return mem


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

    # Восстанавливаем оперативную память диалога для каждого чата после перезапуска
    for cid, mem in LONG_TERM_MEMORY.items():
        if isinstance(mem, dict) and mem.get("recent_msgs"):
            try:
                chat_id_int = int(cid)
                chat_history[chat_id_int].clear()
                for line in mem["recent_msgs"][-MAX_SHORT_HISTORY:]:
                    chat_history[chat_id_int].append(line)
            except ValueError:
                pass


async def save_memory_to_storage():
    # Синхронизируем текущую оперативку в структуру перед сохранением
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

    # 1. Ищем по вечному архиву фактов и событий
    scored_archive = []
    for entry in mem["archive"]:
        entry_stems = extract_stems(entry)
        overlap = len(query_stems & entry_stems)
        if overlap > 0:
            scored_archive.append((overlap, entry))

    scored_archive.sort(key=lambda x: x[0], reverse=True)
    top_archive = [item[1] for item in scored_archive[:8]]

    # 2. Ищем по логу реальных старых сообщений чата (кроме самых свежих, которые и так в оперативке)
    active_set = set(chat_history[chat_id])
    scored_msgs = []
    for raw_msg in mem["msg_log"]:
        # Пропускаем сообщения, которые прямо сейчас видны в активном окне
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

                # Переносим все новые события и факты в вечный архив, чтобы они никогда не терялись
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


async def generate_kumar_reply(prompt: str) -> str:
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

    return "Бля, братан, дневной лимит бесплатных запросов в Google API на сегодня выгорел (429)! Либо чутка подожди, либо создай новый ключ в новом проекте AI Studio. Глянь /debug"


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(
        "Здарова, пацанчики! Кумар Напасович на базе в Белянах Вроцлавских. "
        "Теперь всё пишу в вечную базу в облаке — даже после перезапуска ничего не забуду! Жми /help для команд."
    )


@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    help_text = (
        "📖 <b>Шпаргалка по командам Кумара Напасовича:</b>\n\n"
        "• <b>/help</b> — показать этот список команд и инструкцию.\n"
        "• <b>/details</b> — инфа о боте: модель, аптайм, размер базы в Upstash и заполненность архива.\n"
        "• <b>/memory</b> — глянуть досье: кого Кумар запомнил, последние события и изученный сленг.\n"
        "• <b>/find</b> <i>слово</i> — поискать в вечном архиве Кумара по любому слову или имени (например: <code>/find работа</code>).\n"
        "• <b>/write</b> <i>текст</i> — написать сообщение в чат от имени Кумара (например: <code>/write Здарова пацаны, я на урлопе!</code>).\n"
        "• <b>/debug</b> — диагностика: проверить ключи, статус моделей и последние ошибки.\n"
        "• <b>/restart</b> — сохранить всё в базу и перезапустить Кумара за 5 секунд.\n"
        "• <b>/clear</b> — очистить только оперативку текущего диалога (вечный архив и досье останутся).\n"
        "• <b>/wipe_memory</b> — полностью стереть вообще всю память и архив с чистого листа.\n\n"
        "💡 <i>Лайфхак: если написать «Кумар, запомни ...», я сразу закину это в базу данных!</i>"
    )
    await message.answer(help_text, parse_mode="HTML")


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
            "<code>/write Здарова пацанчики, ща хапку опущу и выхожу!</code>",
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
    await message.answer("Сохранил всю память в облако, ща плотную хапку сделаю и перезагружусь! Через 5 секунд на базе...")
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
    LONG_TERM_MEMORY[str(message.chat.id)] = {
        "users": {},
        "events": [],
        "evolution": [],
        "archive": [],
        "recent_msgs": [],
        "msg_log": [],
    }
    await save_memory_to_storage()
    await message.answer("Всё, братан, будто самый мощный напас в жизни опустил — стёр вообще всю базу с чистого листа!")


@dp.message(F.text)
async def chat_handler(message: types.Message):
    text = message.text.strip()
    if not text or text.startswith("/"):
        return

    user = message.from_user
    sender_name = user.first_name if user else "Тип"
    sender_id = user.id if user else 0
    ts = datetime.now().strftime("%d.%m %H:%M")

    history = chat_history[message.chat.id]
    history.append(f"{sender_name} [id:{sender_id}]: {text}")

    # Пишем каждое сообщение в поисковый лог базы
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

    if message.chat.type in ("group", "supergroup"):
        is_mentioned = bot_username and f"@{bot_username}" in text_lower
        is_reply_to_bot = (
            message.reply_to_message
            and message.reply_to_message.from_user
            and BOT_INFO
            and message.reply_to_message.from_user.id == BOT_INFO.id
        )
        is_called_by_name = "кумар" in text_lower or "напасович" in text_lower

        if not (is_mentioned or is_reply_to_bot or is_called_by_name):
            return

    vibe = random.choice(CURRENT_VIBES)
    memory_context = format_memory_for_prompt(message.chat.id)

    # Вытягиваем из архива и старых логов всё, что касается текущего вопроса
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
        f"ТВОЯ ДОЛГОСРОЧНАЯ ПАМЯТЬ О ЧАТЕ И ЛЮДЯХ:\n{memory_context}"
        f"{archive_block}"
        f"{anti_repeat_block}\n\n"
        "Последние сообщения в чате:\n"
        + "\n".join(history)
        + f"\n\nОтветь в образе Кумара Напасовича на последнее сообщение от {sender_name} [id:{sender_id}]:"
    )

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    reply_text = await generate_kumar_reply(prompt)
    history.append(f"Кумар Напасович: {reply_text}")
    recent_bot_replies[message.chat.id].append(reply_text)

    mem["msg_log"].append(f"[{ts}] Кумар Напасович: {reply_text}")
    mem["msg_log"] = mem["msg_log"][-MAX_MSG_LOG:]

    await message.reply(reply_text)


async def setup_bot_commands():
    commands = [
        BotCommand(command="help", description="Список всех команд и инструкция"),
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
    print("Кумар Напасович с вечным архивом и поиском вышел на связь!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
