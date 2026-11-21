"""Bounded IF->THEN rules for game events."""
import time
from uuid import uuid4
from kumar_os_v4_state import ensure_v4_fields,push_notification,record_event
TRIGGERS={'on_battery_low','on_virus_detected','on_incoming_tx','on_attack_blocked'}
ACTIONS={'enable_power_save','run_antivirus','auto_transfer_to_vault','send_tg_alert'}
LIMITS={'free':1,'pro':3,'ultra':999}
def save_rule(econ,rule):
 ensure_v4_fields(econ)
 if not isinstance(rule,dict) or rule.get('trigger') not in TRIGGERS or rule.get('action') not in ACTIONS:raise ValueError('Неизвестный триггер или действие.')
 rules=econ['os_automations_v4'];old=next((x for x in rules if x.get('id')==rule.get('id')),None);limit=LIMITS.get(econ.get('os_plan','free'),1)
 if old is None and len(rules)>=limit:raise ValueError(f'Лимит правил тарифа: {limit}.')
 val=rule.get('value',0)
 if rule['trigger']=='on_incoming_tx' and (type(val)is not int or not 0<=val<=2_000_000_000):raise ValueError('Порог перевода некорректен.')
 if rule['action']=='auto_transfer_to_vault' and (type(val)is not int or not 1<=val<=100):raise ValueError('Процент должен быть от 1 до 100.')
 item={'id':old['id'] if old else uuid4().hex[:12],'trigger':rule['trigger'],'action':rule['action'],'value':val,'enabled':bool(rule.get('enabled',True)),'created_at':old.get('created_at',time.time()) if old else time.time()}
 if old:rules[rules.index(old)]=item
 else:rules.append(item)
 return item
async def dispatch_event(app,uid,event,value=0):
 econ=app.get_user_economy(uid);ensure_v4_fields(econ);ran=0
 from kumar_os_v4_state import battery_level
 if battery_level(econ)<=5 or econ['os_modes'].get('power_save'): return 0
 for rule in list(econ['os_automations_v4']):
  if not rule.get('enabled') or rule.get('trigger')!=event:continue
  if event=='on_incoming_tx' and int(value)<int(rule.get('value',0)):continue
  action=rule['action']
  if action=='enable_power_save':econ['os_modes']['power_save']=True
  elif action=='run_antivirus':
   from kumar_os_viruses import scan_and_clean
   scan_and_clean(econ,cost=0,vip=econ.get('os_plan') in ('pro','ultra') or str(econ.get('status','')).lower()=='vip')
  elif action=='auto_transfer_to_vault':
   from kumar_os_vault import transfer_to_vault
   transfer_to_vault(econ,int(int(value)*int(rule['value'])/100))
  elif action=='send_tg_alert':await app.notify_user(uid,'⚠️ KUMAR OS: сработала автоматизация.')
  push_notification(econ,'automation','Выполнено правило: '+action);record_event(econ,'automation_run',action);ran+=1
 return ran
