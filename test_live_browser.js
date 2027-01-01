/* Real Mini App navigation using isolated, fake Telegram and LIVE responses.
 * No external shares, user records, Telegram operations or money.
 */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const now=Math.floor(Date.now()/1000),cid='cafebabe',token='live_cafebabe_20270108_abcdefghijklmnop';
const invite='https://t.me/KNapasovich_bot?start='+token;
const base={id:123,name:'Тестовый игрок',balance:1234567,authority:2345678,now,role:'user',status:'none',donor_tier:0,title:'Новичок',title_next:'Герой',title_pct:37,title_left:123,free_ts:now-1,pet:{name:'Кот',hunger:12,level:2,bonus:3},quest:{desc:'Доставь коробки',progress:2,target:5,reward_napas:1000},badges:[],garage:[],kebabs:10,reputation:2,unread_notifications:0,privacy:{},items:[],shop:[],ledger:[],titles:[[0,'Новичок']],zamut:{chance:50,wait:3,ready_ts:0,authority:2,reward_min:60,reward_max:100},notify_prefs:{},gold_rain:null};
const row={id:cid,name:'Тестовый квартал',emoji:'🏴',member_count:2,score:12,week_score:3,level:2,rank:1,tracks:{build:1,trade:1,community:1}};
const team={...row,treasury:777,clan_level:4,today:{score:2,participants:2,roles:{architect:1,merchant:1,organizer:0},choices:{build:1,trade:1,community:0}},history:[{day:'2026-12-31',winner:'trade',score:2,participants:2}],roster:[{name:'Тестовый игрок',me:true,role:'boss',participated:false},{name:'Друг',role:'deputy',participated:true}],invite};
const roles=[{id:'architect',label:'Строитель',description:'Подготовь проект.',contract:{title:'Подготовить площадку',count:3,cards:[{id:'3',label:'Начать работы'},{id:'4',label:'Заказать вывеску'},{id:'2',label:'Разметить план'},{id:'1',label:'Осмотреть площадку'}]}},{id:'merchant',label:'Предприниматель',description:'Открой бизнес.',contract:{title:'План',count:3,cards:[{id:'1',label:'Первый'},{id:'2',label:'Второй'},{id:'3',label:'Третий'},{id:'4',label:'Лишний'}]}},{id:'organizer',label:'Организатор',description:'Собери идеи.',contract:{title:'План',count:3,cards:[{id:'1',label:'Первый'},{id:'2',label:'Второй'},{id:'3',label:'Третий'},{id:'4',label:'Лишний'}]}}];
const chapter={day:'2027-01-01',number:1,arc:'Новая эпоха',title:'Пустырь у старого рынка',source:'ai',scene:'Кумар собирает жителей. Ваша команда решит, какой новый проект появится в районе.',roles,choices:[{id:'build',label:'Мастерская',track:'Инфраструктура'},{id:'trade',label:'Новый рынок',track:'Бизнес'},{id:'community',label:'Культурный центр',track:'Сообщество'}]};
const donClan={id:'npc-don',name:'Бригада Дона',emoji:'👑',member_count:3,ai:true,badge:{emoji:'👑',tone:'gold',name:'Бригада Дона'},description:'Виртуальная команда'};
const cityFixture={don:{name:'Дон Кумар',ai:true,clan:donClan,wallet:5500,decisions:1,controlled:0,owned:0,next_at:now+2700,history:[{action:'start',source:'ai',text:'Дон открыл операцию за район.',at:now}],members:[{name:'Дон Кумар',role:'boss',ai:true}]},buildings:[{id:'restaurant',name:'Ресторан',emoji:'🍽️',category:'commercial',tier:'medium',x:460,y:620,level:1,status:'active',claimable:true,control:{clan:row,kind:'owned',mine:true,locked_until:0},base:true,shield_until:0,operation:null}],city_level:4,city_name:'KUMAR LIVE',npcs:[],today:'2027-01-01',now,battle_seconds:21600,max_control:3,max_owned:2,roles:[],daily_done:false,supports_left:3,ranks:[{...row,controlled:1,owned:1,influence:5,wins:1},{...donClan,controlled:0,owned:0,influence:0,wins:0}],history:[],briefing:{title:'Город',scene:'Сигналы на карте.',source:'script'}};
const legacy={clan:{id:cid,name:row.name,level:4,balance:777,owner_id:123,members:[{id:123,name:'Тестовый игрок',role:'boss',contribution:20},{id:456,name:'Друг',role:'deputy',contribution:2}],tasks:[]},roles:{boss:'Босс',deputy:'Заместитель'},wars:[],players:[],pet:{},clan_tasks:{}};
(async()=>{
 const browser=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 async function scenario(width,fromInvite){
  const page=await browser.newPage({viewport:{width,height:820},isMobile:true,hasTouch:true,deviceScaleFactor:1,acceptDownloads:true});
  const errors=[],calls=[];let inTeam=!fromInvite,done=false;
  page.on('pageerror',e=>errors.push(String(e)));
  const state=()=>({chapter,ends_at:now+3600,week_ends_at:now+86400,city_buildings:4,team:inTeam?{...team,roster:team.roster.map(u=>u.me?{...u,participated:done}:u)}:null,personal:{days:done?1:0,streak:done?1:0,today:done,role:done?'architect':null,track:done?'build':null},branch:null,map:[row],last_week:[],invite:!inTeam&&fromInvite?row:null});
  await page.route('**/*',async r=>{
   const u=new URL(r.request().url());
   if(u.hostname==='telegram.org')return r.fulfill({contentType:'text/javascript',body:"window.Telegram={WebApp:{initData:'fixture',ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},onEvent(){},openTelegramLink(url){window.__shared=url},HapticFeedback:{notificationOccurred(){},impactOccurred(){}}}}"});
   if(u.hostname!=='test.kumar')return r.abort();
   if(u.pathname==='/app')return r.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'kumar_app.html'))});
   if(u.pathname==='/warehouse.js'||u.pathname==='/city_map.js'||u.pathname==='/live_city.js')return r.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(__dirname,u.pathname==='/warehouse.js'?'kumar_warehouse.js':u.pathname==='/city_map.js'?'kumar_city_map.js':'kumar_live_city.js'))});
   if(u.pathname==='/launcher-photo')return r.fulfill({contentType:'image/png',body:fs.readFileSync(path.join(__dirname,'kumar_launcher_hero.png'))});
   const body=r.request().postDataJSON()||{};calls.push([u.pathname,body]);let result={ok:true};
   if(u.pathname==='/api/me')result.me={...base,clan:inTeam?{id:cid,name:row.name}:null};
   else if(u.pathname==='/api/live'){
    if(body._view){if(fromInvite&&!inTeam)assert.equal(body.token,token);}
    else if(body.action==='join'){assert.equal(body.token,token);assert.equal(body.confirm,true);inTeam=true;}
    else if(body.action==='contribute'){assert.equal(body.confirm,true);assert.equal(body.clan_id,cid);assert.equal(body.day,chapter.day);assert.equal(body.role,'architect');assert.equal(body.track,'build');if(JSON.stringify(body.steps)!==JSON.stringify(['1','2','3']))return r.fulfill({contentType:'application/json',status:400,body:JSON.stringify({ok:false,msg:'Порядок действий неверный. Попробуй ещё раз.'})});done=true;}
    result.live=state();
   }else if(u.pathname==='/api/live_city')result.city={...cityFixture,team:inTeam?{...row,officer:true,base:{site:'restaurant'},control_count:1,owned_count:1,starts_left:2}:null};
   else if(u.pathname==='/api/clans')result.clans=[{id:cid,name:row.name,members:2}];
   else if(u.pathname==='/api/gameplay')result={ok:true,...legacy};
   else if(u.pathname==='/api/rating')result={ok:true,top:[{id:456,name:'Активный игрок',avatar:'👤',title:'Герой',authority:9000,kebabs:10,badges:[],miniapp_seen_ts:now-600},{id:457,name:'Скрытая активность',avatar:'👤',title:'Игрок',authority:8000,kebabs:1,badges:[]}],total:2,rank:null};
   else if(u.pathname==='/api/music')result={ok:true,tracks:[]};
   return r.fulfill({contentType:'application/json',body:JSON.stringify(result)});
  });
  await page.goto('https://test.kumar/app'+(fromInvite?'?live_invite='+token:''));
  await page.getByRole('button',{name:/Войти в Кумар/}).click();
  if(fromInvite){
   await page.getByRole('heading',{name:row.emoji+' '+row.name}).waitFor();
   assert.equal(calls.filter(([p,b])=>p==='/api/live'&&b.action==='join').length,0);
   await page.locator('[data-live-action="join"]').click();
   await page.getByRole('heading',{name:row.name,exact:true}).waitFor();
   assert.equal(calls.filter(([p,b])=>p==='/api/live'&&b.action==='join').length,1);
   await page.locator('.live-nav [data-live-panel="map"]').click();
  }else{
   await page.locator('.live-teaser').click();
  }
  await page.locator('#city-map canvas').waitFor();
  assert.equal(await page.locator('#tabs [aria-current="page"]').getAttribute('data-tab'),'district');
  assert.equal(await page.getByText('Открыть основной Кумаргород',{exact:false}).count(),0);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.locator('.tc-don-link').tap();
  await page.getByText('Виртуальный аккаунт · без недельных призов',{exact:true}).waitFor();
  await page.getByText('Дон открыл операцию за район.',{exact:true}).waitFor();
  await page.locator('[data-tc-close]').tap();
  await page.locator('[data-live-panel="rank"]').click();
  await page.getByRole('heading',{name:'Самые сильные бригады'}).waitFor();
  await page.locator('.tc-ai-rank').tap();
  await page.getByText('АВТОНОМНЫЙ ИИ-ИГРОК',{exact:true}).waitFor();
  await page.locator('[data-tc-close]').tap();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.locator('[data-live-panel="hq"]').click();
  await page.locator('[data-tc-action="hq-detail"][data-detail="territory"]').tap();
  await page.getByText('Территория бригады',{exact:true}).waitFor();
  await page.locator('[data-tc-close]').tap();
  await page.locator('[data-tc-action="hq-detail"][data-detail="roster"]').tap();
  assert.equal(await page.locator('.live-roster-row').count(),2);
  await page.locator('[data-tc-close]').tap();
  if(width===390)await page.screenshot({path:'/tmp/kumar-live-hq.png',fullPage:true});
  await page.locator('[data-tc-action="hq-detail"][data-detail="share"]').tap();
  await page.locator('[data-live-action="share"]').click();
  assert.equal(new URL(await page.evaluate(()=>window.__shared)).searchParams.get('url'),invite);
  // The actual in-app PNG download is created only on the explicit click.
  const download=page.waitForEvent('download');
  await page.locator('[data-live-action="card"]').click();
  assert.equal((await download).suggestedFilename(),'kumar-live.png');
  await page.locator('[data-tc-close]').tap();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.locator('[data-live-manage]').click();
  await page.getByRole('heading',{name:'Состав и должности'}).waitFor();
  assert.equal(await page.locator('.tc-manage-member').count(),2);
  await page.locator('[data-tc-action="manage"][data-section="treasury"]').click();
  await page.locator('#tc-donation').waitFor();
  await page.locator('[data-tc-close]').click();
  await page.locator('#top [data-open-ranking]').click();
  await page.getByText('Топ авторитетов').waitFor();
  assert.equal(await page.locator('.miniapp-seen').count(),1);
  assert.ok((await page.locator('.miniapp-seen').textContent()).includes('Mini App:'));
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('PASS LIVE browser '+width+'px '+(fromInvite?'invite':'regular'));
 }
 try{await scenario(320,false);await scenario(390,true);await scenario(768,false)}finally{await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)});
