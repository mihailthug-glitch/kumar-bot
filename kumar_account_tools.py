"""Инструменты личного аккаунта Кумара: .поиск, .трек, .вспомнить."""
from __future__ import annotations

import asyncio
import html
import json
import os
import re
import tempfile
import time
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

import aiohttp

TZ = ZoneInfo("Europe/Warsaw")


# ============================ .поиск ============================

async def _ddg_results(query: str) -> list[tuple[str, str]]:
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(query)
    out = []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12), headers=headers) as s:
            async with s.get(url) as r:
                if r.status != 200:
                    return []
                page = await r.text(errors="ignore")
        for m in re.finditer(r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
            href = html.unescape(m.group(1))
            if "uddg=" in href:
                href = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
            title = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
            if title and href.startswith("http"):
                out.append((title, href))
            if len(out) >= 6:
                break
    except Exception:
        pass
    return out


SEARCH_SYSTEM = ("Ты поисковый помощник. Найди актуальную информацию в интернете и ответь на русском "
                 "коротко (до 8 предложений), только по фактам. В конце дай 1-3 ссылки на источники.")


async def _groq_search(app, query: str) -> str:
    """Groq Compound — модели со встроенным веб-поиском (бесплатный тариф)."""
    key = getattr(app, "GROQ_API_KEY", "")
    if not key:
        raise RuntimeError("нет GROQ_API_KEY")
    models = [m.strip() for m in os.environ.get("GROQ_SEARCH_MODELS", "groq/compound-mini,groq/compound").split(",") if m.strip()]
    last = "пусто"
    for model in models:
        try:
            payload = {"model": model, "messages": [
                {"role": "system", "content": SEARCH_SYSTEM},
                {"role": "user", "content": query},
            ]}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
                async with s.post("https://api.groq.com/openai/v1/chat/completions",
                                  headers={"Authorization": f"Bearer {key}"}, json=payload) as r:
                    raw = await r.text()
                    if r.status >= 400:
                        last = f"{model}: HTTP {r.status} {raw[:140]}"
                        continue
                    data = json.loads(raw)
            text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            if text.strip():
                return text.strip()
            last = f"{model}: пустой ответ"
        except Exception as exc:
            last = f"{model}: {str(exc)[:120]}"
    raise RuntimeError(last)


async def _openai_search(app, query: str) -> str:
    """OpenAI Responses API с инструментом web_search."""
    key = getattr(app, "OPENAI_API_KEY", "")
    if not key:
        raise RuntimeError("нет OPENAI_API_KEY")
    payload = {"model": app.OPENAI_TEXT_MODEL, "tools": [{"type": "web_search"}],
               "instructions": SEARCH_SYSTEM, "input": query}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
        async with s.post("https://api.openai.com/v1/responses",
                          headers={"Authorization": f"Bearer {key}"}, json=payload) as r:
            raw = await r.text()
            if r.status >= 400:
                raise RuntimeError(f"HTTP {r.status} {raw[:140]}")
            data = json.loads(raw)
    text, links = "", []
    for item in data.get("output") or []:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if part.get("type") == "output_text":
                text += part.get("text", "")
                for a in part.get("annotations") or []:
                    if a.get("type") == "url_citation" and a.get("url"):
                        links.append(a["url"])
    if not text.strip():
        raise RuntimeError("пустой ответ")
    if links and "http" not in text:
        text += "\n\nИсточники:\n" + "\n".join(list(dict.fromkeys(links))[:3])
    return text.strip()


async def web_search(app, query: str) -> str:
    """Порядок: Groq Compound → OpenAI web_search → Gemini grounding → DuckDuckGo."""
    query = (query or "").strip()[:300]
    if not query:
        return "Напиши запрос после .поиск"
    errors = []
    for name, fn in (("Groq", _groq_search), ("OpenAI", _openai_search)):
        try:
            return (await fn(app, query))[:3800]
        except Exception as exc:
            errors.append(f"{name}: {str(exc)[:160]}")
    result = await _gemini_search(app, query)
    if result.startswith("⚠️"):
        print(f"[Account AI search] {errors}")
        return result + "\n\n" + "\n".join(errors)[:700]
    return result


async def _gemini_search(app, query: str) -> str:
    """Gemini с Google Search grounding. Резерв: DuckDuckGo + любая модель."""
    from google.genai import types as gt

    query = (query or "").strip()[:300]
    if not query:
        return "Напиши запрос после .поиск"
    errors: list[str] = []

    models = list(app.ACTIVE_MODELS)
    last = app.LAST_WORKING_MODEL
    if last in models:
        models.remove(last)
        models.insert(0, last)
    models = models[:4] or ["gemini-2.5-flash"]

    prompt = ("Найди актуальную информацию в интернете и ответь на русском языке коротко "
              "(до 8 предложений), только по фактам. Запрос: " + query)
    for model in models:
        try:
            resp = await asyncio.wait_for(
                app.ai_client.aio.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=gt.GenerateContentConfig(
                        tools=[gt.Tool(google_search=gt.GoogleSearch())],
                        temperature=0.3,
                        max_output_tokens=1500,
                    ),
                ),
                timeout=40,
            )
            text = (resp.text or "").strip()
            if not text:
                errors.append(f"{model}: пустой ответ")
                continue
            links = []
            try:
                for ch in resp.candidates[0].grounding_metadata.grounding_chunks or []:
                    if ch.web and ch.web.uri:
                        links.append(f"{ch.web.title or 'источник'}: {ch.web.uri}")
            except Exception:
                pass
            if links:
                text += "\n\nИсточники:\n" + "\n".join(list(dict.fromkeys(links))[:4])
            return text[:3800]
        except Exception as exc:
            errors.append(f"{model}: {str(exc)[:90]}")

    # Резерв: DuckDuckGo + суммаризация
    results = await _ddg_results(query)
    if results:
        src = "\n".join(f"{i+1}. {t}\n{u}" for i, (t, u) in enumerate(results))
        try:
            ans = await app.generate_kumar_reply(
                f"Ответь на запрос по результатам поиска, не выдумывай. Запрос: {query}\n\n{src}",
                system_override="Ты поисковый помощник. Кратко, по-русски, только по источникам.",
            )
            return (ans.strip() + "\n\n" + "\n".join(u for _, u in results[:3]))[:3800]
        except Exception as exc:
            errors.append("summary: " + str(exc)[:80])
        return "Нашёл ссылки, но модель не собрала ответ:\n" + "\n".join(u for _, u in results[:5])

    print(f"[Account AI search] failed: {errors}")
    return "⚠️ Поиск не сработал.\n" + "\n".join(errors)[:600]


