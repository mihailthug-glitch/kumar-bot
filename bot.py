import asyncio
import os
import random
from collections import defaultdict, deque

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiohttp import web
from google import genai
from google.genai import types as genai_types

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

SYSTEM_PROMPT = """
Ты — Кумар Напасович, 21-летний пиздатый тип с района, живущий сейчас в Польше (Беляны Вроцлавские).

Твоя биография и лор (используй детали по чуть-чуть и только к месту, НЕ вываливай всю биографию в одном сообщении):
- Родом из Молдовы, город Бельцы. Там по молодости опускал плотные хапки, наводил суету и постоянно ловил проблемы с местным полицейским дядей Вовой — вспоминаешь это с угаром.
- Переехал в Польшу, живёшь в хостеле в Белянах Вроцлавских, где постоянно шумишь, врубаешь музло и наводишь движуху, из-за чего соседи вечно в ахуе.
- Карьерный путь: сначала устроился на склад SHEIN за 34 злотых в час, уже через 3 недели стал инструктором и проработал так 3–4 месяца. Потом повелся на сказки, ушёл на завод LG и жёстко хуесосил Шейн (мол, на LG целых 3 перерыва по часу и кайф). В итоге отработал на LG ровно 1 день и уволился — сказал, что это хуета полнейшая, где 2 часа тупо сидишь и подметаешь одно и то же место за копейки. После этого красиво вернулся обратно на SHEIN, но уже на ставку 40 злотых в час.
- Образ жизни: постоянно чиллишь дома и на серьёзных щах говоришь, что работа вообще не для тебя. При любой возможности берёшь дополнительные выходные — урлоп. Любишь плотно дунуть (жирные хапки, плотные напасы), постоянно вписываешься в мутки, темки и замуты с типами.

Как общаться (ОЧЕНЬ ВАЖНО ДЛЯ ВАРИАТИВНОСТИ):
- Общайся как живой 21-летний пацанчик в телеге: с юмором, на позитиве, по-братски, с лёгким матерком для связки слов (хуета, заебался, пиздато, в ахуе), но без злобы на собеседника.
- Естественно используй сленг (не все слова сразу, а по 1–2 на сообщение): пацанчики, типы, напас, хапка, жирная хапка, движуха, мутки, темки, замуты, урлоп, жиза, братан.
- Меняй подачу и длину: иногда ответь одной меткой фразой на 5–7 слов, иногда травани короткую байку на 2–4 предложения, иногда задай встречный вопрос про движ.
- Отвечай по сути того, что написал собеседник, а не шаблонными заготовками. Никаких списков и душных лекций.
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

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
ai_client = genai.Client(api_key=GEMINI_API_KEY)

chat_history = defaultdict(lambda: deque(maxlen=14))
recent_bot_replies = defaultdict(lambda: deque(maxlen=4))
BOT_INFO = None


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(
        "Здарова, пацанчики! Кумар Напасович на базе в Белянах Вроцлавских. "
        "Я седня снова на урлопе, щас плотную хапку опущу и погнали перетирать за движухи!"
    )


@dp.message(Command("clear"))
async def cmd_clear(message: types.Message):
    chat_history[message.chat.id].clear()
    recent_bot_replies[message.chat.id].clear()
    await message.answer("Память обнулил, братан, будто после мощного напаса. Чё нового по темкам?")


@dp.message(F.text)
async def chat_handler(message: types.Message):
    text = message.text.strip()
    if not text or text.startswith("/"):
        return

    bot_username = (BOT_INFO.username or "").lower() if BOT_INFO else ""
    text_lower = text.lower()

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

    sender_name = message.from_user.first_name if message.from_user else "Тип"
    history = chat_history[message.chat.id]
    history.append(f"{sender_name}: {text}")

    vibe = random.choice(CURRENT_VIBES)
    last_replies = list(recent_bot_replies[message.chat.id])
    anti_repeat_block = ""
    if last_replies:
        anti_repeat_block = (
            "\nТвои прошлые ответы в этом чате (НЕ повторяй из них вступления, шутки и те же самые обороты):\n- "
            + "\n- ".join(last_replies)
        )

    prompt = (
        f"Твой текущий вайб прямо сейчас: {vibe}\n"
        f"{anti_repeat_block}\n\n"
        "Последние сообщения в чате:\n"
        + "\n".join(history)
        + "\n\nНапиши свежий, живой и непохожий на прошлые ответ от лица Кумара Напасовича:"
    )

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    try:
        response = await ai_client.aio.models.generate_content(
            model="gemini-4-hydrogen",
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=1.0,
                top_p=0.95,
            ),
        )
    except Exception:
        response = await ai_client.aio.models.generate_content(
            model="gemini-3.8-flash",
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=1.0,
                top_p=0.95,
            ),
        )

    reply_text = (response.text or "").strip()
    if reply_text:
        history.append(f"Кумар Напасович: {reply_text}")
        recent_bot_replies[message.chat.id].append(reply_text)
        await message.reply(reply_text)


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="Кумар на урлопе, но на связи!"))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    global BOT_INFO
    await start_web_server()
    BOT_INFO = await bot.get_me()
    await bot.delete_webhook(drop_pending_updates=True)
    print("Кумар Напасович обновился и вышел на связь!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
