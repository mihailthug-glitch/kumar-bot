/* Browser regression for the real HTML entry point, using only fake Telegram/API data.
 * Run: npm install --no-save playwright && npx playwright install chromium
 * Then: node test_kumar_miniapp2_browser.js (or set CHROMIUM_PATH).
 */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const root=__dirname;
const now=Math.floor(Date.now()/1000);
const base={id:123,name:'Тестовый игрок',username:'tester',balance:1234567,authority:2345678,now,role:'user',status:'none',donor_tier:4,title:'Легенда района',title_next:'Герой',title_pct:37,title_left:123,free_ts:now-1,pet:{name:'Кот',hunger:12,level:2,bonus:3},quest:{desc:'Доставь коробки',progress:2,target:5,reward_napas:1000},badges:['🚲'],garage:[],kebabs:10,reputation:2,unread_notifications:2,privacy:{},items:[],shop:[],ledger:[{reason:'Тест',money:12,authority:0,ts:now,balance:1234567}],titles:[[0,'Новичок']],zamut:{chance:50,wait:3,ready_ts:0,authority:2,reward_min:60,reward_max:100},notify_prefs:{},gold_rain:null};
// Compare actual CSS boxes: no sideways panning, equal outer gutters,
// equal wallet columns, and neither a large total nor the collapsed holiday
// card may push the content beyond its column.
async function assertHomeAlignment(page,label){
 const g=await page.evaluate(()=>{
  const rect=sel=>{const el=document.querySelector(sel),r=el.getBoundingClientRect();return {left:r.left,right:r.right,width:r.width,top:r.top,bottom:r.bottom}};
  const cells=[...document.querySelectorAll('.k2-balances .chip')].map(e=>{const r=e.getBoundingClientRect();const b=e.querySelector('b');return {left:r.left,right:r.right,width:r.width,overflow:b.scrollWidth>b.clientWidth+1}});
  return {viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,bodyWidth:document.body.scrollWidth,view:rect('#view'),line:rect('.k2-topline'),wallet:rect('.k2-balances'),profile:rect('.k2-welcome'),holiday:document.querySelector('.ny-first-screen,.ny-reopen')?rect('.ny-first-screen,.ny-reopen'):null,cells};
 });
 const near=(a,b,msg)=>assert.ok(Math.abs(a-b)<=1.5,label+' '+msg+': '+JSON.stringify(g));
 assert.ok(g.documentWidth<=g.viewport+1&&g.bodyWidth<=g.viewport+1,label+' horizontal overflow '+JSON.stringify(g));
 near(g.view.left,g.viewport-g.view.right,'equal outer gutters');
 for(const [name,r] of Object.entries({header:g.line,wallet:g.wallet,profile:g.profile,...(g.holiday?{holiday:g.holiday}:{})})){
  near(r.left,g.view.left,name+' left');near(r.right,g.view.right,name+' right');
 }
 near(g.cells[0].width,g.cells[1].width,'equal balance widths');
 near(g.cells[0].left,g.view.left,'balance left');
 near(g.cells[1].right,g.view.right,'authority right');
 assert.ok(g.cells.every(c=>!c.overflow),label+' balance text overflow '+JSON.stringify(g));
}
(async()=>{
 const browser=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 async function scenario(width,admin=false,holiday=false){
  const page=await browser.newPage({viewport:{width,height:820},isMobile:true,hasTouch:true,deviceScaleFactor:1});
  const errors=[],calls=[],external3d=[];let releaseOwnProfile;const ownProfileGate=new Promise(resolve=>{releaseOwnProfile=resolve});let me={...base,is_owner:admin,role:admin?'owner':'user'};if(holiday)me={...me,ultra:true,limited_title:'🎄Легенда 2026',newyear:{start:now-60,end:now+3600,active:true,gift:true,ultra_until:now+2592000,spoons:0,ready_at:0,spoon_limit:10,seconds:10,reward:1000}};
  page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/*',async r=>{
   const u=new URL(r.request().url());
   if(u.hostname==='telegram.org')return r.fulfill({contentType:'text/javascript',body:`window.Telegram={WebApp:{initData:'fixture',ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},onEvent(){},HapticFeedback:{notificationOccurred(){},impactOccurred(){}}}}`});
   if(u.hostname!=='test.kumar'){if(u.pathname.includes('three.min.js'))external3d.push(u.href);return r.abort()}
   if(u.pathname==='/app')return r.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(root,'kumar_app.html'))});
   if(u.pathname==='/warehouse.js'||u.pathname==='/city_map.js'||u.pathname==='/live_city.js')return r.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(root,u.pathname==='/warehouse.js'?'kumar_warehouse.js':u.pathname==='/city_map.js'?'kumar_city_map.js':'kumar_live_city.js'))});
   if(u.pathname==='/launcher-photo')return r.fulfill({contentType:'image/png',body:fs.readFileSync(path.join(root,'kumar_launcher_hero.png'))});
   const body=r.request().postDataJSON()||{};calls.push([u.pathname,body]);
   let result={ok:true};
   if(u.pathname==='/api/me')result.me=me;
   else if(u.pathname==='/api/profile'){
    if(body.avatar||body.remove_avatar){
      const photo=body.remove_avatar?null:{mime:'image/jpeg',data:body.avatar};
      me={...me,identity:{...(me.identity||{}),avatar_photo:photo}};
      return r.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,profile:{id:123,name:me.name,avatar_photo:photo},me})});
    }
    assert.equal(body._view,true);const id=String(body.target);if(id==='123')await ownProfileGate;result.profile=id==='777'?{id:777,hidden:true,name:'Скрытый профиль'}:{id:Number(id),name:id==='123'?me.name:'Другая персона',avatar:'👤',title:'Игрок',authority:24,reputation:3,donor_tier:id==='123'?4:0};
   }else if(u.pathname==='/api/search'){
    assert.equal(body._view,true);result.players=[{id:777,name:'Скрытый профиль',avatar:'🔒',title:'Игрок'},{id:456,name:'Другая персона',avatar:'👤',title:'Игрок'}];result.mode='search';
   }else if(u.pathname==='/api/newyear'){if(body.action==='start')me={...me,newyear:{...me.newyear,ready_at:me.now+1}};else if(body.action==='claim')me={...me,balance:me.balance+1000,newyear:{...me.newyear,spoons:me.newyear.spoons+1,ready_at:0}};else if(body.action==='present')me={...me,balance:me.balance+2500,newyear:{...me.newyear,present:{kind:'napas',amount:2500,label:'+2 500 напасов'}}};result={ok:true,me,newyear:me.newyear,msg:'Подарок'};}
   else if(u.pathname==='/api/free'){me={...me,now:now+1,free_ts:now+86400,balance:me.balance+10000};result={ok:true,me,msg:'Подгон получен'}}
   else if(u.pathname==='/api/notifications')result={ok:true,items:[],unread:0,prefs:{}};
   else if(u.pathname==='/api/warehouse')result={ok:true,warehouse:{level:1,balance:1234567,shift_active:false,message:'Склад готов'}};
   else if(u.pathname==='/api/rating')result={ok:true,top:[],total:0,rank:null};
   else if(u.pathname==='/api/music')result={ok:true,tracks:[]};
   else if(u.pathname==='/api/os') result=holiday?{ok:true,os:{plan:'ultra',plan_label:'KUMAR ULTRA',name:'Тестовый игрок',role:'user',balance:me.balance,ultra_agent_enabled:false,v4:{battery:100,cpu:5,apps:[{id:'settings',name:'Настройки',icon:'⚙️'},{id:'mission_hub',name:'Центр заданий',icon:'🎯'},{id:'cyber_arena',name:'Кибер-арена',icon:'🧩'},{id:'game_tools',name:'Игровые утилиты',icon:'🎮'},{id:'terminal',name:'Терминал',icon:'⌨️'},{id:'app_store',name:'App Store',icon:'🛍️'}],installed_apps:['settings','mission_hub','cyber_arena','game_tools','terminal','app_store'],missions:{completed:0,total:3,items:[{id:'fixture',title:'Тестовый контракт',reward:100,description:'Проверка',progress:0,target:1}]},viruses:[],modes:{},theme:'aurora_ultra',battery_cap:100}}}:{ok:false,msg:'Тест: OS недоступна'};
   else if(u.pathname==='/api/ultra_agent'){
    if(body.action==='enable'||body.action==='disable')return r.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,access:{enabled:body.action==='enable'}})});
    const state=body.action==='plan'?'review':body.action==='execute'?'done':'cancelled';
    if(body.action==='execute')assert.equal(body.confirm,true);
    result={ok:true,agent:{plan_id:'fake-plan-token',state,steps:[{action:'save_note',label:'Сохранить в Избранное',target:'Избранное',text:'Тестовая заметка'}],results:state==='done'?[{index:0,status:'done',msg:'Подтверждено Telegram.'}]:[]}};
   }
   else if(u.pathname==='/api/donate')result={ok:true,my:{},top:[]};
   return r.fulfill({contentType:'application/json',body:JSON.stringify(result)});
  });
  await page.goto('https://test.kumar/app');
  await page.getByRole('button',{name:/Войти в Кумар/}).waitFor();
  assert.equal(await page.locator('#app').getAttribute('data-kumar-build'),'2.0');
  if(width===390&&!admin)await page.screenshot({path:'/tmp/k2-gate.png',fullPage:true});
  await page.getByRole('button',{name:/Войти в Кумар/}).click();
  await page.getByText('Ежедневный подгон').waitFor();
  const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
  assert.equal(overflow,false,'horizontal overflow on home '+width);
  await assertHomeAlignment(page,'home '+width);
  if(width===390&&!admin&&!holiday){
   // Same personal avatar storage from Home and My Profile; explicit confirmation.
   await page.locator('[data-avatar-edit]').tap();
   await page.locator('#quick-avatar-file').setInputFiles({name:'fixture.png',mimeType:'image/png',buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZsAAAAASUVORK5CYII=','base64')});
   assert.equal(calls.filter(([p,b])=>p==='/api/profile'&&b.avatar).length,0);
   await page.locator('[data-avatar-save]').click();
   await page.locator('.k2-welcome [data-avatar-edit] img').waitFor();
   assert.equal(calls.filter(([p,b])=>p==='/api/profile'&&b.avatar).length,1);
   await page.locator('[data-avatar-edit]').tap();
   await page.locator('[data-avatar-remove]').click();
   await page.locator('#sheet').waitFor({state:'hidden'});
   assert.equal(await page.locator('.k2-welcome [data-avatar-edit] img').count(),0);
  }
  assert.equal(await page.locator('#tabs button').count(),5);
  assert.equal(await page.locator('#tabs [aria-current="page"]').count(),1);
  if(holiday){
   assert.equal(await page.locator('html').evaluate(el=>el.classList.contains('ny-active')),true);
   // Real home starts with the seasonal panel collapsed to save space.
   await page.locator('[data-ny-collapse="0"]').click();
   await page.getByText('Новый год на районе!').waitFor();
   await page.locator('[data-ny-collapse="1"]').click();
   await page.locator('[data-ny-collapse="0"]').waitFor();
   await assertHomeAlignment(page,'collapsed holiday '+width);
   assert.equal(await page.locator('.ny-first-screen').count(),0);
   assert.equal(calls.filter(([p])=>p==='/api/newyear').length,0);
   await page.reload();
   await page.getByRole('button',{name:/Войти в Кумар/}).click();
   await page.locator('[data-ny-collapse="0"]').click();
   await page.getByText('Новый год на районе!').waitFor();
   await page.getByText('🎄Легенда 2026',{exact:true}).first().waitFor();
   await page.locator('.ny-tree-hit').click();
   await page.getByText('Подарок открыт',{exact:true}).waitFor();
   assert.equal(await page.locator('[data-ny-present]').isDisabled(),true);
   await page.locator('[data-ny-open]').click();
   await page.getByRole('heading',{name:'Оливье от Дона'}).waitFor();
   await page.locator('[data-ny-play="start"]').click();
   await page.getByText('1/10 ложек сегодня').waitFor({timeout:15000});
   assert.equal(calls.filter(([p,b])=>p==='/api/newyear'&&b.action==='claim').length,1);
   await page.locator('[data-move-game=""]').click();
   assert.equal(await page.locator('[data-move-game="olivier"]').count(),1);
   await page.locator('#tabs [data-tab="home"]').click();
   await page.getByText('Новый год на районе!').waitFor();
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await page.locator('.ultra-center [data-shell="os"]').click();
   await page.locator('[data-os-view="ultra_agent"]').waitFor();
   // Android WebView regression: expand each dashboard section in place,
   // with no OS API action, no scroll-to-top, and preserved state on return.
   for(const id of ['installed','games','device','help']){
    const fold=page.locator('[data-os-fold="'+id+'"]');
    await fold.scrollIntoViewIfNeeded();
    const beforeScroll=await page.evaluate(()=>scrollY),n=calls.length;
    await fold.click();
    assert.equal(await fold.getAttribute('aria-expanded'),'true');
    assert.equal(await page.locator('#os-fold-'+id).isVisible(),true);
    assert.ok(Math.abs((await page.evaluate(()=>scrollY))-beforeScroll)<60,'OS fold jumped scroll '+id);
    assert.equal(calls.length,n,'Expanding OS fold must not launch app or save');
   }
   await page.locator('#os-fold-games [data-os-view="missions"]').click();
   await page.getByText('Тестовый контракт',{exact:true}).waitFor();
   assert.ok(calls.some(([p,b])=>p==='/api/os'&&b.action==='v4_app_launch'&&b.app_id==='mission_hub'));
   await page.locator('[data-os-view="home"]').click();
   assert.equal(await page.locator('[data-os-fold="games"]').getAttribute('aria-expanded'),'true');
   await page.locator('#os-fold-games [data-os-view="games"]').click();
   await page.locator('.os-head h1').getByText('Игры',{exact:true}).waitFor();
   assert.ok(calls.some(([p,b])=>p==='/api/os'&&b.action==='v4_app_launch'&&b.app_id==='game_tools'));
   await page.locator('[data-os-view="home"]').click();
   await page.locator('[data-os-view="ultra_agent"]').click();
   await page.locator('[data-ua-access="enable"]').click();
   // A real touch must focus the editor, not trigger the ancestor shell.
   const instruction=page.locator('#ua-instruction');
   await instruction.waitFor();
   const osLoads=calls.filter(([p])=>p==='/api/os').length;
   await instruction.tap();
   assert.equal(await page.evaluate(()=>document.activeElement?.id),'ua-instruction','tap must focus Ultra Agent input');
   await instruction.pressSequentially('Сохрани тестовую заметку в Избранное');
   assert.equal(await instruction.inputValue(),'Сохрани тестовую заметку в Избранное');
   assert.equal(calls.filter(([p])=>p==='/api/os').length,osLoads,'tap must not reload the OS shell');
   // The draft must survive an incidental render and navigation back to Agent.
   await page.evaluate(()=>render());
   assert.equal(await instruction.inputValue(),'Сохрани тестовую заметку в Избранное');
   await page.locator('[data-os-view="home"]').click();
   await page.locator('[data-os-view="ultra_agent"]').click();
   assert.equal(await instruction.inputValue(),'Сохрани тестовую заметку в Избранное');
   await page.locator('.ua-panel .ua-tag').tap();
   assert.equal(await instruction.inputValue(),'Сохрани тестовую заметку в Избранное');
   await page.locator('[data-ua-action="plan"]').click();
   await page.getByText('Тестовая заметка',{exact:true}).waitFor();
   assert.ok(calls.some(([p,b])=>p==='/api/ultra_agent'&&b.action==='plan'&&b.instruction==='Сохрани тестовую заметку в Избранное'));
   assert.equal(calls.filter(([p,b])=>p==='/api/ultra_agent'&&b.action==='execute').length,0);
   await page.locator('[data-ua-action="execute"]').click();
   await page.getByText('Все шаги завершены').waitFor();
   assert.equal(calls.filter(([p,b])=>p==='/api/ultra_agent'&&b.action==='execute').length,1);
   await page.locator('.os-back[data-shell="gate"]').click();
   await page.getByRole('button',{name:/Войти в Кумар/}).click();
   await page.getByText('Ежедневный подгон').waitFor();
  }else assert.equal(await page.locator('[data-ny-open]').count(),0);

  if(width===390&&!admin)await page.screenshot({path:'/tmp/k2-home.png',fullPage:true});
  await page.locator('[data-do="free"]').click();
  await page.getByRole('button',{name:'Получено'}).waitFor();
  assert.equal(calls.filter(([p])=>p==='/api/free').length,1);
  await page.locator('#tabs [data-tab="district"]').click();
  await page.getByText('Твой мир.').waitFor();
  assert.equal(await page.locator('button[data-tab="world"]').count(),0);
  assert.equal(await page.locator('button[data-tab="evo"]').count(),0);
  await page.locator('button[data-tab="city"]').click();
  await page.getByText('Топ авторитетов').waitFor();
  assert.equal(await page.locator('#tabs [aria-current="page"]').getAttribute('data-tab'),'district');
  await page.locator('[data-back]').click();await page.getByText('Твой мир.').waitFor();
  await page.locator('#tabs [data-tab="more"]').click();
  assert.equal(await page.locator('#app').getAttribute('data-workspace-build'),'3.2');
  if(width===390&&!admin&&!holiday){
   // Compact groups are closed on first entry, and searching reveals matching rows
   // across categories without making an API call.
   assert.equal(await page.locator('[data-k2-menu-item]:visible').count(),0);
   const requestCount=calls.length;
   await page.locator('[data-k3-category="wallet"]').click();
   assert.equal(await page.locator('[data-k3-category="wallet"]').getAttribute('aria-expanded'),'true');
   await page.locator('[data-k3-pin="pay"]').click();
   assert.equal(await page.locator('[data-k3-pin="pay"]').getAttribute('aria-pressed'),'false');
   await page.locator('[data-k3-category="world"]').click();
   assert.equal(await page.locator('[data-k3-category="wallet"]').getAttribute('aria-expanded'),'false');
   await page.locator('[data-k3-pin="daily"]').click();
   assert.equal(await page.locator('[data-k3-pin="daily"]').getAttribute('aria-pressed'),'true');
   assert.equal(await page.locator('#k3-pin-count').textContent(),'4/4');
   // Limit and permission guard apply even with manually corrupted local storage.
   await page.locator('[data-k3-pin="live"]').click();
   assert.equal(await page.locator('[data-k3-pin="live"]').getAttribute('aria-pressed'),'false');
   await page.locator('#k2-menu-search').fill('склад');
   assert.equal(await page.locator('[data-k2-menu-item]:visible').count(),1);
   assert.equal(await page.locator('[data-k2-menu-item]:visible').getAttribute('data-tab'),'work');
   await page.locator('#k2-menu-search').fill('штаб цель');
   assert.equal(await page.locator('[data-k2-menu-item]:visible').getAttribute('data-more'),'daily');
   await page.locator('#k2-menu-search').fill('Kumar World');
   await page.locator('#k2-menu-empty').waitFor();
   assert.equal(calls.length,requestCount,'Local navigation settings must not call API');
   await page.locator('#tabs [data-tab="home"]').click();
   assert.equal(await page.locator('.k3-shortcuts [data-more="daily"]').count(),1);
   assert.equal(await page.locator('.k3-shortcuts [data-more="pay"]').count(),0);
   await page.locator('[data-k3-fold="home-life"] > summary').click();
   assert.equal(await page.locator('[data-k3-fold="home-life"]').evaluate(e=>e.open),true);
   await page.evaluate(()=>render());
   assert.equal(await page.locator('[data-k3-fold="home-life"]').evaluate(e=>e.open),true);
   const pins=await page.evaluate(()=>{
    const key=k3PinKey(),original=localStorage.getItem(key),id=S.me.id;
    S.me.id=124;const other=k3Pins();S.me.id=id;
    localStorage.setItem(key,JSON.stringify(['admin','world','world','unknown','shop']));
    const filtered=k3Pins();localStorage.setItem(key,original);
    return {other,filtered,saved:k3Pins()};
   });
   assert.deepEqual(pins.other,['work','pay','player','shop']);
   assert.deepEqual(pins.filtered,['daily','shop']);
   assert.deepEqual(pins.saved,['work','player','shop','daily']);
   await page.reload();
   await page.getByRole('button',{name:/Войти в Кумар/}).click();
   assert.equal(await page.locator('.k3-shortcuts [data-more="daily"]').count(),1);
   const countBeforeGoal=calls.filter(([p])=>p!=='/api/me').length;
   await page.locator('.k4-hub-link').click();
   await page.getByRole('heading',{name:'Штаб дня'}).waitFor();
   assert.equal(await page.locator('.k4-day-row').count(),3);
   await page.locator('#k4-goal-input').fill('2000000');
   await page.locator('[data-k4-goal-save]').click();
   assert.equal(await page.locator('.k4-goal-value').count(),1);
   assert.equal(await page.evaluate(()=>k4Goal()),2000000);
   assert.equal(await page.evaluate(()=>{const id=S.me.id;S.me.id=124;const v=k4Goal();S.me.id=id;return v}),0);
   assert.equal(calls.filter(([p])=>p!=='/api/me').length,countBeforeGoal);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await page.goto('https://test.kumar/app?workspace=31');
   await page.getByRole('heading',{name:'Штаб дня'}).waitFor();
   assert.equal(await page.evaluate(()=>k4Goal()),2000000);
   await page.locator('[data-k4-goal-clear]').click();
   assert.equal(await page.evaluate(()=>k4Goal()),0);
   await page.locator('#k4-goal-input').fill('43210');
   await page.evaluate(()=>render());
   assert.equal(await page.locator('#k4-goal-input').inputValue(),'43210');
   const beforeCode=calls.filter(([p])=>p!=='/api/me').length;
   await page.locator('.kc-links [data-more="code"]').click();
   assert.equal(await page.locator('[data-code-cell]').count(),16);
   await page.locator('[data-code-action="hint"]').click();
   await page.locator('.kc-cell.hint').click();
   await page.locator('[data-code-action="undo"]').click();
   assert.equal(await page.evaluate(()=>codeState().moves.length),0);
   const answer=await page.evaluate(()=>codeSolve(codeState().board));
   for(const i of answer)await page.locator('[data-code-cell="'+i+'"]').click();
   await page.locator('.kc-finish').waitFor();
   assert.equal(await page.evaluate(()=>codeState().best),answer.length);
   await page.locator('[data-code-action="restart"]').click();
   assert.equal(await page.locator('[data-code-cell]').count(),16);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   assert.equal(calls.filter(([p])=>p!=='/api/me').length,beforeCode);

   assert.equal(calls.filter(([p])=>['/api/world','/ws-ticket'].includes(p)).length,0);
   await page.locator('#tabs [data-tab="more"]').click();
  }
  await page.locator('#k2-menu-search').fill('история баланса');
  assert.equal(await page.locator('[data-k2-menu-item]:visible').count(),1);
  await page.locator('#k2-menu-search').fill('неизвестный раздел 123');
  await page.locator('#k2-menu-empty').waitFor();
  await page.locator('#k2-menu-search').fill('');
  assert.equal(await page.locator('[data-more="admin"]').count(),admin?1:0);
  if(width===390&&!admin)await page.screenshot({path:'/tmp/k2-menu.png',fullPage:true});
  await page.locator('#top [data-more="history"]').click();
  await page.getByRole('heading',{name:'📜 История баланса'}).waitFor();
  await page.getByRole('button',{name:'Мой профиль',exact:true}).click();
  await page.locator('#player-search').waitFor();
  assert.equal(await page.locator('[data-k3-fold="profile-tools"]').evaluate(e=>e.open),false);
  assert.equal(await page.locator('[data-k3-fold="profile-tools"] [data-open-privacy]').isVisible(),false);
  await page.locator('[data-k3-fold="profile-tools"] > summary').click();
  assert.equal(await page.locator('[data-k3-fold="profile-tools"] [data-open-privacy]').isVisible(),true);
  await page.locator('#player-search').fill('Тест');
  // Force the delayed profile response to arrive while the user is typing.
  // Search draft and focus must survive the response instead of a full-screen rerender.
  releaseOwnProfile();
  await page.locator('#k2-player-profile-content').getByText('Тестовый игрок',{exact:true}).waitFor();
  assert.equal(await page.locator('#player-search').inputValue(),'Тест');
  assert.equal(await page.evaluate(()=>document.activeElement?.id),'player-search');
  await page.locator('#player-search').press('Enter');
  await page.getByText('Другая персона').waitFor();
  await page.locator('[data-open-profile="777"]').click();
  await page.getByText('Профиль скрыт настройками приватности.',{exact:false}).waitFor();
  await page.locator('[data-back]').click();
  await page.locator('#player-search').waitFor();
  await page.getByText('Другая персона').click();
  await page.getByRole('heading',{name:'Профиль игрока'}).waitFor();
  await page.getByText('Другая персона',{exact:true}).waitFor();
  assert.equal(await page.locator('#player-search').count(),0);
  await page.getByRole('button',{name:'Уведомления (2)'}).click();
  await page.locator('#sheet.on').waitFor();
  await page.locator('#sheet [data-ok]').click();
  await page.locator('#top [data-shell="gate"]').click();
  await page.getByRole('button',{name:/Войти в Кумар/}).waitFor();
  assert.equal(await page.locator('#tabs').isVisible(),false);
  if(width===390&&!admin&&!holiday){
   // These timers previously checked tab but not shell. The launcher retains
   // the last game tab in S, so no game calls may be made while it's open.
   const before=calls.length;
   await page.evaluate(()=>{S.tab='move';S.sub.move='durak';S.sub.mode='multi'});
   await page.waitForTimeout(2800);
   await page.evaluate(()=>{S.tab='move';S.sub.move='nards';S.sub.mode='multi'});
   await page.waitForTimeout(2800);
   await page.evaluate(()=>{S.tab='work';S.sub.work='lg';S.sub.mode='multi'});
   await page.waitForTimeout(1800);
   assert.equal(calls.slice(before).filter(([p])=>['/api/durak','/api/nards','/api/rooms','/api/lg_room','/api/wh_room'].includes(p)).length,0);
   await page.evaluate(()=>{S.tab='player';S.sub.mode='';S.sub.move='';S.sub.work=''});
  }
  await page.getByRole('button',{name:/Kumar Donate/}).click();
  await page.getByRole('heading',{name:'💎 Kumar Donate'}).waitFor();
  await page.locator('[data-donate-back]').click();
  await page.getByRole('button',{name:/Войти в Кумар/}).waitFor();
  assert.equal(external3d.length,0,'Three.js must not load before entering a 3D game');
  await page.getByRole('button',{name:/Войти в Кумар/}).click();
  await page.locator('#tabs [data-tab="work"]').click();
  await page.locator('[data-work="warehouse"]').click();
  await page.locator('[data-mode-set="solo"]').click();
  await page.locator('#warehouse-interact[data-bound="1"]').waitFor();
  assert.ok(external3d.length>0,'Three.js loads on demand');
  await page.locator('#tabs [data-tab="home"]').click();
  await page.getByText('Ежедневный подгон').waitFor();
  assert.deepEqual(errors,[],'browser errors '+errors.join('; '));
  await page.close();console.log(`PASS ${width}px ${admin?'owner':'player'}`);
 }
 async function previewScenario(){
  const page=await browser.newPage({viewport:{width:320,height:820},isMobile:true,hasTouch:true,deviceScaleFactor:1});
  const previewNow=Date.now()/1000;
  let me={...base,now:previewNow,preview:true,balance:987654321012345,authority:123456789012345,wanted:12,ultra:true,limited_title:'🎄Легенда 2026',newyear:{start:previewNow-60,end:previewNow+3600,active:true,gift:true,ultra_until:previewNow+2592000,spoons:0,ready_at:0,spoon_limit:10,seconds:10,reward:1000}};
  const calls=[],errors=[],qaCalls=[];let access=false;
  page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/*',async r=>{
    const u=new URL(r.request().url());
    if(u.hostname==='telegram.org')return r.fulfill({contentType:'text/javascript',body:`window.Telegram={WebApp:{initData:'fixture',ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},onEvent(){},HapticFeedback:{notificationOccurred(){},impactOccurred(){}}}}`});
    if(u.hostname!=='test.kumar')return r.abort();
    if(u.pathname==='/app')return r.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(root,'kumar_app.html'))});
    if(u.pathname==='/live_city.js')return r.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(root,'kumar_live_city.js'))});
    if(u.pathname==='/launcher-photo')return r.fulfill({contentType:'image/png',body:fs.readFileSync(path.join(root,'kumar_launcher_hero.png'))});
    if(!u.pathname.startsWith('/api/'))return r.abort();
    const body=r.request().postDataJSON()||{};
    if(u.pathname==='/api/ultra_agent_qa'){qaCalls.push(body.action);return r.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,qa:body.action==='check'?{provider:{state:'passed'},connection:'ready',token:'qa-one',note:'Тестовая заметка'}:{provider:{state:'passed'},connection:'sent'}})})}
    calls.push(u.pathname);
    assert.equal(u.pathname,'/api/newyear_preview','preview must never contact real APIs except explicit live QA');
    let result={ok:true,me};
    if(body.action==='game'){
      if(body.game_action==='start')me={...me,newyear:{...me.newyear,ready_at:Date.now()/1000+1}};
      if(body.game_action==='claim')me={...me,balance:me.balance+1000,newyear:{...me.newyear,ready_at:0,spoons:1}};
      if(body.game_action==='present')me={...me,balance:me.balance+2500,newyear:{...me.newyear,present:{kind:'napas',amount:2500,label:'+2 500 напасов'}}};
      result={ok:true,me,newyear:me.newyear};
    }else if(body.action==='os')result={ok:true,os:{plan:'ultra',role:'user',name:'Тестовый игрок',balance:me.balance,ultra_agent_enabled:access,v4:{theme:'aurora_ultra',battery:100,cpu:5,apps:[],installed_apps:[],missions:{}}}};
    else if(body.action==='agent'&&body.agent_action==='enable'){access=true;result={ok:true,access:{enabled:true}};}
    else if(body.action==='reset'){me={...me,balance:55500,newyear:{...me.newyear,spoons:0,ready_at:0,present:null}};result={ok:true,me};}
    return r.fulfill({contentType:'application/json',body:JSON.stringify(result)});
  });
  await page.goto('https://test.kumar/app?newyear_preview=1');
  await page.getByRole('button',{name:/Войти в Кумар/}).click();
  await page.locator('#ny-preview-banner').waitFor();
  await assertHomeAlignment(page,'320px preview with large totals and wanted card');
  await page.locator('[data-ny-collapse="1"]').click();
  await assertHomeAlignment(page,'320px collapsed preview');
  await page.evaluate(()=>window.scrollTo(0,250));
  const tops=await page.evaluate(()=>({banner:document.querySelector('#ny-preview-banner').getBoundingClientRect().bottom,header:document.querySelector('#top').getBoundingClientRect().top}));
  assert.ok(tops.header>=tops.banner-1,'header must not slide beneath preview banner');
  await page.locator('[data-ny-collapse="0"]').click();
  await page.locator('[data-ny-present]').click();
  await page.getByText('Подарок открыт',{exact:true}).waitFor();
  await page.locator('[data-ny-open]').click();
  await page.locator('[data-ny-play="start"]').click();
  await page.getByText('1/10 ложек сегодня').waitFor({timeout:15000});
  await page.locator('[data-ny-reset]').click();
  await page.getByText('Новый год на районе!').waitFor();
  await page.locator('.ultra-center [data-shell="os"]').click();
  await page.locator('[data-os-view="ultra_agent"]').click();
  await page.locator('[data-ua-access="enable"]').click();
  await page.locator('#ua-instruction').waitFor();
  assert.deepEqual(qaCalls,[]);
  await page.locator('[data-ua-qa="check"]').click();
  await page.locator('[data-ua-qa="send"]').waitFor();
  assert.deepEqual(qaCalls,['check']);
  await page.locator('[data-ua-qa="send"]').click();
  await page.getByText('Telegram подтвердил отправку в твоё Избранное.',{exact:false}).waitFor();
  assert.deepEqual(qaCalls,['check','send']);
  assert.ok(calls.length>=5);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('PASS isolated owner preview');
 }
 try{if(process.env.KUMAR_ONLY_ULTRA==='1')await scenario(390,false,true);else{await scenario(320);await scenario(390);await scenario(430,true);await scenario(768);await scenario(390,false,true);await previewScenario()}}finally{await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)});
