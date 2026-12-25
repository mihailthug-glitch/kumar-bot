"""Broadcast only the newest signed Jarviss build after a five-hour quiet window."""
from __future__ import annotations

import asyncio
import re
import time

RELEASE_URL = "https://api.github.com/repos/mihailthug-glitch/Jarviss/releases?per_page=30"
CHECK_EVERY = 5 * 60
QUIET_PERIOD = 5 * 60 * 60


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
    """Track the newest signed build and broadcast it only after five quiet hours."""
    build, apk, page = await _latest_build()
    if not build:
        return 0

    state = B.get_global_data().setdefault("jarviss_update", {})
    last = int(state.get("last_build") or 0)
    pending = int(state.get("pending_build") or 0)
    now = time.time()

    if build <= last:
        return 0

    if last == 0:
        # First run: establish a baseline and never broadcast historical releases.
        state["last_build"] = build
        for key in ("pending_build", "pending_since", "pending_fcm_done", "pending_telegram_done"):
            state.pop(key, None)
        await save()
        print(f"[Jarviss Update] initialized release watcher at build {build}; no historical broadcast")
        return 0

    if build > pending:
        previous_pending = pending
        pending = build
        state["pending_build"] = build
        state["pending_since"] = now
        state["pending_fcm_done"] = False
        state["pending_telegram_done"] = False
        await save()
        print(
            f"[Jarviss Update] queued build {build}; five-hour quiet window started "
            f"(previously announced={last}, superseded pending={previous_pending})"
        )
        return 0

    pending_since = float(state.get("pending_since") or now)
    remaining = QUIET_PERIOD - (now - pending_since)
    if remaining > 0:
        print(
            f"[Jarviss Update] build {pending} is pending; "
            f"{int(remaining // 60)} quiet-window minutes remain"
        )
        return 0

    # A newer signed release was not seen for five hours. Deliver each channel once,
    # persisting its completion separately so a failure in one channel won't duplicate
    # successful notifications in the other on the next poll.
    from kumar_fcm import send_app_update

    push_sent = 0
    if not state.get("pending_fcm_done"):
        tokens = _all_tokens(B)
        for i in range(0, len(tokens), 500):
            push_sent += await asyncio.to_thread(
                send_app_update, tokens[i:i + 500], build=pending, apk_url=apk, page_url=page
            )
        state["pending_fcm_done"] = True
        await save()

    telegram_sent = 0
    if not state.get("pending_telegram_done"):
        telegram_sent = await _announce_telegram(B, pending, apk)
        state["pending_telegram_done"] = True
        await save()

    state["last_build"] = pending
    for key in ("pending_build", "pending_since", "pending_fcm_done", "pending_telegram_done"):
        state.pop(key, None)
    await save()
    print(
        f"[Jarviss Update] stable build {pending} announced after five quiet hours: "
        f"FCM accepted by {push_sent} devices; Telegram DMs sent to "
        f"{telegram_sent}/{len(_telegram_recipients(B))}"
    )
    return push_sent + telegram_sent


# Last signed release that existed before this watcher was activated.
# Bootstrap from it once so the first post-deploy check announces the current latest APK.
INITIAL_LAST_BUILD = 705


async def ensure_initial_baseline(B, save) -> dict:
    """Seed the watcher from the last known release without suppressing the current release."""
    state = B.get_global_data().setdefault("jarviss_update", {})
    try:
        last = int(state.get("last_build") or 0)
    except (TypeError, ValueError):
        last = 0
    if last > 0:
        return state
    state["last_build"] = INITIAL_LAST_BUILD
    await save()
    print(f"[Jarviss Update] initialized migration baseline at build {INITIAL_LAST_BUILD}")
    return state


async def watch(B, save) -> None:
    await asyncio.sleep(30)
    while True:
        try:
            # This migration is idempotent and ensures the first live release is not
            # mistaken for a historical baseline when the worker is first deployed.
            await ensure_initial_baseline(B, save)
            await check_once(B, save)
        except Exception as exc:  # never let the watcher die
            print(f"[Jarviss Update] check failed: {type(exc).__name__}")
        await asyncio.sleep(CHECK_EVERY)
