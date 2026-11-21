"""Offline integration tests. Only external SDK surfaces and absent game modules are substituted."""
import asyncio
import hashlib
import hmac
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

import kumar_os_core as core
import kumar_os_admin as admin
import kumar_os_state as state
from kumar_os_roles import OWNER_TELEGRAM_ID as OWNER, has_permission
from kumar_os_access import unavailable
from kumar_os_automations import execute, matches
from kumar_os_migration import migrate

# Host-independent aiogram keyboard objects for CI without Telegram packages.
try:
    import aiogram
except ImportError:
    aiogram = NS(F=MagicMock(), types=NS())
    aiogram_modules = {"aiogram":aiogram,"aiogram.filters":NS(Command=MagicMock()),
                       "aiogram.types":NS(InlineKeyboardButton=NS,InlineKeyboardMarkup=NS)}
else:
    aiogram_modules = {}

with patch.dict(sys.modules,aiogram_modules):
    import kumar_os as router

host_imports = {m:MagicMock() for m in ("kumar_social","kumar_gameplay","kumar_fun",
                "kumar_progression","kumar_contacts","kumar_warehouse","kumar_economy")}
host_imports["kumar_economy"].EXTRA_ITEMS = {}
with patch.dict(sys.modules,host_imports):
    import kumar_webapp as web


class Host:
    BOT_TOKEN = "integration-test"
    ACTIVE_MODELS = ["one","two","three"]
    ACTIVE_IMAGE_MODELS = []
    MODEL_STATUS = {}

    def __init__(self):
        self.g = {"economy":{}}
        self.saved = ""
        self.notify_user = AsyncMock(return_value=True)
        self.memory = {}
        self.ACCOUNT_AI = NS(clients={})

    def get_user_economy(self, uid, name=None):
        e = self.g["economy"].setdefault(str(uid),{})
        if name:
            e["name"] = name
        return core.ensure_os_fields(e,uid)

    def get_chat_mem(self,uid):
        return self.memory.setdefault(uid,{"users":{}})

    def get_global_data(self):
        return self.g

    def is_admin(self,uid):
        return False

    def get_player_name(self,user):
        return user.first_name or "Игрок"

    async def save_memory_to_storage(self,**kwargs):
        self.saved = json.dumps(self.g)


class OSTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = Host()
        self.os = router.KumarOSManager(MagicMock(),self.app)
        self.api = web.KumarWebApi(self.app)

    def callback(self, uid, data):
        msg = NS(chat=NS(type="private",id=uid), edit_text=AsyncMock(),answer=AsyncMock(),reply=AsyncMock(),
                 from_user=NS(id=222222,first_name="Бот"))
        return NS(from_user=NS(id=uid,first_name="Игрок",username="player"),message=msg,
                  id="test-event",data="kumar_os:"+data,answer=AsyncMock())

    async def test_owner_from_bot_authored_menu_persists_and_reloads(self):
        self.app.g["economy"][str(OWNER)] = {"os_plan":"free","role":"user","balance":123}
        msg = self.callback(OWNER,"main").message
        await self.os.show_from_menu(msg,OWNER)
        body = msg.edit_text.await_args.args[0]
        self.assertIn("KUMAR ULTRA",body)
        self.assertIn("OWNER",body)
        saved = json.loads(self.app.saved)["economy"]
        self.assertEqual(set(saved),{str(OWNER)})
        self.assertEqual(saved[str(OWNER)]["os_role"],"owner")
        self.assertEqual(saved[str(OWNER)]["os_plan"],"ultra")
        self.assertEqual(saved[str(OWNER)]["balance"],123)

    async def test_owner_protections(self):
        e = self.app.get_user_economy(OWNER)
        with self.assertRaises(ValueError):
            core.set_plan(e,"free")
        with self.assertRaises(ValueError):
            await admin.admin_change_plan(self.app,OWNER,OWNER,"pro")
        with self.assertRaises(PermissionError):
            await admin.admin_set_role(self.app,OWNER,OWNER,"user")
        with self.assertRaises(PermissionError):
            admin.admin_update_permissions(self.app,OWNER,OWNER,{"users_view":False})

    async def test_denied_admin_access(self):
        for action in ("admin","adm_user:88","adm_plan:88:pro","adm_role:88:admin","adm_flag:maintenance:1"):
            cb = self.callback(10,action)
            await self.os.callback_handler(cb)
            self.assertFalse(cb.message.edit_text.await_count,action)
        self.assertNotIn("88",self.app.g["economy"])

    async def test_admin_without_grants(self):
        self.app.get_user_economy(10)["os_role"]="admin"
        for fn in (admin.admin_change_plan(self.app,10,88,"pro"),admin.admin_set_role(self.app,10,88,"admin")):
            with self.assertRaises(PermissionError):
                await fn
        with self.assertRaises(PermissionError):
            admin.set_admin_note(self.app,10,88,"x")
        self.assertFalse(has_permission(10,self.app.get_user_economy(10),"system_manage",self.app))

    async def test_confirm_rechecks_revoked_plan_privilege(self):
        await admin.admin_set_role(self.app,OWNER,10,"admin")
        admin.admin_update_permissions(self.app,OWNER,10,{"plans_manage":True})
        self.os.confirmation(10,"adm_plan:88:ultra","issue","admin")
        token=self.os._confirmations[10][0]
        admin.admin_update_permissions(self.app,OWNER,10,{"plans_manage":False})
        await self.os.callback_handler(self.callback(10,"confirm:"+token))
        self.assertNotIn("88",self.app.g["economy"])

    async def test_one_confirmation_one_audit(self):
        self.os.confirmation(OWNER,"adm_plan:88:pro","issue","admin")
        token=self.os._confirmations[OWNER][0]
        for uid in (44,OWNER,OWNER):
            await self.os.callback_handler(self.callback(uid,"confirm:"+token))
        changes=[e for e in self.app.g["os_audit"] if e["action"]=="plan_set"]
        self.assertEqual(len(changes),1)
        self.assertEqual(changes[0]["actor_id"],OWNER)

    async def test_purchase_replay_using_host_ledger_contract(self):
        def debit(econ, amount, **kw):
            econ["balance"] -= amount
            econ.setdefault("ledger",[]).append(amount)
        tx = NS(debit=debit, TxError=ValueError)
        e=self.app.get_user_economy(10)
        e["balance"]=2_100_000
        with patch.dict(sys.modules,{"kumar_tx":tx}):
            results=await asyncio.gather(core.purchase_pro(10,e),core.purchase_pro(10,e),return_exceptions=True)
        self.assertEqual(e["balance"],1_100_000)
        self.assertEqual(e["ledger"],[1_000_000])
        self.assertEqual(sum(isinstance(r,core.PurchaseError) for r in results),1)

    async def test_limits_and_gates(self):
        e=self.app.get_user_economy(8)
        self.assertFalse(core.update_setting(e,"primary_model","one")[0])
        for plan,cap in (("pro",15),("ultra",30)):
            e={"os_plan":plan}
            for i in range(cap):
                self.assertTrue(core.add_automation(e,str(i),trigger_type="manual")[0])
            self.assertFalse(core.add_automation(e,"overflow",trigger_type="manual")[0])
            self.assertTrue(core.update_setting(e,"primary_model","one")[0])
        with patch.dict(core.get_limits.__globals__["LIMITS"]["free"],{"max_modules_on":3}):
            self.assertFalse(core.set_module(self.app.get_user_economy(8),"chat_analytics",True)[0])

    async def test_automation_dedup_and_errors(self):
        e=self.app.get_user_economy(8)
        e["os_plan"]="pro"
        core.set_module(e,"autopilot",True)
        self.assertTrue(core.add_automation(e,"Test",trigger_type="manual")[0])
        a=e["os_automations"][0]
        results=await asyncio.gather(*(execute(self.app,8,a["id"],event_id="m1") for _ in range(2)),return_exceptions=True)
        self.assertEqual(a["runs"],1)
        self.assertEqual(sum(isinstance(r,ValueError) for r in results),1)
        a["last_trigger_ts"]=0
        self.app.notify_user.return_value=False
        with self.assertRaises(ValueError):
            await execute(self.app,8,a["id"],event_id="m2")
        self.assertEqual(a["errors"],1)
        self.assertEqual(a["runs"],1)

    async def test_automation_trigger_conditions(self):
        a={"trigger":{"type":"chat","value":"@work"},"condition":{"type":"text_match","value":"done"}}
        self.assertTrue(matches(a,"Done",5,"work"))
        self.assertFalse(matches(a,"undone",5,"work"))
        self.assertFalse(matches(a,"Done",6,"different"))
        self.assertFalse(core.add_automation({"os_plan":"pro"},"test",trigger_type="schedule")[0])

    async def test_model_policy(self):
        e=self.app.get_user_economy(8)
        e.update(os_plan="pro",os_settings={"primary_model":"three","backup_model":"one"})
        self.assertEqual(state.model_order(e,self.app.ACTIVE_MODELS),["three","one"])
        e["os_settings"]["auto_failover"]=False
        self.assertEqual(state.model_order(e,self.app.ACTIVE_MODELS),["three"])
        e["os_plan"]="free"
        self.assertEqual(state.model_order(e,self.app.ACTIVE_MODELS),["one","two"])

    async def test_backup_integrity_scope_and_no_secret_export(self):
        e=self.app.get_user_economy(8)
        e.update(balance=500,session_enc="private",os_admin_notes="private",os_plan="pro")
        state.create_backup(e,8)
        self.assertNotIn("private",json.dumps(e["os_backup"]))
        with self.assertRaises(ValueError):
            state.verify_backup(e,10)
        e["os_plan"]="free"
        state.restore_backup(e,8)
        self.assertEqual(e["balance"],500)
        self.assertEqual(e["os_plan"],"free")
        e["os_backup"]["data"]["prefs"]["compact_mode"]=123
        with self.assertRaises(ValueError):
            state.restore_backup(e,8)

    async def test_migration_preserves_first_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)/"memory.json"
            self.app.g["economy"]={str(OWNER):{"os_plan":"free","other":123}}
            migrate(self.app.g,str(base))
            migrate(self.app.g,str(base))
            snap=json.loads(Path(str(base)+".pre-os3.json").read_text())
            self.assertEqual(snap["profiles"][str(OWNER)]["os_plan"],"free")
            self.assertEqual(self.app.g["economy"][str(OWNER)]["other"],123)

    async def test_broadcast_pacing_and_concurrent_calls(self):
        self.app.get_user_economy(1)
        self.app.get_user_economy(2)
        j=admin.queue_broadcast(self.app,OWNER,"Announcement")
        send=AsyncMock(return_value=True)
        with patch.object(admin.asyncio,"sleep",new_callable=AsyncMock) as pause:
            await asyncio.gather(admin.run_broadcast(self.app,j["id"],send),admin.run_broadcast(self.app,j["id"],send))
        self.assertEqual(pause.await_count,3)
        self.assertTrue(all(c.args[0]>=0.05 for c in pause.await_args_list))
        self.assertEqual(send.await_count,3)
        self.assertEqual(j["sent"],3)

    def signed(self,uid,age=0):
        pairs={"user":json.dumps({"id":uid,"first_name":"Name"}),"auth_date":str(int(time.time())-age)}
        key=hmac.digest(b"WebAppData", self.app.BOT_TOKEN.encode(),"sha256")
        pairs["hash"]=hmac.new(key,"\n".join(f"{k}={v}" for k,v in sorted(pairs.items())).encode(),hashlib.sha256).hexdigest()
        return "tma "+urlencode(pairs)

    async def test_miniapp_auth_id_isolation_and_expiry(self):
        lim=web.RateLimiter()
        for auth in ("",self.signed(10,100000)):
            status,_=await web.dispatch(self.api,lim,"GET","os",auth,{})
            self.assertEqual(status,401)
        status,result=await web.dispatch(self.api,lim,"GET","os",self.signed(10),{"user_id":OWNER})
        self.assertEqual(status,200)
        self.assertEqual(result["os"]["plan"],"free")
        self.assertNotIn(str(OWNER),self.app.g["economy"])
        status,result=await web.dispatch(self.api,lim,"GET","os",self.signed(OWNER),{})
        self.assertEqual(result["os"]["plan"],"ultra")

    async def test_features_across_both_transports(self):
        admin.set_feature_flag(self.app,OWNER,"pro_purchase_enabled",False)
        self.assertTrue(unavailable(self.app,22,"buy_pro_yes"))
        with self.assertRaises(web.ApiError):
            await self.api.act_os({"id":22},{"action":"buy_pro"})
        admin.set_feature_flag(self.app,OWNER,"maintenance",True)
        self.assertTrue(unavailable(self.app,22,"main"))
        self.assertFalse(unavailable(self.app,OWNER,"adm_flags"))

    async def test_all_personal_screens_and_old_routes(self):
        for action in ("main","modules","card:ai_memory","stats","history","ai","plan","compare","settings",
                       "autos","accounts","inbox","updates","backup","backup_make","backup_check",
                       "quick","pin:chat_analytics~7","categories","support","memory","daily","plan_history"):
            with self.subTest(route=action):
                cb=self.callback(48,action)
                await self.os.callback_handler(cb)
                self.assertTrue(cb.message.edit_text.called,cb.answer.await_args)
                body=cb.message.edit_text.await_args.args[0]
                self.assertLessEqual(len(body),4096)
                kb=cb.message.edit_text.await_args.kwargs["reply_markup"]
                for row in kb.inline_keyboard:
                    for b in row:
                        self.assertLessEqual(len((getattr(b,"callback_data","") or "").encode()),64)

    async def test_private_group_guard(self):
        cb=self.callback(OWNER,"adm_users:0")
        cb.message.chat.type="supergroup"
        await self.os.callback_handler(cb)
        self.assertFalse(cb.message.edit_text.called)

    async def test_log_does_not_include_provider_exception(self):
        self.app.MODEL_STATUS={"one":"bad secret_value_for_test"}
        result=await self.api.get_os({"id":11},{})
        self.assertNotIn("secret_value_for_test",json.dumps(result))

