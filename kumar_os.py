"""KUMAR OS — personal control panel inside the existing Kumar bot.

Premium tech UI: graphite / neon-green, minimal emoji, card layout.
Registers handlers with callback prefix ``kumar_os:``.
"""
from __future__ import annotations

import html
import time
from typing import Any

from aiogram import F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from kumar_os_plans import (
    PLAN_FREE,
    PLAN_PRO,
    PLAN_ULTRA,
    PLAN_LABELS,
    PRO_PRICE,
    MODULES,
    FEATURES,
    TRIGGERS,
    CONDITIONS,
    ACTIONS,
    get_limits,
)
from kumar_os_roles import is_system_owner, resolve_os_role, ROLE_OWNER, ROLE_ADMIN
from kumar_os_admin import (
    system_overview, list_users, user_card, admin_change_plan, admin_set_role, list_admins,
    analytics_snapshot, system_health, get_feature_flags, set_feature_flag,
    queue_broadcast, run_broadcast, set_admin_note, admin_update_permissions,
)
from kumar_os_audit import list_audit
from kumar_os_analytics import collect_account_analytics
from kumar_os_roles import has_permission, PERMISSIONS, get_admin_permissions
from kumar_os_modules import (
    list_module_cards,
    model_snapshot,
    account_summary,
    backend_hint,
)
from kumar_os_core import (
    ensure_os_fields,
    get_plan,
    get_plan_label,
    set_plan,
    check_access,
    has_os_access,
    check_module,
    set_module,
    log_action,
    record_open,
    get_history,
    get_settings,
    update_setting,
    list_available_modules,
    list_features,
    add_automation,
    toggle_automation,
    delete_automation,
    get_stats_summary,
    purchase_pro,
    PurchaseError,
    admin_set_plan,
    get_purchase_log,
    owns_pro_or_higher,
    update_automation,
    record_automation_run,
)

OWNER_ID = 8647510533

# Visual constants
HR = "────────────────────────"
HR_THIN = "· · · · · · · · · · · ·"
NEON = "▸"  # subtle accent instead of heavy emoji


def _on(v: bool) -> str:
    return "ON" if v else "OFF"


def _plan_tag(plan: str) -> str:
    tags = {
        PLAN_FREE: "FREE",
        PLAN_PRO: "PRO",
        PLAN_ULTRA: "ULTRA",
    }
    return tags.get(plan, "FREE")


def _plan_card(plan: str) -> str:
    if plan == PLAN_ULTRA:
        return (
            f"<b>ULTRA</b>\n"
            f"Эксклюзивный уровень доступа.\n"
            f"Для получения — @mcvixer"
        )
    if plan == PLAN_PRO:
        return (
            f"<b>PRO</b>\n"
            f"Расширенный доступ к KUMAR OS.\n"
            f"Разблокировано за {PRO_PRICE:,} напасов"
        )
    return (
        f"<b>FREE</b>\n"
        f"Базовый доступ к экосистеме Кумара"
    )


