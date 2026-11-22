"""Allow-listed game terminal. Never executes shell, Python, SQL or filesystem commands."""
import shlex,time,hashlib,secrets,random
from kumar_os_v4_state import ensure_v4_fields,spend_battery,set_cpu_load,record_event,battery_level,check_daily_limit,consume_daily_limit
from kumar_os_access_v4 import require_operational
def _resolve_username(app, username):
    wanted=str(username).lstrip('@').casefold()
    for key, profile in (app.get_global_data().get('economy') or {}).items():
        if str(key).isdigit() and isinstance(profile,dict):
            actual=str(profile.get('username') or profile.get('telegram_username') or profile.get('tg_username') or profile.get('os_username') or '').lstrip('@').casefold()
            if actual and actual==wanted:return int(key)
    return None

FUN_COMMANDS={'fortune','dice','coin','8ball','rps','joke','neofetch','top','echo','man'}
FORTUNES=[
 'Сегодня лучше не ставить всё на один код. Сначала scan.',
 'Батарея любит тишину. Не спеши с атаками.',
 'Кто рано встаёт, тот первым находит сигнал.',
 'Звёзды советуют проверить Сейф. Ты кое-что забыл там.',
 'Твой главный враг сегодня — вирус в фоне. Запусти защиту.',
 'День подходит для ежедневных заданий. Они ждут.',
 'Удача улыбнётся тем, кто вводит help и читает подсказки.',
 'Не рискуй напасами там, где можно просто подождать.',
 'Тебя ждёт неожиданная награда. Возможно, это пятисотка из decrypt.',
 'Сегодня OS работает ровно так, как ты её настроил.',
]
JOKES=[
 'Почему компьютер простудился? Он подхватил вирус.',
 'Программист ушёл из дома без пароля — вернулся, а дом уже в облаке.',
 'Двоичная система: есть 10 типов людей — те, кто понимает её, и те, кто нет.',
 'Что сказал терминал на вечеринке? «Я тебя не понимаю, введи help».',
 'Батарея 1%: «Ну вот, опять я один на один с вашими вкладками».',
 'Почему Defender такой спокойный? Потому что у него всё под контролем.',
]
EIGHT_BALL=['Бесспорно.','Да.','Скорее да, чем нет.','Пока не ясно, спроси позже.','Лучше не сейчас.','Нет.','Даже не думай.','Звёзды говорят: да.']
MAN={
 'help':'help — полная справка по командам, сгруппированная по разделам.',
 'about':'about — что такое Kumar OS.',
 'whoami':'whoami — твой ID, тариф и число приложений.',
 'sysinfo':'sysinfo — батарея, процессор, приложения и угрозы.',
 'neofetch':'neofetch — карточка системы с батареей и тарифом. Бесплатно.',
 'top':'top — какие процессы сейчас нагружают систему. Бесплатно.',
 'history':'history — последние 10 введённых команд.',
 'missions':'missions — ежедневные задания и прогресс. Награды забираются в Центре заданий.',
 'scan':'scan — ищет сигнал с 4-значным кодом и даёт небольшую награду. Тратит 5% батареи. Не чаще раза в минуту.',
 'decrypt':'decrypt <код> — пробует код из сигнала, например decrypt 1234. За взлом 500 напасов. 5 попыток.',
 'dice':'dice [граней] — бросок кубика, по умолчанию 6. Например: dice 20. Бесплатно.',
 'coin':'coin — подбрасывает монетку. Бесплатно.',
 '8ball':'8ball <вопрос> — шар судьбы отвечает на вопрос. Например: 8ball идти ли спать. Бесплатно.',
 'rps':'rps <камень|ножницы|бумага> — игра с компьютером. Бесплатно.',
 'fortune':'fortune — предсказание дня. Одно и то же весь день, каждый день новое. Бесплатно.',
 'joke':'joke — случайная шутка. Бесплатно.',
 'echo':'echo <текст> — повторяет текст. Полезно для проверки.',
 'man':'man <команда> — объясняет любую команду.',
 'clear':'clear — очищает экран терминала.',
 'ping':'ping @ник — проверяет, онлайн ли OS другого игрока. Тратит 1% батареи.',
 'audit':'audit --me — последние 10 событий безопасности твоей OS.',
 'inject':'inject @ник adware|miner|skimmer — игровая атака. Только ULTRA, нужен Exploit Lab. Перезарядка 2 минуты.',
 'sudo':'sudo — админ-команды. Доступны только тем, у кого есть права.',
}

