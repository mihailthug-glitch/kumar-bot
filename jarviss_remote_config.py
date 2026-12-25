"""Public, data-only configuration for legacy Jarviss Android clients."""
from __future__ import annotations

from copy import deepcopy
from aiohttp import web


REMOTE_CONFIG = {
    "schema": 1,
    "revision": 25,
    "theme": {
        "background": "#08080C",
        "surface": "#101015",
        "card": "#15121A",
        "divider": "#28222B",
        "primary": "#A9102B",
        "accent": "#FF405A",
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
