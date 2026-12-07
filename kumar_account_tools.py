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



_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
       "Accept-Language": "ru,en;q=0.8"}


def _clean(t: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", t or "")).strip()


async def _bing_results(query: str) -> list[tuple[str, str, str]]:
    import base64
    url = "https://www.bing.com/search?setlang=ru&q=" + urllib.parse.quote_plus(query)
    out = []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12), headers=_UA) as s:
            async with s.get(url) as r:
                if r.status != 200:
                    return []
                page = await r.text(errors="ignore")
        for blk in re.findall(r'<li class="b_algo".*?</li>', page, re.S):
            m = re.search(r'<h2[^>]*><a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
            if not m:
                continue
            href = html.unescape(m.group(1))
            if "bing.com/ck/a" in href:
                u = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("u", [""])[0]
                if u.startswith("a1"):
                    u = u[2:]
                    try:
                        href = base64.urlsafe_b64decode(u + "=" * (-len(u) % 4)).decode("utf-8", "ignore")
                    except Exception:
                        pass
            sn = re.search(r"<p[^>]*>(.*?)</p>", blk, re.S)
            out.append((_clean(m.group(2)), href, _clean(sn.group(1)) if sn else ""))
            if len(out) >= 6:
                break
    except Exception:
        pass
    return out


async def _wiki_results(query: str) -> list[tuple[str, str, str]]:
    out = []
    for lang in ("ru", "en"):
        url = (f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=3&srsearch="
               + urllib.parse.quote_plus(query))
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), headers=_UA) as s:
                async with s.get(url) as r:
                    if r.status != 200:
                        continue
                    data = await r.json(content_type=None)
            for it in (data.get("query") or {}).get("search") or []:
                t = it.get("title", "")
                out.append((t, f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(t.replace(" ", "_")),
                            _clean(it.get("snippet", ""))))
        except Exception:
            pass
        if out:
            break
    return out


async def _groq_chat_models(key: str) -> list[str]:
    env = [m.strip() for m in os.environ.get("GROQ_CHAT_MODELS", "").split(",") if m.strip()]
    if env:
        return env
    found = []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {key}"}) as r:
                if r.status == 200:
                    data = await r.json(content_type=None)
                    found = [m.get("id", "") for m in data.get("data", [])]
    except Exception:
        pass
    pref = [m for m in ("llama-3.3-70b-versatile", "openai/gpt-oss-120b", "openai/gpt-oss-20b",
                        "llama-3.1-8b-instant") if m in found] or []
    return pref or ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]


async def _free_search(app, query: str) -> str:
    """Без платных поисковых API: Bing + DDG + Wikipedia, ответ собирает Groq (или сырые выдачи)."""
    bing, ddg, wiki = await asyncio.gather(_bing_results(query), _ddg_results(query), _wiki_results(query))
    items = list(bing)
    items += [(t, u, "") for t, u in ddg]
    items += wiki
    seen, uniq = set(), []
    for t, u, sn in items:
        if u not in seen:
            seen.add(u)
            uniq.append((t, u, sn))
    uniq = uniq[:10]
    if not uniq:
        raise RuntimeError("поисковики ничего не отдали")
    ctx = "\n\n".join(f"[{i+1}] {t}\n{sn}\n{u}" for i, (t, u, sn) in enumerate(uniq))
    key = getattr(app, "GROQ_API_KEY", "")
    if key:
        now = datetime.now(TZ).strftime("%d.%m.%Y %H:%M")
        for model in await _groq_chat_models(key):
            try:
                payload = {"model": model, "temperature": 0.2, "messages": [
                    {"role": "system", "content": SEARCH_SYSTEM + f" Сегодня {now}. Отвечай ТОЛЬКО по выдаче ниже; "
                     "если ответа в ней нет, так и скажи."},
                    {"role": "user", "content": f"Запрос: {query}\n\nВыдача поиска:\n{ctx}"}]}
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45)) as s:
                    async with s.post("https://api.groq.com/openai/v1/chat/completions",
                                      headers={"Authorization": f"Bearer {key}"}, json=payload) as r:
                        if r.status >= 400:
                            continue
                        data = await r.json(content_type=None)
                text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                if text.strip():
                    return text.strip()
            except Exception:
                continue
    lines = [f"🔎 {query}"]
    for t, u, sn in uniq[:5]:
        lines.append(f"• {t}\n{sn[:160]}\n{u}")
    return "\n\n".join(lines)


async def web_search(app, query: str) -> str:
    """Groq Compound → OpenAI → бесплатный (Bing/DDG/Wiki + Groq) → Gemini."""
    query = (query or "").strip()[:300]
    if not query:
        return "Напиши запрос после .поиск"
    errors = []
    for name, fn in (("Groq", _groq_search), ("OpenAI", _openai_search)):
        try:
            return (await fn(app, query))[:3800]
        except Exception as exc:
            errors.append(f"{name}: {str(exc)[:160]}")
    try:
        return (await _free_search(app, query))[:3800]
    except Exception as exc:
        errors.append(f"Free: {str(exc)[:120]}")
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


