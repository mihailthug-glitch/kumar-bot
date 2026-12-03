"""Tells every installed Jarviss app that a newer signed build was released (FCM data message `app_update`)."""
from __future__ import annotations

import asyncio
import re

RELEASE_URL = "https://api.github.com/repos/mihailthug-glitch/Jarviss/releases/latest"
CHECK_EVERY = 20 * 60


async def _latest_build() -> tuple[int, str, str]:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "kumar-bot"}) as http:
        async with http.get(RELEASE_URL) as resp:
            if resp.status != 200:
                return 0, "", ""
            data = await resp.json()
    match = re.fullmatch(r"build-signed-(\d+)", str(data.get("tag_name") or ""))
    if not match:
        return 0, "", ""
    apk = next((a.get("browser_download_url") for a in data.get("assets") or [] if a.get("name") == "Jarviss.apk"), "")
    return int(match.group(1)), str(apk or ""), str(data.get("html_url") or "")


def _all_tokens(B) -> list[str]:
    out: list[str] = []
    economy = B.get_global_data().get("economy") or {}
    for econ in economy.values():
        if isinstance(econ, dict):
            out.extend(t for t in (econ.get("fcm_tokens") or []) if isinstance(t, str))
    return list(dict.fromkeys(out))


async def check_once(B, save) -> int:
    """Returns how many devices were notified (0 on first run, when nothing new, or on errors)."""
    build, apk, page = await _latest_build()
    if not build:
        return 0
    state = B.get_global_data().setdefault("jarviss_update", {})
    last = int(state.get("last_build") or 0)
    if build <= last:
        return 0
    state["last_build"] = build
    await save()
    if last == 0:  # first run: remember the current build, do not announce it
        return 0
    from kumar_fcm import send_app_update
    sent = 0
    tokens = _all_tokens(B)
    for i in range(0, len(tokens), 500):
        sent += await asyncio.to_thread(send_app_update, tokens[i:i + 500], build=build, apk_url=apk, page_url=page)
    print(f"[Jarviss Update] build {build}: push accepted by {sent} devices")
    return sent


async def watch(B, save) -> None:
    await asyncio.sleep(30)
    while True:
        try:
            await check_once(B, save)
        except Exception as exc:  # never let the watcher die
            print(f"[Jarviss Update] check failed: {type(exc).__name__}")
        await asyncio.sleep(CHECK_EVERY)
