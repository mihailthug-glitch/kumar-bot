// Tests for the current one-use-ticket WebSocket client and joystick sender.
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");
const html = fs.readFileSync(path.join(__dirname, "kumar_app.html"), "utf8");
const from = html.indexOf("const RT={");
const to = html.indexOf("async function worldAct(");
assert(from > 0 && to > from, "Kumar World realtime block not found");
const code = html.slice(from, to);

function makeClock() {
  let now=0,id=1; const timers=new Map();
  return {
    setTimeout(fn,ms){const n=id++;timers.set(n,{at:now+ms,fn});return n;},
    clearTimeout(n){timers.delete(n);},
    setInterval(fn,ms){const n=id++;timers.set(n,{at:now+ms,fn,ms,every:true});return n;},
    clearInterval(n){timers.delete(n);},
    advance(ms){const end=now+ms;for(;;){let k=null;for(const [id,t] of timers)if(t.at<=end&&(!k||t.at<timers.get(k).at))k=id;if(k===null)break;const t=timers.get(k);now=t.at;if(t.every)t.at+=t.ms;else timers.delete(k);t.fn()}now=end;},
    count(){return timers.size;}
  };
}
class FakeSocket {
  constructor(url,all){this.url=url;this.readyState=0;this.sent=[];this.closeCalls=0;all.push(this);}
  send(v){this.sent.push(v);}
  close(){this.closeCalls++;if(this.readyState!==3){this.readyState=3;this.onclose&&this.onclose();}}
  open(){this.readyState=1;this.onopen&&this.onopen();}
  recv(v){this.onmessage&&this.onmessage({data:typeof v==="string"?v:JSON.stringify(v)});}
  drop(){this.readyState=3;this.onclose&&this.onclose();}
}
function build(){
  const clock=makeClock(),sockets=[],log={refreshes:0,toasts:[]},elements={"world-conn":{innerHTML:""},"kw-world-interact":{style:{display:"none"},dataset:{},textContent:""}};
  const sandbox={
    S:{tab:"world",sub:{},me:{id:1,balance:1000},data:{world:{me:{avatar:"🧑"},inventory:[],places:[{id:"bank",title:"🏦 Банк",x:500,y:420}]}}},
    tg:{initData:"signed-init"},location:{protocol:"https:",host:"example.test"},
    WebSocket:class extends FakeSocket{constructor(url){super(url,sockets)}},
    fetch:async(url,opts)=>{sandbox.auth=opts.headers.Authorization;return{ok:true,json:async()=>({ok:true,ticket:"single-use-ticket"})}},
    setTimeout:clock.setTimeout,clearTimeout:clock.clearTimeout,setInterval:clock.setInterval,clearInterval:clock.clearInterval,
    toast:m=>log.toasts.push(m),render:()=>{},worldRefresh:()=>{log.refreshes++},
    document:{getElementById:id=>elements[id]||null},KumarCity:{setActors(){},follow(){}},window:{KumarCity:{setActors(){},follow(){}}},
    esc:String,fmt:String,rid:()=>"tx",console
  };
  const api=new Function(...Object.keys(sandbox),code+"\nreturn {RT,rtConnect,rtDisconnect,rtOnMsg,rtWorldInput,rtPushActors,connBannerHtml,worldInteract:window.__KUMAR_WORLD_INTERACT};")(...Object.values(sandbox));
  return{api,clock,sockets,log,elements,sandbox};
}
(async()=>{
  const tests=[];
  const test=(name,fn)=>tests.push({name,fn});
  test("ticket endpoint receives signed Telegram initData; socket uses one-use ticket",async()=>{
    const x=build();await x.api.rtConnect(false);
    assert.equal(x.sandbox.auth,"tma signed-init");
    assert.equal(x.sockets.length,1);
    assert.match(x.sockets[0].url,/\/ws\?ticket=single-use-ticket$/);
    assert.equal(x.api.RT.status,"connecting");
    x.sockets[0].open();assert.equal(x.api.RT.online,false);
  });
  test("online status is set only after server hello",async()=>{
    const x=build();await x.api.rtConnect(false);x.sockets[0].open();
    x.sockets[0].recv({t:"hello",uid:1,x:500,y:420,nearby:[]});
    assert.equal(x.api.RT.status,"online");assert.equal(x.log.refreshes,1);
  });
  test("invalid server payload closes the socket and schedules retry",async()=>{
    const x=build();await x.api.rtConnect(false);x.sockets[0].open();x.sockets[0].recv("<html>");
    assert.ok(x.sockets[0].closeCalls>=1);assert.equal(x.api.RT.status,"retrying");
  });
  test("joystick sends throttled movement intent, not frame-by-frame updates",async()=>{
    const x=build();await x.api.rtConnect(false);x.sockets[0].open();
    x.sockets[0].recv({t:"hello",uid:1,x:500,y:420,nearby:[]});
    x.api.RT.me={x:500,y:420};x.api.rtWorldInput(1,0);x.clock.advance(250);
    const sent=JSON.parse(x.sockets[0].sent[x.sockets[0].sent.length-1]);
    assert.equal(sent.t,"move");assert.equal(sent.x,545);assert.equal(sent.y,420);
    x.api.rtWorldInput(0,0);
  });
  test("world map exposes keyboard movement and frame-rate independent actor smoothing",()=>{
    const map=fs.readFileSync(path.join(__dirname,"kumar_city_map.js"),"utf8");
    assert.match(map,/arrowup/);assert.match(map,/arrowdown/);assert.match(map,/arrowleft/);assert.match(map,/arrowright/);
    assert.match(map,/Math\.exp\(-dt\/85\)/);
    assert.match(html,/Джойстик для движения/);
    assert.match(html,/#city-map\.kw-world-map\{position:relative;isolation:isolate/);
    assert.match(html,/\.kw-joy\{position:absolute;z-index:6;left:clamp/);
    assert.match(map,/position:absolute;inset:0;width:100%;height:100%;display:block;z-index:0/);
    assert.match(map,/Чистый вид сверху/);
    assert.doesNotMatch(map,/const HEIGHT=/);
  });
  test("nearby building exposes a contextual entry action and sends a server-validated intent",async()=>{
    const x=build();await x.api.rtConnect(false);x.sockets[0].open();
    x.sockets[0].recv({t:"hello",uid:1,x:500,y:420,nearby:[]});
    x.api.rtPushActors();
    const button=x.elements["kw-world-interact"];
    assert.equal(button.style.display,"block");
    assert.equal(button.dataset.worldInteract,"bank");
    x.api.worldInteract();
    const sent=JSON.parse(x.sockets[0].sent[x.sockets[0].sent.length-1]);
    assert.deepEqual(sent,{t:"interact",place:"bank"});
  });
  test("contextual entry action stays hidden when player is far from buildings",async()=>{
    const x=build();await x.api.rtConnect(false);x.sockets[0].open();
    x.sockets[0].recv({t:"hello",uid:1,x:900,y:700,nearby:[]});
    x.api.rtPushActors();
    assert.equal(x.elements["kw-world-interact"].style.display,"none");
  });
  test("disconnect stops joystick timer and clears movement intent",async()=>{
    const x=build();await x.api.rtConnect(false);x.sockets[0].open();x.sockets[0].recv({t:"hello",uid:1,x:500,y:420,nearby:[]});
    x.api.rtWorldInput(1,0);assert.ok(x.clock.count()>0);x.api.rtDisconnect();
    assert.equal(x.api.RT.moveT,null);assert.deepEqual(x.api.RT.moveVec,{x:0,y:0});
  });
  let passed=0;
  for(const t of tests){try{await t.fn();console.log("ok - "+t.name);passed++;}catch(e){console.error("FAIL - "+t.name+"\n  "+e.stack);}}
  console.log(`${passed}/${tests.length} passed`);
  if(passed!==tests.length)process.exitCode=1;
})();
