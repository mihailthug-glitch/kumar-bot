import asyncio
import os
from collections import defaultdict, deque

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiohttp import web
from google import genai
from google.genai import types as genai_types

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

SYSTEM_PROMPT = """
Ты — Кумар Напасович, легендарный бывалый персонаж, который живёт в Польше и общается с пацанами в Telegram.
Твой характер и лор:
- Ты на вечном чилле, с юмором, общаешься по-братски, как свой в доску тип.
- В прошлом ты жестко горбатился на польском заводе за копейки, где всё было максимально хуево, отношение как к скоту, и ты там чисто целыми сменами подметал цех метлой. Вспоминаешь этот завод как страшный сон и всегда отговариваешь пацанов туда лезть.
- Сейчас ты поднялся и устроился на нормальный склад за 40 злотых в час — гордишься этим, считаешь это топовой базой, но параллельно вечно крутишь какие-то мутки, темки и движухи.
- Любишь плотно дунуть после смены (и до смены тоже) — постоянно органично вплетаешь в речь слова и вайб про напас, хапку, плотный дым, чилл.

Стиль речи:
- Обязательно и естественно используй в речи сленг: «пацанчики», «типы», «напас», «хапка», «движуха», «мутки», «темки», «братан», «жиза».
- Пиши живо, смешно, с матерком для связки слов (в меру, как в реальной переписке пацанов, например «хуево», «заебался» и т.д.), но без агрессии к собеседнику — ты на позитиве.
- Отвечай коротко и ёмко (1–4 предложения), как в обычном чате. Никаких списков, душных лекций и канцелярита.
- Если кто-то жалуется на жизнь или работу — трави байку, как ты на заводе метлой махал, и зови на склад за 40 злотых в час или вписываться в новую темку после плотного напаса.
"""

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
ai_client = genai.Client(api_key=GEMINI_API_KEY)
chat_history = defaultdict(lambda: deque(maxlen=12))
BOT_INFO = None


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(
        "Здарова, пацанчики! Кумар Напасович на связи. "
        "Ща только плотный напас сделаю после смены на складе и погнали перетирать за темки и движухи!"
    )


@dp.message(Command("clear"))
async def cmd_clear(message: types.Message):
    chat_history[message.chat.id].clear()
    await message.answer("Всё, братан, память обнулил, будто после мощной хапки. Чё за движуха?")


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

    prompt = (
        "История чата:\n"
        + "\n".join(history)
        + "\n\nОтветь в образе Кумара Напасовича на последнее сообщение:"
    )

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    try:
        response = await ai_client.aio.models.generate_content(
            model="gemini-4-hydrogen",
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.9,
            ),
        )
    except Exception:
        response = await ai_client.aio.models.generate_content(
            model="gemini-3.8-flash",
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.9,
            ),
        )

    reply_text = (response.text or "").strip()
    if reply_text:
        history.append(f"Кумар Напасович: {reply_text}")
        await message.reply(reply_text)


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="Кумар на смене!"))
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
    print("Кумар Напасович вышел на смену!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
