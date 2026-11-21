"""Small personal OS screens. All reads and writes use the authenticated caller."""
from datetime import datetime, timezone
from html import escape
from secrets import token_urlsafe
import time

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from kumar_os_core import log_action
from kumar_os_plans import TOOLS, plan_rank
from kumar_os_modules import list_module_cards
from kumar_os_state import (CATEGORIES, QUICK, create_backup, restore_backup, verify_backup)

GROUPS = {"ИИ": ("ai_memory", "ai_search","assistant","model_manager"), "Медиа": ("voice_studio", "media_studio","image_tools"),
          "Telegram": ("account_manager", "chat_analytics", "rp_engine"),
          "Автоматизация": ("autopilot","smart_triggers","smart_notifications"),
          "Система": ("dashboard","activity_history","backup_center")}


def button(label, action):
    return InlineKeyboardButton(text=label, callback_data="kumar_os:" + action)


def date(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d.%m %H:%M UTC") if ts else "Нет данных"


def panel(title, lines, rows):
    return "<b>" + title + "</b>\n\n" + "\n".join(lines), InlineKeyboardMarkup(
        inline_keyboard=rows + [[button("← Главная", "main")]])


class PersonalPanels:
    def confirmation(self, uid, action, description, back):
        token = token_urlsafe(9)
        self._confirmations[uid] = (token, time.monotonic() + 180, action)
        return panel("Подтверждение", [escape(description)], [[button("Подтвердить", "confirm:" + token),
                                                                button("Отмена", "cancel_confirm:" + back)]])

    def take_confirmation(self, uid, token):
        saved = self._confirmations.get(uid)
        if not saved or token != saved[0] or time.monotonic() > saved[1]:
            raise ValueError("Подтверждение устарело.")
        del self._confirmations[uid]
        return saved[2]

    def personal_panel(self, user, parts):
        uid = user.id
        econ = self._econ(uid)
        action = parts[1]
        arg = parts[2] if len(parts) > 2 else ""
        if action == "modules":
            cards = {c["id"]: c for c in list_module_cards(econ, uid)}
            rows = []
            lines = []
            for group,members in GROUPS.items():
                group_buttons = []
                labels = []
                for mid in members:
                    title = cards[mid]["title"] if mid in cards else TOOLS[mid][0]
                    labels.append(title)
                    group_buttons.append(button(title, ("card:" if mid in cards else "tool:")+mid))
                lines.append(f"<b>{group}</b> · " + ", ".join(labels))
                rows.extend(group_buttons[i:i+2] for i in range(0,len(group_buttons),2))
            return panel("🧩 Модули и инструменты", lines, rows)
        if action == "tool":
            if arg not in TOOLS:
                raise ValueError("Инструмент не найден.")
            title,desc,route,shared,minimum = TOOLS[arg]
            allowed = plan_rank(econ["os_plan"]) >= plan_rank(minimum)
            lines=[desc, "Доступен с "+minimum.upper()]
            if shared:
                lines.append("Управляется модулем "+shared+".")
            return panel(title,lines,[[button("Открыть" if allowed else "Посмотреть тариф",route if allowed else "plan")],
                                      [button("← Каталог","modules")]])
        if action == "card":
            card = next((c for c in list_module_cards(econ, uid) if c["id"] == arg), None)
            if not card:
                raise ValueError("Модуль не найден.")
            rows = []
            if card["toggleable"]:
                rows.append([button("Выключить" if card["enabled"] else "Включить",
                                    f"mod:{arg}:{int(not card['enabled'])}")])
            else:
                rows.append([button("Сравнить тарифы", "compare")])
            routes = {"chat_analytics": "chat_analytics:7", "autopilot": "autos",
                      "account_manager": "accounts", "ai_memory": "memory"}
            if arg in routes:
                rows.append([button("Открыть раздел", routes[arg])])
            rows.append([button("← Каталог", "modules")])
            return panel(escape(card["title"]), [escape(card["desc"]), card["plan_label"] + " · " + card["status_label"],
                        card["state"], "Нужен запущенный личный аккаунт." if card["requires_account"] else ""], rows)
        if action in ("inbox", "readall", "read", "erase"):
            items = econ["os_inbox"]
            if action == "readall":
                for item in items:
                    item["read"] = True
            if action in ("read", "erase"):
                item = next((i for i in items if i["id"] == arg), None)
                if item and action == "read":
                    item["read"] = True
                if item and action == "erase":
                    items.remove(item)
            page = max(0, int(arg)) if action == "inbox" and arg.isdecimal() else 0
            page = min(page, max(0, (len(items)-1)//5))
            lines, rows = [], []
            for item in list(reversed(items))[page*5:page*5+5]:
                lines.append(f"{'✓' if item['read'] else '●'} {CATEGORIES[item['category']]} · {date(item['ts'])}\n{escape(item['text'])}")
                rows.append([button("Прочитано", "read:"+item["id"]), button("Удалить", "erase:"+item["id"])])
            nav = []
            if page:
                nav.append(button("Назад", f"inbox:{page-1}"))
            if (page+1)*5 < len(items):
                nav.append(button("Дальше", f"inbox:{page+1}"))
            if nav:
                rows.append(nav)
            rows.append([button("Прочитать все", "readall"), button("Категории", "categories")])
            return panel("🔔 Уведомления", lines or ["Здесь появятся изменения тарифа, модулей и результаты сценариев."], rows)
        if action in ("categories", "mute"):
            muted = econ["os_settings"]["muted"]
            if action == "mute" and arg in CATEGORIES and arg not in ("system", "security"):
                if arg in muted:
                    muted.remove(arg)
                else:
                    muted.append(arg)
            rows = [[button(("○ " if k in muted else "● ")+v, "mute:"+k)] for k,v in CATEGORIES.items() if k not in ("system","security")]
            return panel("Категории уведомлений", ["Системные сообщения и предупреждения безопасности включены всегда."], rows)
        if action in ("quick", "pin"):
            arg = arg.replace("~",":")
            fav = econ["os_favorites"]
            if action == "pin" and arg in QUICK:
                if arg in fav:
                    fav.remove(arg)
                elif len(fav) < 4:
                    fav.append(arg)
                else:
                    raise ValueError("Можно закрепить четыре раздела.")
            return panel("Быстрые действия", ["Выбери до четырёх разделов для главной."],
                         [[button(("★ " if k in fav else "☆ ")+v, "pin:"+k.replace(":","~"))] for k,v in QUICK.items()])
        if action in ("backup", "backup_make", "backup_check", "backup_restore"):
            note = ""
            if action == "backup_make":
                create_backup(econ, uid)
                log_action(econ, "Создана копия настроек")
            if action == "backup_check":
                verify_backup(econ, uid)
                note = "Целостность подтверждена."
            if action == "backup_restore":
                restore_backup(econ, uid)
                log_action(econ, "Восстановлены настройки")
                note = "Настройки восстановлены."
            saved = econ.get("os_backup", {}).get("data", {}).get("created")
            rows = [[button("Сохранить текущие настройки", "backup_make")]]
            if saved:
                rows.append([button("Проверить", "backup_check"), button("Восстановить", "backup_restore")])
            return panel("Резервная копия", ["Последняя копия · "+date(saved),
                "Одна копия в профиле. Включает вид панели, избранное, категории, стиль и переключатели модулей. Баланс и права хранятся отдельно.",note], rows)
        if action in ("memory","memory_clear"):
            mem = self.app.get_chat_mem(uid)
            record = mem.get("users", {}).get(str(uid), {})
            if action == "memory_clear":
                record["facts"] = []
                log_action(econ, "Очищены личные факты")
            facts = record.get("facts") or []
            return panel("Память личного чата", [escape(str(x)[:190]) for x in facts[-12:]] or ["Сохранённых фактов пока нет."],
                         [[button("Очистить личные факты", "memory_clear")]] if facts else [])
        if action == "updates":
            return panel("KUMAR OS 3.0", ["Исправлен вход владельца из меню. Добавлены личные уведомления, резервные копии настроек и подтверждения операций.",
                        "Расписание и проверка условий через ИИ пока в разработке."], [])
        if action == "support":
            return panel("🆘 Помощь", ["• Модули → карточка → Включить. Доступ и лимит указаны в тарифе.",
                "• Автоматизации → Новый сценарий. Выбери условие, действие и подтверди результат.",
                "• В ИИ-центре выбери стиль. PRO открывает выбор основной и запасной модели.",
                "• Статистика чатов требует активного личного подключения. Управление доступно в /accountai.",
                "• Если кнопка устарела, открой /kumaros заново."],
                [[InlineKeyboardButton(text="Написать в поддержку", url="https://t.me/mcvixer")], [button("Что нового", "updates")]])
        raise ValueError("Неизвестный раздел.")
