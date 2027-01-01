"""Autonomous, labelled fictional AI team for KUMAR LIVE.

Its records never enter real Telegram accounts, player economy, weekly awards,
or legacy clan tables. The language model may choose only a server-generated
game action; it receives no user identities, chats, or personal account data.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections import Counter

KEY = "live_don_npc_v1"
CLAN_ID = "npc-don"
DON_ID = "npc:don"
MEMBERS = (DON_ID, "npc:signal", "npc:logistics")
NAMES = {DON_ID:"Дон Кумар", "npc:signal":"Искра · ИИ", "npc:logistics":"Беркут · ИИ"}
INTERVAL = 45 * 60
PLANNER_INTERVAL = 3 * 3600
MAX_CONTROL = 2
MAX_OWNED = 1
MAX_VOTES = 2
# The owner selected full AI battles. Limit the Don to the same fictional
# operation rules and never proactively target a real clan's base.
ALLOW_RIVAL_ATTACKS = True


def record(root):
    data = root.get(KEY)
    return data if isinstance(data, dict) else None


def clan(root):
    data = record(root)
    c = data.get("clan") if data else None
    return c if isinstance(c, dict) and c.get("id") == CLAN_ID else None


def create(root, now):
    if clan(root):
        return False
    root[KEY] = {
        "clan": {"id":CLAN_ID,"name":"Бригада Дона","emoji":"👑","brand_emblem":"crown",
                 "description":"Виртуальная команда Кумара. Действует самостоятельно, не участвует в денежных или недельных наградах игроков.",
                 "owner_id":DON_ID,"members":list(MEMBERS),
                 "roles":{DON_ID:"boss",MEMBERS[1]:"deputy",MEMBERS[2]:"fighter"},
                 "ai":True},
        "wallet":5500,"created_at":now,"next_at":now,"planner_after":now,
        "decisions":0,"patrol_day":"","history":[{"at":now,"action":"create","text":"Дон Кумар создал собственную ИИ-бригаду.","source":"system"}],
    }
    return True


def virtual_credit(root, amount):
    data=record(root)
    if data and type(amount) is int and amount>0:
        data["wallet"]=min(2_000_000_000,max(0,int(data.get("wallet",0)))+amount)


def _econ():
    return {"clan_id":CLAN_ID}


def candidates(root, now):
    import kumar_live_territory as T
    data=record(root)
    if not data or not clan(root):
        return []
    st=T._state(root)
    choices=[]
    day=T.LIVE.day_at(now).isoformat()
    # Combat support is rule-governed, never fabricated as human gameplay.
    for site,op in sorted(st["operations"].items()):
        if CLAN_ID not in (op["attacker"],op.get("defender")) or op["ends_at"]<=now:
            continue
        votes=[v for v in op.get("votes",{}).values() if v.get("clan")==CLAN_ID]
        if len(votes)>=MAX_VOTES or now<op["started_at"]+900*(len(votes)+1):
            continue
        roles={v["role"] for v in votes}
        for uid in MEMBERS:
            if uid in op["votes"]:
                continue
            try:T.ENGINE._eligible(root,st,uid,_econ(),now,site,"battle",op["id"])
            except T.CityError:continue
            role=next((x for x in T.ROLE_MAP if x not in roles),None)
            if role:
                choices.append({"action":"support","site":site,"member":uid,"role":role,"operation":op["id"]})
                break
    active_attack=any(op["attacker"]==CLAN_ID for op in st["operations"].values())
    controlled,owned=T._counts(st,CLAN_ID)
    mybase=st["bases"].get(CLAN_ID)
    busy_sites=set(st["operations"])
    starts=st["days"].get(day,{}).get("starts",{}).get(CLAN_ID,0)
    if not active_attack and starts<T.MAX_STARTS:
        for site in sorted(T.CLAIMABLE):
            if site in busy_sites:
                continue
            ctl=st["controls"].get(site)
            mode=T._operation_mode(st,site,CLAN_ID)
            if not mode or ctl and ctl.get("locked_until",0)>now:
                continue
            if mode=="own" and owned>=MAX_OWNED or mode!="own" and controlled>=MAX_CONTROL:
                continue
            if mode=="challenge":
                if not ALLOW_RIVAL_ATTACKS or ctl.get("kind")!="protected" or data.get("last_attack_day")==day:
                    continue
                otherbase=st["bases"].get(ctl["clan"],{})
                if otherbase.get("site")==site:
                    continue
            choices.append({"action":"start","site":site,"mode":mode,"income":T.hourly_income(site)})
    if not mybase:
        for site,ctl in sorted(st["controls"].items()):
            if ctl["clan"]==CLAN_ID and ctl["kind"]=="owned" and site not in busy_sites:
                choices.append({"action":"base","site":site})
    if not active_attack and controlled>=MAX_CONTROL and starts<T.MAX_STARTS:
        # Pivot from an inferior protected point only when another higher
        # yield target is available; never abandon the protected HQ.
        targets=[]
        for site in T.CLAIMABLE:
            ctl=st["controls"].get(site)
            if site in busy_sites or ctl and ctl.get("locked_until",0)>now:
                continue
            if not ctl or (ALLOW_RIVAL_ATTACKS and ctl["clan"]!=CLAN_ID
                           and ctl.get("kind")=="protected"
                           and data.get("last_attack_day")!=day):
                targets.append(T.hourly_income(site))
        if targets:
            for site,ctl in sorted(st["controls"].items()):
                if ctl["clan"]==CLAN_ID and ctl["kind"]=="protected" and site not in busy_sites and max(targets)>T.hourly_income(site)+100:
                    choices.append({"action":"release","site":site,"income":max(targets)-T.hourly_income(site)})
                    break
    if now-float(data.get("last_patrol",0))>=3*3600:
        choices.append({"action":"patrol","site":"park"})
    if int(data.get("wallet",0))>=500 and now-float(data.get("last_resupply",0))>=6*3600:
        choices.append({"action":"resupply","site":"park"})
    return choices


def _fallback(options):
    order={"support":0,"base":1,"own":2,"challenge":3,"protect":4,"patrol":5,"release":6,"resupply":7}
    return min(options,key=lambda o:(order.get(o.get("mode") or o["action"],9),-o.get("income",0),o.get("site",""))) if options else None


def _public_options(options):
    # No actual clan identifiers, account IDs, member names or private data.
    return [{"index":i,"action":o["action"],"site":o.get("site"),"mode":o.get("mode"),
             "income":o.get("income"),"role":o.get("role")} for i,o in enumerate(options)]


def _event(data, now, action, text, source):
    data.setdefault("history",[]).append({"at":now,"action":action,"text":text,"source":source})
    del data["history"][:-20]
    data["decisions"]=int(data.get("decisions",0))+1
    if source=="ai":
        data["ai_decisions"]=int(data.get("ai_decisions",0))+1
        data["last_ai_at"]=now
    data["last_at"]=now


def apply(root, now, choice, source):
    import kumar_live_territory as T
    data=record(root)
    if not data or choice not in candidates(root,now):
        return False
    st=T._state(root)
    action=choice["action"];site=choice.get("site")
    name=T.CATALOG[site]["name"] if site in T.CATALOG else "город"
    if action=="support":
        uid=choice["member"]
        _,op=T.ENGINE._eligible(root,st,uid,_econ(),now,site,"battle",choice["operation"])
        op["votes"][str(uid)]={"clan":CLAN_ID,"role":choice["role"]}
        d=T._day(st,now);d["support"][str(uid)]=int(d["support"].get(str(uid),0))+1
        text=NAMES[uid]+" добавил вклад в операцию: "+name+"."
    elif action=="start":
        op=T.start(root,DON_ID,_econ(),now,site,True)
        if op["mode"]=="challenge":data["last_attack_day"]=T.LIVE.day_at(now).isoformat()
        text={"protect":"Дон открыл операцию за свободный район: ","own":"Дон закрепляет владение: ","challenge":"Дон бросил игровой вызов за точку: "}[op["mode"]]+name+"."
        T.ENGINE.wake.set()
    elif action=="base":
        T.set_base(root,DON_ID,_econ(),now,site,True)
        text="Дон открыл свой штаб: "+name+"."
    elif action=="release":
        T.release(root,DON_ID,_econ(),site,True)
        text="Дон освобождает точку для новой стратегии: "+name+"."
    elif action=="patrol":
        data["last_patrol"]=now
        data["patrols"]=int(data.get("patrols",0))+1
        text="Дон проверил сигналы города. Патруль завершён."
    elif action=="resupply":
        data["wallet"]-=500
        data["last_resupply"]=now
        data["supplies"]=int(data.get("supplies",0))+1
        text="Дон потратил 500 виртуальных напасов на снабжение своей команды."
    else:
        return False
    _event(data,now,action,text,source)
    return True


def public_profile(root, now):
    import kumar_live_territory as T
    data=record(root);c=clan(root)
    if not data or not c:
        return None
    st=T._state(root)
    return {"id":DON_ID,"name":"Дон Кумар","ai":True,"avatar":"👑","clan":T._public(root,CLAN_ID),
            "wallet":max(0,int(data.get("wallet",0))),"decisions":max(0,int(data.get("decisions",0))),
            "ai_decisions":max(0,int(data.get("ai_decisions",0))),
            "next_at":data.get("next_at",now),"last_at":data.get("last_at",0),
            "controlled":T._counts(st,CLAN_ID)[0],"owned":T._counts(st,CLAN_ID)[1],
            "base":(st["bases"].get(CLAN_ID) or {}).get("site"),
            "members":[{"name":NAMES[u],"role":c["roles"][u],"ai":True} for u in MEMBERS],
            "history":list(reversed(data.get("history",[])[-5:])),
            "offensive":ALLOW_RIVAL_ATTACKS,"patrols":int(data.get("patrols",0)),"supplies":int(data.get("supplies",0))}


class DonEngine:
    def __init__(self, planner=None):
        self.planner=planner
        self.lock=asyncio.Lock()

    async def tick(self,B,now,can_run=lambda:True):
        import kumar_live_territory as T
        eng=T.ENGINE
        if not can_run():return False
        async with self.lock:
            async with eng.lock:
                root=B.get_global_data()
                if create(root,now):eng.dirty=True
                now=await eng._prepare(B,root,now)
                data=record(root)
                if data["next_at"]>now or not can_run():
                    return False
                options=candidates(root,now)
                # The first decision opens a visible city operation if any
                # neutral site is available; later moves can be tactical.
                if not data.get("decisions"):
                    neutral=[o for o in options if o.get("mode")=="protect"]
                    if neutral:options=neutral
                # Persist reservation before an external planner call to avoid
                # repeated model requests if a process restarts middecision.
                data["next_at"]=now+INTERVAL
                slot=data["next_at"]
                use_ai=len(options)>1 and now>=data.get("planner_after",0)
                if use_ai:data["planner_after"]=now+PLANNER_INTERVAL
                eng.dirty=True
                await eng._save(B)
            picked=None;source="rules"
            if use_ai:
                try:
                    planner=self.planner
                    if planner is None:
                        from kumar_account_tools import ask_llm
                        planner=ask_llm
                    payload=json.dumps({"options":_public_options(options),"goal":"развитие вымышленной ИИ-бригады"},ensure_ascii=False)
                    raw=await asyncio.wait_for(planner(B,"Выбери один индекс из предложенных действий игры KUMAR LIVE. Учитывай баланс и защиту своего вымышленного района. Ответ только JSON {\"index\":0}. Никаких иных действий.",payload,max_chars=300),timeout=12)
                    parsed=json.loads(re.sub(r"^```(?:json)?\s*|\s*```$","",raw.strip(),flags=re.I))
                    index=parsed.get("index") if isinstance(parsed,dict) else None
                    if type(index) is int and 0<=index<len(options):
                        picked=options[index];source="ai"
                except Exception:
                    pass
            async with eng.lock:
                if not can_run():return False
                root=B.get_global_data()
                now=await eng._prepare(B,root,now)
                data=record(root)
                if not data or data.get("next_at")!=slot or not can_run():
                    return False
                current=candidates(root,now)
                # Revalidate after the AI response. A human may have changed
                # the game, and no free-form AI output is ever executed.
                if picked not in current:
                    preferred=[o for o in options if o in current]
                    picked=_fallback(preferred or current);source="rules"
                if picked and apply(root,now,picked,source):
                    eng.dirty=True
                    await eng._save(B)
                    return True
                return False

    async def watch(self,B,can_run=lambda:True):
        while can_run():
            try:
                now=B.now_local().timestamp()
                await self.tick(B,now,can_run)
                data=record(B.get_global_data()) or {}
                delay=max(5,min(INTERVAL,float(data.get("next_at",now+60))-B.now_local().timestamp()))
                await asyncio.sleep(delay)
            except Exception as exc:
                print("[Kumar LIVE Don]",type(exc).__name__,flush=True)
                await asyncio.sleep(60)


ENGINE=DonEngine()
