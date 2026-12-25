"""Public, data-only configuration for legacy Jarviss Android clients."""
from __future__ import annotations

from copy import deepcopy
from aiohttp import web


REMOTE_CONFIG = {
    "schema": 1,
    "revision": 24,
    "theme": {
        "background": "#09090D",
        "surface": "#111116",
        "card": "#17131B",
        "divider": "#29232D",
        "primary": "#B5122B",
        "accent": "#FF354F",
    },
    "features": {
        "text_commands": True,
        "new_profile": True,
        "kumar_chat": True,
    },
    "branding": {
        "app_name": "Kumar",
        "welcome": "Добро пожаловать в Kumar",
        "profile_subtitle": "Твой профиль, публикации и оформление",
        "feed_hint": "Делись моментами и общайся",
        "release_message": "Обновление Kumar: быстрее, удобнее и красивее",
    },
    "limits": {
        "max_gallery_items": 24,
    },
    "resources": {},
}


async def config_handler(_request: web.Request) -> web.Response:
    response = web.json_response(deepcopy(REMOTE_CONFIG))
    response.headers["Cache-Control"] = "public, max-age=300"
    response.headers["X-Kumar-Config-Revision"] = str(REMOTE_CONFIG["revision"])
    return response


def register(app: web.Application) -> None:
    app.router.add_get("/jarvis/config", config_handler)
