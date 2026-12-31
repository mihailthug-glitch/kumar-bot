"""Curated app store and theme policy.

Every catalog entry has a plain-language ``desc`` shown in the App Store.
Entries marked ``soon`` are visible but cannot be installed or charged yet,
because their feature is not built.
"""
from kumar_os_plans import PLAN_FREE,PLAN_PRO,PLAN_ULTRA,plan_rank

APP_CATALOG={
 'personal_kumar':{'name':'Личный Kumar','icon':'🤖','category':'tools','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True,
   'desc':'Твой личный аккаунт: подключение, запуск и свои команды с точкой, например .погода.'},
 'cyber_arena':{'name':'Кибер-арена','icon':'🧩','category':'games','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True,
   'desc':'Каждый день новая головоломка: угадай 4-значный код за 6 попыток. Победа приносит 100 000 напасов.'},
 'mission_hub':{'name':'Центр заданий','icon':'🎯','category':'games','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True,
   'desc':'Ежедневные контракты: выполняй команды в терминале и забирай награду. Бесплатно.'},
 'settings':{'name':'Настройки','icon':'⚙️','category':'system','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True,
   'desc':'Звук, уведомления и внешний вид системы.'},
 'app_store':{'name':'App Store','icon':'🛍️','category':'system','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True,
   'desc':'Магазин приложений: установка и удаление программ.'},
 'defender':{'name':'Kumar Defender','icon':'🛡️','category':'security','price':0,'required_plan':PLAN_FREE,'battery_cost':0,'system':True,
   'desc':'Ищет и удаляет вирусы. Включи режим защиты, чтобы блокировать чужие атаки.'},
 'terminal':{'name':'Терминал','icon':'⌨️','category':'tools','price':0,'required_plan':PLAN_FREE,'battery_cost':0,
   'desc':'Консоль с командами: help, scan, decrypt, предсказания, кубик и мини-игры.'},
 'vault':{'name':'Сейф','icon':'🔐','category':'security','price':0,'required_plan':PLAN_FREE,'battery_cost':1,
   'desc':'Личный сейф за PIN-кодом: храни напасы и заметки. Можно задать ложный PIN.'},
 'automations':{'name':'Автоматизации','icon':'⚡','category':'tools','price':0,'required_plan':PLAN_FREE,'battery_cost':2,
   'desc':'Правила «если… то…»: например, включать энергосбережение при низкой батарее.'},
 'crypto_tracker':{'name':'Крипто-трекер','icon':'📈','category':'finance','price':2500,'required_plan':PLAN_PRO,'battery_cost':3,
   'desc':'Игровой рынок: три монеты, курсы меняются каждый час. Покупай и продавай за напасы. Тариф PRO.'},
 'theme_pack':{'name':'Пакеты тем','icon':'🎨','category':'personalization','price':1000,'required_plan':PLAN_FREE,'battery_cost':0,
   'desc':'Темы оформления: тёмная, светлая, неон, ретро. Некоторые открываются на тарифах.'},
 'game_tools':{'name':'Игровые утилиты','icon':'🎮','category':'games','price':0,'required_plan':PLAN_FREE,'battery_cost':0,
   'desc':'Мини-игры без риска: кубик, монетка, шар судьбы, камень-ножницы-бумага, предсказание дня.'},
 'exploit_lab':{'name':'Exploit Lab','icon':'🧪','category':'security','price':0,'required_plan':PLAN_FREE,'battery_cost':0,
   'desc':'Атака на OS другого игрока: выбери цель из списка. FREE — 2 атаки в день, PRO — без лимита.'},
 'ghost_tools':{'name':'Ghost Tools','icon':'👻','category':'security','price':0,'required_plan':PLAN_FREE,'battery_cost':5,
   'desc':'Режим призрака: OS не отвечает на ping других игроков. FREE — 2 включения в день, PRO — без лимита.'},
}
CATEGORY_LABELS={'games':'Игры','system':'Система','security':'Безопасность','tools':'Инструменты','finance':'Финансы','personalization':'Оформление','ultra':'ULTRA'}
SYSTEM_APPS={k for k,v in APP_CATALOG.items() if v.get('system')}
THEMES={'kumar_dark':{'title':'Kumar Dark','min_plan':PLAN_FREE},'kumar_light':{'title':'Kumar Light','min_plan':PLAN_FREE},'cyberpunk':{'title':'Cyberpunk Neon','min_plan':PLAN_FREE},'retro_terminal':{'title':'Retro Terminal 90s','min_plan':PLAN_PRO},'kumar_gold':{'title':'Kumar Gold','min_plan':PLAN_ULTRA},'aurora_ultra':{'title':'Ultra Aurora · Северное сияние','min_plan':PLAN_ULTRA}}

def catalog_for(econ):
 plan=econ.get('os_plan',PLAN_FREE); installed=set(econ.get('os_installed_apps',[]))
 rows=[]
 for k,v in APP_CATALOG.items():
  soon=bool(v.get('soon'))
  rows.append({'id':k,**v,'installed':k in installed,'soon':soon,
               'available':(not soon) and plan_rank(plan)>=plan_rank(v['required_plan']),
               'category_label':CATEGORY_LABELS.get(v['category'],v['category'])})
 return rows

def install(econ,app_id):
 from kumar_tx import debit
 meta=APP_CATALOG.get(app_id)
 if not meta:return False,'Приложение не найдено.'
 if app_id in SYSTEM_APPS:return True,'Системное приложение уже установлено.'
 if meta.get('soon'):return False,'Скоро: это приложение ещё в разработке. Напасы не списаны.'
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
