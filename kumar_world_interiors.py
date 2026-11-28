"""Статические планировки общественных интерьеров Kumar World.

Это серверный каталог помещений: клиент получает только разрешённую планировку,
а WebSocket повторно проверяет открытость здания и близость игрока к входу.
"""
from __future__ import annotations

from copy import deepcopy

PUBLIC_INTERIORS = {
    "bank": {
        "title": "Банк Кумаргорода", "emoji": "🏦",
        "description": "Операционный зал, стойка обслуживания и зона ожидания.",
        "capacity": 16,
        "furniture": [
            {"title": "Стойка банка", "emoji": "🏧", "x": 50, "y": 24, "rotation": 0},
            {"title": "Рабочий стол", "emoji": "🗄️", "x": 27, "y": 37, "rotation": 0},
            {"title": "Рабочий стол", "emoji": "🗄️", "x": 73, "y": 37, "rotation": 0},
            {"title": "Диван ожидания", "emoji": "🛋️", "x": 27, "y": 66, "rotation": 0},
            {"title": "Диван ожидания", "emoji": "🛋️", "x": 73, "y": 66, "rotation": 0},
        ],
    },
    "hospital": {
        "title": "Городская больница", "emoji": "🏥",
        "description": "Регистратура, палаты и зона ожидания.", "capacity": 16,
        "furniture": [
            {"title": "Регистратура", "emoji": "🩺", "x": 50, "y": 22, "rotation": 0},
            {"title": "Больничная койка", "emoji": "🛏️", "x": 24, "y": 48, "rotation": 90},
            {"title": "Больничная койка", "emoji": "🛏️", "x": 76, "y": 48, "rotation": 90},
            {"title": "Медицинский шкаф", "emoji": "🧰", "x": 24, "y": 75, "rotation": 0},
            {"title": "Кресло ожидания", "emoji": "💺", "x": 76, "y": 75, "rotation": 0},
        ],
    },
    "police": {
        "title": "Полицейский участок", "emoji": "🚔",
        "description": "Стойка дежурного, рабочие места и комната разбора.", "capacity": 16,
        "furniture": [
            {"title": "Стойка дежурного", "emoji": "🛡️", "x": 50, "y": 22, "rotation": 0},
            {"title": "Рабочий стол", "emoji": "🗄️", "x": 25, "y": 47, "rotation": 0},
            {"title": "Рабочий стол", "emoji": "🗄️", "x": 75, "y": 47, "rotation": 0},
            {"title": "Доска объявлений", "emoji": "📋", "x": 50, "y": 73, "rotation": 0},
        ],
    },
    "supermarket": {
        "title": "Супермаркет", "emoji": "🛒",
        "description": "Торговый зал, стеллажи и кассовая зона.", "capacity": 20,
        "furniture": [
            {"title": "Стеллаж", "emoji": "🛒", "x": 25, "y": 35, "rotation": 90},
            {"title": "Стеллаж", "emoji": "🛒", "x": 50, "y": 35, "rotation": 90},
            {"title": "Стеллаж", "emoji": "🛒", "x": 75, "y": 35, "rotation": 90},
            {"title": "Касса", "emoji": "💳", "x": 50, "y": 75, "rotation": 0},
        ],
    },
    "restaurant": {
        "title": "Ресторан", "emoji": "🍽️",
        "description": "Зал для гостей и стойка обслуживания.", "capacity": 20,
        "furniture": [
            {"title": "Стойка", "emoji": "🍹", "x": 50, "y": 22, "rotation": 0},
            {"title": "Столик", "emoji": "🍽️", "x": 25, "y": 48, "rotation": 0},
            {"title": "Столик", "emoji": "🍽️", "x": 75, "y": 48, "rotation": 0},
            {"title": "Столик", "emoji": "🍽️", "x": 50, "y": 76, "rotation": 0},
        ],
    },
}


def get_public_interior(place: str) -> dict:
    """Возвращает копию планировки; неизвестные здания не имеют публичного интерьера."""
    item = PUBLIC_INTERIORS.get(str(place))
    if item is None:
        raise ValueError("У этого здания пока нет общественного интерьера.")
    result = deepcopy(item)
    result["place_id"] = str(place)
    result["furniture"] = [dict(f, index=i) for i, f in enumerate(result["furniture"])]
    return result


def is_public_interior(place: str) -> bool:
    return str(place) in PUBLIC_INTERIORS
