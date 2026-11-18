import asyncio,json,unittest
from unittest.mock import AsyncMock,patch
from test_kumar_gameplay import B
from kumar_progression import prepare,sync,upgrade_business
from kumar_gameplay import Gameplay,RuleError
from kumar_webapp import KumarWebApi,ApiError
class ProgressionTests(unittest.TestCase):
 def setUp(self):B.LONG_TERM_MEMORY={}
 def test_retroactive_rewards_ledger_and_restart(self):
  e=B.get_user_economy(1);e.update(authority=4000,balance=100)
  prepare(e);sync(e,B.TITLE_THRESHOLDS,1,'Миграция')
  self.assertEqual(e['balance'],7600) # 5 titles: 500+1000+1500+2000+2500
  self.assertEqual(len(e['title_claims']),5)
  self.assertEqual(sum(x['money'] for x in e['ledger'] if 'Звание' in x['reason']),7500)
  B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY));e=B.get_user_economy(1)
  e['authority']=10;sync(e,B.TITLE_THRESHOLDS,2)
  e['authority']=4000;sync(e,B.TITLE_THRESHOLDS,3)
  self.assertEqual(e['balance'],7600)
 def test_actual_save_and_history_transfer(self):
  async def run():
   a=B.get_user_economy(1);b=B.get_user_economy(2)
   a['ledger_checkpoint']=[a['balance'],a['authority']]
   with patch.object(B,'MEMORY_FILE','/tmp/kumar35-test-memory.json'),patch.object(B,'UPSTASH_URL',''):
    await KumarWebApi(B).act_pay({'id':1},{'target':2,'amount':123})
   self.assertEqual(a['ledger'][-1]['money'],-123)
   self.assertEqual(b['ledger'][-1]['money'],123)
  asyncio.run(run())
 def test_business_levels_and_clan_tasks(self):
  e=B.get_user_economy(1);e['balance']=200000
  e['kebab_shop']={'owned':True,'last_tick_ts':B.now_local().timestamp()}
  upgrade_business(B,e)
  self.assertEqual(B.get_kebab_shop_hourly_yield(e['kebab_shop']),(1250,125))
  e['kebab_shop']['level']=5
  with self.assertRaises(ValueError):upgrade_business(B,e)
  B.create_clan(1,'Test');g=Gameplay(B)
  with self.assertRaises(RuleError):g.act(1,'clan_task',{'task':'raid'})
  g.act(1,'clan_task',{'task':'delivery'})
  with self.assertRaises(RuleError):g.act(1,'clan_task',{'task':'delivery'})
  before=e['balance'];B.get_user_economy(2)['balance']=10000;B.join_clan(2,g.clan(1)['id'])
  g.act(2,'clan_task',{'task':'delivery'})
  self.assertEqual(e['balance'],before+900)
  with self.assertRaises(RuleError):g.act(2,'clan_task',{'task':'delivery'})
  g.clan(1)['level']=2
  before=e['balance'];g.act(1,'clan_task',{'task':'patrol'})
  g.clan(1)['tasks'][-1]['ends_ts']=g.now-1
  g.settle();g.settle()
  self.assertEqual(e['balance'],before)
 def test_snitch_reduction_and_duel_notification(self):
  async def run():
   api=KumarWebApi(B);e=B.get_user_economy(1);e.update(authority=1000,balance=10000)
   B.POLICE_ENCOUNTERS['reduction']={'user_id':1}
   with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock),patch.object(B.bot,'send_message',new_callable=AsyncMock) as notify:
    await api.act_police({'id':1},{'enc':'reduction','action':'snitch'})
    self.assertEqual(e['authority'],850)
    B.get_user_economy(2)['balance']=10000
    await api.act_duel({'id':1},{'action':'create','target':2,'amount':100})
    self.assertEqual(notify.await_args.kwargs['chat_id'],2)
  asyncio.run(run())
 def test_duel_restart_and_profile_rights(self):
  B.ACTIVE_DUELS['a']={'challenger_id':1,'target_id':2}
  B.LONG_TERM_MEMORY=json.loads(json.dumps(B.LONG_TERM_MEMORY))
  self.assertEqual(B.ACTIVE_DUELS['a']['target_id'],2)
  async def run():
   api=KumarWebApi(B)
   with self.assertRaises(ApiError):await api.act_profile({'id':1},{'theme':'ice'})
   e=B.get_user_economy(1);e['peak_authority']=10000
   with patch.object(B,'save_memory_to_storage',new_callable=AsyncMock):await api.act_profile({'id':1},{'theme':'ice'})
   self.assertEqual(e['profile_theme'],'ice')
  asyncio.run(run())
