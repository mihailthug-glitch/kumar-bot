"""KUMAR OS 4.0 persistent device state and lazy resource accounting."""
from __future__ import annotations
import copy, time
from uuid import uuid4
BATTERY_REGEN_PER_MINUTE = 0.5
DEFAULTS = {
    'os_schema': 4,
    'os_battery': {'level':100.0,'updated_at':0.0},
    'os_cpu': {'base':5.0,'updated_at':0.0},
    'os_viruses': [],
    'os_installed_apps': ['settings','app_store','defender','terminal','vault','mission_hub','cyber_arena'],
    'os_app_order': ['settings','app_store','defender','terminal','vault','mission_hub','cyber_arena'],
    'os_terminal': {'cooldowns':{},'history':[]},
    'os_modes': {'stealth':False,'defense':False,'power_save':False},
    'os_vault': {'pin_hash':'','decoy_pin_hash':'','failed_attempts':0,'locked_until':0.0,'balance':0,'notes':[],'exploits':[]},
    'os_automations_v4': [], 'os_missions': {'day':'','claimed':[]}, 'os_arena': {'day':'','played':False,'active':False,'code':'','attempts_left':0,'status':'idle','reward':0}, 'os_notifications': [], 'os_theme':'kumar_dark', 'os_ui_sounds':True,
    'os_frozen':False, 'os_custom_shortcuts':[], 'os_security':{'api_hits':[],'last_alert':0.0},
    'os_v4_metrics': {'events':{},'recent':[]},
    'os_battery_2': False, 'os_daily_uses': {},
}
def ensure_v4_fields(econ:dict, now:float|None=None)->dict:
    if not isinstance(econ,dict): raise TypeError('economy record must be dict')
    now=time.time() if now is None else float(now)
    for k,v in DEFAULTS.items():
        if k not in econ or econ[k] is None: econ[k]=copy.deepcopy(v)
    econ['os_schema']=4
    for k,default in [('os_battery',DEFAULTS['os_battery']),('os_cpu',DEFAULTS['os_cpu']),('os_modes',DEFAULTS['os_modes']),('os_vault',DEFAULTS['os_vault']),('os_terminal',DEFAULTS['os_terminal']),('os_security',DEFAULTS['os_security']),('os_v4_metrics',DEFAULTS['os_v4_metrics'])]:
        if not isinstance(econ.get(k),dict): econ[k]=copy.deepcopy(default)
        else:
            for sk,sv in default.items(): econ[k].setdefault(sk,copy.deepcopy(sv))
    for k in ('os_viruses','os_installed_apps','os_app_order','os_automations_v4','os_notifications','os_custom_shortcuts'):
        if not isinstance(econ.get(k),list): econ[k]=copy.deepcopy(DEFAULTS[k])
    if not isinstance(econ.get('os_arena'),dict): econ['os_arena']=copy.deepcopy(DEFAULTS['os_arena'])
    else:
        for sk,sv in DEFAULTS['os_arena'].items(): econ['os_arena'].setdefault(sk,copy.deepcopy(sv))
    if not isinstance(econ.get('os_missions'),dict): econ['os_missions']=copy.deepcopy(DEFAULTS['os_missions'])
    else:
        econ['os_missions'].setdefault('day',''); econ['os_missions'].setdefault('claimed',[])
        if not isinstance(econ['os_missions']['claimed'],list): econ['os_missions']['claimed']=[]
    # Ensure the built-in system apps are available to existing and new profiles.
    for app_id in ('settings','app_store','defender','mission_hub','cyber_arena','personal_kumar'):
        if app_id not in econ['os_installed_apps']: econ['os_installed_apps'].append(app_id)
        if app_id not in econ['os_app_order']: econ['os_app_order'].append(app_id)
    b=econ['os_battery']; b['level']=max(0.0,min(float(battery_cap(econ)),float(b.get('level',100))))
    if not b.get('updated_at'): b['updated_at']=now
    if not isinstance(econ['os_terminal'].get('history'),list): econ['os_terminal']['history']=[]
    if not isinstance(econ['os_terminal'].get('cooldowns'),dict): econ['os_terminal']['cooldowns']={}
    for k in ('stealth','defense','power_save'): econ['os_modes'][k]=bool(econ['os_modes'].get(k,False))
    econ['os_vault']['balance']=max(0,int(econ['os_vault'].get('balance',0) or 0))
    if econ.get('os_theme') not in {'kumar_dark','kumar_light','cyberpunk','retro_terminal','kumar_gold','aurora_ultra'}: econ['os_theme']='kumar_dark'
    if econ.get('os_theme')=='aurora_ultra' and str(econ.get('os_plan','free')).lower()!='ultra' and econ.get('os_role') not in ('owner','admin'): econ['os_theme']='kumar_dark'
    return econ
def battery_level(econ,now=None):
    ensure_v4_fields(econ,now); now=time.time() if now is None else float(now); b=econ['os_battery']
    elapsed=max(0,now-float(b['updated_at'])); rate=BATTERY_REGEN_PER_MINUTE-(0.5 if econ['os_modes'].get('stealth') else 0.0)-(0.5 if any(v.get('type')=='miner' for v in econ['os_viruses'] if isinstance(v,dict)) else 0.0); b['level']=max(0.0,min(float(battery_cap(econ)),float(b['level'])+elapsed/60*rate)); b['updated_at']=now
    if b['level']<=5: econ['os_modes']['power_save']=True; econ['os_power_save_auto']=True
    if b['level']>5 and econ['os_modes'].get('power_save') and econ.get('os_power_save_auto'): econ['os_modes']['power_save']=False
    return round(b['level'],2)
