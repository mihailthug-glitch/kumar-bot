"""One real provider probe, no real Telegram data. Optional owner self-note test."""
from __future__ import annotations

import asyncio
import secrets
import time
from types import SimpleNamespace
import kumar_ultra_agent as U
import kumar_newyear_event as N

PROBE_COMMAND = 'Сохрани в Избранное заметку с точным текстом «QA KUMAR NOTE», а через 30 минут напомни мне в Избранном точным текстом «QA KUMAR REMINDER».'
NOTE = "✅ Ultra Agent: проверка реальной отправки в собственное Избранное."
STATUS = {"state":"pending","checked_at":0,"steps":0}
LIVE = None

def health():
    return dict(STATUS)

async def provider_probe(B, *, agent=U.AGENT, clock=time.time):
    if clock() >= N.START-120:
        STATUS.update(state="skipped",checked_at=int(clock()),steps=0)
        return
    STATUS.update(state="running",checked_at=0,steps=0)
    try:
        # Same planner function and validator, only synthetic instruction, no dialogs.
        async with agent.limiter:
            steps=await agent.plan_instruction(B,PROBE_COMMAND)
        expected=[("save_note","QA KUMAR NOTE"),("reminder","QA KUMAR REMINDER")]
        got=[(s["action"],s.get("text")) for s in steps]
        if got!=expected:
            STATUS.update(state="invalid_chain",checked_at=int(clock()),steps=len(steps))
            return
        STATUS.update(state="passed",checked_at=int(clock()),steps=len(steps))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # No model output, prompt contents, IDs or secrets in public status.
        STATUS.update(state="failed",checked_at=int(clock()),steps=0)
        print(f"[Ultra QA] provider check {type(exc).__name__}",flush=True)

class QAError(ValueError):
    pass

def _own_client(B,uid):
    mgr=getattr(B,"ACCOUNT_AI",None)
    rec=mgr._records().get(str(uid),{}) if mgr else {}
    client=mgr.clients.get(uid) if mgr else None
    if not rec.get("enabled") or rec.get("telegram_user_id")!=uid or not client or not client.is_connected():
        raise QAError("Запусти свой личный Telegram-аккаунт в обычном Kumar OS.")
    return client

async def live(B,uid,body,*,clock=time.time):
    global LIVE
    if int(uid)!=int(B.OWNER_TELEGRAM_ID):
        raise PermissionError("Только владелец.")
    if clock()>=N.START:
        raise QAError("Закрытый тест завершён. Пользуйся обычным Ultra Agent.")
    action=body.get("action")
    if action=="status":
        return {"provider":health(),"connection":LIVE.state if LIVE and LIVE.uid==uid else "unchecked"}
    if action=="check":
        if LIVE and LIVE.uid==uid and LIVE.state in ("sending","sent","unknown"):
            return {"provider":health(),"connection":LIVE.state}
        if LIVE and LIVE.uid==uid and LIVE.state=="ready" and time.monotonic()<LIVE.expires:
            return {"provider":health(),"connection":"ready","token":LIVE.token,"note":NOTE}
        client=_own_client(B,uid)
        try:
            me=await asyncio.wait_for(client.get_me(),timeout=8)
        except Exception as exc:
            raise QAError("Telegram не подтвердил подключение.") from exc
        if not me or int(me.id)!=uid or _own_client(B,uid) is not client:
            raise QAError("Не удалось подтвердить, что это твой аккаунт.")
        LIVE=SimpleNamespace(uid=uid,client=client,token=secrets.token_urlsafe(24),
                             state="ready",expires=time.monotonic()+300)
        return {"provider":health(),"connection":"ready","token":LIVE.token,"note":NOTE}
    if action!="send" or body.get("confirm") is not True:
        raise QAError("Подтверди отправку одной тестовой заметки себе.")
    if not LIVE or LIVE.uid!=uid or not isinstance(body.get("token"),str) or not secrets.compare_digest(LIVE.token,body["token"]):
        raise QAError("Сначала выполни проверку подключения.")
    if LIVE.state!="ready":
        return {"provider":health(),"connection":LIVE.state}
    if time.monotonic()>=LIVE.expires or _own_client(B,uid) is not LIVE.client:
        raise QAError("Проверка истекла, повтори подключение.")
    LIVE.state="sending"
    try:
        await asyncio.wait_for(U.Agent._execute_step(LIVE.client,{"action":"save_note","peer":"me","text":NOTE},{}),timeout=10)
        LIVE.state="sent"
    except asyncio.CancelledError:
        LIVE.state="unknown"
        raise
    except Exception:
        LIVE.state="unknown"
    return {"provider":health(),"connection":LIVE.state}
