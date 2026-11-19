/* Kumar Warehouse 3D — detailed scene + character from photo (blue vest, sunglasses). */
(()=>{
 'use strict';
 const SPEED=6.2, SEND_MS=650;
 const PICK={x:-7,z:4,r:2.6}, DROP={x:8,z:5,r:3.4}, BOUNDS={x:12,z:9};
 const FWD=(()=>{const l=Math.hypot(8,11);return{x:-8/l,z:-11/l}})(), RIGHT={x:-FWD.z,z:FWD.x};
 let renderer=null,scene=null,camera=null,player=null,carried=null,box=null,delivery=null,raf=0,host=null,canvasRef=null;
 let position={x:6,z:5},move={x:0,y:0},keys={},lastT=0,lastSent=0,lastSentPos=null,posInit=false,held=false,hintT=0;
 let resizeBound=false,keysBound=false,walkPhase=0,playerParts=null;
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 const dist=(a,b)=>Math.hypot(a.x-b.x,a.z-b.z);
 const state=()=>window.__KUMAR_WAREHOUSE_STATE||{};

 function teardown(){
  cancelAnimationFrame(raf);raf=0;
  if(renderer){try{renderer.dispose()}catch(e){}}
  renderer=scene=camera=player=carried=box=delivery=canvasRef=playerParts=null;
 }

 function mat(c,rough=.78,metal=0){
  return new THREE.MeshStandardMaterial({color:c,roughness:rough,metalness:metal});
 }

 function makeWorld(canvas){
  const THREE=window.THREE;
  if(!THREE||!canvas)return false;
  canvasRef=canvas;
  scene=new THREE.Scene();
  scene.background=new THREE.Color(0x0e151c);
  scene.fog=new THREE.Fog(0x0e151c,16,38);

  camera=new THREE.PerspectiveCamera(52,1,.1,80);
  renderer=new THREE.WebGLRenderer({canvas,antialias:false,alpha:false,powerPreference:'high-performance'});
  renderer.setPixelRatio(Math.min(devicePixelRatio||1,1.4));
  renderer.shadowMap.enabled=false;

  scene.add(new THREE.HemisphereLight(0xd0e4ff,0x2a3028,1.35));
  const sun=new THREE.DirectionalLight(0xffe6c0,1.55);
  sun.position.set(-6,12,5);scene.add(sun);
  const fill=new THREE.DirectionalLight(0x88aacc,.45);
  fill.position.set(8,6,-4);scene.add(fill);
  [[-5,4.2,-3],[3,4.2,0],[8,4.2,4]].forEach(([x,y,z])=>{
   const l=new THREE.PointLight(0xffcc88,.55,12,2);l.position.set(x,y,z);scene.add(l);
  });

  const block=(x,y,z,w,h,d,color,r=.8)=>{
   const m=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),mat(color,r));
   m.position.set(x,y,z);scene.add(m);return m;
  };

  const floor=new THREE.Mesh(new THREE.PlaneGeometry(32,24),mat(0x3a454e,.92));
  floor.rotation.x=-Math.PI/2;scene.add(floor);
  const grid=new THREE.GridHelper(30,30,0x4a5860,0x3a4650);
  grid.position.y=.015;scene.add(grid);
  const lineMat=new THREE.MeshBasicMaterial({color:0xc9a227});
  [[-11,0,-8,22,.04,.12],[11,0,-8,22,.04,.12],[-11,0,8,22,.04,.12]].forEach(([x,y,z,w,h,d])=>{
   const ln=new THREE.Mesh(new THREE.BoxGeometry(d,h,w),lineMat);ln.position.set(x,.02,z);scene.add(ln);
  });

  block(0,3,-11,30,6,.4,0x2a333c);
  block(-14.5,3,0,.4,6,22,0x2a333c);
  block(14.5,3,0,.4,6,22,0x2a333c);

  const boxColors=[0xb77d45,0x9f6639,0xc69a60,0x8a5a30,0xd4a060];
  [-7.5,-3.5,0.5].forEach((z,zi)=>{
   for(let level=0;level<4;level++){
    const y=level*1.15+0.55;
    block(-5.2,y,z,7.2,.1,.5,0x8a6a44);
    block(-8.6,y+.5,z,.18,2.1,.55,0x5a6a72);
    block(-1.8,y+.5,z,.18,2.1,.55,0x5a6a72);
    for(let j=0;j<3;j++){
     const c=boxColors[(j+level+zi)%5];
     block(-7.1+j*2.05,y+.42,z,.85,.7,.42,c,.75);
    }
  }});

  [3,6.5].forEach((z,zi)=>{
   for(let level=0;level<3;level++){
    const y=level*1.2+0.55;
    block(11,y,z,5,.1,.45,0x8a6a44);
    block(8.7,y+.5,z,.16,2,.5,0x5a6a72);block(13.3,y+.5,z,.16,2,.5,0x5a6a72);
    for(let j=0;j<2;j++) block(9.8+j*2.1,y+.4,z,.9,.65,.4,boxColors[(j+zi)%5],.75);
   }
  });

  block(2.8,.28,-2.5,2.4,.45,9,0x2a353c);
  for(let z=-6.5;z<1.5;z+=.5) block(2.8,.55,z,2.1,.06,.18,0x7a8a92);
  for(let z=-6;z<1;z+=1.1){
   const r=new THREE.Mesh(new THREE.CylinderGeometry(.08,.08,2.0,8),mat(0x555e66,.4,.3));
   r.rotation.z=Math.PI/2;r.position.set(2.8,.42,z);scene.add(r);
  }

  delivery=new THREE.Mesh(
    new THREE.BoxGeometry(4.2,.07,3.2),
    new THREE.MeshStandardMaterial({color:0x1ecf78,emissive:0x0a6b3a,emissiveIntensity:.55,roughness:.6})
  );
  delivery.position.set(DROP.x,.04,DROP.z);scene.add(delivery);
  for(let i=0;i<4;i++){
   block(6.3+i*1.1,.35,2.4,.9,.55,.9,0x2f6b4a);
   block(6.3+i*1.1,.08,2.4,1,.06,1,0x6a5a3a);
  }

  block(-2,0.55,7.5,2.2,.1,1.2,0x4a3a28);
  block(-2.7,0.3,7.5,.12,.5,1.1,0x3a2e20);block(-1.3,0.3,7.5,.12,.5,1.1,0x3a2e20);
  block(-2,1.0,7.3,.5,.4,.15,0x1a1a1a);

  const barrel=(x,z)=>{
   const g=new THREE.Group();
   const body=new THREE.Mesh(new THREE.CylinderGeometry(.45,.48,1.1,12),mat(0x4a5a3a,.7));
   body.position.y=.55;g.add(body);
   const top=new THREE.Mesh(new THREE.CylinderGeometry(.46,.46,.06,12),mat(0x5a6a4a));
   top.position.y=1.12;g.add(top);
   g.position.set(x,0,z);scene.add(g);
  };
  barrel(-9.5,6); barrel(10,-4); barrel(-3,-7.5);

  box=block(PICK.x,.55,PICK.z,1.05,1.05,1.05,0xe4a64f,.65);
  box.userData.baseY=.55;
  const ring=new THREE.Mesh(
    new THREE.RingGeometry(1.15,1.55,28),
    new THREE.MeshBasicMaterial({color:0xffc83d,side:THREE.DoubleSide,transparent:true,opacity:.85})
  );
  ring.rotation.x=-Math.PI/2;ring.position.set(PICK.x,.03,PICK.z);scene.add(ring);

  for(let x=-10;x<=10;x+=5) block(x,5.2,0,.25,.25,20,0x3a4550);

  // PLAYER — blue vest, sunglasses, jeans (photo reference)
  player=new THREE.Group();
  const skin=mat(0xe0b48c,.7);
  const vest=mat(0x2a6fd4,.55);
  const jeans=mat(0x3b5a7a,.75);
  const shoe=mat(0x1a1a1a,.6);
  const hair=mat(0x3a2a1a,.85);
  const glass=mat(0x111111,.3,.4);

  const legL=new THREE.Mesh(new THREE.CylinderGeometry(.13,.15,.55,8),jeans);legL.position.set(-.16,.28,0);
  const legR=new THREE.Mesh(new THREE.CylinderGeometry(.13,.15,.55,8),jeans);legR.position.set(.16,.28,0);
  const shoeL=new THREE.Mesh(new THREE.BoxGeometry(.22,.1,.32),shoe);shoeL.position.set(-.16,.04,.04);
  const shoeR=new THREE.Mesh(new THREE.BoxGeometry(.22,.1,.32),shoe);shoeR.position.set(.16,.04,.04);
  const stripeL=new THREE.Mesh(new THREE.BoxGeometry(.08,.04,.33),mat(0xeeeeee));stripeL.position.set(-.16,.06,.04);
  const stripeR=new THREE.Mesh(new THREE.BoxGeometry(.08,.04,.33),mat(0xeeeeee));stripeR.position.set(.16,.06,.04);

  const torso=new THREE.Mesh(new THREE.CylinderGeometry(.32,.36,.7,10),vest);torso.position.y=.9;
  const sleeveL=new THREE.Mesh(new THREE.CylinderGeometry(.1,.11,.28,8),mat(0x6ba3d4));sleeveL.position.set(-.38,.95,0);sleeveL.rotation.z=.4;
  const sleeveR=new THREE.Mesh(new THREE.CylinderGeometry(.1,.11,.28,8),mat(0x6ba3d4));sleeveR.position.set(.38,.95,0);sleeveR.rotation.z=-.4;
  const zip=new THREE.Mesh(new THREE.BoxGeometry(.04,.55,.02),mat(0x1a4a9a));zip.position.set(0,.92,.34);

  const head=new THREE.Mesh(new THREE.SphereGeometry(.26,12,10),skin);head.position.y=1.48;
  const hairCap=new THREE.Mesh(new THREE.SphereGeometry(.255,12,8),hair);hairCap.position.y=1.52;hairCap.scale.set(1,.55,1);
  const glasses=new THREE.Group();
  const gL=new THREE.Mesh(new THREE.BoxGeometry(.16,.07,.04),glass);gL.position.set(-.1,1.5,.22);
  const gR=new THREE.Mesh(new THREE.BoxGeometry(.16,.07,.04),glass);gR.position.set(.1,1.5,.22);
  const bridge=new THREE.Mesh(new THREE.BoxGeometry(.06,.03,.03),glass);bridge.position.set(0,1.5,.23);
  glasses.add(gL,gR,bridge);

  const armL=new THREE.Mesh(new THREE.CylinderGeometry(.09,.1,.45,8),skin);armL.position.set(-.42,.85,0);
  const armR=new THREE.Mesh(new THREE.CylinderGeometry(.09,.1,.45,8),skin);armR.position.set(.42,.85,0);

  player.add(legL,legR,shoeL,shoeR,stripeL,stripeR,torso,sleeveL,sleeveR,zip,head,hairCap,glasses,armL,armR);

  carried=new THREE.Mesh(new THREE.BoxGeometry(.7,.6,.7),mat(0xe4a64f,.65));
  carried.position.set(0,2.05,.15);carried.visible=false;player.add(carried);

  playerParts={legL,legR,armL,armR,torso};
  scene.add(player);
  player.position.set(position.x,0,position.z);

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
  if(!canvasRef||!canvasRef.isConnected){teardown();return}
  const dt=Math.min(.05,Math.max(0,(t-(lastT||t))/1000));lastT=t;
  let ix=move.x+((keys.ArrowRight||keys.d||keys.D)?1:0)-((keys.ArrowLeft||keys.a||keys.A)?1:0);
  let iy=move.y+((keys.ArrowDown||keys.s||keys.S)?1:0)-((keys.ArrowUp||keys.w||keys.W)?1:0);
  const mag=Math.hypot(ix,iy);
  if(mag>1){ix/=mag;iy/=mag}
  const moving=mag>0.08;
  if(moving){
   const vx=RIGHT.x*ix+FWD.x*(-iy), vz=RIGHT.z*ix+FWD.z*(-iy);
   position.x=clamp(position.x+vx*SPEED*dt,-BOUNDS.x,BOUNDS.x);
   position.z=clamp(position.z+vz*SPEED*dt,-BOUNDS.z,BOUNDS.z);
   player.rotation.y=Math.atan2(vx,vz);
   sendPos(false);
   walkPhase+=dt*10;
  }else{
   sendPos(false);
   walkPhase*=0.9;
  }
  if(playerParts){
   const s=Math.sin(walkPhase)*(moving?.35:0);
   playerParts.legL.rotation.x=s;
   playerParts.legR.rotation.x=-s;
   playerParts.armL.rotation.x=-s*.7;
   playerParts.armR.rotation.x=s*.7;
  }
  player.position.set(position.x,0,position.z);
  camera.position.set(position.x+8,9.2,position.z+11);
  camera.lookAt(position.x,0.6,position.z);
  if(box)box.position.y=box.userData.baseY+Math.sin(Date.now()*.003)*.08;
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
