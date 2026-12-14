"""Tells every installed Jarviss app that a newer signed build was released (FCM data message `app_update`)."""
from __future__ import annotations

import asyncio
import re

RELEASE_URL = "https://api.github.com/repos/mihailthug-glitch/Jarviss/releases?per_page=30"
CHECK_EVERY = 5 * 60


async def _latest_build() -> tuple[int, str, str]:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "kumar-bot"}) as http:
        async with http.get(RELEASE_URL) as resp:
            if resp.status != 200:
                return 0, "", ""
            data = await resp.json()
    best: tuple[int, str, str] = (0, "", "")
    if not isinstance(data, list):
        return best
    for release in data:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        match = re.fullmatch(r"build-signed-(\d+)", str(release.get("tag_name") or ""))
        if not match:
            continue
        build = int(match.group(1))
        if build <= best[0]:
            continue
        apk = next((
            asset.get("browser_download_url") for asset in release.get("assets") or []
            if isinstance(asset, dict) and asset.get("name") == "Jarviss.apk"
        ), "")
        if not isinstance(apk, str) or not apk.startswith("https://"):
            continue
        best = (build, apk, str(release.get("html_url") or ""))
    return best


def _all_tokens(B) -> list[str]:
    out: list[str] = []
    economy = B.get_global_data().get("economy") or {}
    for econ in economy.values():
        if isinstance(econ, dict):
            out.extend(t for t in (econ.get("fcm_tokens") or []) if isinstance(t, str))
    return list(dict.fromkeys(out))


def _telegram_recipients(B) -> list[int]:
    """Collect real Telegram chat IDs, including native Jarviss accounts linked through /klogin."""
    root = B.get_global_data() or {}
    found: set[int] = set()
    economy = root.get("economy") or {}
    if isinstance(economy, dict):
        for raw_id in economy:
            try:
                uid = int(raw_id)
            except (TypeError, ValueError):
                continue
            if uid > 0:
                found.add(uid)
    market = root.get("market") or {}
    links = market.get("links") or {}
    if isinstance(links, dict):
        for raw_tg_id in links.values():
            try:
                uid = int(raw_tg_id)
            except (TypeError, ValueError):
                continue
            if uid > 0:
                found.add(uid)
    return sorted(found)


async def _announce_telegram(B, build: int, apk: str) -> int:
    bot = getattr(B, "bot", None)
    if bot is None or not apk.startswith("https://"):
        return 0
    try:
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="⬇ Скачать актуальный APK", url=apk)
        ]])
    except Exception:
        markup = None
    text = (
        f"🆕 <b>Вышло новое обновление Kumar!</b>\n"
        f"Версия: <b>build {int(build)}</b>\n\n"
        f"Скачать: {apk}"
    )
    sent = 0
    recipients = _telegram_recipients(B)
    for uid in recipients:
        try:
            await bot.send_message(
                chat_id=uid, text=text, parse_mode="HTML",
                reply_markup=markup, disable_web_page_preview=True,
            )
            sent += 1
        except Exception as exc:
            # Users who blocked the bot or never opened its private chat are expected failures.
            print(f"[Jarviss Update] Telegram DM failed for {uid}: {type(exc).__name__}")
        await asyncio.sleep(0.04)
    return sent


async def check_once(B, save) -> int:
    """Returns how many devices were notified (0 on first run, when nothing new, or on errors)."""
    build, apk, page = await _latest_build()
    if not build:
        return 0
    state = B.get_global_data().setdefault("jarviss_update", {})
    last = int(state.get("last_build") or 0)
    if build <= last:
        return 0
    print(f"[Jarviss Update] discovered signed release build={build}; previously announced={last}")
    state["last_build"] = build
    await save()
    if last == 0:  # first run: remember the current build, do not announce it
        print(f"[Jarviss Update] initialized release watcher at build {build}; no historical broadcast")
        return 0
    from kumar_fcm import send_app_update
    push_sent = 0
    tokens = _all_tokens(B)
    for i in range(0, len(tokens), 500):
        push_sent += await asyncio.to_thread(send_app_update, tokens[i:i + 500], build=build, apk_url=apk, page_url=page)
    telegram_sent = await _announce_telegram(B, build, apk)
    print(
        f"[Jarviss Update] build {build}: FCM accepted by {push_sent} devices; "
        f"Telegram DMs sent to {telegram_sent}/{len(_telegram_recipients(B))}"
    )
    return push_sent + telegram_sent


async def watch(B, save) -> None:
    await asyncio.sleep(30)
    while True:
        try:
            await check_once(B, save)
        except Exception as exc:  # never let the watcher die
            print(f"[Jarviss Update] check failed: {type(exc).__name__}")
        await asyncio.sleep(CHECK_EVERY)
