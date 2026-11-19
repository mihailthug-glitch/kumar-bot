/* Kumar Warehouse 3D client. Server remains authoritative for orders, energy and rewards. */
(()=>{
 'use strict';
 let renderer,scene,camera,player,box,delivery,raf=0,host=null,position={x:0,z:4},move={x:0,y:0},keys={},mounted=false,held=false;
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 function makeWorld(canvas){
  if(!window.THREE||!canvas)return;
  const THREE=window.THREE;canvasRef=canvas;scene=new THREE.Scene();scene.background=new THREE.Color(0x111a20);scene.fog=new THREE.Fog(0x111a20,18,42);
  camera=new THREE.PerspectiveCamera(55,1,.1,100);renderer=new THREE.WebGLRenderer({canvas,antialias:false,alpha:false});renderer.setPixelRatio(Math.min(devicePixelRatio||1,1.5));renderer.shadowMap.enabled=false;
  scene.add(new THREE.HemisphereLight(0xddeeff,0x35402d,2));const light=new THREE.DirectionalLight(0xffe2b6,1.6);light.position.set(-5,10,6);scene.add(light);
  const mat=(c)=>new THREE.MeshStandardMaterial({color:c,roughness:.82});
  const floor=new THREE.Mesh(new THREE.PlaneGeometry(30,22),mat(0x38434a));floor.rotation.x=-Math.PI/2;scene.add(floor);
  const grid=new THREE.GridHelper(30,30,0x61706c,0x46534f);grid.position.y=.012;scene.add(grid);
  function block(x,y,z,w,h,d,color){const m=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),mat(color));m.position.set(x,y,z);scene.add(m);return m}
  // shelving rows and stored parcels
  [-7,-3,1].forEach((z,ri)=>{for(let level=0;level<3;level++){block(-5,level*1.25+0.7,z,7,.12,.45,0x9a7044);block(-8.35,level*1.25+1.05,z,0.16,2.3,.5,0x687b7d);block(-1.65,level*1.25+1.05,z,0.16,2.3,.5,0x687b7d);for(let j=0;j<3;j++)block(-7.2+j*2.1,level*1.25+1.05,z,.8,.65,.38,[0xb77d45,0x9f6639,0xc69a60][(j+level)%3]);}});
  // conveyor
  block(3,0.3,-3,2.2,.5,8,0x303c42);for(let z=-6;z<1;z+=.55)block(3,0.57,z,1.9,.05,.12,0x879397);
  // shipping bay / green target
  delivery=new THREE.Mesh(new THREE.BoxGeometry(4,.06,3),new THREE.MeshStandardMaterial({color:0x20c875,emissive:0x08743b,emissiveIntensity:.5}));delivery.position.set(8,.05,5);scene.add(delivery);
  for(let i=0;i<4;i++)block(6.4+i*1.05,.6,5,.85,1,.85,0x367a57);
  box=block(-7,.55,4,1,1,1,0xe4a64f);box.userData.baseY=.55;
  player=new THREE.Group();const body=new THREE.Mesh(new THREE.CapsuleGeometry(.38,.65,3,6),mat(0xb8f23c));body.position.y=.8;player.add(body);const head=new THREE.Mesh(new THREE.SphereGeometry(.27,8,6),mat(0xe0b48c));head.position.y=1.45;player.add(head);scene.add(player);player.position.set(position.x,0,position.z);
  resize();window.addEventListener('resize',resize);animate();
 }
 function resize(){if(!renderer||!host)return;const r=host.getBoundingClientRect();renderer.setSize(Math.max(1,r.width),Math.max(1,r.height),false);camera.aspect=r.width/Math.max(1,r.height);camera.updateProjectionMatrix()}
 function animate(){raf=requestAnimationFrame(animate);if(!renderer)return;const speed=.105;position.x=clamp(position.x+move.x*speed,-12,12);position.z=clamp(position.z+move.y*speed,-9,9);if(keys.ArrowLeft||keys.a)position.x-=speed;if(keys.ArrowRight||keys.d)position.x+=speed;if(keys.ArrowUp||keys.w)position.z-=speed;if(keys.ArrowDown||keys.s)position.z+=speed;position.x=clamp(position.x,-12,12);position.z=clamp(position.z,-9,9);if((Math.abs(move.x)+Math.abs(move.y)>0.08||keys.ArrowLeft||keys.ArrowRight||keys.ArrowUp||keys.ArrowDown||keys.a||keys.d||keys.w||keys.s)&&Date.now()-lastMoveSent>800){lastMoveSent=Date.now();window.__KUMAR_WAREHOUSE_MOVE?.(position.x,position.z)}player.position.set(position.x,0,position.z);camera.position.set(position.x+8,9,position.z+11);camera.lookAt(position.x,0,position.z);box.position.y=box.userData.baseY+Math.sin(Date.now()*.003)*.07;renderer.render(scene,camera)}
 function near(a,b,range){return Math.hypot(a.x-b.x,a.z-b.z)<=range}
 function sync(state){if(!player)return;const st=state?.stage;held=st==='deliver';if(box)box.visible=!held; if(delivery)delivery.material.emissiveIntensity=held?.9:.35;}
 function mount(){const canvas=document.getElementById('warehouse-canvas');if(!canvas)return;host=document.getElementById('warehouse-world');if(renderer&&canvasRef!==canvas){cancelAnimationFrame(raf);renderer.dispose();renderer=null;scene=null;player=null}if(!renderer){makeWorld(canvas)}else{resize()}sync(window.__KUMAR_WAREHOUSE_STATE||{});bindControls()}
 function bindControls(){const joy=document.getElementById('warehouse-joystick'),stick=document.getElementById('warehouse-stick');if(joy&&!joy.dataset.bound){joy.dataset.bound='1';const set=e=>{const r=joy.getBoundingClientRect(),dx=e.clientX-(r.left+r.width/2),dy=e.clientY-(r.top+r.height/2),lim=31;move.x=clamp(dx/lim,-1,1);move.y=clamp(dy/lim,-1,1);stick.style.transform=`translate(${move.x*lim}px,${move.y*lim}px)`};joy.addEventListener('pointerdown',e=>{joy.setPointerCapture(e.pointerId);set(e)});joy.addEventListener('pointermove',e=>{if(e.buttons)set(e)});const end=()=>{move={x:0,y:0};stick.style.transform=''};joy.addEventListener('pointerup',end);joy.addEventListener('pointercancel',end)}
  if(!window.__kumarWarehouseKeys){window.__kumarWarehouseKeys=1;window.addEventListener('keydown',e=>{keys[e.key]=true});window.addEventListener('keyup',e=>{keys[e.key]=false})}
  const btn=document.getElementById('warehouse-interact');if(btn&&!btn.dataset.bound){btn.dataset.bound='1';btn.addEventListener('click',()=>{const state=window.__KUMAR_WAREHOUSE_STATE||{};if(!state.shift_active)return window.__KUMAR_WAREHOUSE_ACTION?.('start');if(state.stage==='deliver'){if(near(position,{x:8,z:5},3.4))window.__KUMAR_WAREHOUSE_ACTION?.('deliver');else window.__KUMAR_WAREHOUSE_TOAST?.('Донеси коробку до зелёной зоны отгрузки.');}else if(near(position,{x:-7,z:4},2.5))window.__KUMAR_WAREHOUSE_ACTION?.('pick');else window.__KUMAR_WAREHOUSE_TOAST?.('Подойди к коробке у зоны приёмки.');})}
 }
 window.KumarWarehouse={mount,sync};
})();
