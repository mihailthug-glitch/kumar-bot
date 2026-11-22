/* Kumar Warehouse 3D — склад, зона погрузки, грузовик и напарник (смена на двоих). */
(()=>{
 'use strict';
 const SPEED=6.2, SEND_MS=750;
 // Зоны — совпадают с серверными константами (kumar_warehouse.py)
 const PICK={x:-7,z:4,r:2.6};        // приёмка: коробки на стеллаже
 const DROP={x:5,z:5,r:3.4};         // зелёная зона «Погрузка»
 const TRUCK={x:10,z:5,r:2.0};       // задний борт грузовика
 const TRUCK_REAR=10.8;              // x заднего борта: внутрь не зайти
 const BOUNDS={x:11.5,z:9};
 const FWD=(()=>{const l=Math.hypot(8,11);return{x:-8/l,z:-11/l}})(), RIGHT={x:-FWD.z,z:FWD.x};
 const T=()=>window.THREE;
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 const dist=(a,b)=>Math.hypot(a.x-b.x,a.z-b.z);

 let renderer=null,scene=null,camera=null,player=null,carried=null,box=null,padBox=null,delivery=null,raf=0,host=null,canvasRef=null;
 let partner=null,partnerTarget=null,room=null,worldBuilt=false;
 let position={x:6,z:5},move={x:0,y:0},keys={},lastT=0,lastSent=0,lastSentPos=null,posInit=false,hintT=0;
 let resizeBound=false,keysBound=false,walkPhase=0,playerParts=null;
 const state=()=>window.__KUMAR_WAREHOUSE_STATE||{};

 function teardown(){
  cancelAnimationFrame(raf);raf=0;
  if(renderer){try{renderer.dispose()}catch(e){}}
  renderer=scene=camera=player=carried=box=padBox=delivery=canvasRef=playerParts=partner=null;worldBuilt=false;
 }
 function mat(c,rough=.78,metal=0){return new (T().MeshStandardMaterial)({color:c,roughness:rough,metalness:metal})}
 function glow(c){return new (T().MeshBasicMaterial)({color:c})}

 /* Текстуры вывесок: рисуем текст на canvas */
 function signTex(lines,bg,fg){
  const c=document.createElement('canvas');c.width=512;c.height=180;const g=c.getContext('2d');
  g.fillStyle=bg;g.fillRect(0,0,512,180);
  g.strokeStyle=fg;g.lineWidth=10;g.strokeRect(8,8,496,164);
  g.fillStyle=fg;g.textAlign='center';g.textBaseline='middle';
  lines.forEach((t,i)=>{g.font=`bold ${i?34:52}px system-ui`;g.fillText(t,256,i?122:64)});
  const tex=new (T().CanvasTexture)(c);return tex;
 }
 function signPlane(lines,bg,fg,w,h,x,y,z,rotY=0){
  const m=new (T().Mesh)(new (T().PlaneGeometry)(w,h),new (T().MeshBasicMaterial)({map:signTex(lines,bg,fg)}));
  m.position.set(x,y,z);m.rotation.y=rotY;scene.add(m);return m;
 }
 function nameSprite(text){
  const c=document.createElement('canvas');c.width=256;c.height=64;const g=c.getContext('2d');
  g.fillStyle='rgba(7,16,13,.85)';g.fillRect(0,8,256,48);
  g.fillStyle='#ffd27a';g.font='bold 30px system-ui';g.textAlign='center';g.textBaseline='middle';
  g.fillText(String(text||'Напарник').slice(0,16),128,34);
  const sp=new (T().Sprite)(new (T().SpriteMaterial)({map:new (T().CanvasTexture)(c),depthTest:false}));
  sp.scale.set(2.2,.55,1);sp.position.y=2.45;return sp;
 }

 /* Человечек: синий жилет и очки (как на фото). Напарник — оранжевый жилет. */
 function buildPerson(vestHex,sleeveHex){
  const g=new (T().Group)();
  const skin=mat(0xe0b48c,.7),vest=mat(vestHex,.55),jeans=mat(0x3b5a7a,.75),shoe=mat(0x1a1a1a,.6),hair=mat(0x3a2a1a,.85),glass=mat(0x111111,.3,.4);
  const legL=new (T().Mesh)(new (T().CylinderGeometry)(.13,.15,.55,8),jeans);legL.position.set(-.16,.28,0);
  const legR=new (T().Mesh)(new (T().CylinderGeometry)(.13,.15,.55,8),jeans);legR.position.set(.16,.28,0);
  const shoeL=new (T().Mesh)(new (T().BoxGeometry)(.22,.1,.32),shoe);shoeL.position.set(-.16,.04,.04);
  const shoeR=new (T().Mesh)(new (T().BoxGeometry)(.22,.1,.32),shoe);shoeR.position.set(.16,.04,.04);
  const torso=new (T().Mesh)(new (T().CylinderGeometry)(.32,.36,.7,10),vest);torso.position.y=.9;
  const sleeveL=new (T().Mesh)(new (T().CylinderGeometry)(.1,.11,.28,8),mat(sleeveHex));sleeveL.position.set(-.38,.95,0);sleeveL.rotation.z=.4;
  const sleeveR=new (T().Mesh)(new (T().CylinderGeometry)(.1,.11,.28,8),mat(sleeveHex));sleeveR.position.set(.38,.95,0);sleeveR.rotation.z=-.4;
  const head=new (T().Mesh)(new (T().SphereGeometry)(.26,12,10),skin);head.position.y=1.48;
  const cap=new (T().Mesh)(new (T().SphereGeometry)(.255,12,8),hair);cap.position.y=1.52;cap.scale.set(1,.55,1);
  const gL=new (T().Mesh)(new (T().BoxGeometry)(.16,.07,.04),glass);gL.position.set(-.1,1.5,.22);
  const gR=new (T().Mesh)(new (T().BoxGeometry)(.16,.07,.04),glass);gR.position.set(.1,1.5,.22);
  const armL=new (T().Mesh)(new (T().CylinderGeometry)(.09,.1,.45,8),skin);armL.position.set(-.42,.85,0);
  const armR=new (T().Mesh)(new (T().CylinderGeometry)(.09,.1,.45,8),skin);armR.position.set(.42,.85,0);
  const hold=new (T().Mesh)(new (T().BoxGeometry)(.7,.6,.7),mat(0xe4a64f,.65));hold.position.set(0,2.05,.15);hold.visible=false;
  g.add(legL,legR,shoeL,shoeR,torso,sleeveL,sleeveR,head,cap,gL,gR,armL,armR,hold);
  return{group:g,parts:{legL,legR,armL,armR},carry:hold};
 }

 /* Рисуем склад: поле, стеллажи, погрузка, грузовик, погрузчик, вывески */
 function makeWorld(canvas){
  const THREE=T();
  if(!THREE||!canvas)return false;
  canvasRef=canvas;
  scene=new THREE.Scene();
  scene.background=new THREE.Color(0x0e151c);
  scene.fog=new THREE.Fog(0x0e151c,20,44);
  camera=new THREE.PerspectiveCamera(52,1,.1,90);
  renderer=new THREE.WebGLRenderer({canvas,antialias:false,alpha:false,powerPreference:'high-performance'});
  renderer.setPixelRatio(Math.min(devicePixelRatio||1,1.4));
  renderer.shadowMap.enabled=false;

  scene.add(new THREE.HemisphereLight(0xd0e4ff,0x2a3028,1.35));
  const sun=new THREE.DirectionalLight(0xffe6c0,1.5);sun.position.set(-6,12,5);scene.add(sun);
  const fill=new THREE.DirectionalLight(0x88aacc,.42);fill.position.set(8,6,-4);scene.add(fill);
  // Потолочные лампы
  for(let x=-12;x<=12;x+=6)for(let z=-6;z<=6;z+=6){
   const l=new THREE.PointLight(0xffd9a0,.45,11,2);l.position.set(x,4.6,z);scene.add(l);
   const bulb=new THREE.Mesh(new THREE.BoxGeometry(.9,.08,.35),glow(0xfff1d0));bulb.position.set(x,5.05,z);scene.add(bulb);
  }

  const block=(x,y,z,w,h,d,color,r=.8)=>{const m=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),mat(color,r));m.position.set(x,y,z);scene.add(m);return m};

  // Пол и разметка
  const floor=new THREE.Mesh(new THREE.PlaneGeometry(34,24),mat(0x3a454e,.92));floor.rotation.x=-Math.PI/2;scene.add(floor);
  const grid=new THREE.GridHelper(32,32,0x4a5860,0x3a4650);grid.position.y=.015;scene.add(grid);
  const yel=glow(0xc9a227);
  [[-11,-.02,0,.12,.04,22],[-2,-.02,0,.12,.04,22]].forEach(([x,y,z,w,h,d])=>{const ln=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),yel);ln.position.set(x,.02,z);scene.add(ln)});
  // Жёлтая «полоса безопасности» вокруг погрузки
  const bandMat=glow(0xe0b020);
  [[5,1.4,.12,4.6],[5,8.6,.12,4.6]].forEach(([x,z,w,d])=>{const b=new THREE.Mesh(new THREE.BoxGeometry(4.6,.03,.12),bandMat);b.position.set(x,.03,z);scene.add(b)});

  // Стены и потолочные балки
  block(0,3,-11.6,34,6,.4,0x2a333c);
  block(-16.6,3,0,.4,6,24,0x2a333c);
  block(16.6,3,0,.4,6,24,0x2a333c);
  for(let x=-14;x<=14;x+=4) block(x,5.2,0,.25,.25,22,0x3a4550);

  // Ворота (рулон) на заднем плане и надписи
  block(0,2.2,-11.35,8,4.4,.1,0x3b4a55,.5);
  for(let y=.4;y<4.4;y+=.35) block(0,y,-11.28,8,.05,.05,0x2f3b44,.6);
  signPlane(['КУМАР СКЛАД','ВОРОТА №1'],'#1b2a22','#ffc83d',7,2.4,0,4.4,-11.2);
  signPlane(['ПРИЁМКА','▼'],'#0b0d10','#8ab4ff',2.8,1,-7,3.1,1.8);
  signPlane(['ПОГРУЗКА','▼ зелёная зона'],'#0c2b1d','#1ecf78',3.4,1.2,5,2.6,1.8);
  signPlane(['ОФИС'],'#0b0d10','#ffc83d',2,.7,-13,2.6,-9.5,Math.PI/2);

  // Стеллажи с коробками (левая часть) — приёмка
  const boxColors=[0xb77d45,0x9f6639,0xc69a60,0x8a5a30,0xd4a060];
  const rack=(x,z,len,along,levels,bays)=>{
   const isZ=along==='z';
   for(let b=0;b<bays;b++){
    for(let lv=0;lv<levels;lv++){
     const y=lv*1.15+.55;
     const sx=isZ?x:x-len/2+(b+.5)*(len/bays), sz=isZ?z-len/2+(b+.5)*(len/bays):z;
     const bw=isZ?.6:len/bays-.2, bd=isZ?len/bays-.2:.6;
     block(sx,y,sz,bw,.1,bd,0x8a6a44);
     for(let j=0;j<2;j++){
      const c=boxColors[(j+lv+b)%5];
      block(sx+(isZ?0:(j-.5)*.8),y+.4,sz+(isZ?(j-.5)*.8:0),.8,.65,.8,c,.75);
     }
    }
   }
   // стойки
   for(let i=0;i<=bays;i++){
    const off=-len/2+i*(len/bays);
    block(isZ?x:x+off,levels*.6,isZ?z+off:z,isZ?.12:.12,levels*1.2+.4,isZ?.12:.12,0x5a6a72,.6);
   }
  };
  rack(-7,-5,8,'z',4,4);
  rack(-2.2,-5,8,'z',4,4);
  // Задний стеллаж справа
  rack(10,-7.6,8,'x',3,4);
  // Паллеты с коробками и обмоткой у приёмки
  for(let i=0;i<3;i++){
   block(-11.5+i*1.1,.22,-1.5,1,.25,1.2,0x7a5a34);
   for(let k=0;k<2;k++) block(-11.5+i*1.1,.7+k*.6,-1.5,.95,.55,1.1,boxColors[(i+k)%5],.7);
  }
  // Бочки
  const barrel=(x,z)=>{const g=new THREE.Group();const b=new THREE.Mesh(new THREE.CylinderGeometry(.45,.48,1.1,12),mat(0x4a5a3a,.7));b.position.y=.55;g.add(b);const t=new THREE.Mesh(new THREE.CylinderGeometry(.46,.46,.06,12),mat(0x5a6a4a));t.position.y=1.12;g.add(t);g.position.set(x,0,z);scene.add(g)};
  barrel(-13.5,6.5);barrel(-12.5,7.5);barrel(-2,8.6);barrel(13,-3);

  // Офис в углу: стены и окно
  block(-12.5,1.5,-9.4,4.4,3,.2,0x3a4a55);
  block(-14.5,1.5,-7.4,.2,3,4.2,0x3a4a55);
  const win=new THREE.Mesh(new THREE.PlaneGeometry(2.2,1.2),new THREE.MeshBasicMaterial({color:0x8fd4ff}));win.position.set(-12.5,1.8,-9.28);scene.add(win);

  // Зона погрузки (зелёный пол) с паллетами
  delivery=new THREE.Mesh(new THREE.BoxGeometry(4.2,.07,3.2),new THREE.MeshStandardMaterial({color:0x1ecf78,emissive:0x0a6b3a,emissiveIntensity:.55,roughness:.6}));
  delivery.position.set(DROP.x,.04,DROP.z);scene.add(delivery);
  for(let i=0;i<3;i++){
   block(3.6+i*1.4,.22,2.4,1.2,.4,1.1,0x6a5a3a);
  }
  // Коробка, лежащая на погрузке (появляется, когда её положил первый работник)
  padBox=block(DROP.x,.6,DROP.z,1.05,1.05,1.05,0xe4a64f,.65);padBox.visible=false;

  // Грузовик: прицеп с открытым задним бортом, кабина, колёса
  const truck=new THREE.Group();
  const paint=mat(0xe8eef3,.55,.1), red=mat(0xc8382e,.55), dark=mat(0x1b2126,.4,.3), wheel=mat(0x111111,.9);
  const chassis=new THREE.Mesh(new THREE.BoxGeometry(5.6,.3,2.3),mat(0x2a2f36,.8));chassis.position.set(13.6,.5,5);truck.add(chassis);
  const trailer=new THREE.Mesh(new THREE.BoxGeometry(3.8,2.9,2.5),paint);trailer.position.set(12.7,2.0,5);truck.add(trailer);
  const stripe=new THREE.Mesh(new THREE.BoxGeometry(3.8,.25,2.52),red);stripe.position.set(12.7,1.1,5);truck.add(stripe);
  const door=new THREE.Mesh(new THREE.BoxGeometry(.06,2.35,2.1),dark);door.position.set(10.82,1.7,5);truck.add(door);
  const cab=new THREE.Mesh(new THREE.BoxGeometry(1.8,1.8,2.2),red);cab.position.set(15.5,1.4,5);truck.add(cab);
  const glassF=new THREE.Mesh(new THREE.BoxGeometry(.06,.8,1.8),dark);glassF.position.set(16.42,1.7,5);truck.add(glassF);
  const roofCab=new THREE.Mesh(new THREE.BoxGeometry(1.5,.12,1.9),red);roofCab.position.set(15.5,2.4,5);truck.add(roofCab);
  const sideLogo=new THREE.Mesh(new THREE.PlaneGeometry(3.2,1.1),new THREE.MeshBasicMaterial({map:signTex(['КУМАР','ЛОГИСТИК'],'#e8eef3','#1b2126')}));
  sideLogo.position.set(12.7,2.2,6.27);truck.add(sideLogo);
  [[11.4,6.3],[11.4,3.7],[13.9,6.3],[13.9,3.7],[15.6,6.2],[15.6,3.8]].forEach(([x,z])=>{
   const w=new THREE.Mesh(new THREE.CylinderGeometry(.42,.42,.36,14),wheel);w.rotation.x=Math.PI/2;w.position.set(x,.42,z);truck.add(w);
  });
  // Фары
  const lamp=new THREE.Mesh(new THREE.BoxGeometry(.05,.2,.4),glow(0xfff1b0));lamp.position.set(16.44,.9,5.6);truck.add(lamp);
  const lamp2=lamp.clone();lamp2.position.z=4.4;truck.add(lamp2);
  // Тень-пятно под грузовиком
  const shade=new THREE.Mesh(new THREE.PlaneGeometry(6.2,3.2),new THREE.MeshBasicMaterial({color:0x000000,transparent:true,opacity:.28}));
  shade.rotation.x=-Math.PI/2;shade.position.set(13.5,.02,5);truck.add(shade);
  scene.add(truck);

  // Рампа-погрузчик у грузовика
  block(9.7,.12,5,1.6,.1,2.2,0x5a5f66,.5);

  // Погрузчик (жёлтый) в глубине склада
  const fl=new THREE.Group();
  const fBody=new THREE.Mesh(new THREE.BoxGeometry(1.5,.8,1.9),mat(0xf0b400,.5));fBody.position.y=.7;fl.add(fBody);
  const fCab=new THREE.Mesh(new THREE.BoxGeometry(1.4,1.0,.1),mat(0x222222,.4));fCab.position.set(0,1.5,.95);fl.add(fCab);
  const roof=new THREE.Mesh(new THREE.BoxGeometry(1.6,.1,1.9),mat(0xf0b400,.5));roof.position.set(0,2.1,0);fl.add(roof);
  [[-.5,-.3],[.5,-.3]].forEach(([x,z])=>{const p=new THREE.Mesh(new THREE.BoxGeometry(.08,2.2,.08),mat(0x333333,.4));p.position.set(x,1.2,-1.1+z*0);fl.add(p)});
  [[-.5,-1.05],[.5,-1.05]].forEach(([x,z])=>{const f=new THREE.Mesh(new THREE.BoxGeometry(.12,.08,1.1),mat(0x444444,.4));f.position.set(x,.2,z-.55);fl.add(f)});
  [[-.7,.7],[.7,.7],[-.7,-.7],[.7,-.7]].forEach(([x,z])=>{const w=new THREE.Mesh(new THREE.CylinderGeometry(.25,.25,.2,12),wheel);w.rotation.x=Math.PI/2;w.position.set(x,.25,z);fl.add(w)});
  fl.position.set(-11.2,0,-3.5);fl.rotation.y=Math.PI/2;scene.add(fl);

  // Ящики-горки в тени и мелкий мусор для атмосферы
  block(-14.2,.3,-4,.6,.6,.6,0xb77d45,.75);block(-13.6,.3,-3.2,.6,.6,.6,0x9f6639,.75);block(-14.2,.9,-4,.5,.5,.5,0xc69a60,.75);

  // Коробка на приёмке (та, что берём) с жёлтым кольцом
  box=block(PICK.x,.55,PICK.z,1.05,1.05,1.05,0xe4a64f,.65);box.userData.baseY=.55;
  const ring=new THREE.Mesh(new THREE.RingGeometry(1.15,1.55,28),new THREE.MeshBasicMaterial({color:0xffc83d,side:THREE.DoubleSide,transparent:true,opacity:.85}));
  ring.rotation.x=-Math.PI/2;ring.position.set(PICK.x,.03,PICK.z);scene.add(ring);

  // Свой персонаж
  const me=buildPerson(0x2a6fd4,0x6ba3d4);
  player=me.group;playerParts=me.parts;carried=me.carry;
  scene.add(player);
  player.position.set(position.x,0,position.z);
  worldBuilt=true;
  resize();
  ensurePartner();
  return true;
 }

 /* Напарник: оранжевый жилет, имя над головой */
 function ensurePartner(){
  if(!scene||!room||!room.partner)return;
  if(!partner){
   const pb=buildPerson(0xff7a1a,0xffb27a);
   partner={group:pb.group,parts:pb.parts,carry:pb.carry,label:null,name:'',pos:{x:room.partner.x,z:room.partner.z},walk:0};
   scene.add(partner.group);
  }
  const nm=room.partner.name||'Напарник';
  if(partner.name!==nm){
   if(partner.label)partner.group.remove(partner.label);
   partner.label=nameSprite(nm);partner.group.add(partner.label);partner.name=nm;
  }
  partnerTarget={x:room.partner.x,z:room.partner.z};
 }

 function resize(){
  if(!renderer||!host||!camera)return;
  const r=host.getBoundingClientRect();
  renderer.setSize(Math.max(1,r.width),Math.max(1,r.height),false);
  camera.aspect=Math.max(1,r.width)/Math.max(1,r.height);camera.updateProjectionMatrix();
 }

 function sendPos(force){
  const now=Date.now();
  if(!force&&now-lastSent<SEND_MS)return;
  if(lastSentPos&&Math.abs(lastSentPos.x-position.x)<.01&&Math.abs(lastSentPos.z-position.z)<.01)return;
  lastSent=now;lastSentPos={x:position.x,z:position.z};
  window.__KUMAR_WAREHOUSE_MOVE?.(position.x,position.z);
 }

 /* План действий в смене на двоих: что делать роли и куда идти */
 function roomPlan(v){
  if(!v)return null;
  if(v.role==='pick'){
   if(v.holding)return{target:DROP,action:'put',label:'📦 Положить на погрузку',text:'Неси коробку на зелёную зону погрузки.',near:'Ты на погрузке — жми «Положить на погрузку».'};
   if(v.box==='pickup')return{target:PICK,action:'take',label:'✋ Взять коробку',text:'Подойди к коробке у приёмки.',near:'Ты у коробки — жми «Взять коробку».'};
   return{target:null,action:null,label:'⏳ Ждём загрузки',text:'Коробка на погрузке. Новую возьмёшь, когда её загрузят в грузовик.',near:''};
  }
  if(v.holding)return{target:TRUCK,action:'put',label:'🚚 Загрузить в грузовик',text:'Неси коробку к заднему борту грузовика.',near:'Ты у грузовика — жми «Загрузить в грузовик».'};
  if(v.box==='staged')return{target:DROP,action:'take',label:'✋ Взять с погрузки',text:'Забери коробку с зелёной зоны погрузки.',near:'Ты на погрузке — жми «Взять с погрузки».'};
  return{target:null,action:null,label:'⏳ Ждём коробку',text:'Коробки с приёмки пока нет. Жди напарника.',near:''};
 }

 function updateHint(){
  const el=document.getElementById('warehouse-hint');if(!el)return;
  let txt;
  if(room){
   const p=roomPlan(room);
   if(!p.target)txt=p.text;
   else{const d=dist(position,p.target);txt=d<=p.target.r?p.near:`${p.text} До цели: ${Math.max(0,d-p.target.r).toFixed(0)} м`}
  }else{
   const st=state();
   if(!st.shift_active)txt='Нажми «Начать смену», чтобы начать работу.';
   else if(st.stage==='deliver'){const d=dist(position,DROP);txt=d<=DROP.r?'Ты в зоне погрузки — жми «Доставить».':`До зелёной зоны: ${Math.max(0,d-DROP.r).toFixed(0)} м`}
   else{const d=dist(position,PICK);txt=d<=PICK.r?'Ты у коробки — жми «Забрать».':`До коробки: ${Math.max(0,d-PICK.r).toFixed(0)} м`}
  }
  if(el.textContent!==txt)el.textContent=txt;
 }

 function animate(t){
  raf=requestAnimationFrame(animate);
  if(!renderer)return;
  if(!canvasRef||!canvasRef.isConnected){teardown();return}
  const dt=Math.min(.05,Math.max(0,(t-(lastT||t))/1000));lastT=t;
  let ix=move.x+((keys.ArrowRight||keys.d||keys.D)?1:0)-((keys.ArrowLeft||keys.a||keys.A)?1:0);
  let iy=move.y+((keys.ArrowDown||keys.s||keys.S)?1:0)-((keys.ArrowUp||keys.w||keys.W)?1:0);
  const mag=Math.hypot(ix,iy);
  if(mag>1){ix/=mag;iy/=mag}
  const moving=mag>0.08;
  if(moving){
   const vx=RIGHT.x*ix+FWD.x*(-iy), vz=RIGHT.z*ix+FWD.z*(-iy);
   let nx=clamp(position.x+vx*SPEED*dt,-BOUNDS.x,BOUNDS.x);
   let nz=clamp(position.z+vz*SPEED*dt,-BOUNDS.z,BOUNDS.z);
   // задний борт грузовика — не заехать внутрь прицепа
   if(Math.abs(nz-5)<2.0&&nx>TRUCK_REAR)nx=TRUCK_REAR;
   position.x=nx;position.z=nz;
   player.rotation.y=Math.atan2(vx,vz);
   sendPos(false);
   walkPhase+=dt*10;
  }else{
   sendPos(false);
   walkPhase*=0.9;
  }
  if(playerParts){
   const s=Math.sin(walkPhase)*(moving?.35:0);
   playerParts.legL.rotation.x=s;playerParts.legR.rotation.x=-s;
   playerParts.armL.rotation.x=-s*.7;playerParts.armR.rotation.x=s*.7;
  }
  player.position.set(position.x,0,position.z);
  // напарник плавно догоняет последнюю присланную позицию
  if(partner&&partnerTarget){
   if(Math.hypot(partnerTarget.x-partner.pos.x,partnerTarget.z-partner.pos.z)>3){partner.pos.x=partnerTarget.x;partner.pos.z=partnerTarget.z}
   const k=Math.min(1,dt*12);
   partner.pos.x+=(partnerTarget.x-partner.pos.x)*k;
   partner.pos.z+=(partnerTarget.z-partner.pos.z)*k;
   const pdx=partnerTarget.x-partner.pos.x,pdz=partnerTarget.z-partner.pos.z;
   const pm=Math.hypot(pdx,pdz);
   partner.group.position.set(partner.pos.x,0,partner.pos.z);
   if(pm>.05)partner.group.rotation.y=Math.atan2(pdx,pdz);
   partner.walk+=dt*(pm>.05?10:0);
   const ps=Math.sin(partner.walk)*(pm>.05?.35:0);
   partner.parts.legL.rotation.x=ps;partner.parts.legR.rotation.x=-ps;
   partner.parts.armL.rotation.x=-ps*.7;partner.parts.armR.rotation.x=ps*.7;
  }
  camera.position.set(position.x+8,9.2,position.z+11);
  camera.lookAt(position.x,0.6,position.z);
  if(box)box.position.y=box.userData.baseY+Math.sin(Date.now()*.003)*.08;
  if(t-hintT>250){hintT=t;updateHint();updateButton()}
  renderer.render(scene,camera);
 }

 function updateButton(){
  const btn=document.getElementById('warehouse-interact');if(!btn||!room)return;
  const p=roomPlan(room);
  const label=p.label;
  if(btn.textContent!==label)btn.textContent=label;
  btn.disabled=!p.action;
 }

 function sync(st){
  st=st||state();
  if(room){
   // режим напарника: коробка на приёмке, на погрузке, в руках
   if(box)box.visible=room.box==='pickup';
   if(padBox)padBox.visible=room.box==='staged';
   if(carried)carried.visible=!!room.holding;
   if(partner)partner.carry.visible=!!(room.partner&&room.partner.holding);
   if(delivery){const p=roomPlan(room);delivery.material.emissiveIntensity=p&&p.target===DROP&&p.action?.95:.35}
  }else{
   const held=!!st.shift_active&&st.stage==='deliver';
   if(box)box.visible=!held;
   if(carried)carried.visible=held;
   if(padBox)padBox.visible=false;
   if(partner)partner.carry.visible=false;
   if(delivery)delivery.material.emissiveIntensity=held?.95:.35;
  }
  updateHint();updateButton();
 }

 function setPos(x,z){
  if(isFinite(x)&&isFinite(z)){position.x=+x;position.z=+z;lastSentPos={x:+x,z:+z};posInit=true}
 }

 /* Получает свежее состояние смены на двоих (с сервера, раз в ~1.5 с) */
 function setRoom(v){
  room=v||null;
  if(!room||!room.partner){
   if(partner&&scene){scene.remove(partner.group);partner=null;partnerTarget=null}
   if(!room)return;
  }
  if(!posInit&&room.me&&isFinite(room.me.x)&&isFinite(room.me.z))setPos(room.me.x,room.me.z);
  if(worldBuilt)ensurePartner();
  sync(state());
 }

 function mount(){
  const canvas=document.getElementById('warehouse-canvas');
  host=document.getElementById('warehouse-world');
  if(!canvas||!host)return;
  const st=state();
  if(!posInit&&isFinite(st.pos_x)&&isFinite(st.pos_z)&&st.shift_active&&!room)setPos(st.pos_x,st.pos_z);
  if(room&&room.me&&!posInit&&isFinite(room.me.x))setPos(room.me.x,room.me.z);
  try{bindControls()}catch(e){console.error('warehouse controls',e)}
  const warn=t=>{if(!host.querySelector('.wh-warn'))host.insertAdjacentHTML('beforeend','<div class="warehouse-hint wh-warn" style="top:8px;bottom:auto">'+t+'</div>')};
  try{
   if(renderer&&canvasRef!==canvas)teardown();
   if(!renderer){
    if(!window.THREE)warn('3D не загрузился. Проверь интернет и открой вкладку заново.');
    else if(makeWorld(canvas)){lastT=0;raf=requestAnimationFrame(animate)}
   }else resize();
   if(!resizeBound){resizeBound=true;window.addEventListener('resize',resize)}
  }catch(e){
   console.error('warehouse 3D',e);teardown();
   warn('3D не запустилось на этом устройстве. Смену можно начать кнопкой ниже.');
  }
  try{sync(st)}catch(e){}
 }

 function bindControls(){
  const joy=document.getElementById('warehouse-joystick'),stick=document.getElementById('warehouse-stick');
  if(joy&&!joy.dataset.bound){
   joy.dataset.bound='1';
   const lim=36;
   const set=e=>{const r=joy.getBoundingClientRect(),dx=e.clientX-(r.left+r.width/2),dy=e.clientY-(r.top+r.height/2);
    move.x=clamp(dx/lim,-1,1);move.y=clamp(dy/lim,-1,1);
    const m=Math.hypot(move.x,move.y);if(m>1){move.x/=m;move.y/=m}
    stick.style.transform=`translate(${move.x*lim}px,${move.y*lim}px)`};
   joy.addEventListener('pointerdown',e=>{e.preventDefault();try{joy.setPointerCapture(e.pointerId)}catch(_){}set(e)});
   joy.addEventListener('pointermove',e=>{if(e.pressure>0||e.buttons)set(e)});
   const end=()=>{move={x:0,y:0};stick.style.transform=''};
   joy.addEventListener('pointerup',end);joy.addEventListener('pointercancel',end);joy.addEventListener('lostpointercapture',end);
  }
  if(!keysBound){keysBound=true;
   window.addEventListener('keydown',e=>{if(/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName))return;keys[e.key]=true});
   window.addEventListener('keyup',e=>{keys[e.key]=false});
   window.addEventListener('blur',()=>{keys={}});
  }
  const btn=document.getElementById('warehouse-interact');
  if(btn&&!btn.dataset.bound){
   btn.dataset.bound='1';
   btn.addEventListener('click',()=>{
    const toast=window.__KUMAR_WAREHOUSE_TOAST;
    if(room){
     const p=roomPlan(room);
     if(!p.action)return toast?.('Пока ждём напарника.');
     if(dist(position,p.target)<=p.target.r)return window.__KUMAR_WAREHOUSE_ROOM_ACTION?.(p.action);
     return toast?.(p.target===PICK?'Подойди к коробке у приёмки.':p.target===TRUCK?'Подойди к заднему борту грузовика.':'Подойди к зелёной зоне погрузки.');
    }
    const st=state(),act=window.__KUMAR_WAREHOUSE_ACTION;
    if(!st.shift_active){if(!act)return toast?.('Склад не готов, обнови мини-апп.');return act('start')}
    if(st.stage==='deliver'){
     if(dist(position,DROP)<=DROP.r)act?.('deliver');else toast?.('Донеси коробку до зелёной зоны погрузки.');
    }else{
     if(dist(position,PICK)<=PICK.r)act?.('pick');else toast?.('Подойди к коробке у зоны приёмки.');
    }
   });
  }
 }

 window.KumarWarehouse={mount,sync,setPos,setRoom,pos:()=>({x:position.x,z:position.z})};
})();
