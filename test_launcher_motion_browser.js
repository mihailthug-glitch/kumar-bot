/* Actual Mini App launcher, responsive navigation and motion controls.
 * All Telegram/API data is synthetic, no external messages or downloads.
 */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const now=Math.floor(Date.now()/1000);
const me={id:123,name:'Тестовый игрок с длинным именем',username:'very_long_test_username_123456789',balance:1234567,authority:2345678,now,role:'user',status:'none',donor_tier:0,title:'Новичок',title_next:'Герой',title_pct:37,title_left:123,free_ts:now-1,pet:{name:'Кот',hunger:12,level:2,bonus:3},quest:{desc:'Доставь коробки',progress:2,target:5,reward_napas:1000},badges:[],garage:[],kebabs:10,reputation:2,unread_notifications:0,privacy:{},items:[],shop:[],ledger:[],titles:[[0,'Новичок']],zamut:{chance:50,wait:3,ready_ts:0,authority:2,reward_min:60,reward_max:100},notify_prefs:{},gold_rain:null};
const live={chapter:{day:'2027-01-01',number:1,season:1,arc:'Новая эпоха',title:'Пустырь у рынка',source:'script',scene:'Первая глава района.',roles:[],choices:[]},ends_at:now+3600,week_ends_at:now+86400,city_buildings:4,team:null,personal:{days:0,streak:0,today:false},branch:null,map:[],last_week:[],invite:null};
(async()=>{
 const browser=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 async function run(width,reduced){
   const page=await browser.newPage({viewport:{width,height:820},isMobile:true,hasTouch:true,deviceScaleFactor:1});
   await page.emulateMedia({reducedMotion:reduced?'reduce':'no-preference'});
   await page.addInitScript(()=>{window.__navMotions=0;const actual=Element.prototype.animate;Element.prototype.animate=function(...args){if(this.id==='view')window.__navMotions++;return actual.apply(this,args)}});
   const errors=[],calls=[];page.on('pageerror',e=>errors.push(String(e)));
   await page.route('**/*',async r=>{
    const u=new URL(r.request().url());if(u.hostname==='telegram.org')return r.fulfill({contentType:'text/javascript',body:"window.Telegram={WebApp:{initData:'fixture',ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},onEvent(){},HapticFeedback:{notificationOccurred(){},impactOccurred(){}}}}"});
    if(u.hostname!=='test.kumar')return r.abort();
    if(u.pathname==='/app')return r.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'kumar_app.html'))});
    if(u.pathname==='/warehouse.js'||u.pathname==='/city_map.js'||u.pathname==='/live_city.js')return r.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(__dirname,u.pathname==='/warehouse.js'?'kumar_warehouse.js':u.pathname==='/city_map.js'?'kumar_city_map.js':'kumar_live_city.js'))});
    if(u.pathname==='/launcher-photo')return r.fulfill({contentType:'image/png',body:fs.readFileSync(path.join(__dirname,'kumar_launcher_hero.png'))});
    const body=r.request().postDataJSON()||{};calls.push([u.pathname,body]);let out={ok:true};
    if(u.pathname==='/api/me')out.me=width===390?{...me,username:'kumar_player'}:me;
    else if(u.pathname==='/api/live')out.live=live;
    else if(u.pathname==='/api/live_city')out.city={buildings:[{id:'restaurant',name:'Ресторан',emoji:'🍽️',tier:'medium',x:460,y:620,level:1,status:'active',claimable:true}],city_level:4,npcs:[],now,battle_seconds:21600,max_control:3,max_owned:2,team:null,roles:[],daily_done:false,supports_left:3,ranks:[],history:[]};
    else if(u.pathname==='/api/os')out.os={plan:'free',name:'Тестовый игрок',role:'user',v4:{battery:100,cpu:5,apps:[],installed_apps:[],missions:{completed:0,total:3},viruses:[],modes:{},theme:'kumar_dark',battery_cap:100}};
    else if(u.pathname==='/api/music')out.tracks=[];
    return r.fulfill({contentType:'application/json',body:JSON.stringify(out)});
   });
   await page.goto('https://test.kumar/app');
   await page.getByRole('button',{name:/Войти в Кумар/}).waitFor();
   await page.locator('.launcher-hero img').evaluate(img=>img.decode());
   assert.equal(await page.locator('.launcher-tile').count(),4);
   assert.equal(await page.locator('[data-shell="os"]').count(),1);
   assert.equal(await page.locator('[data-apk-open]').count(),1);
   assert.equal(await page.locator('[data-donate-open]').count(),1);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'launcher overflow '+width);
   assert.equal(await page.locator('.launcher-hero img').evaluate(img=>img.naturalWidth>0),true);
   if(width===390&&!reduced){await page.waitForTimeout(300);await page.screenshot({path:'/tmp/kumar-launcher-v3.png',fullPage:true})}
   const start=await page.evaluate(()=>window.__navMotions);
   if(reduced)assert.equal(start,0);else assert.ok(start>=1);
   await page.evaluate(()=>render());
   assert.equal(await page.evaluate(()=>window.__navMotions),start,'same screen should not replay navigation animation');
   await page.getByRole('button',{name:/Войти в Кумар/}).click();
   await page.getByText('Ежедневный подгон').waitFor();
   const after=await page.evaluate(()=>window.__navMotions);
   assert.equal(after,start+(reduced?0:1));
   await page.evaluate(()=>render());
   assert.equal(await page.evaluate(()=>window.__navMotions),after);
   await page.locator('#top [data-shell="gate"]').click();
   await page.locator('[data-gate-motion]').waitFor();
   if(!reduced){
    await page.locator('[data-gate-motion]').click();
    assert.equal(await page.evaluate(()=>localStorage.getItem('kumar_reduce_motion')),'1');
    assert.equal(await page.locator('body').evaluate(el=>el.classList.contains('reduce-motion')),true);
   }
   const quiet=await page.evaluate(()=>window.__navMotions);
   await page.locator('[data-gate-live]').click();
   await page.locator('#city-map canvas').waitFor();
   assert.equal(await page.evaluate(()=>window.__navMotions),quiet,'reduced mode must not animate navigation');
   assert.equal(await page.locator('#tabs [aria-current="page"]').getAttribute('data-tab'),'district');
   assert.equal(calls.filter(([p,b])=>p==='/api/live'&&!b._view).length,0);
   assert.deepEqual(errors,[]);
   await page.close();
   console.log('PASS premium launcher '+width+'px '+(reduced?'system-reduced':'normal and quiet mode'));
 }
 try{await run(320,false);await run(390,false);await run(768,true)}finally{await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)});
