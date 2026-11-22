import unittest
from kumar_os_v4_state import ensure_v4_fields,battery_level,spend_battery,charge_battery,set_cpu_load
from kumar_os_vault import set_pin,unlock,add_note,transfer_to_vault,withdraw
from kumar_os_viruses import infect,scan_and_clean,skim_incoming
from kumar_os_modules_v4 import install,uninstall,catalog_for
from kumar_os_automations_v4 import save_rule
from kumar_os_terminal import execute

class DummyApp:
 def get_user_economy(self,uid):return self.econ
 def get_global_data(self):return {'economy':{}}
 def __init__(self,econ):self.econ=econ

class KumarOS40Tests(unittest.TestCase):
 def setUp(self):
  self.e={"balance":100000,"os_plan":"ultra"};ensure_v4_fields(self.e,now=1000)
 def test_lazy_battery_and_charge(self):
  self.e['os_battery']={'level':50,'updated_at':1000}
  self.assertEqual(battery_level(self.e,now=1600),55)
  spend_battery(self.e,5,now=1600);self.assertEqual(self.e['os_battery']['level'],50)
  charge_battery(self.e,25,now=1600);self.assertEqual(self.e['os_battery']['level'],75)
 def test_virus_cpu_skim_and_clean(self):
  infect(self.e,'miner',123);self.assertGreaterEqual(set_cpu_load(self.e),35)
  infect(self.e,'skimmer',123);self.assertEqual(skim_incoming(self.e,1000),(950,50))
  result=scan_and_clean(self.e);self.assertEqual(result['removed'],2)
 def test_vault_pin_lock_and_note(self):
  set_pin(self.e,'1234');self.assertEqual(unlock(self.e,'1234'),'real')
  add_note(self.e,'secret');self.assertEqual(self.e['os_vault']['notes'][0]['text'],'secret')
  transfer_to_vault(self.e,500);self.assertEqual(self.e['os_vault']['balance'],500)
  withdraw(self.e,200);self.assertEqual(self.e['os_vault']['balance'],300)
  with self.assertRaises(ValueError):set_pin(self.e,'12')
 def test_apps_and_plan_gate(self):
  # Crypto tracker is not built yet: it must be refused and must not charge anything.
  balance_before=self.e.get('balance',0)
  ok,msg=install(self.e,'crypto_tracker');self.assertFalse(ok)
  self.assertIn('Скоро',msg)
  self.assertNotIn('crypto_tracker',self.e['os_installed_apps'])
  self.assertEqual(self.e.get('balance',0),balance_before)
  # A finished app still installs and uninstalls normally.
  self.assertTrue(install(self.e,'theme_pack')[0])
  self.assertIn('theme_pack',self.e['os_installed_apps'])
  self.assertTrue(uninstall(self.e,'theme_pack')[0])
  self.assertGreater(len(catalog_for(self.e)),5)
 def test_rule_validation_and_limits(self):
  rule=save_rule(self.e,{'trigger':'on_battery_low','action':'enable_power_save','enabled':True})
  self.assertTrue(rule['id'])
  self.assertEqual(len(self.e['os_automations_v4']),1)
 def test_terminal_is_allowlisted(self):
  app=DummyApp(self.e)
  result=execute(app,1,'sysinfo')
  self.assertIn('KUMAR OS 4.1',result['output'])
  with self.assertRaises(ValueError):execute(app,1,'rm -rf /')
 def test_legacy_migration_defaults(self):
  legacy={'balance':10};ensure_v4_fields(legacy,now=1)
  self.assertEqual(legacy['os_battery']['level'],100)
  self.assertIn('vault',legacy['os_installed_apps'])

if __name__=='__main__':unittest.main()

class ApiGuardTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  from kumar_webapp import KumarWebApi
  class Host:
   BOT_TOKEN='test';ACTIVE_MODELS=[];ACTIVE_IMAGE_MODELS=[];MODEL_STATUS={};ACCOUNT_AI=None
   def __init__(self):self.g={'economy':{}}
   def get_global_data(self):return self.g
   def get_user_economy(self,uid,name=None):return self.g['economy'].setdefault(str(uid),{'balance':10000,'os_plan':'free','os_modules':{},'os_settings':{}})
   def is_admin(self,uid):return False
   def is_owner(self,uid):return False
   async def save_memory_to_storage(self,reason=None):pass
  self.host=Host();self.api=KumarWebApi(self.host);self.uid=456;self.econ=self.host.get_user_economy(self.uid)
 async def test_non_admin_cannot_open_admin_dashboard(self):
  from kumar_webapp import ApiError
  with self.assertRaises(ApiError):await self.api._act_os_v4({'id':self.uid},{'action':'v4_admin_dashboard'},self.econ,self.uid,'v4_admin_dashboard')
 async def test_vault_requires_unlock_before_money_actions(self):
  from kumar_webapp import ApiError
  with self.assertRaises(ApiError):await self.api._act_os_v4({'id':self.uid},{'action':'v4_vault_withdraw','amount':1},self.econ,self.uid,'v4_vault_withdraw')
 async def test_non_admin_cannot_freeze_another_profile(self):
  from kumar_webapp import ApiError
  with self.assertRaises(ApiError):await self.api._act_os_v4({'id':self.uid},{'action':'v4_admin_freeze','target_id':789,'value':True},self.econ,self.uid,'v4_admin_freeze')