def _fun(cmd,args,uid,econ):
 """Free mini-games and utilities. They never change balance and cost no battery."""
 if cmd=='fortune':
  idx=int(hashlib.sha256(f"{uid}:{time.strftime('%Y-%m-%d')}".encode()).hexdigest(),16)%len(FORTUNES)
  return '🔮 Предсказание на сегодня:\n'+FORTUNES[idx]
 if cmd=='dice':
  sides=6
  if len(args)>=2:
   if not args[1].isdigit() or not 2<=int(args[1])<=1000:raise ValueError('Укажи число граней от 2 до 1000, например: dice 20')
   sides=int(args[1])
  return f'🎲 Кубик d{sides}: выпало {random.randint(1,sides)}'
 if cmd=='coin':return '🪙 '+random.choice(['Орёл','Решка'])
 if cmd=='8ball':
  if len(args)<2:raise ValueError('Задай вопрос: 8ball идти ли спать')
  return '🎱 '+random.choice(EIGHT_BALL)
 if cmd=='rps':
  names={'rock':'камень','scissors':'ножницы','paper':'бумага'}
  aliases={'камень':'rock','rock':'rock','ножницы':'scissors','scissors':'scissors','бумага':'paper','paper':'paper'}
  if len(args)<2 or args[1].lower() not in aliases:raise ValueError('Выбери: rps камень | ножницы | бумага')
  you=aliases[args[1].lower()];me=random.choice(list(names))
  beats={'rock':'scissors','scissors':'paper','paper':'rock'}
  result='Ничья!' if you==me else ('Ты победил!' if beats[you]==me else 'Я победил!')
  return f'Ты: {names[you]} · Я: {names[me]}\n{result}'
 if cmd=='joke':return '😂 '+random.choice(JOKES)
 if cmd=='echo':return ' '.join(args[1:])[:300]
 if cmd=='man':
  if len(args)<2:raise ValueError('Напиши команду, например: man scan')
  key=args[1].lower()
  if key not in MAN:raise ValueError(f'Справки для «{key}» нет. Введи help.')
  return MAN[key]
 if cmd=='neofetch':
  bat=battery_level(econ);cpu=set_cpu_load(econ);plan=econ.get('os_plan','free').upper()
  filled=max(0,min(10,round(bat/10)))
  return ('  ╔════════════════════╗\n  ║   KUMAR OS 4.1     ║\n  ╚════════════════════╝\n\n'
   f'Игрок     ID {uid}\n'
   f'Тариф     {plan}\n'
   f'Батарея   {bat:.0f}% [{"█"*filled}{"░"*(10-filled)}]\n'
   f'Процессор {cpu:.0f}%\n'
   f'Приложения {len(econ.get("os_installed_apps",[]))}\n'
   f'Угрозы    {len(econ.get("os_viruses",[]))}')
 if cmd=='top':
  cpu=set_cpu_load(econ)
  rows=[('kumar_os',max(0.5,round(cpu*0.4,1))),('terminal',0.3)]
  if econ['os_modes'].get('defense'):rows.append(('defender',15.0))
  if any(isinstance(v,dict) and v.get('type')=='miner' for v in econ.get('os_viruses',[])):rows.append(('miner.exe',30.0))
  rows.sort(key=lambda r:-r[1])
  return 'PID  ПРОЦЕСС      CPU\n'+'\n'.join(f'{i+100:<4} {name:<12} {load:>5}%' for i,(name,load) in enumerate(rows))
 raise ValueError('Команда неизвестна. Введи help.')

