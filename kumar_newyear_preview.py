"""Owner-only, pre-release sandbox. No production economy, LLM or Telegram calls."""
import secrets
import time
import kumar_newyear_event as N

class PreviewError(ValueError):
    pass

class Preview:
    def __init__(self):
        self.reset()

    def reset(self):
        self.base=time.monotonic()
        self.econ={"balance":5500,"authority":10,"os_plan":"free","name":"Тестовый игрок"}
        N.grant(self.econ,N.MIDNIGHT+60,track_dirty=False)
        self.access=False
        self.plan=None
        self.theme="aurora_ultra"

    def now(self):
        return N.MIDNIGHT+60+max(0,time.monotonic()-self.base)

    def me(self):
        n=N.view(self.econ,self.now())
        return {"id":123,"name":"Тестовый игрок","username":"preview","role":"user","status":"none",
            "now":self.now(),"balance":self.econ["balance"],"authority":self.econ["authority"],
            "title":"Пахан","title_next":"Легенда Белян","title_left":4991,"title_pct":17,
            "limited_title":N.TITLE,"ultra":True,"newyear":n,"preview":True,
            "free_ts":self.now()+86400,"pet":{"name":"Кот","hunger":32,"level":2,"bonus":3},
            "quest":{"desc":"Тестовый квест","progress":2,"target":5,"reward_napas":1000},
            "badges":[],"garage":[],"items":[],"shop":[],"ledger":self.econ.get("ledger",[])[:],
            "titles":[[0,"Новичок"]],"zamut":{"chance":50,"wait":3,"ready_ts":0,"authority":2,
                "reward_min":60,"reward_max":100},"privacy":{},"notify_prefs":{},"gold_rain":None,
            "kebabs":0,"reputation":0,"unread_notifications":0}

    def os(self):
        from kumar_os_modules_v4 import THEMES
        return {"plan":"ultra","role":"user","plan_label":"KUMAR ULTRA","name":"Тестовый игрок",
                "balance":self.econ["balance"],"ultra_agent_enabled":self.access,
                "v4":{"battery":100,"cpu":5,"apps":[],"installed_apps":[],"missions":{"completed":0,"total":3},
                      "viruses":[],"modes":{},"theme":self.theme,"themes":THEMES,"battery_cap":100,
                      "automations":[],"vault":{"configured":False,"balance":0,"notes_count":0}}}

    def act(self,action,body):
        if action=="reset":
            self.reset()
            return {"me":self.me(),"msg":"Тестовый баланс сброшен."}
        if action=="me":
            return {"me":self.me()}
        if action=="os":
            if body.get("theme") in ("aurora_ultra","kumar_gold","kumar_dark","cyberpunk","retro_terminal","kumar_light"):
                self.theme=body["theme"]
            return {"os":self.os()}
        if action=="game":
            result=N.play(self.econ,str(body.get("game_action","")),self.now(),track_dirty=False)
            return {**result,"me":self.me()}
        if action=="agent":
            op=body.get("agent_action")
            if op in ("enable","disable"):
                if op=="enable" and body.get("confirm") is not True:
                    raise PreviewError("Подтверди тестовый доступ.")
                self.access=op=="enable"
                self.plan=None
                return {"access":{"enabled":self.access}}
            if not self.access:
                raise PreviewError("Включи тестовый доступ.")
            if op=="plan":
                instruction=str(body.get("instruction") or "")[:1200]
                if len(instruction.strip())<3:
                    raise PreviewError("Опиши тестовую задачу.")
                # Explicit mock, no AI calls or access to personal accounts.
                self.plan={"plan_id":secrets.token_urlsafe(16),"state":"review",
                    "steps":[{"action":"save_note","label":"ДЕМО · Сохранить заметку","target":"Тестовое Избранное",
                              "text":instruction},{"action":"find_chat","label":"ДЕМО · Найти чат","target":"Тестовый контакт"}],
                    "results":[],"expires_in":300}
            elif not self.plan or body.get("plan_id")!=self.plan["plan_id"]:
                raise PreviewError("Создай тестовый план заново.")
            elif op=="execute" and body.get("confirm") is True and self.plan["state"]=="review":
                self.plan["state"]="done"
                self.plan["results"]=[{"index":i,"status":"done","msg":"ДЕМО: действие симулировано."} for i in range(len(self.plan["steps"]))]
            elif op=="cancel" and self.plan["state"]=="review":
                self.plan["state"]="cancelled"
            elif op not in ("status","execute","cancel"):
                raise PreviewError("Неизвестный шаг.")
            return {"agent":self.plan}
        raise PreviewError("В тестовом режиме доступны только новогодняя игра, Ultra Space и демонстрация агента.")

_PREVIEW=None

def handle(uid, owner_id, body, *, clock=time.time):
    global _PREVIEW
    if int(uid)!=int(owner_id):
        raise PermissionError("Предпросмотр доступен только владельцу.")
    if clock()>=N.START:
        _PREVIEW=None
        raise PreviewError("Предпросмотр закрыт. Открой обычный мини-апп.")
    if _PREVIEW is None:
        _PREVIEW=Preview()
    return _PREVIEW.act(str(body.get("action") or ""),body)
