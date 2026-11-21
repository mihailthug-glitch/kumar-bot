"""In-game security simulation; no real account/device interaction."""
import time
from uuid import uuid4
from kumar_os_v4_state import ensure_v4_fields,spend_battery,set_cpu_load,push_notification,record_event
VIRUS_TYPES={'adware','miner','skimmer'}
def infect(econ,virus_type,source_id=None):
 ensure_v4_fields(econ)
 if virus_type not in VIRUS_TYPES:raise ValueError('Неизвестный тип вируса.')
 if econ['os_modes'].get('defense'):record_event(econ,'attack_blocked',virus_type);push_notification(econ,'security','Defense Mode заблокировал атаку.');raise PermissionError('Defense Mode заблокировал атаку.')
 if any(v.get('type')==virus_type for v in econ['os_viruses']):raise ValueError('Этот вирус уже активен.')
 v={'id':uuid4().hex[:12],'type':virus_type,'source_id':int(source_id) if source_id else None,'created_at':time.time()};econ['os_viruses'].append(v);set_cpu_load(econ);push_notification(econ,'security','Обнаружена угроза: '+virus_type);record_event(econ,'virus_infected',virus_type);return v
def scan_and_clean(econ,cost=0,vip=False):
 spend_battery(econ,10);from kumar_tx import debit
 if cost and not vip:debit(econ,int(cost),reason='Kumar Defender')
 found=list(econ['os_viruses']);econ['os_viruses']=[];set_cpu_load(econ);push_notification(econ,'security',f'Kumar Defender удалил угроз: {len(found)}');record_event(econ,'antivirus_scan',str(len(found)));return {'found':found,'removed':len(found),'battery':econ['os_battery']['level']}
def skim_incoming(econ,amount):
 amount=max(0,int(amount)); virus=next((v for v in econ.get('os_viruses',[]) if v.get('type')=='skimmer'),None); stolen=int(amount*.05) if virus else 0;return amount-stolen,stolen