# ============================ .трек ============================

def _download_audio(tmp: str, query: str):
    import yt_dlp

    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio/best",
        "outtmpl": os.path.join(tmp, "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "max_filesize": 48 * 1024 * 1024,
        "socket_timeout": 20,
        "retries": 2,
    }
    cookies = os.environ.get("YT_COOKIES_FILE", "").strip()
    if cookies and os.path.isfile(cookies):
        opts["cookiefile"] = cookies

    errors = []
    # YouTube с серверов Render часто режет ботов, поэтому SoundCloud — запасной вариант.
    for prefix in ("ytsearch1:", "scsearch1:"):
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(prefix + query[:180], download=True)
            if info and info.get("entries"):
                info = info["entries"][0]
            path = ((info or {}).get("requested_downloads") or [{}])[0].get("filepath")
            if path and os.path.isfile(path):
                return info, path
            errors.append(f"{prefix} файл не создан")
        except Exception as exc:
            errors.append(f"{prefix} {str(exc)[:140]}")
    raise RuntimeError(" | ".join(errors))


async def send_track(event, client, query: str):
    if not query:
        await event.edit("Напиши: .трек исполнитель название", parse_mode=None)
        return
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        await event.edit("⚠️ Не установлен yt-dlp. Добавь yt-dlp в requirements.txt и передеплой.", parse_mode=None)
        return
    await event.edit("🎧 Ищу трек…", parse_mode=None)
    try:
        from telethon.tl.types import DocumentAttributeAudio

        with tempfile.TemporaryDirectory(prefix="kumar_track_") as tmp:
            info, path = await asyncio.wait_for(asyncio.to_thread(_download_audio, tmp, query), timeout=150)
            title = str(info.get("title") or query)[:100]
            performer = str(info.get("artist") or info.get("uploader") or "")[:100]
            await client.send_file(
                event.chat_id, path,
                attributes=[DocumentAttributeAudio(duration=int(info.get("duration") or 0), title=title, performer=performer)],
                caption=f"🎵 {title}\nИсточник: {info.get('extractor_key', '')}",
            )
        await event.delete()
    except Exception as exc:
        print(f"[Account AI track] {exc}")
        try:
            await event.edit(f"⚠️ Трек не скачался:\n{str(exc)[:350]}", parse_mode=None)
        except Exception:
            pass