class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app=Host()
        self.os=router.KumarOSManager(MagicMock(),self.app)
        self.api=web.KumarWebApi(self.app)

    def cb(self,uid,action):
        return OSTests.callback(self,uid,action)

    async def test_complete_wizard_confirm_edit(self):
        uid=180
        self.app.g["economy"][str(uid)]={"os_plan":"pro"}
        async def click(action):
            await self.os.callback_handler(self.cb(uid,action))
        async def type_text(value):
            cb=self.cb(uid,"main")
            message=cb.message
            message.from_user=cb.from_user
            message.text=value
            message.reply=AsyncMock()
            await self.os.on_auto_text(message)
        async def finish(name):
            await type_text(name)
            await click("aw_trig:keyword")
            await type_text("ping")
            await click("aw_cond:always")
            await click("aw_act:reminder")
            await type_text("Позвонить")
            self.assertEqual(self.os._pending_auto[uid]["step"],"preview")
            await click("confirm:"+self.os._confirmations[uid][0])
        await click("auto_new")
        await finish("Первый")
        e=self.app.get_user_economy(uid)
        self.assertEqual(len(e["os_automations"]),1)
        a=e["os_automations"][0]
        await execute(self.app,uid,a["id"])
        self.assertEqual(self.app.g["alarms"][0]["chat_id"],uid)
        await click("auto_edit:"+a["id"])
        await finish("Новый")
        self.assertEqual(len(e["os_automations"]),1)
        self.assertEqual(a["name"],"Новый")
        self.assertEqual(a["runs"],1)
        await click("auto_del:"+a["id"])
        self.assertEqual(len(e["os_automations"]),1)
        await click("confirm:"+self.os._confirmations[uid][0])
        self.assertFalse(e["os_automations"])

    async def test_miniapp_purchase_requires_bound_preview(self):
        for uid in (1,2):
            self.app.get_user_economy(uid)["balance"]=1_500_000
        tok=(await self.api.act_os({"id":1},{"action":"preview_pro"}))["token"]
        with self.assertRaises(web.ApiError):
            await self.api.act_os({"id":2},{"action":"buy_pro","token":tok})
        tx=NS(TxError=ValueError,debit=lambda e,n,**kw:e.update(balance=e["balance"]-n))
        with patch.dict(sys.modules,{"kumar_tx":tx}):
            await self.api.act_os({"id":1},{"action":"buy_pro","token":tok})
            with self.assertRaises(web.ApiError):
                await self.api.act_os({"id":1},{"action":"buy_pro","token":tok})
        self.assertEqual(self.app.get_user_economy(1)["balance"],500000)

    async def test_other_users_inbox_and_facts_isolation(self):
        for uid in (7,8):
            state.notify(self.app.get_user_economy(uid),"security","Сессия "+str(uid))
            self.app.get_chat_mem(uid)["users"]={str(uid):{"facts":["Факт "+str(uid)]}}
        cb=self.cb(7,"memory_clear")
        await self.os.callback_handler(cb)
        await self.os.callback_handler(self.cb(7,"confirm:"+self.os._confirmations[7][0]))
        self.assertEqual(self.app.get_chat_mem(7)["users"]["7"]["facts"],[])
        self.assertEqual(self.app.get_chat_mem(8)["users"]["8"]["facts"],["Факт 8"])
        await self.api.act_os({"id":7},{"action":"read_notifications","user_id":8})
        self.assertFalse(self.app.get_user_economy(8)["os_inbox"][0]["read"])

    async def test_cap_and_directory_pagination(self):
        for uid in range(20,50):
            e=self.app.get_user_economy(uid)
            e["balance"]=uid
            e["os_username"]=f"account_{uid}"
        result=admin.list_users(self.app,page=1,sort="balance")
        self.assertEqual([u["id"] for u in result["users"]],list(range(39,29,-1)))
        self.assertEqual(admin.list_users(self.app,query="@account_32")["total"],1)
        admin.change_cap(self.app,OWNER,21,"max_modules_on",3)
        self.assertFalse(core.set_module(self.app.get_user_economy(21),"chat_analytics",True)[0])

    async def test_scoped_module_and_feature_flags(self):
        await admin.admin_set_role(self.app,OWNER,10,"admin")
        with self.assertRaises(PermissionError):
            admin.set_feature_flag(self.app,10,"maintenance",True)
        with self.assertRaises(PermissionError):
            admin.admin_toggle_module(self.app,10,22,"chat_analytics",True)
        admin.admin_update_permissions(self.app,OWNER,10,{"modules_manage":True})
        admin.admin_toggle_module(self.app,10,22,"chat_analytics",True)
        self.assertTrue(core.check_module(self.app.get_user_economy(22),"chat_analytics"))
