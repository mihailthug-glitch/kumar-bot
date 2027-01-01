/* Kumar City Map — карта Кумаргорода.
   Этап 3: объёмные здания, руины, стадии и уровни. Этап 6: жители по расписанию,
   день и ночь по локальным часам устройства (чисто визуально, на экономику не влияет).
   Перерисовка по запросу; при показе жителей — лёгкий тик 5 кадров/с. */
(()=>{
 'use strict';
 const W=1000,H=800,MIN_S=.35,MAX_S=2.6;
 const SIZE={small:40,medium:50,large:64,central:78,unique:72};
 const C={ground:'#1d2a22',grass:'#24402c',park:'#2a6a3a',water:'#183a58',road:'#2d3238',roadEdge:'#40464f',line:'#c9b458'};
 let host=null,cv=null,ctx=null,dpr=1,view={s:0,x:0,y:0},data=null,raf=0,fitted=false,tick=0,followMe=true,joyActive=false;
 let bgCache={key:'',cv:null},pointers=new Map(),gesture=null,moved=0,ro=null,npcTimer=0,npcPos={},nightAmt=0;
 let lampList=null;
 // Живой трафик и прохожие — локальная визуальная симуляция, не меняет серверную экономику/координаты игроков.
 let trafficAt=0,walkerAt=0;
 const traffic=[
  {x:-90,y:408,dir:1,speed:62,color:'#c94f43',lane:'h'},
  {x:1090,y:432,dir:-1,speed:48,color:'#d5b44c',lane:'h'},
  {x:270,y:408,dir:1,speed:38,color:'#477fa2',lane:'h'},
  {x:730,y:432,dir:-1,speed:57,color:'#d8d8d0',lane:'h'},
  {x:488,y:-90,dir:1,speed:43,color:'#6d9b60',lane:'v'},
  {x:512,y:890,dir:-1,speed:52,color:'#9b668e',lane:'v'},
  {x:180,y:-120,dir:1,speed:34,color:'#b77b45',lane:'v'},
  {x:880,y:920,dir:-1,speed:40,color:'#5b9b91',lane:'v'}
 ];
 const walkerRoutes=[
  [[35,378],[105,378],[105,462],[35,462]],[[245,378],[390,378],[390,462],[245,462]],
  [[550,378],[820,378],[820,462],[550,462]],[[920,378],[970,378],[970,462],[920,462]],
  [[90,70],[90,340],[230,340],[230,70]],[[270,500],[270,740],[430,740],[430,500]],
  [[550,500],[550,680],[820,680],[820,500]],[[930,80],[930,340],[840,340],[840,80]]
 ];
 const walkers=walkerRoutes.map((route,i)=>({route,seg:i%route.length,t:(i*.137)%1,speed:18+(i%4)*5,phase:i*.9,skin:['#e8c39b','#c98f68','#f0d8b0'][i%3],shirt:['#5c91bd','#d0a34d','#b75d58','#679a6a'][i%4]}));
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
  // Тротуары и бордюры: отдельные полосы делают кварталы читаемыми сверху.
  roads.forEach(([x1,y1,x2,y2])=>{
   const vertical=x1===x2;
   g.strokeStyle='#777b70';g.lineWidth=48;g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke();
   g.strokeStyle='#b4b2a0';g.lineWidth=42;g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke();
   g.strokeStyle=C.road;g.lineWidth=30;g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke();
   g.strokeStyle='#555b61';g.lineWidth=1.2;g.setLineDash([3,5]);g.beginPath();g.moveTo(x1+(vertical?21:0),y1+(vertical?0:21));g.lineTo(x2+(vertical?21:0),y2+(vertical?0:21));g.stroke();g.setLineDash([]);
  });
  // Разметка полос, переходы и стоп-линии.
  g.strokeStyle='#e7d99a';g.lineWidth=2;g.setLineDash([18,16]);
  [[0,420,1000,420],[500,0,500,800],[120,0,200,800],[860,0,900,800]].forEach(([x1,y1,x2,y2])=>{g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke()});g.setLineDash([]);
  const crosswalk=(x,y,vertical)=>{g.save();g.translate(x,y);if(vertical)g.rotate(Math.PI/2);g.fillStyle='#d9ded6';for(let i=0;i<7;i++)g.fillRect(-28+i*9,-19,5,38);g.restore()};
  [[500,398,false],[500,442,false],[120,398,false],[200,442,false],[860,398,false],[900,442,false],[480,420,true],[520,420,true]].forEach(a=>crosswalk(...a));
  // Островки зелени и деревья с компактными тенями.
  for(let i=0;i<26;i++){
   const x=35+rnd(i+430)*930,y=35+rnd(i+530)*740;
   const onRoad=(Math.abs(y-420)<34)||(Math.abs(x-500)<34)||(Math.abs(x-160)<34)||(Math.abs(x-880)<34);
   if(onRoad||(x>430&&x<600&&y>490&&y<620))continue;
   g.fillStyle='#17291d';g.beginPath();g.ellipse(x+2,y+5,10,7,0,0,7);g.fill();
   g.fillStyle=i%3?'#347447':'#477e43';g.beginPath();g.arc(x,y,8+rnd(i+9)*5,0,7);g.fill();
   g.strokeStyle='#75a45b';g.lineWidth=1;g.beginPath();g.arc(x-2,y-2,4,0,5);g.stroke();
  }
  // Парковые дорожки, лавочки и фонари.
  g.strokeStyle='#a7a28a';g.lineWidth=7;g.beginPath();g.moveTo(455,550);g.quadraticCurveTo(510,525,575,565);g.stroke();
  for(let i=0;i<4;i++){const x=462+i*34,y=585+(i%2)*8;g.fillStyle='#6b4c32';g.fillRect(x,y,18,4);g.fillStyle='#b58a54';g.fillRect(x,y-2,18,2)}
  for(let i=0;i<10;i++){const x=80+rnd(i+1500)*840,y=70+rnd(i+1600)*660;if(Math.abs(y-420)<38||Math.abs(x-500)<38||Math.abs(x-160)<38||Math.abs(x-880)<38)continue;g.fillStyle='#20272a';g.beginPath();g.arc(x,y,3,0,7);g.fill();g.strokeStyle='#b5b8a5';g.lineWidth=1;g.beginPath();g.arc(x,y,5,0,7);g.stroke()}
  // Динамические автомобили рисуются отдельным слоем в drawTraffic().
  if(level>=2){g.fillStyle='#ffd36a';lamps().forEach(([x,y])=>{g.beginPath();g.arc(x,y,2.2,0,7);g.fill()});}
  return c;
 }

 function buildTerritoryBackground(){
  const c=buildBackground(4),g=c.getContext('2d');
  // Background remains scenery, never looks like an interactive building.
  // Actual catalog buildings have explicit high-contrast touch markers.
  g.save();
  g.font='800 16px system-ui';g.fillStyle='#9db9af4a';g.textAlign='center';
  g.fillText('СЕВЕРНЫЙ РАЙОН',500,88);g.fillText('ЦЕНТР',500,350);g.fillText('ЮЖНЫЙ РАЙОН',490,674);
  g.restore();return c;
 }
 function drawTerritoryBuilding(b){
  const sz=(SIZE[b.tier]||50)*1.13,half=sz/2,x=b.x-half,y=b.y-half;
  const h=7+(b.tier==='large'?8:b.tier==='central'||b.tier==='unique'?12:4);
  const palette={commercial:'#758c7f',residential:'#7897a0',city:'#8c8d9d',state:'#7a8584'};
  const roof=palette[b.category]||'#7c938b',ctl=b.control,op=b.operation,owned=ctl?.kind==='owned',mine=ctl?.mine;
  const col=op?'#f7ad59':mine?'#6df0bf':ctl?.clan?['#b28bfb','#ed8b88','#73bdff','#f0cd7a','#77d3b5'][hash(ctl.clan.id)%5]:'#90b0b4';
  ctx.save();
  if(b.claimable){
   ctx.fillStyle=col+(ctl||op?'28':'0b');ctx.fillRect(x-10,y-h-10,sz+20,sz+h+20);
   ctx.strokeStyle=col+(ctl||op?'cc':'55');ctx.lineWidth=ctl||op?3:1.6;
   if(op)ctx.setLineDash([6,4]);ctx.strokeRect(x-7,y-h-7,sz+14,sz+h+14);ctx.setLineDash([]);
  }
  // 2.5D depth, facade, roof vents and lit windows.
  ctx.fillStyle='#06131679';ctx.fillRect(x+7,y+6,sz+4,sz+4);
  ctx.fillStyle=shade(roof,-.48);ctx.fillRect(x,y,sz,sz+h*.32);
  ctx.beginPath();ctx.moveTo(x+sz,y-h);ctx.lineTo(x+sz+7,y-h+5);ctx.lineTo(x+sz+7,y+sz);ctx.lineTo(x+sz,y+sz+h*.32);ctx.closePath();ctx.fill();
  ctx.fillStyle=shade(roof,.14);ctx.fillRect(x,y-h,sz,sz);
  ctx.strokeStyle=shade(roof,.52);ctx.lineWidth=1.6;ctx.strokeRect(x,y-h,sz,sz);
  ctx.fillStyle=shade(roof,-.18);ctx.fillRect(x+6,y-h+6,sz-12,sz-12);
  ctx.strokeStyle='#e3f0e03a';ctx.strokeRect(x+6,y-h+6,sz-12,sz-12);
  ctx.fillStyle='#142d33';ctx.fillRect(x+sz*.18,y-h+sz*.18,sz*.26,sz*.15);ctx.fillRect(x+sz*.58,y-h+sz*.18,sz*.2,sz*.2);
  ctx.fillStyle='#e4c88b';for(let i=0;i<Math.floor(sz/12);i++)ctx.fillRect(x+6+i*11,y+sz-h*.4,5,3);
  ctx.fillStyle='#0b1c22cc';ctx.beginPath();ctx.arc(b.x,y-h+sz*.54,sz*.24,0,Math.PI*2);ctx.fill();
  ctx.font=`${Math.round(sz*.38)}px system-ui`;ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillStyle='#fff';ctx.fillText(b.emoji,b.x,y-h+sz*.54);
  if(b.claimable){
   const radius=Math.max(12,7/view.s),px=b.x,py=y+sz+radius*.85;
   ctx.fillStyle='#0c2026ee';ctx.strokeStyle=b.base?'#f3d37e':col;ctx.lineWidth=Math.max(1.7,1/view.s);ctx.beginPath();ctx.arc(px,py,radius,0,Math.PI*2);ctx.fill();ctx.stroke();
   ctx.fillStyle=b.base?'#f3d37e':col;ctx.font='bold '+Math.max(15,10/view.s)+'px system-ui';ctx.textBaseline='middle';ctx.fillText(op?'!':b.base?'★':owned?'◆':ctl?'◈':'◇',px,py);
   if(view.s>.58||ctl||op){
    const text=ctl?.clan?.name||b.name,label=String(text).slice(0,12);
    ctx.font='700 '+Math.max(11,8/view.s)+'px system-ui';const width=ctx.measureText(label).width+8;
    ctx.fillStyle='#0a1b22dd';ctx.fillRect(px-width/2,py+radius+2,width,Math.max(13,10/view.s));
    ctx.fillStyle='#eaf3f0';ctx.fillText(label,px,py+radius+Math.max(8,6/view.s));
   }
  }
  ctx.restore();
 }

 function drawBuilding(b){
  if(data?.pick==='territory'){drawTerritoryBuilding(b);return}
  // Чистый вид сверху: здание — плоский footprint, без псевдо-высоты и боковых стен.
  const sz=SIZE[b.tier]||50,seed=hash(b.id),x=b.x-sz/2,y=b.y-sz/2;
  const ruined=b.status==='ruined',top=ruined?'#555a60':topColor(b);
  ctx.save();
  ctx.fillStyle='rgba(0,0,0,.28)';ctx.fillRect(x+4,y+5,sz,sz);
  ctx.fillStyle=ruined?'#34383e':shade(top,-.28);ctx.fillRect(x-2,y-2,sz+4,sz+4);
  ctx.fillStyle=top;ctx.fillRect(x,y,sz,sz);
  ctx.strokeStyle=ruined?'#777d84':'#d7e1ce';ctx.globalAlpha=.72;ctx.lineWidth=2;ctx.strokeRect(x+1,y+1,sz-2,sz-2);ctx.globalAlpha=1;
  // Плоские детали крыши и световые панели читаются именно сверху.
  ctx.fillStyle=ruined?'#25292e':shade(top,.18);ctx.fillRect(x+sz*.12,y+sz*.12,sz*.76,sz*.76);
  ctx.strokeStyle=ruined?'#777':'#ffffff35';ctx.lineWidth=1;ctx.strokeRect(x+sz*.12,y+sz*.12,sz*.76,sz*.76);
  if(!ruined){
   // Кровля с разными техдеталями, вентиляцией и световыми окнами.
   ctx.fillStyle='#18252b';
   const n=Math.max(2,Math.floor(sz/19));
   for(let i=0;i<n;i++){
    const wx=x+sz*.23+i*(sz*.54/Math.max(1,n-1))-3;
    ctx.fillRect(wx,y+sz*.22,6,4);ctx.fillRect(wx,y+sz*.72,6,4);
   }
   ctx.fillStyle='#35464b';ctx.fillRect(x+sz*.38,y+sz*.36,sz*.24,sz*.20);
   ctx.strokeStyle='#b8c9c4';ctx.lineWidth=1;ctx.strokeRect(x+sz*.38,y+sz*.36,sz*.24,sz*.20);
   ctx.fillStyle='#26353a';ctx.fillRect(x+sz*.43,y+sz*.40,sz*.14,sz*.12);
   ctx.fillStyle='#d6d0b0';ctx.fillRect(x+sz*.19,y+sz*.57,sz*.12,sz*.08);
   ctx.fillStyle='#e7d4a0';ctx.fillRect(b.x-5,y+sz-5,10,5);
   ctx.fillStyle='#26343a';ctx.fillRect(b.x-2,y+sz-5,4,5);
   if(b.level>=10){ctx.fillStyle='#ffe27a';ctx.beginPath();ctx.arc(b.x,y+5,3,0,7);ctx.fill()}
  }else{
   ctx.strokeStyle='#202429';ctx.lineWidth=3;
   for(let i=0;i<5;i++){ctx.beginPath();ctx.moveTo(x+rnd(seed+i)*sz,y+rnd(seed+i+10)*sz);ctx.lineTo(x+rnd(seed+i+20)*sz,y+rnd(seed+i+30)*sz);ctx.stroke()}
  }
  ctx.font=`${Math.round(sz*.38)}px system-ui`;ctx.textAlign='center';ctx.textBaseline='middle';
  ctx.globalAlpha=ruined?.55:1;ctx.fillStyle='#fff';ctx.fillText(b.emoji,b.x,b.y);ctx.globalAlpha=1;
  ctx.fillStyle='#0b0d10dd';ctx.fillRect(b.x-13,y+sz+3,26,13);
  ctx.font='bold 10px system-ui';ctx.fillStyle='#fff';ctx.fillText(String(b.level||1)+'/10',b.x,b.y+sz/2+9.5);
  ctx.restore();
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
  let moving=false;
  for(const t of targets){
   const p=npcPos[t.id]||(npcPos[t.id]={x:t.tx,y:t.ty});
   const dx=t.tx-p.x,dy=t.ty-p.y,d=Math.hypot(dx,dy);
   if(d>1.5){const step=Math.min(d,1.8);p.x+=dx/d*step;p.y+=dy/d*step;p.walk=Math.atan2(dy,dx);p.phase=(p.phase||0)+.22;moving=true}
   else {p.x=t.tx;p.y=t.ty;p.phase=(p.phase||0)+.04}
   p.name=t.name;p.emoji=t.emoji;p.target=true;
  }
  Object.keys(npcPos).forEach(k=>{if(!targets.find(t=>t.id===k))delete npcPos[k]});
  return moving;
 }
 function drawNpcs(){
  const sel=window.__KUMAR_EVO_NPC_SEL;
  Object.keys(npcPos).forEach(id=>{
   const p=npcPos[id],s=Math.sin(p.phase||0)*2;
   ctx.save();ctx.translate(p.x,p.y);
   ctx.fillStyle='rgba(0,0,0,.38)';ctx.beginPath();ctx.ellipse(0,7,6,2.8,0,0,7);ctx.fill();
   ctx.strokeStyle='#26352d';ctx.lineWidth=2.2;ctx.lineCap='round';ctx.beginPath();ctx.moveTo(-2,3);ctx.lineTo(-3+s,8);ctx.moveTo(2,3);ctx.lineTo(3-s,8);ctx.stroke();
   ctx.fillStyle=sel===id?'#ffc83d':'#4a7fb8';ctx.beginPath();ctx.roundRect(-3.5,-2,7,7,2);ctx.fill();
   ctx.fillStyle='#f0d8b0';ctx.beginPath();ctx.arc(0,-5,3.5,0,7);ctx.fill();
   if(sel===id){ctx.strokeStyle='#ffc83d';ctx.lineWidth=1.5;ctx.beginPath();ctx.arc(0,0,11,0,7);ctx.stroke()}
   ctx.restore();
  });
 }
 function drawTraffic(){
  const now=performance.now(),dt=trafficAt?Math.min(.12,(now-trafficAt)/1000):.04;trafficAt=now;
  for(const c of traffic){
   if(c.lane==='h'){c.x+=c.dir*c.speed*dt;if(c.dir>0&&c.x>W+45)c.x=-45;if(c.dir<0&&c.x<-45)c.x=W+45}
   else {c.y+=c.dir*c.speed*dt;if(c.dir>0&&c.y>H+45)c.y=-45;if(c.dir<0&&c.y<-45)c.y=H+45}
   const angle=c.lane==='h'?(c.dir>0?0:Math.PI):(c.dir>0?Math.PI/2:-Math.PI/2);
   ctx.save();ctx.translate(c.x,c.y);ctx.rotate(angle);
   ctx.fillStyle='#0009';ctx.beginPath();ctx.ellipse(1,3,15,9,0,0,7);ctx.fill();
   ctx.fillStyle='#101820';ctx.fillRect(-15,-8,30,16);
   ctx.fillStyle=c.color;ctx.fillRect(-13,-7,26,14);
   ctx.fillStyle='#9dc4d0';ctx.fillRect(-6,-6,10,12);
   ctx.fillStyle='#668995';ctx.fillRect(5,-6,5,12);
   ctx.fillStyle='#ffe9a2';ctx.fillRect(12,-6,2,4);ctx.fillRect(12,2,2,4);
   ctx.fillStyle='#d94c42';ctx.fillRect(-14,-6,2,4);ctx.fillRect(-14,2,2,4);
   ctx.restore();
  }
 }
 function drawWalkers(){
  const now=performance.now(),dt=walkerAt?Math.min(.12,(now-walkerAt)/1000):.04;walkerAt=now;
  walkers.forEach((w,i)=>{
   const a=w.route[w.seg],b=w.route[(w.seg+1)%w.route.length],len=Math.hypot(b[0]-a[0],b[1]-a[1])||1;
   w.t+=w.speed*dt/len;if(w.t>=1){w.t-=1;w.seg=(w.seg+1)%w.route.length}
   const aa=w.route[w.seg],bb=w.route[(w.seg+1)%w.route.length],x=aa[0]+(bb[0]-aa[0])*w.t,y=aa[1]+(bb[1]-aa[1])*w.t;
   const angle=Math.atan2(bb[1]-aa[1],bb[0]-aa[0]),swing=Math.sin(now/115+w.phase)*2;
   ctx.save();ctx.translate(x,y);ctx.rotate(angle);
   ctx.fillStyle='#0007';ctx.beginPath();ctx.ellipse(0,5,5,2.4,0,0,7);ctx.fill();
   ctx.strokeStyle='#27302c';ctx.lineWidth=1.8;ctx.lineCap='round';ctx.beginPath();ctx.moveTo(-1,2);ctx.lineTo(-2+swing,6);ctx.moveTo(1,2);ctx.lineTo(2-swing,6);ctx.stroke();
   ctx.fillStyle=w.shirt;ctx.beginPath();ctx.roundRect(-3,-3,6,7,2);ctx.fill();
   ctx.fillStyle=w.skin;ctx.beginPath();ctx.arc(0,-5,3,0,7);ctx.fill();
   ctx.restore();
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
  if(followMe&&data.pick==='world'){const me=actors.find(a=>a.me);if(me){view.x=cv.clientWidth/2-me.dx*view.s;view.y=cv.clientHeight/2-me.dy*view.s;clampView()}}
  nightAmt=ambientNight();
  const key=String(data.city_level)+':'+String(data.pick||'legacy');
  if(bgCache.key!==key)bgCache={key,cv:data.pick==='territory'?buildTerritoryBackground():buildBackground(data.city_level)};
  ctx.setTransform(1,0,0,1,0,0);ctx.clearRect(0,0,cv.width,cv.height);
  ctx.setTransform(dpr*view.s,0,0,dpr*view.s,dpr*view.x,dpr*view.y);
  ctx.drawImage(bgCache.cv,0,0,W,H);
  const sel=window.__KUMAR_EVO_SEL,tnow=performance.now();
  data.buildings.slice().sort((a,b)=>a.y-b.y).forEach(b=>{
   drawBuilding(b);
   drawFeatured(b);
   drawFire(b);
   if(data.pick!=='territory')drawLevelUp(b,tnow);
   if(b.id===sel){const sz=SIZE[b.tier]||50;ctx.strokeStyle='#ffc83d';ctx.lineWidth=3;ctx.strokeRect(b.x-sz/2-4,b.y-sz/2-4,sz+8,sz+8)}
  });
  drawNight();
  drawWeather();
  drawTraffic();
  drawWalkers();
  const npcMoving=stepNpcs(npcTargets());
  drawNpcs();
  if(npcMoving||(data.pick==='world'&&stepActors())||(data&&data.pick==='world'))requestDraw();
  if(data.pick==='world')drawActors();
  if(data.pick!=='territory'&&Object.keys(anims).length)requestDraw();
 }
 function requestDraw(){if(pins)layoutPins();if(!raf)raf=requestAnimationFrame(draw)}
 function clampView(){
  const vw=cv.clientWidth,vh=cv.clientHeight;
  view.s=Math.max(data?.pick==='territory'?Math.min(MIN_S,vw/W*.98,vh/H*.98):MIN_S,Math.min(MAX_S,view.s));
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
  const npc=data.pick==='territory'?null:hitNpc(p);if(npc)return {npc};
  let best=null;
  for(const b of data.buildings){
   const sz=SIZE[b.tier]||50;
   if(data.pick==='territory'){
    const screenX=b.x*view.s+view.x,screenY=b.y*view.s+view.y;
    const half=Math.max(16,sz*view.s*.565+4);
    if(Math.abs(px-screenX)<=half&&Math.abs(py-screenY)<=half+8&&
       (!best||Math.hypot(p.x-b.x,p.y-b.y)<Math.hypot(p.x-best.x,p.y-best.y)))best=b;
   }else if(p.x>=b.x-sz/2&&p.x<=b.x+sz/2&&p.y>=b.y-sz/2&&p.y<=b.y+sz/2&&(!best||b.y>best.y))best=b;

  }
  return best?{building:best}:null;
 }
 let pins=null,pressOrigin=null,pinPressed=null,territoryDrag=false,lastPointerEnd=0;
 function local(e){const r=cv.getBoundingClientRect();return{x:(e.clientX-r.left)*cv.clientWidth/(r.width||1),y:(e.clientY-r.top)*cv.clientHeight/(r.height||1)}}
 function selectTerritory(id){if(id&&data?.pick==='territory'&&window.__KUMAR_TERRITORY_SELECT)window.__KUMAR_TERRITORY_SELECT(id)}
 function layoutPins(){
  if(!pins||data?.pick!=='territory'||!pins.isConnected)return;
  const key=[view.x,view.y,view.s,cv.clientWidth,cv.clientHeight,pins.childElementCount].join('|');
  if(pins._layoutKey===key&&pins._layoutData===data)return;
  pins._layoutKey=key;pins._layoutData=data;
  for(const node of pins.children){
   const b=data.buildings.find(x=>x.id===node.dataset.mapSite);if(!b)continue;
   const x=b.x*view.s+view.x,y=b.y*view.s+view.y;
   node.style.left=x+'px';node.style.top=y+'px';
   node.hidden=x<-20||y<-20||x>cv.clientWidth+20||y>cv.clientHeight+20;
   node.dataset.tone=b.operation?'battle':b.control?.mine?'mine':b.claimable?'claim':'public';
  }
 }
 function mountPins(){
  if(data.pick!=='territory'){if(pins)pins.remove();pins=null;return}
  if(!pins||pins.parentNode!==host){
   if(pins)pins.remove();
   pins=document.createElement('div');pins.className='tc-map-pins';host.appendChild(pins);bindTarget(pins);
   pins.addEventListener('click',e=>{const b=e.target.closest('button[data-map-site]');if(!b||Date.now()-lastPointerEnd<350)return;e.stopPropagation();selectTerritory(b.dataset.mapSite)});
  }
  const ids=data.buildings.map(b=>b.id).join(',');
  if(pins.dataset.ids!==ids){
   pins.dataset.ids=ids;pins.replaceChildren();
   for(const b of data.buildings){
    const button=document.createElement('button');button.type='button';button.className='tc-map-pin';button.dataset.mapSite=b.id;button.setAttribute('aria-label',b.name);button.textContent=b.emoji||'•';pins.appendChild(button);
   }
  }
  layoutPins();
 }
 const begin=e=>{
  try{cv.setPointerCapture(e.pointerId)}catch(_){}
  const pos=local(e);pointers.set(e.pointerId,pos);
  if(pointers.size===1){moved=0;pressOrigin=pos;territoryDrag=false;pinPressed=e.target.closest?.('[data-map-site]')?.dataset.mapSite||null;}
  if(pointers.size===2){const [a,b]=[...pointers.values()];gesture={d:Math.max(1,Math.hypot(a.x-b.x,a.y-b.y)),s:view.s};moved=99;territoryDrag=true;pinPressed=null}
 };
 const move=e=>{
  if(!pointers.has(e.pointerId))return;const p=local(e),prev=pointers.get(e.pointerId);pointers.set(e.pointerId,p);
  if(pointers.size===1){
   if(data.pick==='territory'&&!territoryDrag&&pressOrigin){
    const distance=Math.hypot(p.x-pressOrigin.x,p.y-pressOrigin.y);
    if(distance<(e.pointerType==='touch'?12:7))return;
    view.x+=p.x-pressOrigin.x;view.y+=p.y-pressOrigin.y;territoryDrag=true;moved=99;
   }else{view.x+=p.x-prev.x;view.y+=p.y-prev.y;moved+=Math.abs(p.x-prev.x)+Math.abs(p.y-prev.y);}
   followMe=false;clampView();layoutPins();requestDraw();
  }else if(pointers.size===2&&gesture){
   const [a,b]=[...pointers.values()],d=Math.hypot(a.x-b.x,a.y-b.y);
   const mx=(a.x+b.x)/2,my=(a.y+b.y)/2,w0=toWorld(mx,my);view.s=gesture.s*(d/gesture.d);clampView();
   view.x=mx-w0.x*view.s;view.y=my-w0.y*view.s;clampView();moved=99;layoutPins();requestDraw();
  }
 };
 const end=e=>{
  if(!pointers.has(e.pointerId))return;
  const was=pointers.size;pointers.delete(e.pointerId);
  if(was===1&&moved<8&&!territoryDrag){
   const p=local(e),h=hit(p.x,p.y);
   if(data?.pick==='territory'){lastPointerEnd=Date.now();const id=pinPressed||h?.building?.id;if(id)setTimeout(()=>selectTerritory(id),60);}
   else if(data&&data.pick==='world'){const wp=toWorld(p.x,p.y),ac=actorAt(wp);
    if(ac){if(window.__KUMAR_WORLD_PLAYER)window.__KUMAR_WORLD_PLAYER(ac.id)}
    else if(h&&h.building){if(window.__KUMAR_WORLD_PICK)window.__KUMAR_WORLD_PICK(h.building.id)}
    else if(window.__KUMAR_WORLD_GROUND)window.__KUMAR_WORLD_GROUND(Math.round(wp.x),Math.round(wp.y))}
   else if(h&&h.npc&&window.__KUMAR_EVO_NPC)window.__KUMAR_EVO_NPC(h.npc);
   else if(h&&h.building&&window.__KUMAR_EVO_SELECT)window.__KUMAR_EVO_SELECT(h.building.id);
  }else if(was===1&&data?.pick==='territory')lastPointerEnd=Date.now();
  if(pointers.size<2)gesture=null;
  if(!pointers.size){pressOrigin=null;pinPressed=null;territoryDrag=false;}
 };
 function cancel(e){pointers.delete(e.pointerId);gesture=null;pinPressed=null;territoryDrag=true;if(!pointers.size)pressOrigin=null}
 function bindTarget(target){target.addEventListener('pointerdown',begin);target.addEventListener('pointermove',move);target.addEventListener('pointerup',end);target.addEventListener('pointercancel',cancel);target.addEventListener('lostpointercapture',e=>{if(pointers.has(e.pointerId))cancel(e)})}
 function bind(){
  bindTarget(cv);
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
  window.addEventListener('keydown',e=>{const k=e.key.toLowerCase();if(!map[k]||isTyping(e)||!host||!host.isConnected||data?.pick!=='world')return;e.preventDefault();if(!keyVec[k]){keyVec[k]=true;publish()}});
  const release=e=>{const k=e.key.toLowerCase();if(!map[k]||!keyVec[k])return;delete keyVec[k];publish()};
  window.addEventListener('keyup',release);
  window.addEventListener('blur',()=>{keyVec={};if(window.__KUMAR_WORLD_INPUT)window.__KUMAR_WORLD_INPUT(0,0)});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){keyVec={};if(window.__KUMAR_WORLD_INPUT)window.__KUMAR_WORLD_INPUT(0,0)}});
}
function mount(d){
  const next=document.getElementById('city-map');if(next!==host){pointers.clear();gesture=null;pressOrigin=null;pinPressed=null;territoryDrag=false}host=next;if(!host)return;
  const previousPick=data?.pick;data=d;if(previousPick!==d.pick){fitted=false;followMe=d.pick==='world'}if(d.pick!=='territory')noteLevels(d);bindKeyboard();
  // Мини-апп перерисовывает экран целиком (тап по зданию, обновление данных): host каждый раз новый элемент.
  // position:relative нужен именно ему, иначе absolute-canvas растягивается на весь экран и «пропадает».
  host.style.position='relative';host.style.isolation='isolate';
  if(!cv){
   cv=document.createElement('canvas');cv.style.cssText='position:absolute;inset:0;width:100%;height:100%;display:block;z-index:0;touch-action:none;cursor:pointer';
   host.appendChild(cv);ctx=cv.getContext('2d');bind();
  }else if(!host.contains(cv)){host.appendChild(cv)}
  try{if(!ro)ro=new ResizeObserver(()=>{resize();requestDraw()});ro.disconnect();ro.observe(host)}catch(_){}
  bindJoystick();
  resize();
  if(!fitted){fit();fitted=true}else clampView();
  mountPins();requestDraw();
  // лёгкий тик: жители ходят и день сменяется, без постоянного цикла анимации
  if(!npcTimer)npcTimer=setInterval(()=>{if(!host||!host.isConnected)return;if(!document.hidden&&!(data?.pick==='territory'&&document.body.classList.contains('reduce-motion')))requestDraw()},200);
 }
 function resize(){
  if(!host||!cv)return;
  dpr=Math.min(window.devicePixelRatio||1,2);
  const w=host.clientWidth||320,h=host.clientHeight||380;
  cv.width=Math.round(w*dpr);cv.height=Math.round(h*dpr);
 }
 window.KumarCity={isInteracting:()=>pointers.size>0,mount,fit:()=>{followMe=data?.pick==='world';fit();requestDraw()},zoom:factor=>{if(!cv||!data)return;const mx=cv.clientWidth/2,my=cv.clientHeight/2,w0=toWorld(mx,my);followMe=false;view.s=Math.min(MAX_S,view.s*factor);view.x=mx-w0.x*view.s;view.y=my-w0.y*view.s;clampView();requestDraw()},setActors,follow:()=>{followMe=true;requestDraw()}};
})();