def execute(app,uid,raw):
 if not isinstance(raw,str) or len(raw)>300:raise ValueError('Команда слишком длинная.')
 econ=app.get_user_economy(uid);ensure_v4_fields(econ);require_operational(econ,battery=1)
 try:args=shlex.split(raw)
 except ValueError:raise ValueError('Проверь кавычки в команде.')
 if not args:return {'output':''}
 cmd=args[0].lower();out='';spend=0;event_target=None
 if cmd=='help':out=(
  'KUMAR TERMINAL · СПРАВКА\n'
  'Введи команду и нажми Enter. Подробно о любой команде: man <команда>\n\n'
  'ИНФО\n'
  '  help            — эта справка\n'
  '  whoami          — твой профиль и тариф\n'
  '  sysinfo         — батарея, процессор, приложения\n'
  '  neofetch        — карточка системы\n'
  '  top             — что сейчас грузит систему\n'
  '  about           — что такое Kumar OS\n'
  '  history         — последние команды\n\n'
  'ЗАДАНИЯ И ВЗЛОМ\n'
  '  missions        — ежедневные задания\n'
  '  scan            — найти сигнал и получить награду\n'
  '  decrypt <код>   — взломать 4-значный код\n\n'
  'МИНИ-ИГРЫ (бесплатно, батарея не тратится)\n'
  '  dice [граней]   — кубик, например dice 20\n'
  '  coin            — монетка\n'
  '  8ball <вопрос>  — шар судьбы\n'
  '  rps <выбор>     — камень-ножницы-бумага\n'
  '  fortune         — предсказание дня\n'
  '  joke            — шутка\n\n'
  'ПРОЧЕЕ\n'
  '  man <команда>   — объяснение команды\n'
  '  echo <текст>    — повторить текст\n'
  '  ping @ник       — проверить OS игрока\n'
  '  audit --me      — журнал безопасности\n'
  '  clear           — очистить экран\n'
  + '  inject @ник <тип> — игровая атака (FREE: 2 в день)\n'
  + '\nСовет: начни с scan, а для взлома используй подсказки после каждой попытки.')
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
  check_daily_limit(econ,'exploit_lab')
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
  spend=8;consume_daily_limit(econ,'exploit_lab');record_event(econ,'terminal_inject',args[2]);event_target=target_id
 elif cmd in FUN_COMMANDS:out=_fun(cmd,args,uid,econ)
 elif cmd=='sudo' and len(args)>1:raise PermissionError('Админ-команды доступны только через админ-панель.')
 else:raise ValueError('Команда неизвестна или недоступна. Введи help.')
 if spend:spend_battery(econ,spend)
 hist=econ['os_terminal'].setdefault('history',[]);hist.append({'cmd':raw[:300],'ts':time.time()});del hist[:-50];set_cpu_load(econ)
 return {'output':out,'battery':econ['os_battery']['level'],'cpu':econ['os_cpu']['base'],'target_id':event_target}


def list_targets(app, uid, limit=60):
    """Players who can be targeted by username. Only public usernames are listed; guests and decoy profiles are hidden."""
    rows = []
    for key, profile in (app.get_global_data().get('economy') or {}).items():
        if not str(key).isdigit() or not isinstance(profile, dict) or int(key) == uid:
            continue
        if profile.get('os_decoy_active') or profile.get('os_role') == 'guest':
            continue
        username = str(profile.get('os_username') or profile.get('username') or profile.get('telegram_username') or profile.get('tg_username') or '').lstrip('@')
        if not username:
            continue
        rows.append({'username': username, 'name': str(profile.get('nickname') or username)[:32],
                     'plan': str(profile.get('os_plan', 'free')).upper(), 'frozen': bool(profile.get('os_frozen'))})
    rows.sort(key=lambda r: r['name'].casefold())
    return rows[:limit]
