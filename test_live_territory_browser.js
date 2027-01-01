/* True browser + local real signed API + virtual clock.
 * No external Telegram, user records, payouts or real accounts.
 */
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {chromium}=require('playwright');
const path=require('node:path');
const server=spawn('python',['-u','test_live_territory_fixture.py'],{cwd:__dirname,stdio:['ignore','pipe','pipe']});
let stderr='';
server.stderr.on('data',d=>stderr+=d);
const ready=new Promise((resolve,reject)=>{
 let buf='';server.stdout.on('data',data=>{buf+=data;const m=buf.match(/READY (\d+)/);if(m)resolve('http://127.0.0.1:'+m[1])});
 server.on('exit',code=>reject(new Error('Fixture stopped '+code+' '+stderr)));
 setTimeout(()=>reject(new Error('Fixture startup timeout '+stderr)),20000).unref();
});
const site='restaurant',cid='cafebabe',rival='decafbad';
(async()=>{
 const base=await ready;
 const browser=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 const pages=[],errors=[];
 async function page(uid,width=390){
   const p=await browser.newPage({viewport:{width,height:820},isMobile:true,hasTouch:true,deviceScaleFactor:1});
   pages.push(p);p.on('pageerror',e=>errors.push(String(e)));
   const auth=(await (await fetch(base+'/fixture/auth?uid='+uid)).json()).initData;
   await p.route('**/*',r=>{
     const u=new URL(r.request().url());
     if(u.hostname==='telegram.org')return r.fulfill({contentType:'text/javascript',body:"window.Telegram={WebApp:{initData:"+JSON.stringify(auth)+",ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},onEvent(){},HapticFeedback:{notificationOccurred(){},impactOccurred(){}}}}"});
     if(u.origin!==base)return r.abort();
     return r.continue();
   });
   await open(p);return p;
 }
 async function open(p){
   await p.goto(base+'/app',{waitUntil:'domcontentloaded'});
   try{await p.locator('[data-gate-live]').click({timeout:30000})}
   catch(e){throw Error('Launcher did not open: '+(await p.locator('body').innerText()).slice(0,600)+' | Browser errors: '+errors.join('; ')+' | '+e.message)}
   await p.locator('#city-map canvas').waitFor();
   assert.equal(await p.getByText('Открыть основной Кумаргород',{exact:false}).count(),0);
   assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 }
 async function clickMap(p){
   // Touch the actual restaurant footprint on the original city coordinates.
   const canvas=p.locator('#city-map canvas'),box=await canvas.boundingBox();
   const s=Math.min(box.width/1000,box.height/800)*.98;
   const ox=1000*s<box.width?(box.width-1000*s)/2:0,oy=800*s<box.height?(box.height-800*s)/2:0;
   // Native pin click / touch plus coordinate hit; no mouse-only event.
   await p.locator('[data-map-site="'+site+'"]').tap();
   await p.locator('.tc-dialog-head b').getByText('Ресторан',{exact:true}).waitFor();
   await p.locator('[data-tc-close]').tap();
   await p.touchscreen.tap(box.x+ox+460*s,box.y+oy+620*s);
   await p.locator('.tc-dialog-head b').getByText('Ресторан',{exact:true}).waitFor();
 }
 async function pickSite(p){
   await p.locator('[data-tc-action="sites"]').tap();
   const tiles=p.locator('.tc-site-grid .tc-site-tile');
   assert.equal(await tiles.count(),24);
   const boxes=await tiles.evaluateAll(nodes=>nodes.slice(0,2).map(e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}}));
   assert.ok(Math.abs(boxes[0].y-boxes[1].y)<2 && boxes[1].x>boxes[0].x,'compact grid, not vertical list '+JSON.stringify(boxes));
   if(!global.gridCaptured){await p.screenshot({path:'/tmp/kumar-compact-grid.png',fullPage:false});global.gridCaptured=true}
   await p.locator('[data-tc-action="site-filter"][data-filter="claim"]').tap();
   assert.equal(await tiles.count(),13);
   await p.locator('.tc-dialog [data-tc-site="'+site+'"]').tap();
   await p.locator('.tc-dialog-head b').getByText('Ресторан',{exact:true}).waitFor();
 }
 async function close(p){await p.locator('[data-tc-close]').click()}
 async function start(p){
   await p.locator('[data-tc-action="confirm-start"]').click();
   await p.locator('[data-tc-action="run"][data-command="start"]').click();
   await p.locator('.tc-battle-score').waitFor();
 }
 async function puzzle(p,role,wrong=false){
   await p.locator('[data-tc-action="battle"]').click();
   const result=p.waitForResponse(r=>r.url().endsWith('/api/live_city')&&r.request().postDataJSON()?.action==='challenge');
   await p.locator('[data-tc-role="'+role+'"]').click();
   const q=(await (await result).json()).challenge;const seq=q.rule==='reverse'?[...q.sequence].reverse():q.sequence;
   await p.getByText('Твой ход',{exact:true}).waitFor();if(wrong)await p.screenshot({path:'/tmp/kumar-territory-puzzle.png',fullPage:false});
   if(wrong){
      for(const i of [...seq].reverse())await p.locator('[data-tc-cell="'+i+'"]').click();
      await p.locator('[data-tc-action="submit"]').click();await p.locator('#tc-puzzle-hint').getByText('Сигналы не совпали.',{exact:false}).waitFor();
   }
   for(const i of seq)await p.locator('[data-tc-cell="'+i+'"]').click();
   await p.locator('[data-tc-action="submit"]').click();
   await p.getByText('Связь установлена',{exact:true}).waitFor();
   await p.locator('[data-tc-action="close"]').click();
 }
 const state=async()=>await (await fetch(base+'/fixture/state')).json();
 const advance=async(seconds)=>await (await fetch(base+'/fixture/advance',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({seconds})})).json();
 try{
   const p1=await page(1,320),p2=await page(2,390),p4=await page(4,390);
   const writes=[];
   p1.on('request',req=>{if(req.url().endsWith('/api/live_city')&&req.method()==='POST')writes.push(req.postDataJSON()?.action)});
   await p1.locator('[data-tc-action="radar"]').tap();
   await p1.locator('[data-filter="free"]').tap();
   assert.ok(await p1.locator('.tc-target').count()>0);
   assert.equal(await p1.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await close(p1);
   await p1.locator('[data-tc-action="practice"]').tap();
   await p1.locator('[data-role="organizer"]').tap();
   await p1.getByText('Твой ход',{exact:true}).waitFor();
   for(const i of await p1.evaluate(()=>[...TC.puzzle.sequence].reverse()))await p1.locator('[data-tc-cell="'+i+'"]').tap();
   await p1.locator('[data-tc-action="submit"]').tap();
   await p1.getByText('Чистый сигнал',{exact:true}).waitFor();await close(p1);
   assert.deepEqual(writes,[]);
   console.log('PASS training and free-building radar without live writes');
   // No separate city view, real map pointer hit and operation confirmation.
   await p1.screenshot({path:'/tmp/kumar-territory-map.png',fullPage:false});await clickMap(p1);await start(p1);
   const op=(await state()).territory.operations[site];
   assert.equal(op.mode,'protect');assert.equal(op.ends_at-op.started_at,21600);
   await puzzle(p1,'architect',true);console.log('PASS first signal puzzle with rejected wrong pattern');
   const refresh=p2.waitForResponse(r=>r.url().endsWith('/api/live_city'));await p2.locator('[data-tc-action="refresh"]').click();await refresh;
   await p2.locator('[data-tc-action="radar"]').tap();
   const target=p2.locator('.tc-target.hot[data-tc-site="'+site+'"]');
   await target.waitFor();assert.match(await target.innerText(),/Логист/);
   await target.tap();await puzzle(p2,'merchant');
   await advance(21600);await open(p1);await pickSite(p1);
   await p1.locator('.tc-site-status').getByText('Крыша',{exact:false}).waitFor();
   const s1=await state();assert.equal(s1.territory.controls[site].kind,'protected');console.log('PASS two distinct contributors, protected after 6h');
   await advance(7200);await open(p1);await pickSite(p1);await start(p1);
   assert.equal((await state()).territory.operations[site].mode,'own');
   await puzzle(p1,'architect');await open(p2);await pickSite(p2);await puzzle(p2,'merchant');
   await advance(21600);await open(p1);await pickSite(p1);console.log('PASS ownership settled');
   await p1.locator('[data-tc-action="confirm-base"]').click();
   await p1.locator('[data-tc-action="run"][data-command="set_base"]').click();
   await p1.locator('.tc-dialog [data-tc-action="enter-base"]').click();
   await p1.locator('#tc-base-scene > svg').waitFor();await p1.locator('.tc-actor.mine').waitFor();await p1.screenshot({path:'/tmp/kumar-territory-base.png',fullPage:false});
   await open(p2);await p2.locator('.tc-base-shortcut[data-tc-action="enter-base"]').click();
   await p2.locator('#tc-base-scene > svg').waitFor();
   assert.equal(await p2.locator('.tc-actor').count(),2);
   await p2.locator('[data-tc-station="board"]').click();await p2.getByText('Доска операций',{exact:true}).last().waitFor();
   await p2.locator('[data-tc-close]').click();
   await p2.locator('#tc-base-scene').click({position:{x:100,y:140}});
   await p2.waitForTimeout(2700);
   assert.equal(await p2.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   // Enemy cannot enter or see base interior; real signed server denies it.
   const enemyAuth=(await (await fetch(base+'/fixture/auth?uid=4')).json()).initData;
   const denied=await fetch(base+'/api/live_city',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'tma '+enemyAuth},body:JSON.stringify({action:'enter_base'})});
   assert.equal(denied.status,400);
   const final=await state();assert.equal(final.territory.controls[site].kind,'owned');assert.equal(final.territory.bases[cid].site,site);
   assert.equal(final.legacy_unchanged,true);assert.equal([1,2,3].reduce((n,i)=>n+final.balances[i]-12345,0),1600);
   await p4.locator('[data-tc-action="refresh"]').click();await pickSite(p4);
   assert.equal(await p4.locator('.tc-dialog [data-tc-action="enter-base"]').count(),0);
   // End the base shield, attack the actual owned restaurant from another clan.
   await advance(21600);
   const p5=await page(5,390);
   await open(p4);await pickSite(p4);await start(p4);
   assert.equal((await state()).territory.operations[site].mode,'challenge');
   await puzzle(p4,'architect');await open(p5);await pickSite(p5);await puzzle(p5,'organizer');
   await advance(21600);
   const after=await state();
   assert.equal(after.territory.controls[site].clan,rival);
   assert.equal(after.territory.controls[site].kind,'protected');
   assert.equal(after.territory.bases[cid],undefined);
   // A previous member cannot keep a stale room after a successful attack.
   if(await p1.locator('#tc-base-scene').count())await p1.evaluate(()=>tcSyncBase());
   await p1.locator('#city-map canvas').waitFor();
   assert.equal(after.legacy_unchanged,true);
   assert.equal([1,2,3].reduce((n,i)=>n+after.balances[i]-12345,0),4000);
   console.log('PASS rival capture, former base revoked and client exits');
   // Test actual in-LIVE treasury and role management, with no silent debit.
   await p1.locator('.live-nav [data-live-panel="hq"]').click();
   await p1.locator('[data-live-manage]').click();
   await p1.locator('.tc-manage-member').first().waitFor();
   await p1.locator('#tc-role-2').selectOption('fighter');
   await p1.locator('[data-tc-action="manage-role"][data-target="2"]').click();
   assert.equal((await state()).roles[cid]['2'],'deputy');
   await p1.locator('[data-tc-action="manage-confirm"]').click();
   await p1.locator('.tc-manage-member').first().waitFor();
   assert.equal((await state()).roles[cid]['2'],'fighter');
   await p1.locator('[data-tc-action="manage"][data-section="treasury"]').click();
   await p1.locator('#tc-donation').fill('100');
   await p1.locator('[data-tc-action="manage-donate"]').click();
   assert.equal((await state()).balances['1'],after.balances['1']);
   await p1.locator('[data-tc-action="manage-confirm"]').click();
   await p1.locator('#tc-donation').waitFor();
   const managed=await state();
   assert.equal(managed.balances['1'],after.balances['1']-100);assert.equal(managed.treasury[cid],877);
   assert.equal(managed.legacy_unchanged,true);
   await p1.locator('[data-tc-close]').click();
   console.log('PASS in-LIVE roles and treasury via real existing API, explicit confirmation');
   await p1.locator('[data-tc-action="brand-edit"]').tap();
   await p1.locator('[data-tc-action="brand-pick"][data-emblem="dragon"]').tap();
   await p1.locator('#tc-brand-description').tap();
   await p1.locator('#tc-brand-description').fill('Сильная команда');
   await p1.locator('[data-tc-action="brand-save"]').tap();
   await p1.locator('.tc-team-title').getByText('Сильная команда',{exact:true}).waitFor();
   assert.equal(await p1.locator('.tc-team-title .clan-emblem').textContent(),'🐉');
   await p1.locator('[data-tc-action="hq-detail"][data-detail="roster"]').tap();
   assert.ok(await p1.locator('.tc-roster-grid .clan-emblem').count()>=2);
   await p1.locator('[data-tc-close]').tap();
   await p1.locator('[data-tc-action="hq-detail"][data-detail="directory"]').tap();
   await p1.locator('[data-tc-action="clan-detail"][data-clan-id="'+cid+'"]').tap();
   await p1.getByText('Сильная команда',{exact:true}).last().waitFor();
   await p1.locator('[data-tc-close]').tap();
   console.log('PASS boss emblem/description real API, directory and member badges');


   if(errors.length)throw Error(errors.join('\n'));
   console.log('PASS real API + interactive map + six-hour operation + ownership + two-player private base + no lost legacy data');
 }finally{await browser.close();server.kill()}
})().catch(err=>{console.error(err,stderr);server.kill();process.exit(1)});
