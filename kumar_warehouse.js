/* Kumar Warehouse 3D client. Сервер остаётся главным по заказам, позиции и наградам. */
(()=>{
 'use strict';
 const SPEED=6, SEND_MS=700;
 const PICK={x:-7,z:4,r:2.6}, DROP={x:8,z:5,r:3.4}, BOUNDS={x:12,z:9};
 // камера смотрит на игрока из точки (+8, +11): поворачиваем ввод, чтобы «вверх» на джойстике = «вверх» на экране
 const FWD=(()=>{const l=Math.hypot(8,11);return{x:-8/l,z:-11/l}})(), RIGHT={x:-FWD.z,z:FWD.x};
 let renderer=null,scene=null,camera=null,player=null,carried=null,box=null,delivery=null,raf=0,host=null,canvasRef=null;
 let position={x:6,z:5},move={x:0,y:0},keys={},lastT=0,lastSent=0,lastSentPos=null,posInit=false,held=false,hintT=0;
 let resizeBound=false,keysBound=false;
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 const dist=(a,b)=>Math.hypot(a.x-b.x,a.z-b.z);
 const state=()=>window.__KUMAR_WAREHOUSE_STATE||{};

 function teardown(){
  cancelAnimationFrame(raf);raf=0;
  if(renderer){try{renderer.dispose()}catch(e){}}
  renderer=scene=camera=player=carried=box=delivery=canvasRef=null;
 }

 function makeWorld(canvas){
  const THREE=window.THREE;
  if(!THREE||!canvas)return false;
  canvasRef=canvas;
  scene=new THREE.Scene();scene.background=new THREE.Color(0x111a20);scene.fog=new THREE.Fog(0x111a20,18,42);
  camera=new THREE.PerspectiveCamera(55,1,.1,100);
  renderer=new THREE.WebGLRenderer({canvas,antialias:false,alpha:false});
  renderer.setPixelRatio(Math.min(devicePixelRatio||1,1.5));renderer.shadowMap.enabled=false;
  scene.add(new THREE.HemisphereLight(0xddeeff,0x35402d,2));
  const light=new THREE.DirectionalLight(0xffe2b6,1.6);light.position.set(-5,10,6);scene.add(light);
  const mat=c=>new THREE.MeshStandardMaterial({color:c,roughness:.82});
  const floor=new THREE.Mesh(new THREE.PlaneGeometry(30,22),mat(0x38434a));floor.rotation.x=-Math.PI/2;scene.add(floor);
  const grid=new THREE.GridHelper(30,30,0x61706c,0x46534f);grid.position.y=.012;scene.add(grid);
  const block=(x,y,z,w,h,d,color)=>{const m=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),mat(color));m.position.set(x,y,z);scene.add(m);return m};
  // стеллажи с коробками
  [-7,-3,1].forEach(z=>{for(let level=0;level<3;level++){
   block(-5,level*1.25+0.7,z,7,.12,.45,0x9a7044);
   block(-8.35,level*1.25+1.05,z,0.16,2.3,.5,0x687b7d);block(-1.65,level*1.25+1.05,z,0.16,2.3,.5,0x687b7d);
   for(let j=0;j<3;j++)block(-7.2+j*2.1,level*1.25+1.05,z,.8,.65,.38,[0xb77d45,0x9f6639,0xc69a60][(j+level)%3]);
  }});
  // конвейер
  block(3,0.3,-3,2.2,.5,8,0x303c42);for(let z=-6;z<1;z+=.55)block(3,0.57,z,1.9,.05,.12,0x879397);
  // зона отгрузки
  delivery=new THREE.Mesh(new THREE.BoxGeometry(4,.06,3),new THREE.MeshStandardMaterial({color:0x20c875,emissive:0x08743b,emissiveIntensity:.5}));
  delivery.position.set(DROP.x,.05,DROP.z);scene.add(delivery);
  for(let i=0;i<4;i++)block(6.4+i*1.05,.6,2.6,.85,1,.85,0x367a57);
  // коробка у приёмки (+ жёлтое кольцо на полу)
  box=block(PICK.x,.55,PICK.z,1,1,1,0xe4a64f);box.userData.baseY=.55;
  const ring=new THREE.Mesh(new THREE.RingGeometry(1.2,1.5,32),new THREE.MeshBasicMaterial({color:0xffc83d,side:THREE.DoubleSide}));
  ring.rotation.x=-Math.PI/2;ring.position.set(PICK.x,.03,PICK.z);scene.add(ring);
  // игрок (CapsuleGeometry нет в three r128 — собираем из цилиндра и сфер)
  player=new THREE.Group();
  const body=new THREE.Mesh(new THREE.CylinderGeometry(.34,.38,1.0,10),mat(0xb8f23c));body.position.y=.75;player.add(body);
  const head=new THREE.Mesh(new THREE.SphereGeometry(.28,10,8),mat(0xe0b48c));head.position.y=1.5;player.add(head);
  carried=new THREE.Mesh(new THREE.BoxGeometry(.7,.6,.7),mat(0xe4a64f));carried.position.set(0,2.15,0);carried.visible=false;player.add(carried);
  scene.add(player);player.position.set(position.x,0,position.z);
  resize();
  return true;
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

 function updateHint(){
  const el=document.getElementById('warehouse-hint');if(!el)return;
  const st=state();let txt;
  if(!st.shift_active)txt='Нажми «Начать смену», чтобы начать работу.';
  else if(st.stage==='deliver'){const d=dist(position,DROP);txt=d<=DROP.r?'Ты в зоне отгрузки — жми «Доставить».':`До зелёной зоны: ${Math.max(0,d-DROP.r).toFixed(0)} м`}
  else{const d=dist(position,PICK);txt=d<=PICK.r?'Ты у коробки — жми «Забрать».':`До коробки: ${Math.max(0,d-PICK.r).toFixed(0)} м`}
  if(el.textContent!==txt)el.textContent=txt;
 }

 function animate(t){
  raf=requestAnimationFrame(animate);
  if(!renderer)return;
  if(!canvasRef||!canvasRef.isConnected){teardown();return}   // вкладку закрыли — не жжём батарею
  const dt=Math.min(.05,Math.max(0,(t-(lastT||t))/1000));lastT=t;
  let ix=move.x+((keys.ArrowRight||keys.d||keys.D)?1:0)-((keys.ArrowLeft||keys.a||keys.A)?1:0);
  let iy=move.y+((keys.ArrowDown||keys.s||keys.S)?1:0)-((keys.ArrowUp||keys.w||keys.W)?1:0);
  const mag=Math.hypot(ix,iy);
  if(mag>1){ix/=mag;iy/=mag}
  if(mag>0.08){
   const vx=RIGHT.x*ix+FWD.x*(-iy), vz=RIGHT.z*ix+FWD.z*(-iy);
   position.x=clamp(position.x+vx*SPEED*dt,-BOUNDS.x,BOUNDS.x);
   position.z=clamp(position.z+vz*SPEED*dt,-BOUNDS.z,BOUNDS.z);
   player.rotation.y=Math.atan2(vx,vz);
   sendPos(false);
  }else sendPos(false);   // дослать последнюю позицию после остановки
  player.position.set(position.x,0,position.z);
  camera.position.set(position.x+8,9,position.z+11);camera.lookAt(position.x,0,position.z);
  box.position.y=box.userData.baseY+Math.sin(Date.now()*.003)*.07;
  if(t-hintT>250){hintT=t;updateHint()}
  renderer.render(scene,camera);
 }

 function sync(st){
  st=st||state();
  held=!!st.shift_active&&st.stage==='deliver';
  if(box)box.visible=!held;
  if(carried)carried.visible=held;
  if(delivery)delivery.material.emissiveIntensity=held?.95:.35;
  updateHint();
 }

 function setPos(x,z){
  if(isFinite(x)&&isFinite(z)){position.x=+x;position.z=+z;lastSentPos={x:+x,z:+z};posInit=true}
 }

 function mount(){
  const canvas=document.getElementById('warehouse-canvas');
  host=document.getElementById('warehouse-world');
  if(!canvas||!host)return;
  const st=state();
  if(!posInit&&isFinite(st.pos_x)&&isFinite(st.pos_z)&&st.shift_active)setPos(st.pos_x,st.pos_z);
  // Кнопка и джойстик привязываются ПЕРВЫМИ: даже если 3D не запустится, смена должна стартовать.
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
    const st=state(),act=window.__KUMAR_WAREHOUSE_ACTION,toast=window.__KUMAR_WAREHOUSE_TOAST;
    if(!st.shift_active){if(!act)return toast?.('Склад не готов, обнови мини-апп.');return act('start')}
    if(st.stage==='deliver'){
     if(dist(position,DROP)<=DROP.r)act?.('deliver');else toast?.('Донеси коробку до зелёной зоны отгрузки.');
    }else{
     if(dist(position,PICK)<=PICK.r)act?.('pick');else toast?.('Подойди к коробке у зоны приёмки.');
    }
   });
  }
 }

 window.KumarWarehouse={mount,sync,setPos,pos:()=>({x:position.x,z:position.z})};
})();