class KumarOSManager:
    def __init__(self, dp, app):
        self.dp = dp
        self.app = app
        self._pending_auto: dict[int, dict] = {}  # user_id -> wizard state
        self._PENDING_TTL = 600  # seconds
        self._analytics_cache: dict[tuple[int, int], tuple[float, dict]] = {}
        self._admin_user_query: dict[int, str] = {}
        self._admin_user_plan_filter: dict[int, str] = {}

        dp.callback_query.register(self.callback_handler, F.data.startswith("kumar_os:"))
        dp.message.register(self.cmd_kumar_os, Command("kumaros", "os", "кумарос"))
        dp.message.register(self.cmd_grant_ultra, Command("grantultra"))
        dp.message.register(self.cmd_os_admin, Command("osadmin", "osplan"))
        dp.message.register(self.on_auto_text, F.text)

    # ------------------------------------------------------------------
    # Host bridge
    # ------------------------------------------------------------------

    def _econ(self, user_id: int, name: str | None = None) -> dict:
        e = self.app.get_user_economy(user_id, name)
        ensure_os_fields(e, user_id)
        return e

    async def _save(self, reason: str = "KUMAR OS") -> None:
        await self.app.save_memory_to_storage(reason=reason)

    def _is_admin(self, user_id: int) -> bool:
        econ = self._econ(user_id)
        return resolve_os_role(user_id, econ, self.app) in (ROLE_OWNER, ROLE_ADMIN)

    def _has_perm(self, user_id: int, perm: str) -> bool:
        econ = self._econ(user_id)
        return has_permission(user_id, econ, perm, self.app)

    def _purge_stale_pending(self) -> None:
        now = time.time()
        dead = [uid for uid, st in self._pending_auto.items()
                if now - float(st.get("_ts", now)) > self._PENDING_TTL]
        for uid in dead:
            self._pending_auto.pop(uid, None)


    def _name(self, user: types.User) -> str:
        try:
            return html.escape(self.app.get_player_name(user))
        except Exception:
            return html.escape(user.first_name or "User")

    async def _edit(self, message: types.Message, text: str, kb: InlineKeyboardMarkup) -> None:
        """Edit in place; fallback to answer if message is gone / not editable."""
        try:
            await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            try:
                await message.answer(text, reply_markup=kb, parse_mode="HTML")
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Shared nav rows
    # ------------------------------------------------------------------

    def _nav(self, *, home: bool = True) -> list[list[InlineKeyboardButton]]:
        row = [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")]
        if home:
            row.append(InlineKeyboardButton(text="Kumar", callback_data="menu:main"))
        return [row]

    # ------------------------------------------------------------------
    # Screens
    # ------------------------------------------------------------------

    def render_main(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        record_open(econ)
        plan = get_plan(econ, user.id)
        stats = get_stats_summary(econ)
        name = self._name(user)
        role = resolve_os_role(user.id, econ, self.app)
        cards = list_module_cards(econ, user.id)
        modules_on = sum(1 for c in cards if c.get("enabled"))
        autos = int(stats.get("automations", 0))
        account = account_summary(self.app, user.id)
        account_status = "подключён" if account.get("connected") else "не подключён"
        plan_title = "KUMAR ULTRA · OWNER" if role == ROLE_OWNER else PLAN_LABELS.get(plan, "KUMAR FREE")
        text = (
            f"<b>KUMAR OS 2.1</b> · <code>ТВОЯ ПАНЕЛЬ УПРАВЛЕНИЯ</code>\n"
            f"{HR}\n"
            f"Привет, <b>{name}</b>\n\n"
            f"Тариф: <b>{html.escape(plan_title)}</b>\n"
            f"Модули включены: <b>{modules_on}/{len(cards)}</b>\n"
            f"Автоматизации: <b>{autos}</b>\n"
            f"Telegram-аккаунт: <b>{account_status}</b>\n"
            f"{HR_THIN}\n"
            f"Выбери раздел ниже. Внутри каждого раздела есть описание, требования и управление.\n"
        )
        rows = [
            [InlineKeyboardButton(text="🤖 ИИ-центр", callback_data="kumar_os:ai"), InlineKeyboardButton(text="🧩 Модули", callback_data="kumar_os:modules")],
            [InlineKeyboardButton(text="📊 Chat Analytics", callback_data="kumar_os:chat_analytics:7"), InlineKeyboardButton(text="👤 Аккаунты", callback_data="kumar_os:accounts")],
            [InlineKeyboardButton(text="⚙️ Автоматизации", callback_data="kumar_os:autos"), InlineKeyboardButton(text="📈 Моя статистика", callback_data="kumar_os:stats")],
            [InlineKeyboardButton(text="🛠 Настройки", callback_data="kumar_os:settings"), InlineKeyboardButton(text="💎 Мой тариф", callback_data="kumar_os:plan")],
            [InlineKeyboardButton(text="🕘 История действий", callback_data="kumar_os:history")],
        ]
        if role == ROLE_OWNER or (role == ROLE_ADMIN and any(self._has_perm(user.id, p) for p in ("users_view", "analytics_view", "plans_manage", "audit_view"))):
            rows.insert(0, [InlineKeyboardButton(text="🛡 Админ-панель", callback_data="kumar_os:admin")])
        rows.append([InlineKeyboardButton(text="← Главное меню Кумара", callback_data="menu:main")])
        return text, InlineKeyboardMarkup(inline_keyboard=rows)


    def render_plan(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        plan = get_plan(econ, user.id)
        bal = int(econ.get("balance", 0))
        plan_ts = float(econ.get("os_plan_ts") or 0)
        since = "—"
        if plan_ts > 0 and plan != PLAN_FREE:
            days = max(0, int((time.time() - plan_ts) / 86400))
            since = f"{days} дн."

        text = (
            f"<b>МОЙ ТАРИФ</b>\n"
            f"{HR}\n"
            f"{_plan_card(plan)}\n\n"
            f"Chat Analytics: <b>FREE</b> на любом тарифе (при подключённом аккаунте)\n"
            f"Активен с          <code>{since}</code>\n"
            f"Баланс             <code>{bal:,}</code> нап.\n"
            f"{HR_THIN}\n"
        )

        rows: list[list[InlineKeyboardButton]] = []
        if plan == PLAN_FREE:
            text += f"Доступно обновление до <b>PRO</b> за {PRO_PRICE:,} напасов."
            rows.append([InlineKeyboardButton(
                text=f"Разблокировать PRO · {PRO_PRICE:,}",
                callback_data="kumar_os:buy_pro",
            )])
        elif plan == PLAN_PRO:
            text += "Следующий уровень — <b>ULTRA</b> (по запросу)."
            rows.append([InlineKeyboardButton(text="ULTRA", callback_data="kumar_os:ultra_info")])
        else:
            text += "Максимальный уровень доступа."

        rows.append([InlineKeyboardButton(text="Сравнение тарифов", callback_data="kumar_os:compare")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_compare(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        cur = _plan_tag(get_plan(econ, user.id))

        text = (
            f"<b>СРАВНЕНИЕ ТАРИФОВ</b>\n"
            f"{HR}\n"
            f"<b>FREE</b>  ·  базовый доступ\n"
            f"  настройки · базовый ИИ · Chat Analytics · память · голос · медиа\n\n"
            f"<b>PRO</b>  ·  {PRO_PRICE:,} напасов (разово)\n"
            f"  AI Search · RP Engine · Account Manager · AutoPilot\n"
            f"  расширенные настройки ИИ и автоматизации\n\n"
            f"<b>ULTRA</b>  ·  только через @mcvixer\n"
            f"  всё из PRO + эксклюзивные модули\n"
            f"  приоритетный режим\n"
            f"{HR_THIN}\n"
            f"Текущий уровень: <code>{cur}</code>"
        )
        rows: list[list[InlineKeyboardButton]] = []
        if get_plan(econ, user.id) == PLAN_FREE:
            rows.append([InlineKeyboardButton(
                text=f"Разблокировать PRO · {PRO_PRICE:,}",
                callback_data="kumar_os:buy_pro",
            )])
        rows.append([InlineKeyboardButton(text="← Тариф", callback_data="kumar_os:plan")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_modules(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        plan = get_plan(econ, user.id)
        cards = list_module_cards(econ, user.id)
        on_n = sum(1 for c in cards if c["enabled"])
        lines = ["<b>🧩 КАТАЛОГ МОДУЛЕЙ</b>", f"Тариф: <b>{_plan_tag(plan)}</b> · включено <b>{on_n}</b>", HR]
        rows: list[list[InlineKeyboardButton]] = []
        labels = {"ВКЛЮЧЁН":"🟢 ВКЛЮЧЁН", "ВЫКЛЮЧЕН":"⚪ ВЫКЛЮЧЕН", "НЕДОСТУПЕН ПО ТАРИФУ":"🔒 НУЖЕН PRO", "В РАЗРАБОТКЕ":"🧪 В РАЗРАБОТКЕ"}
        for c in cards:
            title = html.escape(c["title"])
            lines.append(f"<b>{title}</b> · {labels.get(c['state'], c['state'])}")
            lines.append(html.escape(c["desc"]))
            examples = {
                "ai_memory": "Команды: /memory — память чата, /find слово — поиск по архиву.",
                "voice_studio": "Отправь Кумару голосовое сообщение — ответ может прийти голосом.",
                "ai_search": "В личном аккаунте: .поиск запрос. Требуется подключённый личный аккаунт.",
                "rp_engine": "В личном аккаунте: .обнять @юзер, .набить @юзер и другие RP-действия.",
                "autopilot": "Создание и ручной запуск сценариев доступны; фоновые триггеры ещё не все подключены.",
                "media_studio": "Команды: /pic описание — картинка, /gen ситуация — генератор отмазок.",
                "account_manager": "Подключение и управление личным Telegram-аккаунтом через раздел «Аккаунты».",
            }
            if c["id"] in examples:
                lines.append("<i>" + html.escape(examples[c["id"]]) + "</i>")
            if c["id"] == "chat_analytics":
                lines.append("Бесплатно. Нужен подключённый и запущенный Telegram-аккаунт.")
                rows.append([InlineKeyboardButton(text="📊 Открыть Chat Analytics", callback_data="kumar_os:chat_analytics:7")])
            elif c["id"] == "account_manager":
                lines.append("Управление личным Telegram-аккаунтом · PRO.")
            if c["toggleable"]:
                label = "Выключить" if c["enabled"] else "Включить"
                rows.append([InlineKeyboardButton(text=f"{label} · {c['title'][:20]}", callback_data=f"kumar_os:mod:{c['id']}:{'0' if c['enabled'] else '1'}")])
            elif c["state"] == "НЕДОСТУПЕН ПО ТАРИФУ":
                rows.append([InlineKeyboardButton(text=f"Открыть тариф · {c['title'][:18]}", callback_data="kumar_os:plan")])
            lines.append(HR_THIN)
        lines.append("Статусы показывают фактическое состояние доступа и переключателя. Если модулю нужен аккаунт, OS отдельно подскажет, как подключить его.")
        rows.extend(self._nav())
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    async def render_chat_analytics(self, user: types.User, days: int = 7) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        if not check_module(econ, "chat_analytics"):
            return ("<b>📊 CHAT ANALYTICS</b>\n\nМодуль выключен. Включи его в каталоге модулей — он бесплатный.", InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Включить модуль", callback_data="kumar_os:mod:chat_analytics:1")], [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")]]))
        manager = getattr(self.app, "ACCOUNT_AI", None)
        if manager is None or user.id not in getattr(manager, "clients", {}):
            info = account_summary(self.app, user.id)
            status = "Аккаунт подключён, но личный режим не запущен." if info.get("connected") else "Telegram-аккаунт ещё не подключён."
            body = ("<b>📊 CHAT ANALYTICS · FREE</b>\n" + HR + "\n" + status + "\n\n" +
                    "1. Открой «Аккаунты».\n2. Подключи свой Telegram-аккаунт.\n3. Запусти личный режим Кумара.\n4. Вернись сюда и нажми «Обновить аналитику».\n\n" +
                    "Аналитика считает только количество и активность сообщений. Текст переписок не читается и не сохраняется.")
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="👤 Открыть аккаунты", callback_data="kumar_os:accounts")], [InlineKeyboardButton(text="↻ Обновить аналитику", callback_data=f"kumar_os:chat_analytics:{days}")], [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")]])
            return body, kb
        key = (user.id, days)
        cached = self._analytics_cache.get(key)
        if cached and time.time() - cached[0] < 60:
            data = cached[1]
        else:
            try:
                data = await collect_account_analytics(manager, user.id, days)
                self._analytics_cache[key] = (time.time(), data)
            except Exception as exc:
                body = "<b>📊 CHAT ANALYTICS</b>\n\nНе удалось получить статистику: " + html.escape(str(exc)[:220])
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="↻ Повторить", callback_data=f"kumar_os:chat_analytics:{days}")], [InlineKeyboardButton(text="← Аккаунты", callback_data="kumar_os:accounts")]])
                return body, kb
        lines = ["<b>📊 CHAT ANALYTICS · FREE</b>", f"Период: <b>{days} дн.</b>", HR,
                 f"Сообщений в выборке: <b>{data['total']}</b>", f"Входящие: <b>{data['incoming']}</b>",
                 f"Исходящие: <b>{data['outgoing']}</b>", f"С медиа: <b>{data['media']}</b>",
                 f"Активных чатов: <b>{data['active_chats']}</b>", HR, "<b>Самые активные чаты</b>"]
        for i, item in enumerate(data["top_chats"], 1):
            lines.append(f"{i}. {html.escape(item['title'])} — <b>{item['total']}</b>")
        if not data["top_chats"]:
            lines.append("За выбранный период сообщений не найдено.")
        lines.extend([HR, f"Выборка: {html.escape(data['sample_limit'])}.", "Это оценка по последним сообщениям доступных чатов, не полный архив.", "Текст сообщений не читается и не сохраняется."])
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Сегодня", callback_data="kumar_os:chat_analytics:1"), InlineKeyboardButton(text="7 дней", callback_data="kumar_os:chat_analytics:7"), InlineKeyboardButton(text="30 дней", callback_data="kumar_os:chat_analytics:30")], [InlineKeyboardButton(text="↻ Обновить", callback_data=f"kumar_os:chat_analytics:{days}")], [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")]])
        return "\n".join(lines), kb


    def render_settings(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        s = get_settings(econ)
        notify = _on(bool(s.get("notify_os")))
        compact = _on(bool(s.get("compact_mode")))
        style = html.escape(str(s.get("ai_style", "default")))

        text = (
            f"<b>НАСТРОЙКИ</b>\n"
            f"{HR}\n"
            f"Уведомления OS     <code>{notify}</code>\n"
            f"Компактный вид     <code>{compact}</code>\n"
            f"Стиль ИИ           <code>{style}</code>\n"
        )
        if not check_access(econ, "advanced_ai"):
            text += f"\n<code>advanced_ai</code> доступен с PRO"

        rows: list[list[InlineKeyboardButton]] = [
            [InlineKeyboardButton(
                text=f"Уведомления · {'OFF' if s.get('notify_os') else 'ON'}",
                callback_data=f"kumar_os:set:notify_os:{0 if s.get('notify_os') else 1}",
            )],
            [InlineKeyboardButton(
                text=f"Компакт · {'OFF' if s.get('compact_mode') else 'ON'}",
                callback_data=f"kumar_os:set:compact_mode:{0 if s.get('compact_mode') else 1}",
            )],
        ]
        if check_access(econ, "advanced_ai"):
            rows.append([
                InlineKeyboardButton(text="default", callback_data="kumar_os:set:ai_style:default"),
                InlineKeyboardButton(text="short", callback_data="kumar_os:set:ai_style:short"),
                InlineKeyboardButton(text="detailed", callback_data="kumar_os:set:ai_style:detailed"),
            ])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_stats(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        st = get_stats_summary(econ)
        plan_since = float(st.get("plan_since") or 0)
        since_str = "—"
        if plan_since > 0:
            days = max(0, int((time.time() - plan_since) / 86400))
            since_str = f"{days} дн."

        text = (
            f"<b>СТАТИСТИКА</b>\n"
            f"{HR}\n"
            f"Тариф              <code>{_plan_tag(st.get('plan', 'free'))}</code>\n"
            f"С              <code>{since_str}</code>\n"
            f"Открытий панели    <code>{st.get('opens', 0)}</code>\n"
            f"Переключений       <code>{st.get('module_toggles', 0)}</code>\n"
            f"Модулей ON         <code>{st.get('modules_on', 0)}</code>\n"
            f"История            <code>{st.get('history_len', 0)}</code>\n"
            f"Автоматизации      <code>{st.get('automations', 0)}</code>\n"
            f"Запуски авто       <code>{st.get('automations_run', 0)}</code>\n"
        )
        if not check_access(econ, "extended_stats"):
            text += f"\n<code>extended_stats</code> — PRO"

        rows = self._nav()
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_history(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        hist = get_history(econ, limit=10)
        lines = [
            f"<b>ИСТОРИЯ</b>\n"
            f"{HR}"
        ]
        if not hist:
            lines.append("<code>пусто</code>")
        else:
            for entry in reversed(hist):
                ts = float(entry.get("ts") or 0)
                tstr = time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"
                action = html.escape(str(entry.get("action", ""))[:50])
                lines.append(f"<code>{tstr}</code>  {action}")

        if not check_access(econ, "extended_stats"):
            lines.append(f"\nполная история — PRO")

        lines.append(HR)
        rows = self._nav()
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_ai_center(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        s = get_settings(econ)
        plan = get_plan(econ, user.id)
        limits = get_limits(plan)
        snap = model_snapshot(self.app)
        style = html.escape(str(s.get("ai_style", "default")))
        primary = html.escape(str(s.get("primary_model") or snap.get("last_working") or "auto"))
        backup = html.escape(str(s.get("backup_model") or "—"))
        failover = _on(bool(s.get("auto_failover", True)))
        mem = _on(bool(s.get("memory_enabled", True)))
        models = snap.get("text_models") or []
        models_line = ", ".join(html.escape(m) for m in models[:4]) or "не обнаружены"

        text = (
            f"<b>ИИ-ЦЕНТР</b>\n"
            f"{HR}\n"
            f"Стиль              <code>{style}</code>\n"
            f"Память             <code>{mem}</code>\n"
            f"Основная модель    <code>{primary}</code>\n"
            f"Резервная модель   <code>{backup}</code>\n"
            f"Auto-failover      <code>{failover}</code>\n"
            f"{HR_THIN}\n"
            f"Доступные модели:\n<code>{models_line}</code>\n"
        )
        if snap.get("last_working"):
            text += f"Последняя рабочая: <code>{html.escape(str(snap['last_working']))}</code>\n"
        if not limits.get("model_select"):
            text += f"\nВыбор моделей — PRO"

        rows: list[list[InlineKeyboardButton]] = [
            [
                InlineKeyboardButton(text="default", callback_data="kumar_os:set:ai_style:default"),
                InlineKeyboardButton(text="short", callback_data="kumar_os:set:ai_style:short"),
                InlineKeyboardButton(text="detailed", callback_data="kumar_os:set:ai_style:detailed"),
            ],
            [InlineKeyboardButton(
                text=f"Память · {'OFF' if s.get('memory_enabled', True) else 'ON'}",
                callback_data=f"kumar_os:set:memory_enabled:{0 if s.get('memory_enabled', True) else 1}",
            )],
        ]
        if limits.get("model_select") and models:
            # primary model buttons (up to 3)
            row = []
            for m in models[:3]:
                short = m.replace("gemini-", "g-")[:18]
                row.append(InlineKeyboardButton(
                    text=short,
                    callback_data=f"kumar_os:set:primary_model:{m[:40]}",
                ))
            if row:
                rows.append(row)
            if limits.get("backup_model") and len(models) > 1:
                row2 = []
                for m in models[1:4]:
                    short = m.replace("gemini-", "g-")[:18]
                    row2.append(InlineKeyboardButton(
                        text=f"b:{short}",
                        callback_data=f"kumar_os:set:backup_model:{m[:40]}",
                    ))
                if row2:
                    rows.append(row2)
            if limits.get("auto_failover"):
                rows.append([InlineKeyboardButton(
                    text=f"Failover · {'OFF' if s.get('auto_failover', True) else 'ON'}",
                    callback_data=f"kumar_os:set:auto_failover:{0 if s.get('auto_failover', True) else 1}",
                )])
        elif not limits.get("model_select"):
            rows.append([InlineKeyboardButton(text="Разблокировать PRO", callback_data="kumar_os:buy_pro")])

        rows.append([InlineKeyboardButton(text="AI-автоответчик", callback_data="menu:account_ai")])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_accounts(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        info = account_summary(self.app, user.id)
        mod_on = check_module(econ, "account_manager")
        conn = "YES" if info.get("connected") else "NO"
        en = "YES" if info.get("enabled") else "NO"
        text = (
            f"<b>АККАУНТЫ</b>\n"
            f"{HR}\n"
            f"Модуль Account Manager  <code>{_on(mod_on)}</code>\n"
            f"Сессия подключена       <code>{conn}</code>\n"
            f"Клиент активен          <code>{en}</code>\n"
            f"{HR_THIN}\n"
            f"Подключение личного аккаунта доступно через AI-автоответчик.\n"
            f"Это исключение нужно, чтобы Chat Analytics оставался FREE.\n"
            f"Полный Account Manager с PRO; OS не хранит вторую копию ключей.\n"
        )
        rows = [
            [InlineKeyboardButton(text="Открыть AI-автоответчик", callback_data="menu:account_ai")],
        ]
        if has_os_access(econ, "pro_modules") and not mod_on:
            rows.append([InlineKeyboardButton(
                text="Включить Account Manager",
                callback_data="kumar_os:mod:account_manager:1",
            )])
        rows.extend(self._nav())
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_autos(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        if not has_os_access(econ, "automation_builder"):
            text = (
                f"<b>АВТОМАТИЗАЦИИ</b>\n"
                f"{HR}\n"
                f"Конструктор: триггер → условие → действие.\n\n"
                f"Доступно с тарифа <b>PRO</b>."
            )
            rows = [
                [InlineKeyboardButton(text=f"Разблокировать PRO · {PRO_PRICE:,}", callback_data="kumar_os:buy_pro")],
                *self._nav(),
            ]
            return text, InlineKeyboardMarkup(inline_keyboard=rows)

        limits = get_limits(get_plan(econ))
        autos = econ.get("os_automations") or []
        lines = [
            f"<b>АВТОМАТИЗАЦИИ</b>",
            f"сценариев <code>{len(autos)}/{limits.get('max_automations', 2)}</code>",
            HR,
        ]
        rows: list[list[InlineKeyboardButton]] = []

        if not autos:
            lines.append("<code>нет сценариев</code>")
        else:
            for a in autos:
                en = _on(bool(a.get("enabled")))
                name = html.escape(str(a.get("name", "?"))[:28])
                tr = a.get("trigger") if isinstance(a.get("trigger"), dict) else {"type": str(a.get("trigger", "")), "value": ""}
                cd = a.get("condition") if isinstance(a.get("condition"), dict) else {"type": "always", "value": ""}
                ac = a.get("action") if isinstance(a.get("action"), dict) else {"type": "notify", "value": str(a.get("action", ""))}
                tr_l = TRIGGERS.get(tr.get("type", ""), tr.get("type", "?"))
                ac_l = ACTIONS.get(ac.get("type", ""), ac.get("type", "?"))
                lines.append(
                    f"<code>{en:3}</code>  <b>{name}</b>  runs:{int(a.get('runs') or 0)}\n"
                    f"     {html.escape(tr_l)} → {html.escape(ac_l)}"
                )
                aid = a.get("id", "")
                rows.append([
                    InlineKeyboardButton(
                        text=f"{'OFF' if a.get('enabled') else 'ON'} · {name[:14]}",
                        callback_data=f"kumar_os:auto_tog:{aid}",
                    ),
                    InlineKeyboardButton(text="Журнал", callback_data=f"kumar_os:auto_log:{aid}"),
                    InlineKeyboardButton(text="Удал.", callback_data=f"kumar_os:auto_del:{aid}"),
                ])

        lines.append(HR)
        rows.append([InlineKeyboardButton(text="Новый сценарий", callback_data="kumar_os:auto_new")])
        rows.extend(self._nav())
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_auto_log(self, user: types.User, auto_id: str) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        auto = next((a for a in (econ.get("os_automations") or []) if a.get("id") == auto_id), None)
        if not auto:
            return self.render_autos(user)
        name = html.escape(str(auto.get("name", "?")))
        lines = [f"<b>ЖУРНАЛ</b>  {name}", HR]
        log = auto.get("run_log") or []
        if not log:
            lines.append("<code>срабатываний ещё не было</code>")
        else:
            for e in reversed(log[-10:]):
                ts = float(e.get("ts") or 0)
                tstr = time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"
                lines.append(f"<code>{tstr}</code>  {html.escape(str(e.get('note', '')))}")
        lines.append(HR)
        rows = [
            [InlineKeyboardButton(text="Запуск вручную", callback_data=f"kumar_os:auto_run:{auto_id}")],
            [InlineKeyboardButton(text="← Сценарии", callback_data="kumar_os:autos")],
            *self._nav(),
        ]
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_buy_pro_confirm(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id, user.first_name)
        bal = int(econ.get("balance", 0))
        after = bal - PRO_PRICE
        enough = bal >= PRO_PRICE
        after_line = (
            f"После покупки     <code>{after:,}</code>"
            if enough else
            f"Не хватает        <code>{PRO_PRICE - bal:,}</code>"
        )
        text = (
            f"<b>ПОДТВЕРЖДЕНИЕ ПОКУПКИ</b>\n"
            f"{HR}\n"
            f"Тариф              <b>KUMAR PRO</b>\n"
            f"Стоимость          <code>{PRO_PRICE:,}</code> напасов\n"
            f"Текущий баланс     <code>{bal:,}</code>\n"
            f"{after_line}\n"
            f"{HR_THIN}\n"
            f"Разовая покупка. Повторно не списывается.\n"
            f"Откроет модули, расширенный ИИ,\n"
            f"автоматизации и расширенную статистику.\n"
            f"{HR}"
        )
        rows: list[list[InlineKeyboardButton]] = []
        if enough:
            rows.append([InlineKeyboardButton(
                text="Подтвердить покупку",
                callback_data="kumar_os:buy_pro_yes",
            )])
        else:
            rows.append([InlineKeyboardButton(
                text="Недостаточно напасов",
                callback_data="kumar_os:plan",
            )])
        rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:plan")])
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_ultra_info(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        text = (
            f"<b>ULTRA</b>\n"
            f"{HR}\n"
            f"Эксклюзивный уровень доступа.\n\n"
            f"Не продаётся через магазин.\n"
            f"Не имеет автоматической покупки.\n\n"
            f"Для получения обращайтесь к @mcvixer."
        )
        rows = [
            [InlineKeyboardButton(text="← Тариф", callback_data="kumar_os:plan")],
            *self._nav(),
        ]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)


    # ------------------------------------------------------------------
    # Admin Control Center
    # ------------------------------------------------------------------

    def render_admin_home(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        econ = self._econ(user.id)
        role = resolve_os_role(user.id, econ, self.app)
        if role not in (ROLE_OWNER, ROLE_ADMIN) and not is_system_owner(user.id):
            return self.render_main(user)
        ov = system_overview(self.app)
        text = (
            f"<b>KUMAR OS</b>\n"
            f"<code>ADMIN CONTROL CENTER</code>\n"
            f"{HR}\n"
            f"<b>SYSTEM OVERVIEW</b>\n"
            f"Пользователи       <code>{ov['users_total']}</code>\n"
            f"Активны 24ч        <code>{ov['users_active_24h']}</code>\n"
            f"FREE / PRO / ULTRA <code>{ov['plan_free']}</code> / <code>{ov['plan_pro']}</code> / <code>{ov['plan_ultra']}</code>\n"
            f"ADMIN / OWNER      <code>{ov['admins']}</code> / <code>{ov['owners']}</code>\n"
            f"Аккаунты TG        <code>{ov['accounts_connected']}</code>\n"
            f"Модули ON (сумма)  <code>{ov['modules_on_total']}</code>\n"
            f"Автоматизации      <code>{ov['automations_total']}</code>\n"
            f"Аудит записей      <code>{ov['audit_events']}</code>\n"
            f"{HR}"
        )
        rows = []
        if self._has_perm(user.id, "users_view"):
            rows.append([InlineKeyboardButton(text="👥 Пользователи", callback_data="kumar_os:adm_users:0")])
            rows.append([InlineKeyboardButton(text="💎 Тарифы", callback_data="kumar_os:adm_plans")])
        if self._has_perm(user.id, "admin_manage"):
            rows.append([InlineKeyboardButton(text="🛡 Администраторы", callback_data="kumar_os:adm_staff")])
        if self._has_perm(user.id, "analytics_view"):
            rows.append([InlineKeyboardButton(text="📈 Аналитика системы", callback_data="kumar_os:adm_analytics")])
        if self._has_perm(user.id, "system_manage"):
            rows.append([InlineKeyboardButton(text="🩺 Состояние системы", callback_data="kumar_os:adm_health")])
            rows.append([InlineKeyboardButton(text="🚩 Feature flags", callback_data="kumar_os:adm_flags")])
        if self._has_perm(user.id, "notifications_send"):
            rows.append([InlineKeyboardButton(text="📣 Рассылки", callback_data="kumar_os:adm_notify")])
        if self._has_perm(user.id, "audit_view"):
            rows.append([InlineKeyboardButton(text="📜 Журнал действий", callback_data="kumar_os:adm_audit:0")])
        rows.append([InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")])
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_users(self, user: types.User, page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
        query = self._admin_user_query.get(user.id, "")
        plan_filter = self._admin_user_plan_filter.get(user.id, "")
        data = list_users(self.app, page=page, page_size=10, query=query, plan_filter=plan_filter)
        lines = [
            f"<b>УПРАВЛЕНИЕ ПОЛЬЗОВАТЕЛЯМИ</b>",
            f"стр. {data['page']+1}/{data['pages']} · найдено {data['total']}",
            f"Поиск: <code>{html.escape(query or 'не задан')}</code>",
            f"Тариф: <code>{html.escape(plan_filter.upper() or 'все')}</code>",
            HR,
        ]
        rows: list[list[InlineKeyboardButton]] = []
        for u in data["users"]:
            lines.append(
                f"<code>{u['id']}</code> {html.escape(u['name'][:18])}\n"
                f"  {_plan_tag(u['plan'])} · {u['role']} · 🚬{u['balance']:,}"
            )
            rows.append([InlineKeyboardButton(
                text=f"→ {u['id']} {u['name'][:14]}",
                callback_data=f"kumar_os:adm_user:{u['id']}",
            )])
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="«", callback_data=f"kumar_os:adm_users:{page-1}"))
        if page + 1 < data["pages"]:
            nav.append(InlineKeyboardButton(text="»", callback_data=f"kumar_os:adm_users:{page+1}"))
        if nav:
            rows.append(nav)
        search_row = [InlineKeyboardButton(text="🔎 Поиск по ID/имени", callback_data="kumar_os:adm_search")]
        if query:
            search_row.append(InlineKeyboardButton(text="Сбросить", callback_data="kumar_os:adm_search_clear"))
        rows.append(search_row)
        rows.append([
            InlineKeyboardButton(text="Все", callback_data="kumar_os:adm_filter:all"),
            InlineKeyboardButton(text="FREE", callback_data="kumar_os:adm_filter:free"),
            InlineKeyboardButton(text="PRO", callback_data="kumar_os:adm_filter:pro"),
            InlineKeyboardButton(text="ULTRA", callback_data="kumar_os:adm_filter:ultra"),
        ])
        rows.append([InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_user(self, user: types.User, target_id: int) -> tuple[str, InlineKeyboardMarkup]:
        card = user_card(self.app, target_id)
        last = card["last_active_ts"]
        last_s = time.strftime("%d.%m.%Y %H:%M", time.localtime(last)) if last else "нет данных"
        text = (
            f"<b>USER PROFILE</b>\n"
            f"{HR}\n"
            f"ID       <code>{card['id']}</code>\n"
            f"Имя      <b>{html.escape(card['name'] or '—')}</b>\n"
            f"Роль     <code>{card['role']}</code>\n"
            f"Тариф    {_plan_tag(card['plan'])}\n"
            f"Баланс   <code>{card['balance']:,}</code>\n"
            f"Активность <code>{last_s}</code>\n"
            f"{HR_THIN}\n"
            f"Модули ON     <code>{sum(1 for m in card['modules'] if m.get('enabled'))}</code>\n"
            f"Автоматизации <code>{card['automations']['total']}</code> "
            f"(on {card['automations']['active']})\n"
            f"Аккаунт TG    <code>{'YES' if card['account'].get('connected') else 'NO'}</code>\n"
            f"{HR}"
        )
        rows = []
        if self._has_perm(user.id, "users_manage"):
            note = str(card.get("admin_notes") or "").strip()
            text += "\n<b>ЗАМЕТКА АДМИНИСТРАЦИИ</b>\n" + (html.escape(note[:400]) if note else "нет заметки") + "\n"
            rows.append([InlineKeyboardButton(text="✏️ Изменить заметку", callback_data=f"kumar_os:adm_note:{target_id}")])
        if card.get("role") == ROLE_ADMIN and is_system_owner(user.id):
            perms = card.get("admin_perms") or {}
            text += "\n<b>ПРАВА АДМИНИСТРАТОРА</b>\n"
            perm_labels = {
                "users_view":"Просмотр пользователей", "users_manage":"Управление пользователями",
                "plans_manage":"Управление тарифами", "modules_manage":"Управление модулями",
                "automations_view":"Просмотр автоматизаций", "automations_manage":"Управление автоматизациями",
                "notifications_send":"Рассылки", "analytics_view":"Аналитика", "audit_view":"Журнал действий",
                "system_manage":"Настройки системы", "accounts_view":"Просмотр аккаунтов", "admin_manage":"Управление админами",
            }
            for perm in PERMISSIONS:
                enabled = bool(perms.get(perm, False))
                text += f"{'🟢' if enabled else '⚪'} {html.escape(perm_labels.get(perm, perm))}\n"
                rows.append([InlineKeyboardButton(text=f"{'Отключить' if enabled else 'Разрешить'} · {perm_labels.get(perm, perm)[:22]}", callback_data=f"kumar_os:adm_perm:{target_id}:{perm}:{0 if enabled else 1}")])
        if not card.get("is_owner"):
            if self._has_perm(user.id, "plans_manage"):
                rows.append([
                    InlineKeyboardButton(text="PRO", callback_data=f"kumar_os:adm_plan:{target_id}:pro"),
                    InlineKeyboardButton(text="ULTRA", callback_data=f"kumar_os:adm_plan:{target_id}:ultra"),
                    InlineKeyboardButton(text="FREE", callback_data=f"kumar_os:adm_plan:{target_id}:free"),
                ])
            if is_system_owner(user.id):
                rows.append([
                    InlineKeyboardButton(text="Make ADMIN", callback_data=f"kumar_os:adm_role:{target_id}:admin"),
                    InlineKeyboardButton(text="Make USER", callback_data=f"kumar_os:adm_role:{target_id}:user"),
                ])
        else:
            rows.append([InlineKeyboardButton(text="OWNER — защита", callback_data="kumar_os:admin")])
        rows.append([InlineKeyboardButton(text="← Users", callback_data="kumar_os:adm_users:0")])
        rows.append([InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")])
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_plans(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        ov = system_overview(self.app)
        text = (
            f"<b>PLAN MANAGEMENT</b>\n"
            f"{HR}\n"
            f"FREE   <code>{ov['plan_free']}</code>\n"
            f"PRO    <code>{ov['plan_pro']}</code>\n"
            f"ULTRA  <code>{ov['plan_ultra']}</code>\n"
            f"{HR_THIN}\n"
            f"Выдача через карточку пользователя.\n"
            f"Покупка PRO за напасы — без изменений."
        )
        rows = [
            [InlineKeyboardButton(text="User Management", callback_data="kumar_os:adm_users:0")],
            [InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")],
        ]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_staff(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        staff = list_admins(self.app)
        lines = [f"<b>ADMIN MANAGEMENT</b>", HR]
        for s in staff:
            lines.append(f"<code>{s['id']}</code> {html.escape(s['name'][:16])} · <b>{s['role']}</b>")
        rows = [[InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")]]
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_audit(self, user: types.User, page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
        entries = list_audit(self.app, limit=10, offset=page * 10)
        lines = [f"<b>AUDIT LOG</b>  p.{page+1}", HR]
        if not entries:
            lines.append("<code>пусто</code>")
        for e in entries:
            ts = float(e.get("ts") or 0)
            tstr = time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"
            lines.append(
                f"<code>{tstr}</code> {e.get('actor_id')} → {e.get('target_id') or '—'}\n"
                f"  {html.escape(str(e.get('action')))} {e.get('old')}→{e.get('new')}"
            )
        rows = []
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="«", callback_data=f"kumar_os:adm_audit:{page-1}"))
        nav.append(InlineKeyboardButton(text="»", callback_data=f"kumar_os:adm_audit:{page+1}"))
        rows.append(nav)
        rows.append([InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


    def render_admin_analytics(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        a = analytics_snapshot(self.app)
        mods = a.get("modules_enabled_counts") or {}
        top = sorted(mods.items(), key=lambda x: -x[1])[:5]
        top_s = ", ".join(f"{k}:{v}" for k, v in top) or "—"
        text = (
            f"<b>ANALYTICS</b>\n"
            f"{HR}\n"
            f"Новые 1д / 7д / 30д\n"
            f"<code>{a['new_users_1d']}</code> / <code>{a['new_users_7d']}</code> / <code>{a['new_users_30d']}</code>\n"
            f"Актив 1д / 7д\n"
            f"<code>{a['active_1d']}</code> / <code>{a['active_7d']}</code>\n"
            f"PRO покупки 30д   <code>{a['pro_purchases_30d']}</code>\n"
            f"ULTRA выдачи 30д  <code>{a['ultra_grants_30d']}</code>\n"
            f"{HR_THIN}\n"
            f"Модули ON (топ): {html.escape(top_s)}"
        )
        rows = [[InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")]]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_health(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        h = system_health(self.app)
        models = ", ".join(html.escape(m) for m in (h.get("ai_text_models") or [])[:4]) or "—"
        text = (
            f"<b>SYSTEM HEALTH</b>\n"
            f"{HR}\n"
            f"OS version     <code>{html.escape(str(h.get('os_version')))}</code>\n"
            f"Users memory   <code>{h.get('users_in_memory')}</code>\n"
            f"AI last        <code>{html.escape(str(h.get('ai_last_working') or '—'))}</code>\n"
            f"AI models      <code>{models}</code>\n"
            f"Telethon sess  <code>{h.get('telethon_sessions')}</code>\n"
            f"Audit size     <code>{h.get('audit_size')}</code>\n"
            f"{HR_THIN}\n"
            f"Flags: {html.escape(str(h.get('feature_flags')))}"
        )
        rows = [[InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")]]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_flags(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        if not is_system_owner(user.id):
            return self.render_admin_home(user)
        flags = get_feature_flags(self.app)
        lines = [f"<b>FEATURE FLAGS</b>", HR]
        rows: list[list[InlineKeyboardButton]] = []
        for k, v in flags.items():
            lines.append(f"<code>{'ON' if v else 'OFF'}</code>  {html.escape(k)}")
            rows.append([InlineKeyboardButton(
                text=f"{'OFF' if v else 'ON'} · {k}",
                callback_data=f"kumar_os:adm_flag:{k}:{0 if v else 1}",
            )])
        rows.append([InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")])
        return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)

    def render_admin_notify(self, user: types.User) -> tuple[str, InlineKeyboardMarkup]:
        text = (
            f"<b>NOTIFICATION CENTER</b>\n"
            f"{HR}\n"
            f"Рассылка сегменту пользователей.\n"
            f"Перед отправкой будет показан предпросмотр и отдельная кнопка подтверждения.\n\n"
            f"Сегменты: all · free · pro · ultra · admin"
        )
        rows = [
            [InlineKeyboardButton(text="Broadcast ALL", callback_data="kumar_os:adm_bc:all")],
            [InlineKeyboardButton(text="Broadcast PRO", callback_data="kumar_os:adm_bc:pro")],
            [InlineKeyboardButton(text="Broadcast ULTRA", callback_data="kumar_os:adm_bc:ultra")],
            [InlineKeyboardButton(text="← Admin", callback_data="kumar_os:admin")],
        ]
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    async def cmd_kumar_os(self, message: types.Message):
        user = message.from_user
        if not user:
            return
        text, kb = self.render_main(user)
        await self._save("os_open")
        await message.answer(text, reply_markup=kb, parse_mode="HTML")

    def _resolve_target_id(self, message: types.Message) -> int | None:
        if message.reply_to_message and message.reply_to_message.from_user:
            return message.reply_to_message.from_user.id
        parts = (message.text or "").split()
        for tok in parts[1:]:
            t = tok.strip().lstrip("-")
            if t.isdigit():
                return int(tok.strip())
        return None

    async def cmd_grant_ultra(self, message: types.Message):
        """Shortcut: /grantultra → osadmin ultra <id>"""
        if not message.from_user or not self._has_perm(message.from_user.id, "plans_manage"):
            await message.reply("Недостаточно прав: требуется plans_manage.")
            return
        target_id = self._resolve_target_id(message)
        if not target_id:
            await message.reply("Использование: /grantultra <user_id> или ответом.")
            return
        await self._admin_apply(message, target_id, PLAN_ULTRA)

    async def cmd_os_admin(self, message: types.Message):
        """Admin OS control.

        /osadmin status <user_id>
        /osadmin pro <user_id>
        /osadmin ultra <user_id>
        /osadmin free <user_id>
        /osadmin log <user_id>
        Also accepts reply-to instead of user_id.
        """
        user = message.from_user
        if not user or not self._has_perm(user.id, "plans_manage"):
            await message.reply("Недостаточно прав: требуется plans_manage.")
            return

        parts = (message.text or "").split()
        if len(parts) < 2:
            await message.reply(
                "<b>OS ADMIN</b>\n"
                "<code>/osadmin status [id]</code>\n"
                "<code>/osadmin pro [id]</code>\n"
                "<code>/osadmin ultra [id]</code>\n"
                "<code>/osadmin free [id]</code>\n"
                "<code>/osadmin log [id]</code>\n"
                "id можно заменить ответом на сообщение.",
                parse_mode="HTML",
            )
            return

        action = parts[1].lower().strip()
        target_id = self._resolve_target_id(message)
        if target_id is None and len(parts) >= 3 and parts[2].lstrip("-").isdigit():
            target_id = int(parts[2])
        if target_id is None:
            await message.reply("Укажи user_id или ответь на сообщение.")
            return

        if action in ("status", "check", "info"):
            econ = self._econ(target_id)
            plan = get_plan(econ)
            bal = int(econ.get("balance") or 0)
            log = get_purchase_log(econ, limit=5)
            lines = [
                f"<b>OS STATUS</b>  <code>{target_id}</code>",
                f"Тариф   <code>{_plan_tag(plan)}</code>",
                f"Баланс  <code>{bal:,}</code>",
            ]
            if log:
                lines.append("Последние события:")
                for e in reversed(log):
                    lines.append(
                        f"<code>{e.get('event')}</code> "
                        f"{e.get('from', '')}->{e.get('to', e.get('price', ''))}"
                    )
            await message.reply("\n".join(lines), parse_mode="HTML")
            return

        if action in ("log", "history", "purchases"):
            econ = self._econ(target_id)
            log = get_purchase_log(econ, limit=15)
            if not log:
                await message.reply(f"История покупок <code>{target_id}</code> пуста.", parse_mode="HTML")
                return
            lines = [f"<b>OS LOG</b>  <code>{target_id}</code>"]
            for e in reversed(log):
                ts = float(e.get("ts") or 0)
                tstr = time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"
                lines.append(
                    f"<code>{tstr}</code> {html.escape(str(e.get('event')))} "
                    f"{e.get('from', '')}->{e.get('to', '')} "
                    f"{('price=' + str(e['price'])) if 'price' in e else ''}"
                )
            await message.reply("\n".join(lines), parse_mode="HTML")
            return

        plan_map = {
            "pro": PLAN_PRO,
            "ultra": PLAN_ULTRA,
            "free": PLAN_FREE,
            "revoke": PLAN_FREE,
            "remove": PLAN_FREE,
        }
        if action not in plan_map:
            await message.reply("Неизвестное действие. status | pro | ultra | free | log")
            return

        await self._admin_apply(message, target_id, plan_map[action])

    async def _admin_apply(self, message: types.Message, target_id: int, plan: str):
        admin = message.from_user
        econ = self._econ(target_id)
        old, new = await admin_set_plan(
            econ, plan, admin_id=admin.id, target_id=target_id,
        )
        await self._save(f"os_admin_{plan}")
        try:
            self.app.log_admin_action(
                f"{admin.id}: OS {old}->{new} for {target_id}"
            )
        except Exception:
            pass
        await message.reply(
            f"Тариф <code>{target_id}</code>: "
            f"<b>{_plan_tag(old)}</b> → <b>{_plan_tag(new)}</b>",
            parse_mode="HTML",
        )
        if new != old:
            try:
                await self.app.notify_user(
                    target_id,
                    f"<b>KUMAR OS</b>\nТариф изменён: <b>{_plan_tag(new)}</b>.",
                    parse_mode="HTML",
                )
            except Exception:
                pass

    async def _run_ai_automation(self, user_id: int, source_text: str, instruction: str = "") -> str:
        client = getattr(self.app, "ai_client", None)
        if client is None:
            raise RuntimeError("ИИ-клиент не подключён")
        models = list(getattr(self.app, "ACTIVE_MODELS", []) or [])
        if not models:
            raise RuntimeError("Нет доступной ИИ-модели")
        prompt = (
            "Выполни задачу автоматизации для владельца аккаунта. Отвечай по-русски, кратко и по делу.\n"
            f"Инструкция: {instruction or 'Проанализируй сообщение и дай полезную сводку.'}\n"
            f"Исходное сообщение: {source_text[:2500]}"
        )
        errors = []
        for model in models[:4]:
            try:
                response = await self.app.ai_client.aio.models.generate_content(
                    model=model, contents=prompt
                )
                result = (getattr(response, "text", None) or "").strip()
                if result:
                    await self.app.notify_user(user_id, "<b>AutoPilot · ИИ</b>\n" + html.escape(result[:2500]), parse_mode="HTML")
                    return result
                errors.append(f"{model}: empty")
            except Exception as exc:
                errors.append(f"{model}: {type(exc).__name__}")
        raise RuntimeError("Не удалось получить ответ от ИИ: " + ", ".join(errors[:3]))

    async def _process_automation_message(self, message: types.Message) -> None:
        """Run supported message/keyword automations without consuming the host handler."""
        user = message.from_user
        body = (message.text or "").strip()
        if not user or not body or body.startswith("/"):
            return
        econ = self._econ(user.id, user.first_name)
        if not check_module(econ, "autopilot"):
            return
        now = time.time()
        changed = False
        executed = 0
        for auto in list(econ.get("os_automations") or []):
            if executed >= 5 or not isinstance(auto, dict) or not auto.get("enabled"):
                continue
            trigger = auto.get("trigger") if isinstance(auto.get("trigger"), dict) else {}
            condition = auto.get("condition") if isinstance(auto.get("condition"), dict) else {}
            action = auto.get("action") if isinstance(auto.get("action"), dict) else {}
            trigger_type = str(trigger.get("type") or "")
            trigger_value = str(trigger.get("value") or "").strip().casefold()
            lowered = body.casefold()
            if trigger_type == "new_message":
                triggered = True
            elif trigger_type == "keyword":
                triggered = bool(trigger_value and trigger_value in lowered)
            else:
                # schedule, system_event and manual triggers are not background listeners yet
                continue
            if not triggered:
                continue
            condition_type = str(condition.get("type") or "always")
            condition_value = str(condition.get("value") or "").strip().casefold()
            if condition_type == "always":
                passed = True
            elif condition_type in ("text_match", "keyword"):
                passed = bool(condition_value and condition_value in lowered)
            elif condition_type == "chat":
                passed = condition_value in (str(message.chat.id).casefold(), str(getattr(message.chat, "username", "") or "").casefold())
            else:
                # ai_check is intentionally fail-closed until an explicit evaluator is configured
                passed = False
            if not passed:
                continue
            if now - float(auto.get("last_trigger_ts") or 0) < 20:
                continue
            action_type = str(action.get("type") or "log_event")
            action_value = str(action.get("value") or "").strip()
            try:
                if action_type == "notify":
                    note = action_value or f"Сработал сценарий «{auto.get('name', 'AutoPilot')}»"
                    await self.app.notify_user(user.id, f"<b>AutoPilot</b>\n{html.escape(note[:500])}", parse_mode="HTML")
                elif action_type == "draft_reply":
                    draft = action_value or "Автоматизация сработала. Добавь текст черновика в настройках сценария."
                    await message.reply("📝 <b>Черновик AutoPilot:</b>\n" + html.escape(draft[:700]), parse_mode="HTML")
                elif action_type == "ai_process":
                    await self._run_ai_automation(user.id, body, action_value)
                elif action_type == "log_event":
                    log_action(econ, f"autopilot:{auto.get('name', 'scenario')}")
                elif action_type == "run_command":
                    # Never execute arbitrary text as a bot command. Keep this explicit.
                    await self.app.notify_user(user.id, "AutoPilot: запуск произвольных команд отключён из соображений безопасности.", parse_mode=None)
                auto["last_trigger_ts"] = now
                record_automation_run(econ, str(auto.get("id") or ""), note=f"trigger:{trigger_type}")
                changed = True
                executed += 1
            except Exception as exc:
                log_action(econ, f"autopilot_error:{type(exc).__name__}")
                changed = True
        if changed:
            await self._save("os_autopilot_trigger")

    async def on_auto_text(self, message: types.Message):
        self._purge_stale_pending()
        user = message.from_user
        if not user:
            from aiogram.dispatcher.event.bases import SkipHandler
            raise SkipHandler
        if user.id not in self._pending_auto:
            await self._process_automation_message(message)
            from aiogram.dispatcher.event.bases import SkipHandler
            raise SkipHandler
        if message.chat.type != "private":
            from aiogram.dispatcher.event.bases import SkipHandler
            raise SkipHandler

        state = self._pending_auto[user.id]
        step = state.get("step")
        text = (message.text or "").strip()
        if not text:
            return
        if text.lower() in ("/cancel", "отмена", "cancel"):
            self._pending_auto.pop(user.id, None)
            await message.reply("Отменено.")
            return

        if step == "admin_note":
            target_id = int(state.get("target_id") or 0)
            self._pending_auto.pop(user.id, None)
            if not self._has_perm(user.id, "users_manage"):
                await message.reply("Нет права users_manage.")
                return
            try:
                set_admin_note(self.app, user.id, target_id, text[:500])
                await self._save("os_admin_note")
                await message.reply("Заметка сохранена.")
                profile_text, profile_kb = self.render_admin_user(user, target_id)
                await message.answer(profile_text, reply_markup=profile_kb, parse_mode="HTML")
            except Exception as exc:
                await message.reply("Не удалось сохранить заметку: " + html.escape(str(exc)[:180]))
            return

        if step == "admin_user_search":
            if not self._has_perm(user.id, "users_view"):
                self._pending_auto.pop(user.id, None)
                await message.reply("Поиск отменён: нет права users_view.")
                return
            self._pending_auto.pop(user.id, None)
            self._admin_user_query[user.id] = text[:80]
            body, kb = self.render_admin_users(user, 0)
            await message.answer(body, reply_markup=kb, parse_mode="HTML")
            return

        if step == "broadcast_text":
            if not self._has_perm(user.id, "notifications_send"):
                self._pending_auto.pop(user.id, None)
                await message.reply("Рассылка отменена: право notifications_send больше недоступно.")
                return
            state["body"] = html.escape(text[:3500])
            state["step"] = "broadcast_confirm"
            state["_ts"] = time.time()
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ Подтвердить отправку", callback_data="kumar_os:adm_bc_confirm")],
                [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:adm_bc_cancel")],
            ])
            await message.answer(
                f"<b>ПРЕДПРОСМОТР РАССЫЛКИ</b>\n{HR}\n"
                f"Сегмент: <code>{html.escape(str(state.get('segment') or 'all'))}</code>\n"
                f"Получателей будет определено системой при отправке.\n\n"
                f"{state['body'][:2500]}\n\n"
                f"Нажми подтверждение, чтобы отправить. Текст не будет отправлен до подтверждения.",
                reply_markup=kb, parse_mode="HTML",
            )
            return

        if step == "broadcast_confirm":
            await message.reply("Рассылка ожидает подтверждения кнопкой под предпросмотром. Для отмены нажми «Отмена» или отправь /cancel.")
            return

        if step == "name":
            state["name"] = text[:40]
            state["step"] = "trigger_value"
            # ask value depending on trigger
            tr = state.get("trigger_type", "manual")
            if tr in ("keyword", "text_match"):
                await message.reply("Ключевое слово / текст триггера:")
            elif tr == "schedule":
                await message.reply("Время (например 09:30 или cron-like):")
            elif tr == "system_event":
                await message.reply("Код события (например kebab_tick):")
            else:
                state["trigger_value"] = ""
                state["step"] = "condition_type"
                await self._send_condition_picker(message)
            return

        if step == "trigger_value":
            state["trigger_value"] = text[:120]
            state["step"] = "condition_type"
            await self._send_condition_picker(message)
            return

        if step == "condition_value":
            state["condition_value"] = text[:120]
            state["step"] = "action_type"
            await self._send_action_picker(message)
            return

        if step == "action_value":
            state["action_value"] = text[:120]
            await self._finish_auto_wizard(message, user)
            return

    async def _send_condition_picker(self, message: types.Message):
        rows = []
        for cid, label in CONDITIONS.items():
            rows.append([InlineKeyboardButton(
                text=label,
                callback_data=f"kumar_os:aw_cond:{cid}",
            )])
        rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")])
        await message.answer(
            f"<b>УСЛОВИЕ</b>\n{HR}\nВыбери условие:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode="HTML",
        )

    async def _send_action_picker(self, message: types.Message):
        rows = []
        for aid, label in ACTIONS.items():
            rows.append([InlineKeyboardButton(
                text=label,
                callback_data=f"kumar_os:aw_act:{aid}",
            )])
        rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")])
        await message.answer(
            f"<b>ДЕЙСТВИЕ</b>\n{HR}\nВыбери действие:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode="HTML",
        )

    async def _finish_auto_wizard(self, message: types.Message, user: types.User):
        state = self._pending_auto.pop(user.id, {}) or {}
        econ = self._econ(user.id, user.first_name)
        ok, msg = add_automation(
            econ,
            state.get("name", "Сценарий"),
            trigger_type=state.get("trigger_type", "manual"),
            trigger_value=state.get("trigger_value", ""),
            condition_type=state.get("condition_type", "always"),
            condition_value=state.get("condition_value", ""),
            action_type=state.get("action_type", "notify"),
            action_value=state.get("action_value", ""),
        )
        await self._save("os_automation")
        await message.reply("Сценарий создан." if ok else f"Ошибка: {msg}")
        t, kb = self.render_autos(user)
        await message.answer(t, reply_markup=kb, parse_mode="HTML")

    async def callback_handler(self, callback: types.CallbackQuery):
        self._purge_stale_pending()
        user = callback.from_user
        if not user:
            await callback.answer()
            return

        data = callback.data or ""
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else "main"
        msg = callback.message

        try:
            if action == "main":
                text, kb = self.render_main(user)
                await self._edit(msg, text, kb)
                await self._save("os_open")
                await callback.answer()
                return

            if action == "plan":
                text, kb = self.render_plan(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "compare":
                text, kb = self.render_compare(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "modules":
                text, kb = self.render_modules(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "chat_analytics":
                days = int(parts[2]) if len(parts) > 2 and str(parts[2]).isdigit() else 7
                text, kb = await self.render_chat_analytics(user, days)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "settings":
                text, kb = self.render_settings(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "stats":
                text, kb = self.render_stats(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "history":
                text, kb = self.render_history(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "ai":
                text, kb = self.render_ai_center(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "accounts":
                text, kb = self.render_accounts(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "autos":
                text, kb = self.render_autos(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "ultra_info":
                text, kb = self.render_ultra_info(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "buy_pro":
                econ = self._econ(user.id)
                if get_plan(econ, user.id) != PLAN_FREE:
                    await callback.answer("Уже активен PRO или выше.", show_alert=True)
                    return
                text, kb = self.render_buy_pro_confirm(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "buy_pro_yes":
                await self._do_buy_pro(callback)
                return

            if action == "mod" and len(parts) >= 4:
                mid = parts[2]
                enable = parts[3] == "1"
                econ = self._econ(user.id, user.first_name)
                ok, msg_txt = set_module(econ, mid, enable, user_id=user.id)
                if ok:
                    await self._save("os_module_toggle")
                    text, kb = self.render_modules(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("ON" if enable else "OFF")
                else:
                    await callback.answer(msg_txt, show_alert=True)
                return

            if action == "set" and len(parts) >= 4:
                key = parts[2]
                raw = ":".join(parts[3:]) if key in ("primary_model", "backup_model") else parts[3]
                econ = self._econ(user.id, user.first_name)
                if key in ("notify_os", "compact_mode", "auto_failover", "memory_enabled"):
                    value: Any = raw == "1"
                elif key in ("ai_style", "primary_model", "backup_model"):
                    value = raw
                else:
                    await callback.answer("Неизвестная настройка", show_alert=True)
                    return
                ok, msg_txt = update_setting(econ, key, value)
                if ok:
                    await self._save("os_setting")
                    # Return to the screen that makes sense
                    if key in ("ai_style", "primary_model", "backup_model", "auto_failover", "memory_enabled"):
                        text, kb = self.render_ai_center(user)
                    else:
                        text, kb = self.render_settings(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("Сохранено")
                else:
                    await callback.answer(msg_txt, show_alert=True)
                return

            if action == "auto_new":
                econ = self._econ(user.id)
                if not check_access(econ, "automation_builder"):
                    await callback.answer("Нужен PRO", show_alert=True)
                    return
                if not check_module(econ, "autopilot"):
                    await callback.answer("Сначала включи модуль AutoPilot в каталоге модулей.", show_alert=True)
                    return
                # Step 1: pick trigger via buttons
                rows = []
                for tid, label in TRIGGERS.items():
                    rows.append([InlineKeyboardButton(
                        text=label,
                        callback_data=f"kumar_os:aw_trig:{tid}",
                    )])
                rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")])
                body = (
                    f"<b>НОВЫЙ СЦЕНАРИЙ</b>\n"
                    f"{HR}\n"
                    f"Шаг 1/4 — выбери триггер"
                )
                await self._edit(msg, body, InlineKeyboardMarkup(inline_keyboard=rows))
                await callback.answer()
                return

            if action == "aw_trig" and len(parts) >= 3:
                tid = parts[2]
                if tid not in TRIGGERS:
                    await callback.answer("Неизвестный триггер", show_alert=True)
                    return
                self._pending_auto[user.id] = {
                    "step": "name",
                    "trigger_type": tid,
                    "_ts": time.time(),
                }
                body = (
                    f"<b>НОВЫЙ СЦЕНАРИЙ</b>\n"
                    f"{HR}\n"
                    f"Триггер: <b>{html.escape(TRIGGERS[tid])}</b>\n\n"
                    f"Отправь <b>название</b> сценария сообщением.\n"
                    f"Отмена: /cancel"
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")],
                ])
                await self._edit(msg, body, kb)
                await callback.answer()
                return

            if action == "aw_cond" and len(parts) >= 3:
                cid = parts[2]
                if user.id not in self._pending_auto:
                    await callback.answer("Сессия конструктора истекла", show_alert=True)
                    return
                if cid not in CONDITIONS:
                    await callback.answer("Неизвестное условие", show_alert=True)
                    return
                state = self._pending_auto[user.id]
                state["condition_type"] = cid
                if cid in ("text_match", "keyword", "chat", "ai_check"):
                    state["step"] = "condition_value"
                    prompt = {
                        "text_match": "Текст для совпадения:",
                        "keyword": "Ключевое слово:",
                        "chat": "ID или название чата:",
                        "ai_check": "Инструкция для ИИ-проверки:",
                    }[cid]
                    await self._edit(
                        msg,
                        f"<b>УСЛОВИЕ</b>\n{HR}\n{html.escape(CONDITIONS[cid])}\n\n{prompt}",
                        InlineKeyboardMarkup(inline_keyboard=[
                            [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")],
                        ]),
                    )
                else:
                    state["condition_value"] = ""
                    state["step"] = "action_type"
                    rows = [[InlineKeyboardButton(text=label, callback_data=f"kumar_os:aw_act:{aid}")]
                            for aid, label in ACTIONS.items()]
                    rows.append([InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")])
                    await self._edit(
                        msg,
                        f"<b>ДЕЙСТВИЕ</b>\n{HR}\nВыбери действие:",
                        InlineKeyboardMarkup(inline_keyboard=rows),
                    )
                await callback.answer()
                return

            if action == "aw_act" and len(parts) >= 3:
                aid = parts[2]
                if user.id not in self._pending_auto:
                    await callback.answer("Сессия конструктора истекла", show_alert=True)
                    return
                if aid not in ACTIONS:
                    await callback.answer("Неизвестное действие", show_alert=True)
                    return
                state = self._pending_auto[user.id]
                state["action_type"] = aid
                if aid in ("notify", "draft_reply", "run_command", "ai_process"):
                    state["step"] = "action_value"
                    prompt = {
                        "notify": "Текст уведомления (или «.» для шаблона):",
                        "draft_reply": "Черновик ответа / инструкция:",
                        "run_command": "Команда без слэша (например free):",
                        "ai_process": "Промпт для ИИ:",
                    }[aid]
                    await self._edit(
                        msg,
                        f"<b>ДЕЙСТВИЕ</b>\n{HR}\n{html.escape(ACTIONS[aid])}\n\n{prompt}",
                        InlineKeyboardMarkup(inline_keyboard=[
                            [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:autos")],
                        ]),
                    )
                else:
                    state["action_value"] = ""
                    # finalize without extra text
                    class _M:
                        pass
                    fake = message if False else callback.message
                    # finish inline
                    st = self._pending_auto.pop(user.id, {})
                    econ = self._econ(user.id, user.first_name)
                    ok, mtxt = add_automation(
                        econ,
                        st.get("name", "Сценарий"),
                        trigger_type=st.get("trigger_type", "manual"),
                        trigger_value=st.get("trigger_value", ""),
                        condition_type=st.get("condition_type", "always"),
                        condition_value=st.get("condition_value", ""),
                        action_type=aid,
                        action_value="",
                    )
                    await self._save("os_automation")
                    text, kb = self.render_autos(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("Создано" if ok else mtxt)
                    return
                await callback.answer()
                return

            if action == "auto_tog" and len(parts) >= 3:
                aid = parts[2]
                econ = self._econ(user.id)
                autos = econ.get("os_automations") or []
                current = next((a for a in autos if a.get("id") == aid), None)
                if not current:
                    await callback.answer("Не найдено", show_alert=True)
                    return
                ok, _ = toggle_automation(econ, aid, not bool(current.get("enabled")))
                if ok:
                    await self._save("os_auto_toggle")
                    text, kb = self.render_autos(user)
                    await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "auto_del" and len(parts) >= 3:
                aid = parts[2]
                econ = self._econ(user.id)
                ok, _ = delete_automation(econ, aid)
                if ok:
                    await self._save("os_auto_del")
                    text, kb = self.render_autos(user)
                    await self._edit(msg, text, kb)
                await callback.answer("Удалено" if ok else "Не найдено")
                return

            if action == "auto_log" and len(parts) >= 3:
                text, kb = self.render_auto_log(user, parts[2])
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "auto_run" and len(parts) >= 3:
                aid = parts[2]
                econ = self._econ(user.id)
                auto = next((a for a in (econ.get("os_automations") or []) if a.get("id") == aid), None)
                if not check_module(econ, "autopilot"):
                    await callback.answer("Модуль AutoPilot выключен.", show_alert=True)
                    return
                if not auto or not auto.get("enabled"):
                    await callback.answer("Сценарий выключен или не найден", show_alert=True)
                    return
                # Safe manual run: only log + optional notify owner — no spam
                record_automation_run(econ, aid, note="manual_run")
                act = auto.get("action") if isinstance(auto.get("action"), dict) else {}
                if act.get("type") == "notify":
                    note = act.get("value") or f"Сценарий «{auto.get('name')}» сработал вручную"
                    try:
                        await self.app.notify_user(user.id, f"<b>AutoPilot</b>\n{html.escape(str(note)[:200])}", parse_mode="HTML")
                    except Exception:
                        pass
                elif act.get("type") == "log_event":
                    log_action(econ, f"auto_manual:{auto.get('name')}")
                elif act.get("type") == "draft_reply":
                    draft = act.get("value") or "Черновик не задан. Отредактируй сценарий и добавь текст."
                    await self.app.notify_user(user.id, "<b>AutoPilot · черновик</b>\n" + html.escape(str(draft)[:1500]), parse_mode="HTML")
                elif act.get("type") == "ai_process":
                    await self._run_ai_automation(user.id, "Ручной запуск сценария", str(act.get("value") or "Сделай полезную сводку по ручному запуску."))
                elif act.get("type") == "run_command":
                    await self.app.notify_user(user.id, "AutoPilot: произвольный запуск команд отключён из соображений безопасности.", parse_mode=None)
                await self._save("os_auto_run")
                text, kb = self.render_auto_log(user, aid)
                await self._edit(msg, text, kb)
                await callback.answer("Зафиксировано")
                return

            # Server-side authorization for every admin screen/action. Hiding a button
            # is not authorization; callback data can be forged by any client.
            admin_permissions = {
                "adm_users": "users_view", "adm_user": "users_view",
                "adm_search": "users_view", "adm_search_clear": "users_view", "adm_filter": "users_view",
                "adm_plans": "users_view", "adm_staff": "admin_manage",
                "adm_audit": "audit_view", "adm_plan": "plans_manage",
                "adm_role": "admin_manage", "adm_perm": "admin_manage", "adm_note": "users_manage", "adm_analytics": "analytics_view",
                "adm_health": "system_manage", "adm_flags": "system_manage",
                "adm_flag": "system_manage", "adm_notify": "notifications_send",
                "adm_bc": "notifications_send", "adm_bc_confirm": "notifications_send",
            }
            required_perm = admin_permissions.get(action)
            if required_perm and not self._has_perm(user.id, required_perm):
                await callback.answer("Недостаточно прав для этого раздела.", show_alert=True)
                return

            if action == "admin":
                if not is_system_owner(user.id) and not any(self._has_perm(user.id, p) for p in ("users_view", "analytics_view", "plans_manage", "audit_view")):
                    await callback.answer("Нет доступа к админ-панели.", show_alert=True)
                    return
                text, kb = self.render_admin_home(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_search":
                self._pending_auto[user.id] = {"step": "admin_user_search", "_ts": time.time()}
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Отмена", callback_data="kumar_os:adm_users:0")]])
                await self._edit(msg, "<b>ПОИСК ПОЛЬЗОВАТЕЛЯ</b>\nОтправь Telegram ID или часть имени.", kb)
                await callback.answer()
                return

            if action == "adm_search_clear":
                self._admin_user_query.pop(user.id, None)
                text, kb = self.render_admin_users(user, 0)
                await self._edit(msg, text, kb)
                await callback.answer("Поиск сброшен")
                return

            if action == "adm_filter":
                value = parts[2] if len(parts) > 2 else "all"
                self._admin_user_plan_filter[user.id] = "" if value == "all" else value
                text, kb = self.render_admin_users(user, 0)
                await self._edit(msg, text, kb)
                await callback.answer("Фильтр обновлён")
                return

            if action == "adm_users":
                if self._pending_auto.get(user.id, {}).get("step") == "admin_user_search":
                    self._pending_auto.pop(user.id, None)
                page = int(parts[2]) if len(parts) > 2 and str(parts[2]).isdigit() else 0
                text, kb = self.render_admin_users(user, page)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_user" and len(parts) >= 3:
                if self._pending_auto.get(user.id, {}).get("step") == "admin_note":
                    self._pending_auto.pop(user.id, None)
                tid = int(parts[2])
                text, kb = self.render_admin_user(user, tid)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_plans":
                text, kb = self.render_admin_plans(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_staff":
                text, kb = self.render_admin_staff(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_audit":
                page = int(parts[2]) if len(parts) > 2 and str(parts[2]).isdigit() else 0
                text, kb = self.render_admin_audit(user, page)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_plan" and len(parts) >= 4:
                if not self._is_admin(user.id):
                    await callback.answer("Нет прав", show_alert=True)
                    return
                tid = int(parts[2])
                plan = parts[3]
                try:
                    msg_txt = await admin_change_plan(self.app, user.id, tid, plan)
                    await self._save("os_admin_plan")
                    text, kb = self.render_admin_user(user, tid)
                    await self._edit(msg, text, kb)
                    await callback.answer(msg_txt)
                    try:
                        await self.app.notify_user(tid, f"<b>KUMAR OS</b>\nТариф: <b>{plan.upper()}</b>", parse_mode="HTML")
                    except Exception:
                        pass
                except Exception as exc:
                    await callback.answer(str(exc)[:180], show_alert=True)
                return

            if action == "adm_role" and len(parts) >= 4:
                if not is_system_owner(user.id):
                    await callback.answer("Только OWNER", show_alert=True)
                    return
                tid = int(parts[2])
                role = parts[3]
                try:
                    msg_txt = await admin_set_role(self.app, user.id, tid, role)
                    await self._save("os_admin_role")
                    text, kb = self.render_admin_user(user, tid)
                    await self._edit(msg, text, kb)
                    await callback.answer(msg_txt)
                except Exception as exc:
                    await callback.answer(str(exc)[:180], show_alert=True)
                return

            if action == "adm_note" and len(parts) >= 3:
                tid = int(parts[2])
                self._pending_auto[user.id] = {"step": "admin_note", "target_id": tid, "_ts": time.time()}
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Отмена", callback_data=f"kumar_os:adm_user:{tid}")]])
                await self._edit(msg, f"<b>ЗАМЕТКА ДЛЯ {tid}</b>\nОтправь текст заметки (до 500 символов).", kb)
                await callback.answer()
                return

            if action == "adm_perm" and len(parts) >= 5:
                if not is_system_owner(user.id):
                    await callback.answer("Только OWNER", show_alert=True)
                    return
                tid = int(parts[2])
                perm = parts[3]
                enabled = parts[4] == "1"
                try:
                    admin_update_permissions(self.app, user.id, tid, {perm: enabled})
                    await self._save("os_admin_permission")
                    text, kb = self.render_admin_user(user, tid)
                    await self._edit(msg, text, kb)
                    await callback.answer("Право обновлено")
                except Exception as exc:
                    await callback.answer(str(exc)[:160], show_alert=True)
                return

            if action == "adm_analytics":
                text, kb = self.render_admin_analytics(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_health":
                text, kb = self.render_admin_health(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_flags":
                if not is_system_owner(user.id):
                    await callback.answer("Только OWNER", show_alert=True)
                    return
                text, kb = self.render_admin_flags(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_flag" and len(parts) >= 4:
                if not is_system_owner(user.id):
                    await callback.answer("Только OWNER", show_alert=True)
                    return
                key, val = parts[2], parts[3] == "1"
                try:
                    set_feature_flag(self.app, user.id, key, val)
                    await self._save("os_flag")
                    text, kb = self.render_admin_flags(user)
                    await self._edit(msg, text, kb)
                    await callback.answer("OK")
                except Exception as exc:
                    await callback.answer(str(exc)[:160], show_alert=True)
                return

            if action == "adm_notify":
                text, kb = self.render_admin_notify(user)
                await self._edit(msg, text, kb)
                await callback.answer()
                return

            if action == "adm_bc_cancel":
                self._pending_auto.pop(user.id, None)
                await callback.answer("Рассылка отменена")
                try:
                    await msg.edit_text("Рассылка отменена.", reply_markup=None)
                except Exception:
                    pass
                return

            if action == "adm_bc_confirm":
                state = self._pending_auto.get(user.id) or {}
                if state.get("step") != "broadcast_confirm" or not state.get("body"):
                    await callback.answer("Предпросмотр устарел. Создай рассылку заново.", show_alert=True)
                    return
                if not self._has_perm(user.id, "notifications_send"):
                    self._pending_auto.pop(user.id, None)
                    await callback.answer("Недостаточно прав", show_alert=True)
                    return
                self._pending_auto.pop(user.id, None)
                try:
                    segment = str(state.get("segment") or "all")
                    job = queue_broadcast(self.app, user.id, state["body"], segment)
                    await self._save("os_broadcast_queue")
                    async def _send(uid, body):
                        try:
                            return await self.app.notify_user(uid, body, parse_mode="HTML")
                        except Exception:
                            return False
                    result = await run_broadcast(self.app, job["id"], _send)
                    await self._save("os_broadcast_done")
                    await msg.edit_text(
                        f"Рассылка завершена: отправлено <b>{result.get('sent', 0)}</b>, ошибок <b>{result.get('failed', 0)}</b>.",
                        parse_mode="HTML", reply_markup=None,
                    )
                    await callback.answer("Рассылка выполнена")
                except Exception as exc:
                    await callback.answer(str(exc)[:160], show_alert=True)
                return

            if action == "adm_bc" and len(parts) >= 3:
                segment = parts[2]
                self._pending_auto[user.id] = {
                    "step": "broadcast_text",
                    "segment": segment,
                    "_ts": time.time(),
                }
                body = (
                    f"<b>BROADCAST · {html.escape(segment)}</b>\n"
                    f"{HR}\n"
                    f"Отправь текст объявления следующим сообщением.\n"
                    f"/cancel — отмена"
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="Отмена", callback_data="kumar_os:adm_notify")],
                ])
                await self._edit(msg, body, kb)
                await callback.answer()
                return

            # Stale / unknown action
            await callback.answer("Устаревшая кнопка. Открой OS заново.", show_alert=True)
            text, kb = self.render_main(user)
            await self._edit(msg, text, kb)

        except Exception as exc:
            print(f"[KUMAR OS] {exc}")
            try:
                await callback.answer("Ошибка. Открой /kumaros", show_alert=True)
            except Exception:
                pass

    async def _do_buy_pro(self, callback: types.CallbackQuery):
        user = callback.from_user
        if not user:
            return

        # Ignore callback spoofing: only the clicking user can buy for themselves
        econ = self._econ(user.id, user.first_name)

        try:
            result = await purchase_pro(user.id, econ)
        except PurchaseError as e:
            await callback.answer(str(e), show_alert=True)
            # Refresh plan screen so UI stays consistent
            text, kb = self.render_plan(user)
            await self._edit(callback.message, text, kb)
            return

        await self._save("os_buy_pro")

        text = (
            f"<b>PRO АКТИВИРОВАН</b>\n"
            f"{HR}\n"
            f"Списано            <code>{result['price']:,}</code>\n"
            f"Баланс был         <code>{result['balance_before']:,}</code>\n"
            f"Баланс стал        <code>{result['balance_after']:,}</code>\n"
            f"{HR_THIN}\n"
            f"Тариф              <b>PRO</b>\n"
            f"Покупка разовая — повторно не списывается.\n"
            f"{HR}"
        )
        rows = [
            [InlineKeyboardButton(text="Открыть модули", callback_data="kumar_os:modules")],
            [InlineKeyboardButton(text="← OS", callback_data="kumar_os:main")],
        ]
        await self._edit(callback.message, text, InlineKeyboardMarkup(inline_keyboard=rows))
        await callback.answer("PRO активирован")


    async def show_from_menu(self, message: types.Message, user_id: int, edit: bool = True):
        class _U:
            def __init__(self, uid):
                self.id = uid
                self.first_name = None

        user = message.from_user or _U(user_id)
        text, kb = self.render_main(user)
        await self._save("os_open")
        if edit and message:
            await self._edit(message, text, kb)
            return
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
