'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/kumar_app.html','utf8');
const env={S:{skew:0},storage:{},user:'a',hap(){},render(){},toast(){},NY_PREVIEW:false};
vm.createContext(env);
vm.runInContext(`
const localStorage={getItem:k=>storage[k],setItem:(k,v)=>storage[k]=v};
const k3PinKey=()=>'workspace_pins_v1:'+user;
`+html.slice(html.indexOf('let codeCalendar;'),html.indexOf('function k4DayStatus()')),env);
const {codeBoard,codeFlip,codeSolve,codeState,codeAction}=env;
// Independent breadth-first enumeration verifies optimal hints across every reachable state.
const distance=new Map([[0,0]]);
for(const [bits,n] of distance){
 for(let i=0;i<16;i++){
  const next=codeFlip(bits,i);
  if(!distance.has(next))distance.set(next,n+1);
 }
}
assert.equal(distance.size,4096);
assert.equal(codeFlip(0,3),0b10001100);
for(const [bits,n] of distance){
 const result=codeSolve(bits);
 assert.equal(result.length,n);assert.equal(result.reduce(codeFlip,bits),0);
}
for(let day=19000;day<23000;day++){
 assert.ok(distance.get(codeBoard(day))>=4);
 assert.equal(codeBoard(day),codeBoard(day));
}
function solve(){
 const game=codeState();
 for(const i of codeSolve(game.board))codeAction({day:String(game.day),codeCell:String(i)});
 assert.equal(game.board,0);
}
env.S.skew=Date.UTC(2027,2,27,12)/1000-Date.now()/1000;
const g=codeState();
codeAction({day:String(g.day),codeAction:'hint'});
assert.ok(g.hint>=0);
codeAction({day:String(g.day),codeCell:String(g.hint)});
env.S.code=null;
assert.equal(codeState().board,g.board);
codeAction({day:String(g.day),codeAction:'undo'});
assert.equal(codeState().board,g.start);
solve();assert.equal(codeState().streak,1);
codeAction({day:String(g.day),codeAction:'restart'});solve();assert.equal(codeState().streak,1);
env.user='b';assert.equal(codeState().best,0);
env.user='a';assert.ok(codeState().best);
env.S.skew+=86400;solve();assert.equal(codeState().streak,2);
env.S.skew+=172800;assert.equal(codeState().streak,0);
env.storage[codeState().key]='{broken';env.S.code=null;assert.equal(codeState().board,codeState().start);
vm.runInContext(fs.readFileSync(__dirname+'/kumar_live_city.js','utf8'),env);
env.S.skew=0;
const now=Date.now()/1000,s={team:{id:'our'},supports_left:1,max_side_votes:15,roles:[{id:'merchant',label:'Логист'}]};
const op={ends_at:now+300,attacker:{id:'our'},attack:{people:1},can_support:true};
const b={operation:op},d={operation:{...op,attacker:{id:'other'},defender:s.team,defense:{people:1},ends_at:now+50}};
s.buildings=[b,d,{operation:{...op,attacker:{id:'other'}}},{claimable:true,hourly_income:5},{claimable:true,hourly_income:80}];
assert.equal(env.tcRadarRows(s,'team').length,2);
assert.equal(env.tcRadarRows(s,'team')[0],d);
assert.equal(env.tcRadarRows(s,'free')[0].hourly_income,80);
assert.equal(env.tcBattleInfo(s,b).missing[0],'Логист');
d.operation.mine=true;assert.equal(env.tcRadarRows(s,'team')[0],b);
s.supports_left=0;assert.match(env.tcBattleInfo(s,b).reason,/Лимит/);
s.supports_left=3;op.attack.people=15;assert.match(env.tcBattleInfo(s,b).reason,/в сборе/);
op.ends_at=now-1;assert.match(env.tcBattleInfo(s,b).reason,/итоги/);
console.log('PASS 4096 reachable boards, 4000 daily seeds, streaks, accounts and LIVE priorities');
// A transient transport failure may retry once. Permission denial must close immediately.
async function testConnection(){
 const state=vm.runInContext('TC',env);
 const base={position:{x:50,y:50},actors:[]};
 env.S.shell='kumar';env.S.tab='live';
 env.document={hidden:false};env.sheet=()=>{};env.$=()=>null;
 state.base=base;
 const calls=[];
 let result={ok:false,networkError:true};
 env.api=async(path,body)=>{calls.push(body?.action);return result};
 await env.tcSyncBase();
 assert.equal(state.base,base);assert.equal(state.baseRetry,true);
 result={ok:true,base};await env.tcSyncBase();assert.equal(state.baseRetry,false);
 result={ok:false,msg:'Доступ закрыт'};await env.tcSyncBase();
 assert.equal(state.base,null);assert.equal(calls.at(-1),'leave_base');
 state.base=base;result={ok:false,networkError:true};
 await env.tcSyncBase();await env.tcSyncBase();assert.equal(state.base,null);
 env.document.hidden=true;state.base=base;
 const count=calls.length;await env.tcSyncBase();assert.equal(calls.length,count);
 env.document.hidden=false;state.base=null;
 let respond;
 env.api=()=>new Promise(resolve=>respond=resolve);
 const request=env.tcRefresh(true);
 state.state={newer:true};respond({ok:true,city:{older:true}});await request;
 assert.equal(state.state.newer,true);
 console.log('PASS base reconnect, revoked permissions, hidden app and stale city responses');
}
testConnection().catch(e=>{console.error(e);process.exitCode=1});
