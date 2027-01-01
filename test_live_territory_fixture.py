"""Loopback-only synthetic browser fixture for real KUMAR LIVE territory API.
Never used by production, always uses fake players and no Telegram requests.
"""
import asyncio
import json
import os
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp import web
import kumar_webapp as W
import kumar_live as L
import kumar_live_territory as T
from test_kumar_live import auth
from test_kumar_live_territory import B

ROOT=Path(__file__).parent
BROWSER=B()
from kumar_gameplay import pet_defaults
BROWSER._pet_defaults=lambda e:pet_defaults(e.setdefault("pet",{"name":"Тестовый кот","hunger":0,"level":1,"xp":0}))
API=W.KumarWebApi(BROWSER)
API._save=AsyncMock()
API.live_director=L.Director(AsyncMock(return_value="fallback"))
LIMIT=W.RateLimiter(limit=10000,window=10)
# Fixture-only overrides must remain stable across concurrent browser requests.
# Patching per coroutine can restore another in-flight request's mocks early.


def snapshot(tg):
    uid=int(tg["id"]);e=BROWSER.get_user_economy(uid);c=BROWSER.root["clans"].get(e.get("clan_id"))
    return {"id":uid,"name":"Игрок "+str(uid),"username":"fixture_"+str(uid),"balance":e["balance"],
            "authority":e["authority"],"now":BROWSER.now,"role":"user","status":"none","donor_tier":0,
            "title":"Новичок","title_next":"Герой","title_pct":1,"title_left":100,"free_ts":BROWSER.now-1,
            "pet":{"name":"Кот","hunger":0,"level":1,"bonus":0},"items":[],"badges":[],"garage":[],
            "kebabs":0,"reputation":0,"unread_notifications":0,"privacy":{},"shop":[],"ledger":[],
            "titles":[[0,"Новичок"]],"notify_prefs":{},"gold_rain":None,
            "zamut":{"chance":50,"wait":3,"ready_ts":0,"authority":2,"reward_min":60,"reward_max":100},
            "clan":{"id":c["id"],"name":c["name"]} if c else None}

API.snapshot=snapshot
BEFORE=json.loads(json.dumps(BROWSER.root["evolution"]))
CLOCK=time.monotonic()

def tick():
    global CLOCK
    t=time.monotonic()
    BROWSER.now+=t-CLOCK
    CLOCK=t

async def index(r): return web.FileResponse(ROOT/"kumar_app.html")

async def static(r):
    allowed={"city_map.js":"kumar_city_map.js","live_city.js":"kumar_live_city.js",
             "warehouse.js":"kumar_warehouse.js","launcher-photo":"kumar_launcher_hero.png"}
    name=allowed.get(r.match_info["name"])
    return web.FileResponse(ROOT/name) if name else web.Response(status=404)

async def fixture_auth(r):
    uid=int(r.query.get("uid", "1"))
    return web.json_response({"initData":auth(uid)[4:]})

async def advance(r):
    tick()
    body=await r.json()
    BROWSER.now+=int(body["seconds"])
    # Actual settlement rules, same fenced fake save path as production.
    await T.ENGINE.view(BROWSER,1,BROWSER.get_user_economy(1),BROWSER.now)
    return web.json_response({"now":BROWSER.now})

async def state(r):
    tick()
    root=BROWSER.root
    return web.json_response({"now":BROWSER.now,"territory":root.get(T.STATE_KEY,{}),
                              "legacy_unchanged":BEFORE==root["evolution"],
                              "balances":{k:v["balance"] for k,v in root["economy"].items()},
                              "treasury":{k:v.get("balance",0) for k,v in root["clans"].items()},
                              "roles":{k:v.get("roles",{}) for k,v in root["clans"].items()}})

async def handle(r):
    tick()
    name=r.match_info["name"]
    body=await r.json() if r.method=="POST" else {}
    if name=="music":return web.json_response({"ok":True,"tracks":[]})
    if name=="rating":return web.json_response({"ok":True,"top":[],"total":0,"rank":None})
    status,result=await W.dispatch(API,LIMIT,r.method,name,r.headers.get("Authorization",""),body)
    return web.json_response(result,status=status)

async def main():
    patch.object(W.NY,"active",return_value=False).start()
    patch.object(W,"sync").start()
    app=web.Application()
    app.router.add_get("/app",index)
    app.router.add_get("/fixture/auth",fixture_auth)
    app.router.add_post("/fixture/advance",advance)
    app.router.add_get("/fixture/state",state)
    app.router.add_get("/api/{name}",handle)
    app.router.add_post("/api/{name}",handle)
    app.router.add_get("/{name}",static)
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    site=web.TCPSite(runner,"127.0.0.1",0);await site.start()
    port=site._server.sockets[0].getsockname()[1]
    print(f"READY {port}",flush=True)
    await asyncio.Event().wait()

if __name__=="__main__":asyncio.run(main())
