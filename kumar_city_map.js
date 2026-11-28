/* Kumar City Map — карта Кумаргорода.
   Этап 3: объёмные здания, руины, стадии и уровни. Этап 6: жители по расписанию,
   день и ночь по локальным часам устройства (чисто визуально, на экономику не влияет).
   Перерисовка по запросу; при показе жителей — лёгкий тик 5 кадров/с. */
(()=>{
 'use strict';
 const W=1000,H=800,MIN_S=.35,MAX_S=2.6;
 const SIZE={small:40,medium:50,large:64,central:78,unique:72};
 const HEIGHT={small:18,medium:30,large:44,central:60,unique:52};
 const C={ground:'#1d2a22',grass:'#24402c',park:'#2a6a3a',water:'#183a58',road:'#2d3238',roadEdge:'#40464f',line:'#c9b458'};
 let host=null,cv=null,ctx=null,dpr=1,view={s:0,x:0,y:0},data=null,raf=0,fitted=false,tick=0,followMe=true,joyActive=false;
 let bgCache={key:'',cv:null},pointers=new Map(),gesture=null,moved=0,ro=null,npcTimer=0,npcPos={},nightAmt=0;
 let lampList=null;
 const hash=str=>{let h=7;for(const c of str)h=(h*31+c.charCodeAt(0))|0;return Math.abs(h)};
 const rnd=n=>{const x=Math.sin(n*12.9898)*43758.5453;return x-Math.floor(x)};
 function shade(hex,k){const n=parseInt(hex.slice(1),16);let r=n>>16,g=n>>8&255,b=n&255;const f=k<0?0:255,p=Math.abs(k);r=Math.round((f-r)*p+r);g=Math.round((f-g)*p+g);b=Math.round((f-b)*p+b);return '#'+((1<<24)|(r<<16)|(g<<8)|b).toString(16).slice(1)}

  /* ---- день и ночь по локальным часам устройства ---- */
 function ambientNight(){
  const d=new Date(),h=d.getHours()+d.getMinutes()/60;
  const sun=Math.max(0,Math.cos((h-13)/24*Math.PI*2));       // 1 в полдень, 0 ночью
  const t=Math.min(1,Math.max(0,(sun-.15)/.45));
  return .7*(1-t*t*(3-2*t));                                  // плавный переход
 }
 function lamps(){
  if(lampList)return lampList;
  lampList=[];for(let i=0;i<40;i++)lampList.push([rnd(i+700)*W,rnd(i+800)*H]);
  return lampList;
 }

 /* Фон: земля, река, парки, дороги. Кешируется по уровню города. */
 function buildBackground(level){
  const c=document.createElement('canvas');c.width=W;c.height=H;const g=c.getContext('2d');
  g.fillStyle=C.ground;g.fillRect(0,0,W,H);
  for(let i=0;i<40;i++){const x=rnd(i)*W,y=rnd(i+99)*H;g.fillStyle=level>=3?C.grass:'#2a2f25';g.globalAlpha=.5;g.fillRect(x,y,60+rnd(i+7)*60,40+rnd(i+3)*50);}
  g.globalAlpha=1;
  g.fillStyle=C.water;g.beginPath();g.moveTo(0,700);g.quadraticCurveTo(250,650,480,720);g.quadraticCurveTo(740,790,1000,690);g.lineTo(1000,800);g.lineTo(0,800);g.fill();
  g.fillStyle=level>=2?C.park:'#2b3a2c';g.fillRect(440,500,150,100);
  for(let i=0;i<14;i++){const x=450+rnd(i+30)*130,y=510+rnd(i+60)*80;g.fillStyle=level>=2?'#1f5a2c':'#33422f';g.beginPath();g.arc(x,y,9+rnd(i)*5,0,7);g.fill();}
  const roads=[[0,420,1000,420],[500,0,500,800],[120,0,200,800],[860,0,900,800]];
  roads.forEach(([x1,y1,x2,y2])=>{g.strokeStyle=C.roadEdge;g.lineWidth=36;g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke();
    g.strokeStyle=C.road;g.lineWidth=30;g.stroke();});
  if(level>=2){g.strokeStyle=C.line;g.lineWidth=2;g.setLineDash([12,10]);roads.forEach(([x1,y1,x2,y2])=>{g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke()});g.setLineDash([])}
  else{
   for(let i=0;i<70;i++){const x=rnd(i+200)*W,y=rnd(i+300)*H;g.strokeStyle='#15181c';g.lineWidth=1.5;g.beginPath();g.moveTo(x,y);g.lineTo(x+rnd(i)*24-12,y+rnd(i+1)*24-12);g.stroke();}
   for(let i=0;i<10;i++){g.fillStyle='#1a1d21';g.beginPath();g.ellipse(rnd(i+500)*W,rnd(i+600)*H,6+rnd(i)*6,4+rnd(i)*3,0,0,7);g.fill();}
  }
  if(level>=2){g.fillStyle='#ffd36a';lamps().forEach(([x,y])=>{g.beginPath();g.arc(x,y,2.2,0,7);g.fill()});}
  if(level<2){for(let i=0;i<8;i++){const x=120+rnd(i+900)*760,y=410+rnd(i+950)*20;g.fillStyle=['#5a2b2b','#3a3f47','#4b4a2a'][i%3];g.fillRect(x,y,18,9);}}
  return c;
 }

 function drawBuilding(b){
  const sz=SIZE[b.tier]||50,hh=HEIGHT[b.tier]||30,seed=hash(b.id);
  const w=sz,x=b.x-w/2,yBase=b.y+w/2,ruined=b.status==='ruined';
  const h=ruined?Math.round(hh*.45):hh+(b.level>=7?8:0);
  const top=topColor(b);
  ctx.fillStyle='rgba(0,0,0,.35)';ctx.fillRect(x+5,b.y-w/2+5,w,w);
  ctx.fillStyle=ruined?'#3a3d43':shade(top,-.3);
  ctx.fillRect(x,yBase-h,w,h);
  const rows=Math.max(1,Math.floor(h/9)),cols=Math.max(2,Math.floor(w/11));
  for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
   if(ruined&&rnd(seed+r*7+c)<.45)continue;
   const lit=!ruined&&(b.level>=3||nightAmt>.3)&&rnd(seed+r*3+c)<.8;
   ctx.fillStyle=lit?'#ffcf7a':ruined?'#22252a':'#2b3a4a';
   ctx.fillRect(x+4+c*(w-8)/cols,yBase-h+4+r*(h-8)/rows,(w-8)/cols-4,(h-8)/rows-4);
  }
  const yTop=b.y-w/2-h;
  ctx.fillStyle=top;ctx.fillRect(x,yTop,w,w);
  if(ruined){
   ctx.fillStyle='#1d2a22';
   for(let i=0;i<6;i++){ctx.beginPath();ctx.moveTo(x+rnd(seed+i)*w,yTop);ctx.lineTo(x+(i+.5)*(w/6),yTop+6+rnd(seed+i+9)*10);ctx.lineTo(x+(i+1)*(w/6),yTop);ctx.fill()}
  }else{
   ctx.fillStyle=shade(top,.2);ctx.fillRect(x+w*.15,yTop+w*.15,w*.7,w*.7);
   if(b.level>=10){ctx.fillStyle='#ffe27a';ctx.fillRect(x+w/2-1,yTop-16,2,16);ctx.beginPath();ctx.moveTo(x+w/2+1,yTop-16);ctx.lineTo(x+w/2+12,yTop-12);ctx.lineTo(x+w/2+1,yTop-8);ctx.fill();}
  }
  if(ruined){ctx.fillStyle='#4a4d54';for(let i=0;i<5;i++){const rx=x+rnd(seed+i*5)*w,ry=yBase+2+rnd(seed+i*9)*8;ctx.beginPath();ctx.ellipse(rx,ry,3+rnd(i)*3,2+rnd(i)*2,0,0,7);ctx.fill();}}
  if(b.status==='in_progress'&&b.stage_cost){
   const p=Math.min(1,b.stage_progress/b.stage_cost);
   ctx.strokeStyle='#e0a030';ctx.lineWidth=4;ctx.beginPath();ctx.arc(b.x,b.y,w*.62,-Math.PI/2,-Math.PI/2+p*Math.PI*2);ctx.stroke();
  }
  ctx.font=`${Math.round(w*.42)}px system-ui`;ctx.textAlign='center';ctx.textBaseline='middle';
  ctx.globalAlpha=ruined?.45:1;ctx.fillStyle='#fff';ctx.fillText(b.emoji,b.x,b.y-h);ctx.globalAlpha=1;
  if(!ruined){ctx.font='bold 11px system-ui';ctx.fillStyle='#0b0d10cc';ctx.fillRect(b.x-14,yBase+4,28,14);ctx.fillStyle='#fff';ctx.fillText(b.level+'/10',b.x,yBase+11)}
 }

 /* Жители: кружок-фигурка в цвете профессии, плавно идут к зданию из расписания */
 function npcTargets(){
  const out=[];
  if(!data||!data.npcs)return out;
  const hour=new Date().getHours()+new Date().getMinutes()/60;
  const byId={};data.buildings.forEach(b=>byId[b.id]=b);
  data.npcs.forEach((n,idx)=>{
   if(data.city_level<n.min_level)return;
   let loc=n.home;
   for(const [s,e,l] of n.schedule){
    const inR=s<e?(hour>=s&&hour<e):(hour>=s||hour<e);
    if(inR){loc=l==='home'?n.home:l==='work'?n.work:l;break}
   }
   const b=byId[loc];if(!b)return;
   const ang=idx*2.1,r=38;
   out.push({id:n.id,name:n.name,emoji:n.emoji,tx:b.x+Math.cos(ang)*r,ty:b.y+Math.sin(ang)*r*.6+SIZE_OFF(b)});
  });
  return out;
 }
 function SIZE_OFF(b){return (SIZE[b.tier]||50)/2+8}
 function stepNpcs(targets){
  for(const t of targets){
   const p=npcPos[t.id]||(npcPos[t.id]={x:t.tx,y:t.ty});
   p.x+=(t.tx-p.x)*.12;p.y+=(t.ty-p.y)*.12;p.name=t.name;p.emoji=t.emoji;p.target=true;
  }
  Object.keys(npcPos).forEach(k=>{if(!targets.find(t=>t.id===k))delete npcPos[k]});
 }
 function drawNpcs(){
  const sel=window.__KUMAR_EVO_NPC_SEL;
  Object.keys(npcPos).forEach(id=>{
   const p=npcPos[id];
   ctx.fillStyle='rgba(0,0,0,.4)';ctx.beginPath();ctx.ellipse(p.x,p.y+6,6,2.5,0,0,7);ctx.fill();
   ctx.fillStyle=sel===id?'#ffc83d':'#f0d8b0';ctx.beginPath();ctx.arc(p.x,p.y-5,4.2,0,7);ctx.fill();
   ctx.fillStyle=sel===id?'#ffc83d':'#4a7fb8';ctx.fillRect(p.x-3.5,p.y,7,8);
  });
 }
 function drawNight(){
  if(nightAmt<.02)return;
  ctx.fillStyle=`rgba(4,8,28,${nightAmt})`;ctx.fillRect(0,0,W,H);
  if(data.city_level>=2){
   ctx.globalCompositeOperation='lighter';
   lamps().forEach(([x,y])=>{const g=ctx.createRadialGradient(x,y,0,x,y,22);g.addColorStop(0,`rgba(255,200,110,${.55*nightAmt})`);g.addColorStop(1,'rgba(255,200,110,0)');ctx.fillStyle=g;ctx.fillRect(x-22,y-22,44,44)});
   ctx.globalCompositeOperation='source-over';
  }
 }

 /* ---- этап 2: стадии, подсветка избранного, одноразовая анимация, погода ---- */
 const STAGE_TOP={ruined:'#5a5e66',s1:'#6e5d48',s3:'#8f7450',s5:'#5f8fa8',s10:'#d4a82f'};
 function stageOf(level){const l=+level||0;return l<=0?'ruined':l<3?'s1':l<5?'s3':l<10?'s5':'s10'}
 function topColor(b){return STAGE_TOP[stageOf(b.level)]}
 let prevLevels=null,anims={};
 // анимация только при росте уровня с прошлого показа карты; первый показ — без анимации
 function noteLevels(d){
  const cur={};(d.buildings||[]).forEach(b=>cur[b.id]=b.level);
  if(prevLevels){for(const id in cur){if(prevLevels[id]!==undefined&&cur[id]>prevLevels[id])anims[id]=performance.now()}}
  prevLevels=cur;
 }
 function drawFeatured(b){
  const f=data.cl&&data.cl.map&&data.cl.map.featured;
  if(f!==b.id)return;
  const sz=SIZE[b.tier]||50;
  ctx.strokeStyle='rgba(255,200,90,.9)';ctx.lineWidth=3;ctx.setLineDash([6,5]);
  ctx.strokeRect(b.x-sz/2-8,b.y-sz/2-8,sz+16,sz+16);ctx.setLineDash([]);
 }
 function drawLevelUp(b,now){
  const a=anims[b.id];if(a===undefined)return;
  const t=(now-a)/1100;
  if(t>=1){delete anims[b.id];return}
  const sz=SIZE[b.tier]||50;
  ctx.strokeStyle=`rgba(255,215,90,${(1-t).toFixed(3)})`;ctx.lineWidth=4;
  ctx.beginPath();ctx.ellipse(b.x,b.y,sz*(.6+t*.8),sz*(.4+t*.5),0,0,7);ctx.stroke();
 }
 // погода: косметика в экранных координатах, без постоянного цикла анимации
 function drawWeather(){
  const w=data.cl&&data.cl.weather;if(!w)return;
  ctx.setTransform(dpr,0,0,dpr,0,0);
  if(w.kind==='rain'){
   ctx.fillStyle='rgba(40,70,110,.18)';ctx.fillRect(0,0,cv.width,cv.height);
   ctx.strokeStyle='rgba(180,210,255,.35)';ctx.lineWidth=1;ctx.beginPath();
   for(let i=0;i<70;i++){const x=rnd(i+3000)*cv.width,y=rnd(i+3100)*cv.height;ctx.moveTo(x,y);ctx.lineTo(x-5*dpr,y+12*dpr)}
   ctx.stroke();
  }else if(nightAmt<.3){ctx.fillStyle='rgba(255,200,80,.06)';ctx.fillRect(0,0,cv.width,cv.height)}
  ctx.setTransform(dpr*view.s,0,0,dpr*view.s,dpr*view.x,dpr*view.y);
 }

 // горящее здание: красная рамка и значок огня (статично, без анимации)
 function drawFire(b){
  const f=data.cl&&data.cl.fire&&data.cl.fire.active;
  if(!f||f.bid!==b.id)return;
  const sz=SIZE[b.tier]||50;
  ctx.strokeStyle='rgba(255,90,40,.95)';ctx.lineWidth=3;
  ctx.strokeRect(b.x-sz/2-10,b.y-sz/2-10,sz+20,sz+20);
  ctx.font=`${Math.round(sz*.4)}px system-ui`;ctx.textAlign='center';ctx.textBaseline='middle';
  ctx.fillText('🔥',b.x+sz/2,b.y-sz/2-10);
 }

 // ---- Kumar World: персонажи игроков поверх карты. Координаты присылает сервер, здесь только отрисовка ----
 let actors=[],actorFrameAt=0,keysBound=false,keyVec={x:0,y:0};
 function setActors(list){
  const prev=new Map(actors.map(a=>[a.id,a]));
  actors=list.map(a=>{const old=prev.get(a.id);return {...a,dx:old?old.dx:a.x,dy:old?old.dy:a.y}});
  requestDraw();
 }
 function actorAt(p){
  let best=null,bd=22;
  for(const a of actors){if(a.me)continue;const d=Math.hypot(a.x-p.x,a.y-p.y);if(d<bd){bd=d;best=a}}
  return best;
 }
 // плавное движение: каждый кадр приближаем отображаемую точку к серверной
 function stepActors(){
  const now=performance.now(),dt=actorFrameAt?Math.min(64,now-actorFrameAt):16.7;actorFrameAt=now;
  const alpha=1-Math.exp(-dt/85);
  let moving=false;
  for(const a of actors){const ex=a.x-a.dx,ey=a.y-a.dy;
   if(Math.abs(ex)>0.25||Math.abs(ey)>0.25){a.dx+=ex*alpha;a.dy+=ey*alpha;moving=true}else{a.dx=a.x;a.dy=a.y}}
  return moving;
 }
 function drawActors(){
  if(!actors.length)return;
  ctx.save();ctx.textAlign='center';ctx.textBaseline='alphabetic';
  for(const a of actors){
   ctx.fillStyle='#000a';ctx.beginPath();ctx.ellipse(a.dx,a.dy+2,9,4,0,0,7);ctx.fill();
   ctx.font='20px system-ui';ctx.fillStyle='#fff';ctx.fillText(a.avatar||'🧑',a.dx,a.dy-4);
   ctx.font='bold 11px system-ui';const label=a.me?'Ты':(a.name||'…');const tw=ctx.measureText(label).width+10;
   ctx.fillStyle='#0b0d10cc';ctx.fillRect(a.dx-tw/2,a.dy-30,tw,14);
   ctx.fillStyle=a.me?'#ffc83d':'#fff';ctx.fillText(label,a.dx,a.dy-19);
   ctx.fillStyle=a.online===false?'#888':'#3ddc84';ctx.beginPath();ctx.arc(a.dx+tw/2-2,a.dy-30,3,0,7);ctx.fill();
  }
  ctx.restore();
 }
 function draw(){
  raf=0;if(!ctx||!data)return;
  // Камера следует за подтверждённой сервером позицией локального игрока.
  if(followMe){const me=actors.find(a=>a.me);if(me){view.x=cv.clientWidth/2-me.dx*view.s;view.y=cv.clientHeight/2-me.dy*view.s;clampView()}}
  nightAmt=ambientNight();
  const key=String(data.city_level);
  if(bgCache.key!==key)bgCache={key,cv:buildBackground(data.city_level)};
  ctx.setTransform(1,0,0,1,0,0);ctx.clearRect(0,0,cv.width,cv.height);
  ctx.setTransform(dpr*view.s,0,0,dpr*view.s,dpr*view.x,dpr*view.y);
  ctx.drawImage(bgCache.cv,0,0,W,H);
  const sel=window.__KUMAR_EVO_SEL,tnow=performance.now();
  data.buildings.slice().sort((a,b)=>a.y-b.y).forEach(b=>{
   drawBuilding(b);
   drawFeatured(b);
   drawFire(b);
   drawLevelUp(b,tnow);
   if(b.id===sel){const sz=SIZE[b.tier]||50,hh=HEIGHT[b.tier]||30;ctx.strokeStyle='#ffc83d';ctx.lineWidth=3;ctx.strokeRect(b.x-sz/2-4,b.y-sz/2-4-hh,sz+8,sz+hh+8)}
  });
  drawNight();
  drawWeather();
  stepNpcs(npcTargets());
  drawNpcs();
  if(stepActors())requestDraw();
  drawActors();
  if(Object.keys(anims).length)requestDraw();
 }
 function requestDraw(){if(!raf)raf=requestAnimationFrame(draw)}
 function clampView(){
  const vw=cv.clientWidth,vh=cv.clientHeight;
  view.s=Math.max(MIN_S,Math.min(MAX_S,view.s));
  const mw=W*view.s,mh=H*view.s;
  view.x=mw<vw?(vw-mw)/2:Math.max(vw-mw-40,Math.min(40,view.x));
  view.y=mh<vh?(vh-mh)/2:Math.max(vh-mh-40,Math.min(40,view.y));
 }
 function fit(){const vw=cv.clientWidth,vh=cv.clientHeight;view.s=Math.min(vw/W,vh/H)*.98;view.x=0;view.y=0;clampView()}
 function toWorld(px,py){return {x:(px-view.x)/view.s,y:(py-view.y)/view.s}}
 function hitNpc(p){
  let best=null;
  Object.keys(npcPos).forEach(id=>{const q=npcPos[id];if(Math.hypot(q.x-p.x,q.y-p.y)<16){best=id}});
  return best;
 }
 function hit(px,py){
  const p=toWorld(px,py);
  const npc=hitNpc(p);if(npc)return {npc};
  let best=null;
  for(const b of data.buildings){
   const sz=SIZE[b.tier]||50,hh=HEIGHT[b.tier]||30;
   if(p.x>=b.x-sz/2&&p.x<=b.x+sz/2&&p.y>=b.y-sz/2-hh&&p.y<=b.y+sz/2){if(!best||b.y>best.y)best=b}
  }
  return best?{building:best}:null;
 }
 function local(e){const r=cv.getBoundingClientRect();return{x:e.clientX-r.left,y:e.clientY-r.top}}

 function bind(){
  cv.addEventListener('pointerdown',e=>{cv.setPointerCapture(e.pointerId);pointers.set(e.pointerId,local(e));moved=0;
    if(pointers.size===2){const [a,b]=[...pointers.values()];gesture={d:Math.hypot(a.x-b.x,a.y-b.y),s:view.s}}});
  cv.addEventListener('pointermove',e=>{if(!pointers.has(e.pointerId))return;const p=local(e),prev=pointers.get(e.pointerId);
    pointers.set(e.pointerId,p);
    if(pointers.size===1){followMe=false;view.x+=p.x-prev.x;view.y+=p.y-prev.y;moved+=Math.abs(p.x-prev.x)+Math.abs(p.y-prev.y);clampView();requestDraw()}
    else if(pointers.size===2&&gesture){const [a,b]=[...pointers.values()];const d=Math.hypot(a.x-b.x,a.y-b.y);
      const mx=(a.x+b.x)/2,my=(a.y+b.y)/2,w0=toWorld(mx,my);view.s=gesture.s*(d/gesture.d);clampView();
      view.x=mx-w0.x*view.s;view.y=my-w0.y*view.s;clampView();moved=99;requestDraw()}});
  const end=e=>{const was=pointers.size;pointers.delete(e.pointerId);
    if(was===1&&moved<8){const p=local(e);const h=hit(p.x,p.y);
      // режим Kumar World: тап по зданию = перейти туда, NPC и панель города не трогаем
      if(data&&data.pick==='world'){const wp=toWorld(p.x,p.y),ac=actorAt(wp);
        if(ac){if(window.__KUMAR_WORLD_PLAYER)window.__KUMAR_WORLD_PLAYER(ac.id)}
        else if(h&&h.building){if(window.__KUMAR_WORLD_PICK)window.__KUMAR_WORLD_PICK(h.building.id)}
        else if(window.__KUMAR_WORLD_GROUND)window.__KUMAR_WORLD_GROUND(Math.round(wp.x),Math.round(wp.y))}
      else if(h&&h.npc&&window.__KUMAR_EVO_NPC)window.__KUMAR_EVO_NPC(h.npc);
      else if(h&&h.building&&window.__KUMAR_EVO_SELECT)window.__KUMAR_EVO_SELECT(h.building.id)}
    if(pointers.size<2)gesture=null};
  cv.addEventListener('pointerup',end);cv.addEventListener('pointercancel',e=>{pointers.delete(e.pointerId);gesture=null});
  cv.addEventListener('wheel',e=>{e.preventDefault();const p=local(e),w0=toWorld(p.x,p.y);view.s*=e.deltaY<0?1.12:1/1.12;clampView();view.x=p.x-w0.x*view.s;view.y=p.y-w0.y*view.s;clampView();requestDraw()},{passive:false});
 }

 function bindJoystick(){
  const joy=host&&host.querySelector('.kw-joy');
  const knob=host&&host.querySelector('.kw-joy-knob');
  if(!joy||joy.dataset.bound)return;
  joy.dataset.bound='1';
  let active=null,cx=0,cy=0;
  const reset=()=>{active=null;joyActive=false;if(knob)knob.style.transform='translate(0,0)';if(window.__KUMAR_WORLD_INPUT)window.__KUMAR_WORLD_INPUT(0,0)};
  joy.addEventListener('pointerdown',e=>{e.preventDefault();active=e.pointerId;joy.setPointerCapture(e.pointerId);const r=joy.getBoundingClientRect();cx=r.left+r.width/2;cy=r.top+r.height/2;update(e)});
  const update=e=>{if(active!==e.pointerId)return;const max=joy.clientWidth*.32;let dx=e.clientX-cx,dy=e.clientY-cy;const d=Math.hypot(dx,dy);if(d>max){dx*=max/d;dy*=max/d}if(knob)knob.style.transform=`translate(${dx}px,${dy}px)`;const n=Math.hypot(dx,dy);joyActive=n>7;followMe=true;if(window.__KUMAR_WORLD_INPUT)window.__KUMAR_WORLD_INPUT(joyActive?dx/max:0,joyActive?dy/max:0);requestDraw()};
  joy.addEventListener('pointermove',update);joy.addEventListener('pointerup',reset);joy.addEventListener('pointercancel',reset);joy.addEventListener('lostpointercapture',reset);
}
function bindKeyboard(){
  if(keysBound)return;keysBound=true;
  const map={w:[0,-1],arrowup:[0,-1],s:[0,1],arrowdown:[0,1],a:[-1,0],arrowleft:[-1,0],d:[1,0],arrowright:[1,0]};
  const isTyping=e=>{const t=e.target;return t&&(t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))};
  const publish=()=>{let x=0,y=0;for(const k of Object.keys(map))if(keyVec[k]){x+=map[k][0];y+=map[k][1]}const m=Math.hypot(x,y)||1;if(window.__KUMAR_WORLD_INPUT)window.__KUMAR_WORLD_INPUT(x/m,y/m);if(x||y){followMe=true;requestDraw()}};
  window.addEventListener('keydown',e=>{const k=e.key.toLowerCase();if(!map[k]||isTyping(e)||!host||!host.isConnected)return;e.preventDefault();if(!keyVec[k]){keyVec[k]=true;publish()}});
  const release=e=>{const k=e.key.toLowerCase();if(!map[k]||!keyVec[k])return;delete keyVec[k];publish()};
  window.addEventListener('keyup',release);
  window.addEventListener('blur',()=>{keyVec={};if(window.__KUMAR_WORLD_INPUT)window.__KUMAR_WORLD_INPUT(0,0)});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){keyVec={};if(window.__KUMAR_WORLD_INPUT)window.__KUMAR_WORLD_INPUT(0,0)}});
}
function mount(d){
  host=document.getElementById('city-map');if(!host)return;
  data=d;noteLevels(d);bindKeyboard();
  if(!cv){
   host.style.position='relative';
   cv=document.createElement('canvas');cv.style.cssText='width:100%;height:100%;display:block;touch-action:none;cursor:pointer';
   host.appendChild(cv);ctx=cv.getContext('2d');bind();
   try{ro=new ResizeObserver(()=>{resize();requestDraw()});ro.observe(host)}catch(_){}
  }else if(!host.contains(cv)){host.appendChild(cv)}
  bindJoystick();
  resize();
  if(!fitted){fit();fitted=true}else clampView();
  requestDraw();
  // лёгкий тик: жители ходят и день сменяется, без постоянного цикла анимации
  if(!npcTimer)npcTimer=setInterval(()=>{if(!host||!host.isConnected)return;if(!document.hidden)requestDraw()},200);
 }
 function resize(){
  if(!host||!cv)return;
  dpr=Math.min(window.devicePixelRatio||1,2);
  const w=host.clientWidth||320,h=host.clientHeight||380;
  cv.width=Math.round(w*dpr);cv.height=Math.round(h*dpr);
 }
 window.KumarCity={mount,fit:()=>{followMe=true;fit();requestDraw()},setActors,follow:()=>{followMe=true;requestDraw()}};
})();