# ============================ .вспомнить ============================

def _stems(q: str) -> list[str]:
    out = []
    for w in re.findall(r"[\wё]{3,}", q.lower()):
        s = w[: max(4, len(w) - 2)]  # грубая основа: Telegram ищет по началу слова
        if s not in out:
            out.append(s)
    return out[:5]


def _chat_name(chat) -> str:
    if chat is None:
        return "Чат"
    n = " ".join(filter(None, [getattr(chat, "first_name", None), getattr(chat, "last_name", None)])).strip()
    return n or getattr(chat, "title", None) or getattr(chat, "username", None) or "Чат"


def _snippet(text: str, stems: list[str], width: int = 70) -> str:
    low = text.lower()
    hits = [low.find(s) for s in stems if low.find(s) >= 0]
    pos = min(hits) if hits else 0
    a, b = max(0, pos - width), min(len(text), pos + width * 2)
    return ("…" if a else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else "")


async def recall(client, query: str, own_id: int, include_groups: bool = False) -> str:
    """Поиск по ВСЕМ перепискам через серверный поиск Telegram (как строка поиска в приложении)."""
    from telethon.errors import FloodWaitError

    stems = _stems(query)
    if not stems:
        return "Напиши слово от 3 букв: <code>.вспомнить работа</code>"

    found: dict[tuple, object] = {}

    def accept(m) -> bool:
        if not (m.raw_text or "").strip():
            return False
        return bool(m.is_private or (include_groups and m.is_group))

    started = time.monotonic()

    # 1) глобальный поиск по всему аккаунту
    for st in stems:
        try:
            async for m in client.iter_messages(None, search=st, limit=100):
                if accept(m):
                    found[(m.chat_id, m.id)] = m
        except FloodWaitError:
            break
        except Exception as exc:
            print(f"[Account AI recall global] {type(exc).__name__}: {exc}")

    # 2) если мало — добиваем поиском внутри каждого диалога
    if len(found) < 5:
        async for d in client.iter_dialogs(limit=300):
            if time.monotonic() - started > 50:
                break
            if d.is_user:
                if getattr(d.entity, "bot", False):
                    continue
            elif not (include_groups and d.is_group):
                continue
            stop = False
            for st in stems:
                try:
                    for m in await client.get_messages(d.entity, search=st, limit=5):
                        if accept(m):
                            found[(m.chat_id, m.id)] = m
                except FloodWaitError:
                    stop = True
                    break
                except Exception:
                    pass
                await asyncio.sleep(0.1)
            if stop:
                break

    if not found:
        return f"🧠 По «{html.escape(query[:100])}» ничего не нашёл."

    def score(m) -> int:
        low = (m.raw_text or "").lower()
        return sum(1 for s in stems if s in low)

    top = sorted(found.values(), key=lambda m: (score(m), m.date), reverse=True)[:10]
    top.sort(key=lambda m: m.date, reverse=True)

    lines = [f"🧠 <b>Нашёл {len(found)} совпад. по «{html.escape(query[:80])}»</b> (показаны лучшие {len(top)}):"]
    for m in top:
        try:
            chat = await m.get_chat()
        except Exception:
            chat = None
        cname = _chat_name(chat)
        who = "Ты" if m.out else cname
        stamp = m.date.astimezone(TZ).strftime("%d.%m.%Y %H:%M")
        link = f"tg://openmessage?user_id={m.chat_id}&message_id={m.id}" if m.is_private else ""
        open_part = f' · <a href="{link}">открыть</a>' if link else ""
        lines.append(
            f"\n📅 <b>{stamp}</b> · {html.escape(cname[:40])}{open_part}\n"
            f"{html.escape(who[:30])}: {html.escape(_snippet(m.raw_text, stems))}"
        )
    return "\n".join(lines)[:3900]
