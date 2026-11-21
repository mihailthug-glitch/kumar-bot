"""Allow-listed game terminal. Never executes shell, Python, SQL or filesystem commands."""
import shlex,time,hashlib,secrets,random
from kumar_os_v4_state import ensure_v4_fields,spend_battery,set_cpu_load,record_event
from kumar_os_access_v4 import require_operational
def _resolve_username(app, username):
    wanted=str(username).lstrip('@').casefold()
    for key, profile in (app.get_global_data().get('economy') or {}).items():
        if str(key).isdigit() and isinstance(profile,dict):
            actual=str(profile.get('username') or profile.get('telegram_username') or profile.get('tg_username') or profile.get('os_username') or '').lstrip('@').casefold()
            if actual and actual==wanted:return int(key)
    return None

def execute(app,uid,raw):
 if not isinstance(raw,str) or len(raw)>300:raise ValueError('Команда слишком длинная.')
 econ=app.get_user_economy(uid);ensure_v4_fields(econ);require_operational(econ,battery=1)
 try:args=shlex.split(raw)
 except ValueError:raise ValueError('Проверь кавычки в команде.')
 if not args:return {'output':''}
 cmd=args[0].lower();out='';spend=0;event_target=None
 if cmd=='help':out=('KUMAR TERMINAL · ДОСТУПНЫЕ КОМАНДЫ\n\n'
  'help                 — эта справка\n'
  'about                — что такое Kumar OS\n'
  'whoami               — твой профиль и тариф\n'
  'sysinfo              — состояние устройства\n'
  'ping @username       — проверить доступность игрока в OS\n'
  'audit --me           — последние 10 событий безопасности\n'
  'history              — последние команды\n'
  'missions             — ежедневные задания и награды\n'
  'scan                 — найти сигнал и получить код\n'
  'decrypt <код>        — расшифровать сигнал и забрать награду\n'
  'clear                — очистить экран\n'
  'sudo status          — сводка администратора (если есть права)\n'
  + ('inject @username adware|miner|skimmer — игровая атака (ULTRA)\n' if econ.get('os_plan')=='ultra' else '')
  + 'Подсказка: начни с scan. В decrypt используй обратную связь по совпавшим цифрам.')
 elif cmd=='clear':out='__CLEAR__'
 elif cmd=='about':out='Kumar OS — игровая операционная система внутри бота. Исследуй модули, выполняй задания, защищай систему и собирай награды.'
 elif cmd=='whoami':out=f"User ID: {uid}\nPlan: {econ.get('os_plan','free').upper()}\nInstalled apps: {len(econ['os_installed_apps'])}\nRole: {econ.get('os_role','user')}"
 elif cmd=='history':
  rows=econ['os_terminal'].get('history',[])[-10:]
  out='\n'.join(f"{i+1}. {x.get('cmd','')}" for i,x in enumerate(rows)) or 'История пока пуста.'
 elif cmd in ('missions','daily'):
  from kumar_os_missions import snapshot
  data=snapshot(econ)
  out='ЕЖЕДНЕВНЫЕ ЗАДАНИЯ\n'+'\n'.join(f"{'✓' if x['completed'] else '·'} {x['title']}: {x['progress']}/{x['target']} · +{x['reward']} нап." for x in data['items'])+'\nОткрой Центр заданий, чтобы забрать награды.'
 elif cmd=='sysinfo':
  from kumar_os_v4_state import battery_level
  out=f"KUMAR OS 4.1\nBattery: {battery_level(econ):.0f}%\nCPU: {set_cpu_load(econ):.0f}%\nApps: {len(econ['os_installed_apps'])}\nViruses: {len(econ['os_viruses'])}\nPlan: {econ.get('os_plan','free').upper()}" 
 elif cmd=='ping' and len(args)==2:
  target=_resolve_username(app,args[1])
  if not target:out='Request timed out'
  else:
   te=app.get_user_economy(int(target));ensure_v4_fields(te);out='Request timed out' if te['os_modes'].get('stealth') or time.time()-float(te.get('last_active_ts',0) or 0)>300 else 'OS online'
  spend=1
 elif cmd=='audit' and args[1:]==['--me']:
  from kumar_os_audit import list_audit
  out='\n'.join(f"{x['action']} · {time.strftime('%H:%M:%S',time.localtime(x['ts']))}" for x in list_audit(app,limit=10,target_id=uid)) or 'Записей пока нет.'
 elif cmd=='scan':
  cooldowns=econ['os_terminal'].setdefault('cooldowns',{});now=time.time()
  if now-float(cooldowns.get('scan',0))<60:raise ValueError('Повторное сканирование доступно через минуту.')
  cooldowns['scan']=now;spend=5
  code=f'{secrets.randbelow(10000):04d}';econ['os_terminal']['decrypt_code']=code;econ['os_terminal']['decrypt_attempts']=0
  reward=random.randint(50,200)
  from kumar_tx import credit
  credit(econ,reward,reason='Terminal scan reward')
  out=f'Сканирование завершено. Найден тайник: +{reward} напасов. Перехвачен 4-значный сигнал. У тебя 5 попыток: decrypt <код>. После каждой попытки терминал подскажет, сколько цифр на своих местах и сколько есть в коде.';record_event(econ,'terminal_scan')
 elif cmd=='decrypt' and len(args)==2:
  cooldowns=econ['os_terminal'].setdefault('cooldowns',{});now=time.time()
  if now-float(cooldowns.get('decrypt',0))<3:raise ValueError('Подожди несколько секунд перед следующей попыткой.')
  cooldowns['decrypt']=now;spend=3
  if not args[1].isdigit() or len(args[1])!=4:raise ValueError('Нужен четырёхзначный код из 0000–9999.')
  if not econ['os_terminal'].get('decrypt_code'):raise ValueError('Активного сигнала нет. Сначала выполни scan.')
  if args[1]==str(econ['os_terminal'].get('decrypt_code','')):
   from kumar_tx import credit
   credit(econ,500,reason='Terminal decrypt reward');econ['os_terminal'].pop('decrypt_code',None);econ['os_terminal']['decrypt_attempts']=0;out='Шифр взломан. Награда: +500 напасов.';record_event(econ,'terminal_decrypt')
  else:
   from collections import Counter
   secret=str(econ['os_terminal'].get('decrypt_code','0000')).zfill(4);guess=args[1]
   exact=sum(a==b for a,b in zip(secret,guess));common=sum((Counter(secret)&Counter(guess)).values());misplaced=max(0,common-exact)
   econ['os_terminal']['decrypt_attempts']=int(econ['os_terminal'].get('decrypt_attempts',0))+1
   if econ['os_terminal']['decrypt_attempts']>=5:econ['os_terminal'].pop('decrypt_code',None);out='Лимит попыток исчерпан. Запусти scan для нового сигнала.'
   else:out=f'Код неверный. На своих местах: {exact}; верных цифр не на своих местах: {misplaced}. Осталось попыток: {5-int(econ["os_terminal"]["decrypt_attempts"])}.'
 elif cmd=='sudo' and args[1:]==['status']:
  from kumar_os_roles import has_permission,is_system_owner
  if not(is_system_owner(uid) or has_permission(uid,econ,'analytics_view',app)):raise PermissionError('Недостаточно прав.')
  from kumar_os_analytics_v4 import snapshot
  out=str(snapshot(app))
 elif cmd=='sudo' and len(args)>=3 and args[1] in ('freeze','unfreeze'):
  from kumar_os_roles import has_permission,is_system_owner
  if not(is_system_owner(uid) or has_permission(uid,econ,'users_manage',app)):raise PermissionError('Недостаточно прав.')
  name=args[2].lstrip('@').casefold();target_id=_resolve_username(app,name)
  if not target_id:raise ValueError('Пользователь не найден.')
  target=app.get_user_economy(target_id);ensure_v4_fields(target);target['os_frozen']=(args[1]=='freeze');out='OS '+args[1]+': '+name
 elif cmd=='sudo' and len(args)==4 and args[1]=='grant':
  from kumar_os_roles import has_permission,is_system_owner
  if not(is_system_owner(uid) or has_permission(uid,econ,'modules_manage',app)):raise PermissionError('Недостаточно прав.')
  app_id=args[2];name=args[3].lstrip('@').casefold();target_id=_resolve_username(app,name)
  from kumar_os_modules_v4 import APP_CATALOG
  if not target_id or app_id not in APP_CATALOG:raise ValueError('Пользователь или приложение не найдены.')
  target=app.get_user_economy(target_id);ensure_v4_fields(target)
  if app_id not in target['os_installed_apps']:target['os_installed_apps'].append(app_id);target['os_app_order'].append(app_id)
  out='Granted '+app_id+' to '+name
 elif cmd=='inject' and len(args)==3:
  from kumar_os_modules_v4 import APP_CATALOG
  if 'exploit_lab' not in econ.get('os_installed_apps',[]) and 'inject' not in econ.get('os_vault',{}).get('exploits',[]):raise PermissionError('Нужен Exploit Lab или эксплойт в Сейфе.')
  if econ.get('os_plan')!='ultra':raise PermissionError('Inject доступен на ULTRA.')
  username=args[1].lstrip('@').casefold();target_id=_resolve_username(app,username)
  if not target_id:raise ValueError('Игрок не найден по публичному username.')
  if target_id==uid:raise ValueError('Нельзя атаковать собственную OS.')
  cooldowns=econ['os_terminal'].setdefault('cooldowns',{});now=time.time()
  if now-float(cooldowns.get('inject',0))<120:raise ValueError('Эксплойт на перезарядке. Подожди 2 минуты.')
  cooldowns['inject']=now
  target=app.get_user_economy(target_id);ensure_v4_fields(target)
  if target.get('os_frozen'):out='Request blocked: target OS frozen';record_event(target,'attack_blocked',username)
  else:
   from kumar_os_viruses import infect
   try:
    virus=infect(target,args[2],uid);out='Payload delivered: '+virus['type']
   except PermissionError:
    out='Request blocked: Defense Mode';record_event(target,'attack_blocked',username)
  spend=8;record_event(econ,'terminal_inject',args[2]);event_target=target_id
 elif cmd=='sudo' and len(args)>1:raise PermissionError('Админ-команды доступны только через админ-панель.')
 else:raise ValueError('Команда неизвестна или недоступна. Введи help.')
 if spend:spend_battery(econ,spend)
 hist=econ['os_terminal'].setdefault('history',[]);hist.append({'cmd':raw[:300],'ts':time.time()});del hist[:-50];set_cpu_load(econ)
 return {'output':out,'battery':econ['os_battery']['level'],'cpu':econ['os_cpu']['base'],'target_id':event_target}