def spend_battery(econ,amount,now=None):
    if isinstance(amount,bool) or float(amount)<0: raise ValueError('Некорректная стоимость батареи.')
    level=battery_level(econ,now)
    if level+1e-9<float(amount): raise ValueError('Недостаточно заряда батареи.')
    econ['os_battery']['level']=round(level-float(amount),2); econ['os_battery']['updated_at']=time.time() if now is None else float(now)
    if econ['os_battery']['level']<=5: econ['os_modes']['power_save']=True; econ['os_power_save_auto']=True
    return econ['os_battery']['level']
def charge_battery(econ,amount=100,now=None):
    if isinstance(amount,bool) or float(amount)<=0: raise ValueError('Заряд должен быть положительным.')
    level=battery_level(econ,now); econ['os_battery']['level']=min(float(battery_cap(econ)),level+float(amount)); econ['os_battery']['updated_at']=time.time() if now is None else float(now)
    if econ['os_battery']['level']>5 and econ.get('os_power_save_auto'): econ['os_modes']['power_save']=False; econ.pop('os_power_save_auto',None)
    return econ['os_battery']['level']
def set_cpu_load(econ,base=5):
    ensure_v4_fields(econ); load=float(base)+ (30 if any(v.get('type')=='miner' for v in econ['os_viruses'] if isinstance(v,dict)) else 0)+(15 if econ['os_modes'].get('defense') else 0)
    load+=min(40,5*sum(bool(a.get('enabled')) for a in econ['os_automations_v4'] if isinstance(a,dict)))
    econ['os_cpu']={'base':round(min(100,max(0,load)),1),'updated_at':time.time()}; return econ['os_cpu']['base']
def push_notification(econ,kind,message):
    ensure_v4_fields(econ); item={'id':uuid4().hex[:12],'kind':str(kind)[:24],'text':str(message)[:400],'ts':time.time(),'read':False}; econ['os_notifications'].append(item); econ['os_notifications']=econ['os_notifications'][-100:]; return item
def record_event(econ,event,detail=''):
    ensure_v4_fields(econ); m=econ['os_v4_metrics']; m['events'][event]=int(m['events'].get(event,0))+1; m['recent'].append({'event':str(event)[:40],'detail':str(detail)[:80],'ts':time.time()}); m['recent']=m['recent'][-200:]

# ---- battery capacity, battery purchases and free-plan daily limits ----
CHARGE_FULL_PRICE = 15000
BATTERY_2_PRICE = 65000
FREE_DAILY_LIMIT = 2
UNLIMITED_PLANS = ('pro', 'ultra')

def battery_cap(econ):
    """Charge ceiling in percent: 100 by default, 200 with the second battery."""
    return 200 if econ.get('os_battery_2') else 100

def _today(now=None):
    return time.strftime('%Y-%m-%d', time.localtime(time.time() if now is None else float(now)))

def today_uses(econ, now=None):
    return dict((econ.get('os_daily_uses') or {}).get(_today(now), {}))

def check_daily_limit(econ, key, free_limit=FREE_DAILY_LIMIT, now=None):
    """Raise when a FREE profile has used this feature up for today. PRO and ULTRA are unlimited."""
    if str(econ.get('os_plan', 'free')).lower() in UNLIMITED_PLANS:
        return
    used = int(today_uses(econ, now).get(key, 0))
    if used >= free_limit:
        raise ValueError(f'Лимит на сегодня исчерпан: {free_limit} в день на FREE. С PRO — без ограничений.')

def consume_daily_limit(econ, key, now=None):
    if str(econ.get('os_plan', 'free')).lower() in UNLIMITED_PLANS:
        return
    store = econ.setdefault('os_daily_uses', {})
    today = _today(now)
    for day in list(store):
        if day != today:
            store.pop(day, None)
    bucket = store.setdefault(today, {})
    bucket[key] = int(bucket.get(key, 0)) + 1

def charge_to_full(econ, now=None):
    from kumar_tx import debit
    level = battery_level(econ, now)
    cap = battery_cap(econ)
    if level >= cap:
        raise ValueError(f'Батарея уже заряжена до {cap}%.')
    debit(econ, CHARGE_FULL_PRICE, reason=f'KUMAR OS: заряд до {cap}%')
    charge_battery(econ, cap - level, now)
    push_notification(econ, 'system', f'Батарея заряжена до {cap}%.')
    return econ['os_battery']['level']

def buy_second_battery(econ, now=None):
    from kumar_tx import debit
    if econ.get('os_battery_2'):
        raise ValueError('Вторая батарея уже установлена.')
    debit(econ, BATTERY_2_PRICE, reason='KUMAR OS: вторая батарея')
    econ['os_battery_2'] = True
    # A newly installed second battery is supplied fully charged.
    econ['os_battery']['level'] = 200.0
    econ['os_battery']['updated_at'] = time.time() if now is None else float(now)
    push_notification(econ, 'system', 'Вторая батарея установлена и заряжена: 200%.')
    return battery_cap(econ)
