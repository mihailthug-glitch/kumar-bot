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
   if(u.pathname==='/warehouse.js'||u.pathname==='/city_map.js')return r.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(__dirname,u.pathname==='/warehouse.js'?'kumar_warehouse.js':'kumar_city_map.js'))});
   if(u.pathname==='/launcher-photo')return r.fulfill({contentType:'image/png',body:fs.readFileSync(path.join(__dirname,'kumar_launcher_hero.png'))});
   const body=r.request().postDataJSON()||{};calls.push([u.pathname,body]);let result={ok:true};
   if(u.pathname==='/api/me')result.me={...base,clan:inTeam?{id:cid,name:row.name}:null};
   else if(u.pathname==='/api/live'){
    if(body._view){if(fromInvite&&!inTeam)assert.equal(body.token,token);}
    else if(body.action==='join'){assert.equal(body.token,token);assert.equal(body.confirm,true);inTeam=true;}
    else if(body.action==='contribute'){assert.equal(body.confirm,true);assert.equal(body.clan_id,cid);assert.equal(body.day,chapter.day);assert.equal(body.role,'architect');assert.equal(body.track,'build');if(JSON.stringify(body.steps)!==JSON.stringify(['1','2','3']))return r.fulfill({contentType:'application/json',status:400,body:JSON.stringify({ok:false,msg:'Порядок действий неверный. Попробуй ещё раз.'})});done=true;}
    result.live=state();
   }else if(u.pathname==='/api/clans')result.clans=[{id:cid,name:row.name,members:2}];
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
   await page.locator('[data-live-panel="chapter"]').click();
  }else{
   await page.locator('.live-teaser').click();
  }
  await page.getByRole('heading',{name:chapter.title}).waitFor();
  if(width===390)await page.screenshot({path:'/tmp/kumar-live-chapter.png',fullPage:true});
  assert.equal(await page.locator('#tabs [aria-current="page"]').getAttribute('data-tab'),'district');
  assert.equal(await page.locator('[data-live-action="contribute"]').isDisabled(),true);
  await page.locator('[data-live-role="architect"]').click();
  await page.locator('[data-live-track="build"]').click();
  for(const id of ['3','2','1'])await page.locator('[data-live-step="'+id+'"]').click();
  await page.locator('[data-live-action="contribute"]').click();
  await page.getByText('Порядок действий неверный. Попробуй ещё раз.').waitFor();
  await page.getByText('Выбрано 0/3').waitFor();
  for(const id of ['1','2','3'])await page.locator('[data-live-step="'+id+'"]').click();
  await page.locator('[data-live-action="contribute"]').click();
  await page.getByText('Твой выбор засчитан.',{exact:false}).waitFor();
  assert.equal(calls.filter(([p,b])=>p==='/api/live'&&b.action==='contribute').length,2);
  assert.equal(await page.locator('[data-live-role="architect"]').isDisabled(),true);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.locator('[data-live-panel="map"]').click();
  await page.getByRole('heading',{name:'Карта районов'}).waitFor();
  assert.equal(await page.locator('.live-map-tile.mine').count(),1);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.locator('[data-live-panel="hq"]').click();
  await page.getByRole('heading',{name:'Как развивается район'}).waitFor();
  assert.equal(await page.locator('.live-roster-row').count(),2);
  if(width===390)await page.screenshot({path:'/tmp/kumar-live-hq.png',fullPage:true});
  await page.locator('[data-live-action="share"]').click();
  assert.equal(new URL(await page.evaluate(()=>window.__shared)).searchParams.get('url'),invite);
  // The actual in-app PNG download is created only on the explicit click.
  const download=page.waitForEvent('download');
  await page.locator('[data-live-action="card"]').click();
  assert.equal((await download).suggestedFilename(),'kumar-live.png');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.locator('[data-live-manage]').click();
  await page.getByText('Казна, состав и прежние механики сохранены.').waitFor();
  await page.locator('[data-clan-tab="members"]').click();
  await page.getByRole('heading',{name:'Состав и должности'}).waitFor();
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
