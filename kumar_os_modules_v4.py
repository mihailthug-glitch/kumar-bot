"""Curated app store and theme policy."""
from kumar_os_plans import PLAN_FREE,PLAN_PRO,PLAN_ULTRA,plan_rank
APP_CATALOG={
 'cyber_arena':{'name':'Кибер-арена','icon':'🧩','category':'games','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True},
 'mission_hub':{'name':'Центр заданий','icon':'🎯','category':'games','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True},
 'settings':{'name':'Настройки','icon':'⚙️','category':'system','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True},
 'app_store':{'name':'App Store','icon':'🛍️','category':'system','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True},
 'defender':{'name':'Kumar Defender','icon':'🛡️','category':'security','price':0,'required_plan':PLAN_FREE,'battery_cost':10,'system':True},
 'terminal':{'name':'Терминал','icon':'⌨️','category':'tools','price':0,'required_plan':PLAN_FREE,'battery_cost':2},
 'vault':{'name':'Сейф','icon':'🔐','category':'security','price':0,'required_plan':PLAN_FREE,'battery_cost':1},
 'automations':{'name':'Автоматизации','icon':'⚡','category':'tools','price':0,'required_plan':PLAN_FREE,'battery_cost':2},
 'crypto_tracker':{'name':'Крипто-трекер','icon':'📈','category':'finance','price':2500,'required_plan':PLAN_PRO,'battery_cost':3},
 'theme_pack':{'name':'Пакеты тем','icon':'🎨','category':'personalization','price':1000,'required_plan':PLAN_FREE,'battery_cost':0},
 'game_tools':{'name':'Игровые утилиты','icon':'🎮','category':'games','price':0,'required_plan':PLAN_FREE,'battery_cost':1},
 'exploit_lab':{'name':'Exploit Lab','icon':'🧪','category':'ultra','price':15000,'required_plan':PLAN_ULTRA,'battery_cost':8},
 'ghost_tools':{'name':'Ghost Tools','icon':'👻','category':'ultra','price':20000,'required_plan':PLAN_ULTRA,'battery_cost':5},
}
SYSTEM_APPS={k for k,v in APP_CATALOG.items() if v.get('system')}
THEMES={'kumar_dark':{'title':'Kumar Dark','min_plan':PLAN_FREE},'kumar_light':{'title':'Kumar Light','min_plan':PLAN_FREE},'cyberpunk':{'title':'Cyberpunk Neon','min_plan':PLAN_FREE},'retro_terminal':{'title':'Retro Terminal 90s','min_plan':PLAN_PRO},'kumar_gold':{'title':'Kumar Gold','min_plan':PLAN_ULTRA}}
def catalog_for(econ):
 plan=econ.get('os_plan',PLAN_FREE); installed=set(econ.get('os_installed_apps',[])); return [{'id':k,**v,'installed':k in installed,'available':plan_rank(plan)>=plan_rank(v['required_plan'])} for k,v in APP_CATALOG.items()]
def install(econ,app_id):
 from kumar_tx import debit
 meta=APP_CATALOG.get(app_id)
 if not meta:return False,'Приложение не найдено.'
 if app_id in SYSTEM_APPS:return True,'Системное приложение уже установлено.'
 if plan_rank(econ.get('os_plan',PLAN_FREE))<plan_rank(meta['required_plan']):return False,'Требуется тариф '+meta['required_plan'].upper()+'.'
 if app_id in econ['os_installed_apps']:return True,'Уже установлено.'
 try: debit(econ,int(meta['price']),reason='KUMAR OS: '+app_id)
 except ValueError as exc:return False,str(exc)
 econ['os_installed_apps'].append(app_id); econ['os_app_order'].append(app_id); return True,'Приложение установлено.'
def uninstall(econ,app_id):
 if app_id not in APP_CATALOG:return False,'Неизвестное приложение.'
 if app_id in SYSTEM_APPS:return False,'Системное приложение нельзя удалить.'
 econ['os_installed_apps']=[x for x in econ['os_installed_apps'] if x!=app_id]; econ['os_app_order']=[x for x in econ['os_app_order'] if x!=app_id]; return True,'Приложение удалено.'
def reorder(econ,order):
 if not isinstance(order,list) or len(order)!=len(set(order)) or set(order)!=set(econ['os_installed_apps']):return False,'Некорректный порядок приложений.'
 econ['os_app_order']=order[:]; return True,'Порядок сохранён.'
