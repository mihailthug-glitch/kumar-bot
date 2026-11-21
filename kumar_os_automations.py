"""One bounded executor for manual, Mini App and incoming-message runs."""
import asyncio
import html
import time

from kumar_os_access import unavailable
from kumar_os_core import check_module, log_action, record_automation_run
from kumar_os_plans import ACTIONS, CONDITIONS, TRIGGERS
from kumar_os_state import model_order, notify, observe


def matches(auto, body, chat_id, chat_name):
    trigger = auto.get("trigger") or {}
    condition = auto.get("condition") or {}
    if not isinstance(trigger, dict) or not isinstance(condition, dict):
        return False
    kind, value = trigger.get("type"), str(trigger.get("value", "")).casefold().strip()
    chats = {str(chat_id), str(chat_name or "").casefold().lstrip("@")} - {""}
    text = body.casefold()
    if not (kind == "new_message" or kind == "keyword" and value and value in text
            or kind == "chat" and value.lstrip("@") in chats):
        return False
    kind, value = condition.get("type"), str(condition.get("value", "")).casefold().strip()
    return (kind == "always" or kind == "text_match" and text == value
            or kind == "keyword" and bool(value) and value in text
            or kind == "chat" and value.lstrip("@") in chats)


async def execute(app, uid, aid, source="", event_id=""):
    denied = unavailable(app, uid, "auto_run")
    econ = app.get_user_economy(uid)
    if denied or not check_module(econ, "autopilot"):
        raise ValueError(denied or "Для запуска включи AutoPilot на тарифе PRO или ULTRA.")
    auto = next((a for a in econ["os_automations"] if a.get("id") == aid), None)
    if not auto or not auto.get("enabled"):
        raise ValueError("Сценарий выключен или удалён.")
    action = auto.get("action") or {}
    if (not isinstance(action, dict) or action.get("type") not in ACTIONS
            or not isinstance(auto.get("trigger"), dict) or auto["trigger"].get("type") not in TRIGGERS
            or not isinstance(auto.get("condition"), dict) or auto["condition"].get("type") not in CONDITIONS):
        raise ValueError("Эта версия сценария не поддерживается.")
    now = time.time()
    recent = [t for t in econ.get("os_run_times", []) if now - t < 60]
    if event_id and event_id in auto.get("recent_events", []):
        raise ValueError("Это событие уже обработано.")
    if now - auto.get("last_trigger_ts", 0) < 20 or len(recent) >= 10:
        raise ValueError("Лимит запусков. Попробуй через минуту.")
    econ["os_run_times"] = recent + [now]
    auto["last_trigger_ts"] = now
    if event_id:
        auto["recent_events"] = (auto.get("recent_events", []) + [event_id])[-32:]
    kind = action["type"]
    value = action.get("value") or auto.get("name", "Сценарий")
    try:
        if kind == "ai_process":
            answer = ""
            for model in model_order(econ, getattr(app, "ACTIVE_MODELS", [])):
                try:
                    response = await asyncio.wait_for(app.ai_client.aio.models.generate_content(
                        model=model, contents=f"{value}\n{source[:2500]}"), timeout=15)
                    answer = (response.text or "").strip()
                    if answer:
                        break
                except Exception:
                    pass
                log_action(econ, "Ошибка модели AutoPilot: " + model)
            observe(econ, "ai_automation", bool(answer))
            if not answer:
                raise ValueError("ИИ не ответил.")
            value = answer
        if kind == "reminder":
            from uuid import uuid4
            from datetime import datetime, timezone
            alarms = app.get_global_data().setdefault("alarms",[])
            if sum(a.get("user_id")==uid for a in alarms) >= 20:
                raise ValueError("Достигнут лимит напоминаний.")
            due = now + 600
            alarms.append({"id":uuid4().hex[:12],"user_id":uid,"chat_id":uid,
                          "user_name":econ.get("name") or "Игрок", "due_ts":due,
                          "due_str":datetime.fromtimestamp(due,timezone.utc).strftime("%d.%m %H:%M UTC"),
                          "text":value[:300]})
        elif kind == "log_event":
            log_action(econ, "Сценарий · " + auto["name"])
        else:
            title = "Черновик" if kind == "draft_reply" else "AutoPilot"
            if not await app.notify_user(uid, f"<b>{title}</b>\n" + html.escape(value[:2500]), parse_mode="HTML"):
                raise ValueError("Сообщение не доставлено.")
        record_automation_run(econ, aid, "Выполнено")
        notify(econ, "automation", "Выполнен сценарий «" + auto["name"] + "».")
        observe(econ, "autopilot")
    except Exception as exc:
        auto["errors"] = auto.get("errors", 0) + 1
        auto["last_run_ts"] = now
        auto["run_log"] = (auto.get("run_log", []) + [{"ts": now, "note": "Ошибка выполнения"}])[-20:]
        observe(econ, "autopilot", False)
        notify(econ, "error", "Не удалось выполнить сценарий «" + auto["name"] + "».")
        raise ValueError("Ошибка выполнения. Подробности в журнале сценария.") from exc
    finally:
        await app.save_memory_to_storage(reason="os_automation_run")

# KUMAR OS 4.0 event-driven IF -> THEN rules; legacy AutoPilot stays intact.
async def dispatch_v4_event(app, uid, event, value=0):
    from kumar_os_automations_v4 import dispatch_event
    return await dispatch_event(app, uid, event, value)

def save_v4_rule(econ, rule):
    from kumar_os_automations_v4 import save_rule
    return save_rule(econ, rule)