# ============================ LLM-помощник (.кратко, .сравни) ============================

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"


async def _claude_chat(app, system: str, user: str, max_chars: int = 3500) -> str:
    """Claude Messages API — резервный текстовый провайдер. Бросает RuntimeError при ошибке."""
    key = getattr(app, "ANTHROPIC_API_KEY", "")
    if not key:
        raise RuntimeError("нет ANTHROPIC_API_KEY")
    model = getattr(app, "ANTHROPIC_TEXT_MODEL", "") or "claude-haiku-5-5"
    payload = {"model": model, "max_tokens": 2048, "system": system,
               "messages": [{"role": "user", "content": user}]}
    headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json"}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
        async with s.post(ANTHROPIC_URL, headers=headers, json=payload) as r:
            raw = await r.text()
            if r.status >= 400:
                raise RuntimeError(f"HTTP {r.status}")
    data = json.loads(raw)
    text = "".join(part.get("text", "") for part in data.get("content") or [] if part.get("type") == "text")
    if not text.strip():
        raise RuntimeError("пустой ответ")
    return text.strip()[:max_chars]


async def ask_llm(app, system: str, user: str, max_chars: int = 3500) -> str:
    """Kumar Core/Gemini first; provider-specific fallbacks only if the core is unavailable."""
    errors = []
    safe_system = (
        str(system or "").strip()
        + "\n\nНе создавай изображения и не генерируй исходный код, скрипты или блоки кода. "
        "Не выдумывай факты и прямо отмечай неопределённость."
    )
    core = getattr(app, "generate_kumar_reply", None)
    if callable(core):
        try:
            answer = await core(
                str(user or "")[:12000],
                system_override=safe_system,
                request_text=str(user or "")[:5000],
            )
            if isinstance(answer, str) and answer.strip():
                cleaned = answer.strip()
                if not cleaned.lower().startswith((
                    "сейчас не удалось получить ответ от ai-провайдеров",
                    "сейчас недоступны gemini",
                )):
                    return cleaned[:max_chars]
                errors.append("Kumar Core: провайдеры недоступны")
        except Exception as exc:
            errors.append(f"Kumar Core: {str(exc)[:80]}")

    # Compatibility fallback for deployments where the main Kumar engine is absent.
    key = getattr(app, "GROQ_API_KEY", "")
    if key:
        for model in await _groq_chat_models(key):
            try:
                payload = {"model": model, "temperature": 0.3, "messages": [
                    {"role": "system", "content": safe_system}, {"role": "user", "content": user}]}
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
                    async with session.post("https://api.groq.com/openai/v1/chat/completions",
                                             headers={"Authorization": f"Bearer {key}"}, json=payload) as response:
                        raw = await response.text()
                        if response.status >= 400:
                            errors.append(f"Groq {model}: HTTP {response.status}")
                            continue
                text = (json.loads(raw).get("choices") or [{}])[0].get("message", {}).get("content") or ""
                if text.strip():
                    return text.strip()[:max_chars]
            except Exception as exc:
                errors.append(f"Groq {model}: {str(exc)[:60]}")

    okey = getattr(app, "OPENAI_API_KEY", "")
    if okey:
        try:
            payload = {"model": app.OPENAI_TEXT_MODEL, "instructions": safe_system, "input": user}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
                async with session.post("https://api.openai.com/v1/responses",
                                         headers={"Authorization": f"Bearer {okey}"}, json=payload) as response:
                    raw = await response.text()
                    if response.status >= 400:
                        raise RuntimeError(f"HTTP {response.status}")
            text = ""
            for item in json.loads(raw).get("output") or []:
                for part in item.get("content") or []:
                    if part.get("type") == "output_text":
                        text += part.get("text", "")
            if text.strip():
                return text.strip()[:max_chars]
        except Exception as exc:
            errors.append(f"OpenAI: {str(exc)[:60]}")

    if getattr(app, "ANTHROPIC_API_KEY", ""):
        try:
            return await _claude_chat(app, safe_system, user, max_chars)
        except Exception as exc:
            errors.append(f"Claude: {str(exc)[:60]}")

    try:
        models = list(app.ACTIVE_MODELS)[:2] or ["gemini-2.5-flash"]
        for model in models:
            try:
                resp = await asyncio.wait_for(
                    app.ai_client.aio.models.generate_content(
                        model=model,
                        contents=f"{safe_system}\n\n{user}",
                    ),
                    timeout=45,
                )
                if (resp.text or "").strip():
                    return resp.text.strip()[:max_chars]
            except Exception as exc:
                errors.append(f"Gemini {model}: {str(exc)[:50]}")
    except Exception as exc:
        errors.append(f"Gemini: {str(exc)[:50]}")
    raise RuntimeError("; ".join(errors)[:300] or "нет доступных ИИ")
