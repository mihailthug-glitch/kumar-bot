// Smoke-тест UI соцсети (DOM-стабы): node test_kumar_social_ui_smoke.js

const calls=[];let responses={};
globalThis.document={addEventListener(){},getElementById(){return null},querySelector(){return null},querySelectorAll(){return []},createElement(){return {canPlayType:()=>'probably'}},activeElement:null,hidden:false};
globalThis.confirm=()=>true;globalThis.localStorage={getItem(){return null},setItem(){}};
globalThis.navigator={};
const $=()=>({innerHTML:'',style:{},classList:{add(){},remove(){},toggle(){}},insertAdjacentHTML(){}});
globalThis.S={tab:'social',me:{id:111,name:'Me',username:'me'}};
globalThis.toast=(m,k)=>calls.push(['toast',m,k]);
globalThis.render=()=>calls.push(['render']);
globalThis.setInterval=()=>0;globalThis.clearInterval=()=>{};
globalThis.socialAvatar=a=>'<i>'+esc((a&&a.name)||'')+'</i>';
globalThis.memeImage=async()=>'AAAA';
globalThis.loadGameProfile=async()=>{};
globalThis.api=async(name,body)=>{calls.push(['api',name,JSON.stringify(body)]);return responses[name]||{ok:true}};
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
/* ========== KUMAR SOCIAL: лента, сообщения, Discover, профиль, друзья, сообщества, истории ========== */
const KS_NAV=[['feed','🏠','Лента'],['messages','💬','Сообщения'],['discover','🔎','Discover'],['profile','👤','Профиль'],['friends','🤝','Друзья'],['communities','🏘','Сообщества'],['stories','🎞','Истории']];
const KS_PRIVACY=[['profile_public','Публичный профиль'],['show_stats','Показывать статистику'],['show_activity','Показывать активность'],['show_achievements','Показывать достижения'],['allow_messages','Разрешить сообщения'],['allow_friend_requests','Заявки в друзья'],['show_online','Показывать онлайн'],['personalized_recs','Персональные рекомендации']];
const KS_REASON={mutual_friends:'общие друзья',common_follows:'общие подписки',common_communities:'общие сообщества',interests:'интересы',interactions:'взаимодействия'};
const KS_MIME_OK=/^(image\/(png|jpeg|webp|gif)|audio\/(webm|ogg|mpeg|mp4|wav|x-wav))$/;
const K={sec:'feed',loaded:{},loading:{},d:{},lastTab:'',timer:null,pollN:0,typingAt:0,tgOn:true,
 feed:{mode:'for_you',posts:[],cursor:null,openPost:null,post:null,files:[],err:'',replyTo:null},
 conv:{list:[],open:null,msgs:[],statuses:{},typing:[],last:'',hasMore:false,replyTo:null,editId:null,recording:null,err:'',creating:false,search:null,scrollEnd:false},
 disc:{tab:'popular',users:[],communities:[],recs:true,err:''},
 prof:{id:null,card:null,common:null,list:null,listKind:'',requests:[],editing:false,err:''},
 friends:{req:{incoming:[],outgoing:[]},list:[]},
 comm:{mode:'mine',list:[],open:null,card:null,members:[],posts:[],creating:false,err:''},
 stor:{groups:[],flat:[],story:null,file:null,archive:null,err:''}};
const ksD=id=>K.d[id]??'';
const ksUid=v=>{const s=String(v??'').replace(/^p:/,'');return /^\d{1,15}$/.test(s)?s:''};
const ksOk=m=>m&&typeof m==='object'&&KS_MIME_OK.test(String(m.mime||''));
const ksSkel=()=>'<div class="skel"></div><div class="skel"></div>';
const ksErr=m=>`<div class="card ks-err">⚠ ${esc(m||'Ошибка')}</div>`;
const ksEmpty=(t,s='')=>`<div class="card ks-empty"><b>${esc(t)}</b>${s?`<p class="mu">${esc(s)}</p>`:''}</div>`;
const ksMine=u=>!!u&&String(ksUid(u.id))===String(S.me&&S.me.id);
function ksLink(u){const id=ksUid(u&&u.id),name=esc((u&&u.name)||'Игрок');return id?`<span class="ks-link" data-ks="profile" data-ks-id="${id}">${name}</span>`:`<span>${name}</span>`}
function ksAva(u){return typeof socialAvatar==='function'?socialAvatar(u||{avatar:'👤'},true):`<span class="social-avatar tiny">${esc((u&&u.avatar)||'👤')}</span>`}
function ksTime(v){if(!v)return '';const n=Number(v);if(Number.isFinite(n)&&n>0){const d=new Date(n<1e12?n*1000:n);return d.toLocaleString('ru-RU',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'})}return esc(String(v))}
function ksAudioHtml(m){
 const mime=String(m.mime||'');
 const can=document.createElement('audio').canPlayType(mime);
 const src=`data:${esc(mime)};base64,${esc(m.data)}`;
 if(!can)return `<div class="ks-unsup">🎤 Устройство не воспроизводит формат ${esc(mime)}. <a href="${src}" download="voice">Скачать файл</a></div>`;
 return `<audio controls playsinline preload="auto" src="${src}"></audio>`;
}
function ksMediaHtml(m){
 if(!ksOk(m))return '';
 const src=`data:${esc(m.mime)};base64,${esc(m.data)}`;
 if(String(m.mime).startsWith('audio/'))return ksAudioHtml(m);
 return `<img loading="lazy" alt="" src="${src}">`;
}
function ksPreview(m){if(!m)return 'Нет сообщений';if(m.deleted)return 'Сообщение удалено';return m.type==='image'?'📷 Фото':m.type==='voice'?'🎤 Голосовое':m.type==='file'?'📎 Файл':esc(m.text||'')}
function ksBlobB64(blob){return new Promise((res,rej)=>{const fr=new FileReader();fr.onload=()=>res(String(fr.result).split(',')[1]||'');fr.onerror=()=>rej(new Error('read'));fr.readAsDataURL(blob)})}
function ksIdem(){return Math.random().toString(36).slice(2)+Date.now().toString(36)}

/* сетевые хелперы: чтение через POST {_view:true} (см. dispatch в kumar_webapp.py), запись обычным act */
async function ksReq(name,body){return api(name,{_view:true,...body})}
async function ksWrite(name,body,okMsg){
 const r=await api(name,body);
 if(!r.ok)toast(r.msg||'Не получилось','err');
 else if(okMsg)toast(okMsg);
 return r;
}

/* ---------- загрузка по разделам ---------- */
async function ksLoadFeed(more){
 const f=K.feed;
 const body=f.mode==='saved'?{section:'saved'}:{section:'feed',mode:f.mode};
 if(more&&f.cursor)body.cursor=f.cursor;
 const r=await ksReq('feed',body);
 if(!r.ok){f.err=r.msg||'Лента не загрузилась';return}
 f.err='';f.posts=more?f.posts.concat(r.posts||[]):(r.posts||[]);f.cursor=r.next_cursor||null;
}
async function ksLoadPost(id){const r=await ksReq('feed',{section:'post',id});if(r.ok){K.feed.post=r.post;K.feed.err=''}else K.feed.err=r.msg||'Пост не найден'}
async function ksLoadConvList(){
 const r=await ksReq('messenger',{section:'list'});
 if(!r.ok){K.conv.err=r.msg||'Чаты не загрузились';return}
 K.conv.list=r.conversations||[];K.conv.err='';
}
async function ksLoadMsgs(){
 const r=await ksReq('messenger',{section:'messages',conv_id:K.conv.open,limit:50});
 if(!r.ok){K.conv.err=r.msg||'Переписка не открылась';return}
 K.conv.msgs=r.messages||[];K.conv.statuses=r.statuses||{};K.conv.typing=r.typing||[];K.conv.hasMore=!!r.has_more;
 K.conv.last=K.conv.msgs.length?K.conv.msgs[K.conv.msgs.length-1].id:'';K.conv.err='';K.conv.scrollEnd=true;
}
async function ksMarkRead(){if(K.conv.open&&K.conv.last)await api('messenger',{action:'read',conv_id:K.conv.open,last_id:K.conv.last})}
async function ksLoadDisc(){
 const q=ksD('ks-disc-q').trim();
 const me=await ksReq('profile',{});
 if(me.ok&&me.profile)K.disc.recs=(me.profile.privacy||{}).personalized_recs!==false;
 const r=await ksReq('discover',q?{section:'search',q}:{section:K.disc.tab});
 if(!r.ok){K.disc.err=r.msg||'Поиск не работает';return}
 K.disc.err='';K.disc.users=r.users||r.recommended_users||[];K.disc.communities=r.communities||[];
}
async function ksLoadProfile(){
 const id=K.prof.id||S.me.id;
 const r=await ksReq('profile',{target:Number(id)});
 if(!r.ok){K.prof.card=null;K.prof.err=r.msg||'Профиль не найден';return}
 K.prof.card=r.profile;K.prof.err='';K.prof.common=null;
 if(ksMine(r.profile)){const pr=await api('notifications',{action:'prefs'});if(pr.ok&&pr.prefs)K.tgOn=pr.prefs.telegram_social!==false}
 if(!ksMine(r.profile)){
  const rel=r.profile.relation||{};
  const c=await ksReq('social',{section:'common',other:Number(id)});
  K.prof.common=c.ok?(c.common_friends||[]):null;
  if(rel.pending_in){const q=await ksReq('social',{section:'requests'});K.prof.requests=q.ok?(q.incoming||[]):[]}
 }
}
async function ksLoadFriends(){
 const [rq,fr]=await Promise.all([ksReq('social',{section:'requests'}),ksReq('social',{section:'friends',target:Number(S.me.id)})]);
 if(rq.ok)K.friends.req={incoming:rq.incoming||[],outgoing:rq.outgoing||[]};
 if(fr.ok)K.friends.list=fr.friends||[];
}
async function ksLoadComm(){
 if(K.comm.open){
  const [g,p]=await Promise.all([ksReq('communities',{section:'get',id:K.comm.open,with_members:true,limit:50}),ksReq('communities',{section:'posts',id:K.comm.open,limit:15})]);
  if(!g.ok){K.comm.err=g.msg||'Сообщество не найдено';K.comm.card=null;return}
  K.comm.card=g.community;K.comm.members=g.members||[];K.comm.posts=p.ok?(p.posts||[]):[];K.comm.err='';
  return;
 }
 const r=await ksReq('communities',{section:K.comm.mode==='discover'?'discover':'mine',q:ksD('ks-comm-q').trim()});
 if(!r.ok){K.comm.err=r.msg||'Сообщества не загрузились';return}
 K.comm.list=r.communities||[];K.comm.err='';
}
async function ksLoadStories(){
 const r=await ksReq('moments',{section:'feed'});
 if(!r.ok){K.stor.err=r.msg||'Истории не загрузились';return}
 K.stor.err='';K.stor.groups=r.groups||[];
 K.stor.flat=K.stor.groups.flatMap(g=>(g.stories||[]).map(s=>s.id));
}
const KS_LOADERS={
 feed:()=>ksLoadFeed(false),
 messages:async()=>{await ksLoadConvList();if(K.conv.open)await ksLoadMsgs()},
 discover:ksLoadDisc,
 profile:ksLoadProfile,
 friends:ksLoadFriends,
 communities:ksLoadComm,
 stories:ksLoadStories
};
async function ksLoadAndRender(sec){
 if(K.loading[sec])return;
 K.loading[sec]=true;
 try{await KS_LOADERS[sec]()}catch(e){console.error('[ks]',sec,e)}
 finally{
  K.loading[sec]=false;K.loaded[sec]=true;
  if(K.again&&K.again[sec]){K.again[sec]=false;K.loaded[sec]=false;return ksLoadAndRender(sec)}
  if(S.tab==='social'&&K.sec===sec)render();
 }
}
function ksGo(sec){K.sec=sec;if(sec==='profile'&&!K.prof.id)K.prof.id=S.me.id;K.loaded[sec]=false;render()}
function ksOpenProfile(raw){
 const id=ksUid(raw);if(!id)return;
 K.sec='profile';K.prof.id=id;K.prof.editing=false;K.prof.list=null;K.prof.card=null;K.loaded.profile=false;
 if(S.tab!=='social')S.tab='social';
 render();
}

/* ---------- хук после рендера: первая загрузка раздела и опрос чата ---------- */
function ksRenderHook(){
 if(S.tab!=='social'){
  K.lastTab='';K.loaded={};
  if(K.timer){clearInterval(K.timer);K.timer=null}
  return;
 }
 if(K.lastTab!=='social'){K.lastTab='social';K.loaded={};}
 if(!K.loaded[K.sec]&&!K.loading[K.sec])ksLoadAndRender(K.sec);
 const chat=document.getElementById('ks-chat-scroll');
 if(chat&&K.conv.scrollEnd){chat.scrollTop=chat.scrollHeight;K.conv.scrollEnd=false}
 if(K.sec==='messages'&&K.conv.open){ksBindViewport();if(!K.timer)K.timer=setInterval(ksTick,4000)}
 else if(K.timer){clearInterval(K.timer);K.timer=null}
}
async function ksTick(){
 if(S.tab!=='social'||K.sec!=='messages'||!K.conv.open||document.hidden)return;
 K.pollN++;
 if(K.pollN%8===0){await ksLoadMsgs();ksRerenderSoft();return}
 const r=await ksReq('messenger',{section:'messages',conv_id:K.conv.open,since_id:K.conv.last||undefined});
 if(!r.ok)return;
 const have=new Set(K.conv.msgs.map(m=>m.id));
 const fresh=(r.messages||[]).filter(m=>!have.has(m.id));
 const before=JSON.stringify([K.conv.typing,K.conv.statuses]);
 K.conv.statuses=r.statuses||K.conv.statuses;K.conv.typing=r.typing||[];
 if(fresh.length){K.conv.msgs=K.conv.msgs.concat(fresh);K.conv.last=K.conv.msgs[K.conv.msgs.length-1].id;K.conv.scrollEnd=true;ksMarkRead()}
 if(fresh.length||before!==JSON.stringify([K.conv.typing,K.conv.statuses]))ksRerenderSoft();
}
/* не перерисовываем, пока пользователь печатает в поле — иначе теряется фокус */
function ksDur(sec){const n=Number(sec);if(!Number.isFinite(n)||n<0)return '0:00';return Math.floor(n/60)+':'+String(Math.floor(n%60)).padStart(2,'0')}
function ksBars(id){let h=7;for(const c of String(id))h=(h*31+c.charCodeAt(0))|0;let out='';for(let i=0;i<28;i++){h=(h*1103515245+12345)&0x7fffffff;out+=`<i style="height:${28+(h%62)}%"></i>`}return out}
function ksVoiceHtml(m,id){
 const mime=String(m.mime||'');
 if(!document.createElement('audio').canPlayType(mime))return ksAudioHtml(m);
 const src=`data:${esc(mime)};base64,${esc(m.data)}`;
 return `<div class="ks-voice" style="--p:0"><button class="ks-vplay" data-ks="voice-play" data-ks-id="${esc(id)}" aria-label="Воспроизвести">▶</button>`+
  `<div class="ks-wave" data-ks="voice-seek" data-ks-id="${esc(id)}">${ksBars(id)}</div>`+
  `<span class="ks-vtime">${ksDur(m.duration)}</span><audio class="ks-a" id="ks-a-${esc(id)}" preload="auto" playsinline src="${src}"></audio></div>`;
}
function ksVoicePlay(id){
 const a=document.getElementById('ks-a-'+id);if(!a)return;
 document.querySelectorAll('audio.ks-a').forEach(x=>{if(x!==a)x.pause()});
 if(a.paused)a.play().catch(()=>toast('Не получилось включить голосовое','err'));else a.pause();
}
function ksVoiceSeek(id,e,el){
 const a=document.getElementById('ks-a-'+id);if(!a||!Number.isFinite(a.duration)||!e)return;
 const r=el.getBoundingClientRect();
 a.currentTime=a.duration*Math.min(1,Math.max(0,(e.clientX-r.left)/r.width));
}
if(typeof document!=='undefined'){
 ['timeupdate','loadedmetadata','ended','pause','play'].forEach(ev=>document.addEventListener(ev,e=>{
  const a=e.target;if(!a||a.tagName!=='AUDIO'||!a.classList.contains('ks-a'))return;
  const w=a.closest('.ks-voice');if(!w)return;
  const d=Number.isFinite(a.duration)?a.duration:0;
  w.style.setProperty('--p',d?String(Math.min(1,a.currentTime/d)):'0');
  w.classList.toggle('playing',!a.paused);
  const t=w.querySelector('.ks-vtime');
  if(t)t.textContent=ksDur(a.paused&&a.currentTime===0?d:Math.max(0,d-a.currentTime));
  if((ev==='ended'||ev==='pause')&&K.pendingRender&&!document.querySelector('audio.ks-a:not([paused])')){K.pendingRender=false;render()}
 },true));
}
function ksRerenderSoft(){
 if(document.querySelector('audio.ks-a:not([paused])')){K.pendingRender=true;return}
 const a=document.activeElement;if(a&&a.id&&a.id.startsWith('ks-')&&/INPUT|TEXTAREA/.test(a.tagName))return;
 render();
}
function ksSyncAction(){
 const b=document.getElementById('ks-action');if(!b)return;
 const has=!!(ksD('ks-chat-text').trim()||K.conv.editId);
 b.dataset.ks=has?'send':'mic';b.className='ks-ibtn '+(has?'send':'mic');b.textContent=has?'➤':'🎙';
}
function ksBindViewport(){
 if(K.vvBound||typeof window==='undefined')return;K.vvBound=true;
 const vv=window.visualViewport;
 const fit=()=>{
  const h=vv?vv.height:window.innerHeight,top=vv?vv.offsetTop:0;
  document.documentElement.style.setProperty('--ks-vh',h+'px');
  document.documentElement.style.setProperty('--ks-top',top+'px');
  const sc=document.getElementById('ks-chat-scroll');if(sc)sc.scrollTop=sc.scrollHeight;
 };
 if(vv){vv.addEventListener('resize',fit);vv.addEventListener('scroll',fit)}
 window.addEventListener('resize',fit);
 fit();
}
function ksChatRoom(){
 const c=K.conv.list.find(x=>x.id===K.conv.open)||{title:'Чат',type:'dm'};
 const msgs=K.conv.msgs.map(m=>ksMsgHtml(m,c)).join('');
 const typers=K.conv.typing||[];
 const typing=typers.length?`<div class="ks-typing">${typers.map(u=>esc(u.name)).join(', ')} печатает <i></i><i></i><i></i></div>`:'';
 const rep=K.conv.replyTo?K.conv.msgs.find(x=>x.id===K.conv.replyTo):null;
 const sub=c.type==='dm'?(c.peer&&c.peer.online?'<span style="color:#34d399">● онлайн</span>':'личный чат'):`${c.members_count||0} участн.`;
 const has=!!(ksD('ks-chat-text').trim()||K.conv.editId);
 const banners=[
  K.conv.editId?`<div class="ks-banner">✏️<span class="grow">Редактирование сообщения</span><button data-ks="msg-cancel">✕</button></div>`:'',
  rep?`<div class="ks-banner">↩<span class="grow">${esc((rep.text||ksPreview(rep)).slice(0,90))}</span><button data-ks="msg-cancel">✕</button></div>`:''
 ].join('');
 const dock=K.conv.recording
  ?`<div class="ks-recbar"><span class="ks-recdot"></span><span id="ks-rec-t">0:00</span><span class="grow"></span><button class="ks-ibtn ghost" data-ks="mic-cancel" aria-label="Отмена">✕</button><button class="ks-ibtn rec" data-ks="mic" aria-label="Отправить">➤</button></div>`
  :`<label class="ks-ibtn ghost" aria-label="Фото">📎<input id="ks-chat-img" type="file" accept="image/jpeg,image/png"></label>
    <div class="ks-inputwrap">${banners}<textarea id="ks-chat-text" rows="1" placeholder="Сообщение…">${esc(ksD('ks-chat-text'))}</textarea></div>
    <button id="ks-action" class="ks-ibtn ${has?'send':'mic'}" data-ks="${has?'send':'mic'}" aria-label="${has?'Отправить':'Голосовое'}">${has?'➤':'🎙'}</button>`;
 return `<div class="ks-screen" id="ks-screen">
  <div class="ks-screen-head"><button class="ks-ibtn ghost" data-ks="conv-back" aria-label="Назад">‹</button>
   ${c.peer?ksAva(c.peer):'<span class="ks-ava-g">👥</span>'}
   <div class="grow"><b>${esc(c.title||'Чат')}</b><div class="mu ks-small">${sub}</div></div></div>
  ${K.conv.err?`<div style="padding:8px 12px">${ksErr(K.conv.err)}</div>`:''}
  <div id="ks-chat-scroll" class="ks-thread">${msgs||ksEmpty('Пока пусто','Напиши первым ✨')}${typing}</div>
  <div class="ks-dock">${dock}</div>
 </div>`;
}
function ksMsgHtml(m,c){
 const mine=ksMine(m.author);
 if(m.deleted)return `<div class="ks-msg ${mine?'me':'them'}"><i class="mu">Сообщение удалено</i></div>`;
 const orig=m.reply_to?K.conv.msgs.find(x=>x.id===m.reply_to):null;
 const quote=orig?`<div class="ks-quote">${esc((orig.text||ksPreview(orig)||'…')).slice(0,120)}</div>`:'';
 let body='';
 if(m.media&&ksOk(m.media)){
  if(m.type==='image')body=`<img class="ks-msg-img" alt="" src="data:${esc(m.media.mime)};base64,${esc(m.media.data)}">`;
  else if(m.type==='voice')body=ksVoiceHtml(m.media,m.id);
 }
 const st=mine?(()=>{const s=K.conv.statuses[m.id]||m.status;return s==='read'?'<span class="ks-read">✓✓</span>':s==='delivered'?'✓✓':s?'✓':''})():'';
 const rx=Object.entries(m.reactions||{}).map(([e,n])=>`<button class="${m.my_reaction===e?'on':''}" data-ks="msg-react" data-ks-id="${esc(m.id)}" data-ks-v="${esc(e)}" data-ks-on="${m.my_reaction===e?0:1}">${esc(e)} ${n}</button>`).join('');
 return `<div class="ks-msg ${mine?'me':'them'}" id="ks-m-${esc(m.id)}">
  ${!mine&&c.type!=='dm'?`<div class="ks-small" style="margin-bottom:2px">${ksLink(m.author)}</div>`:''}
  ${quote}${m.text?`<div class="ks-msg-text">${esc(m.text)}</div>`:''}${body}
  <div class="ks-meta">${m.edited_ts?'изм. · ':''}${ksTime(m.created)} ${st}</div>
  <div class="ks-msg-act">${rx}
   <button data-ks="msg-react" data-ks-id="${esc(m.id)}" data-ks-v="👍" data-ks-on="1">👍</button>
   <button data-ks="msg-react" data-ks-id="${esc(m.id)}" data-ks-v="🔥" data-ks-on="1">🔥</button>
   <button data-ks="msg-reply" data-ks-id="${esc(m.id)}">↩</button>
   ${mine?`<button data-ks="msg-edit" data-ks-id="${esc(m.id)}">✏️</button><button data-ks="msg-del" data-ks-id="${esc(m.id)}">🗑</button>`:''}
  </div></div>`;
}
async function ksMic(){
 if(K.conv.recording){K.conv.recording.stop();return}
 if(!navigator.mediaDevices||!window.MediaRecorder)return toast('Запись голоса не поддерживается здесь','err');
 let stream;
 try{stream=await navigator.mediaDevices.getUserMedia({audio:true})}catch(e){return toast('Нет доступа к микрофону','err')}
 const chunks=[];const t0=Date.now();
 const pick=['audio/mp4','audio/webm;codecs=opus','audio/webm','audio/ogg;codecs=opus'].find(t=>MediaRecorder.isTypeSupported&&MediaRecorder.isTypeSupported(t));
 const rec=pick?new MediaRecorder(stream,{mimeType:pick}):new MediaRecorder(stream);
 rec.ksCancel=false;
 rec.ondataavailable=e=>{if(e.data&&e.data.size)chunks.push(e.data)};
 rec.onstop=async()=>{
  clearInterval(K.conv.recTimer);clearTimeout(K.conv.recMax);
  stream.getTracks().forEach(t=>t.stop());K.conv.recording=null;
  if(rec.ksCancel){render();return}
  const blob=new Blob(chunks,{type:rec.mimeType||'audio/webm'});
  const mime=(blob.type||'audio/webm').split(';')[0];
  const dur=Math.max(1,Math.round((Date.now()-t0)/1000));
  if(blob.size>300000){toast('Голосовое слишком длинное','err');return render()}
  const data=await ksBlobB64(blob);
  await ksSendMsg({type:'voice',media:{mime,data,duration:dur}});
 };
 rec.start();K.conv.recording=rec;K.conv.recStart=t0;
 K.conv.recTimer=setInterval(()=>{const el=document.getElementById('ks-rec-t');if(el)el.textContent=ksDur((Date.now()-t0)/1000)},250);
 K.conv.recMax=setTimeout(()=>{if(K.conv.recording)K.conv.recording.stop()},120000);
 render();
}
function ksMicCancel(){if(K.conv.recording){K.conv.recording.ksCancel=true;K.conv.recording.stop()}}

/* ---------- ЛЕНТА ---------- */
function ksPostCard(p){
 const mine=ksMine(p.author);const rx=p.reactions||{};
 const media=(p.media||[]).map(ksMediaHtml).join('');
 const btn=(r,icon)=>`<button class="${p.my_reaction===r?'on':''}" data-ks="react" data-ks-id="${esc(p.id)}" data-ks-v="${r}" data-ks-on="${p.my_reaction===r?0:1}">${icon} ${rx[r]||0}</button>`;
 return `<article class="card ks-post">
  <div class="row ks-head">${ksAva(p.author)}<div class="grow"><div>${p.anonymous?'<b>🕶 Аноним</b>':ksLink(p.author)}</div><div class="mu ks-small">${ksTime(p.created)}</div></div></div>
  ${p.title?`<h3 class="ks-title">${esc(p.title)}</h3>`:''}
  ${p.text?`<p class="ks-text">${esc(p.text)}</p>`:''}
  ${media?`<div class="ks-media">${media}</div>`:''}
  <div class="row ks-actions">${btn('like','❤️')}${btn('fire','🔥')}${btn('laugh','😂')}
   <button data-ks="comments" data-ks-id="${esc(p.id)}">💬 ${p.comment_count||0}</button>
   <button data-ks="repost" data-ks-id="${esc(p.id)}">🔁</button>
   <button data-ks="save" data-ks-id="${esc(p.id)}">🔖</button>
   ${mine?`<button data-ks="pdel" data-ks-id="${esc(p.id)}">🗑</button>`:''}
  </div></article>`;
}
function ksPostDetail(){
 const f=K.feed;const p=f.post;
 if(!p)return f.err?ksErr(f.err):ksSkel();
 const cm=(p.comments||[]).map(c=>`<div class="ks-comment ${c.reply_to?'reply':''}">${ksAva(c.author)}<div class="grow"><div>${ksLink(c.author)} <span class="mu ks-small">${ksTime(c.created)}</span></div><div class="ks-text">${esc(c.text||'')}</div><div class="row ks-actions"><button data-ks="reply-comment" data-ks-id="${esc(c.id)}">↩ Ответить</button></div></div></div>`).join('');
 return `<button class="btn alt sm" data-ks="feed-back">← К ленте</button>${ksPostCard(p)}
 <div class="card"><h3>Комментарии · ${(p.comments||[]).length}</h3>
  ${f.replyTo?`<div class="mu ks-small">Ответ на комментарий <button class="btn alt sm" data-ks="reply-cancel">✕</button></div>`:''}
  <textarea id="ks-comment-text" class="ks-ta" maxlength="500" rows="2" placeholder="Написать комментарий">${esc(ksD('ks-comment-text'))}</textarea>
  <button class="btn sm" data-ks="comment" data-ks-id="${esc(p.id)}">Отправить</button></div>
 ${cm||ksEmpty('Комментариев пока нет')}`;
}
function viewKsFeed(){
 const f=K.feed;
 if(!K.loaded.feed)return ksSkel();
 if(f.openPost)return ksPostDetail();
 const modes=[['for_you','Для тебя'],['following','Подписки'],['saved','Сохранённые']];
 const seg=`<div class="seg ks-seg">${modes.map(([m,t])=>`<button class="${f.mode===m?'on':''}" data-ks="mode" data-ks-v="${m}">${t}</button>`).join('')}</div>`;
 const compose=f.mode==='saved'?'':`<div class="card ks-compose">
  <textarea id="ks-post-text" class="ks-ta" maxlength="2000" rows="3" placeholder="Что нового в Kumar?">${esc(ksD('ks-post-text'))}</textarea>
  ${f.files.length?`<div class="ks-thumbs">${f.files.map((m,i)=>`<div class="ks-thumb"><img alt="" src="data:${esc(m.mime)};base64,${esc(m.data)}"><button class="btn alt sm" data-ks="file-rm" data-ks-v="${i}">✕</button></div>`).join('')}</div>`:''}
  <div class="row ks-row"><label class="btn alt sm ks-file">📷 Фото (${f.files.length}/4)<input id="ks-post-files" type="file" accept="image/jpeg,image/png" multiple></label><span class="grow"></span><button class="btn sm" data-ks="publish">Опубликовать</button></div></div>`;
 const list=f.posts.length?f.posts.map(ksPostCard).join(''):ksEmpty(f.mode==='saved'?'Сохранённых нет':f.mode==='following'?'В подписках пока тихо':'Лента пуста',f.mode==='following'?'Подпишись на людей в Discover, и их посты появятся здесь.':'Напиши первый пост или загляни в Discover.');
 return `${seg}${compose}${f.err?ksErr(f.err):''}${list}${f.cursor?`<button class="btn alt" data-ks="more">Ещё</button>`:''}`;
}

/* ---------- СООБЩЕНИЯ ---------- */
function viewKsMessages(){
 if(!K.loaded.messages)return ksSkel();
 if(K.conv.open)return ksChatRoom();
 const L=K.conv.list;
 const head=`<div class="card"><div class="row"><b class="grow">Диалоги</b><button class="btn alt sm" data-ks="group-toggle">＋ Группа</button></div>
  ${K.conv.creating?`<div class="ks-group"><input id="ks-g-title" maxlength="60" placeholder="Название группы" value="${esc(ksD('ks-g-title'))}"><input id="ks-g-members" placeholder="ID участников через запятую" value="${esc(ksD('ks-g-members'))}"><button class="btn sm" data-ks="group-make">Создать группу</button></div>`:''}
  <input id="ks-conv-q" placeholder="Поиск по перепискам" value="${esc(ksD('ks-conv-q'))}" style="margin-top:10px"></div>`;
 if(ksD('ks-conv-q').trim()&&K.conv.search){
  const hits=K.conv.search.map(h=>`<button class="ks-conv" data-ks="conv" data-ks-id="${esc(h.conv_id)}"><span class="grow"><b>${esc(h.message?.author?.name||'')}</b><span class="mu ks-small">${esc((h.message?.text||'').slice(0,90))}</span></span></button>`).join('');
  return head+(hits||ksEmpty('Ничего не найдено'));
 }
 if(K.conv.err)return head+ksErr(K.conv.err);
 if(!L.length)return head+ksEmpty('Диалогов пока нет','Открой профиль человека и нажми «Написать».');
 return head+L.map(c=>`<button class="ks-conv ${c.unread?'hasu':''}" data-ks="conv" data-ks-id="${esc(c.id)}">
   ${c.peer?ksAva(c.peer):'<span class="ks-ava-g">👥</span>'}
   <span class="grow"><b>${esc(c.title||'Чат')}</b><span class="mu ks-small">${ksPreview(c.last_message)}</span></span>
   ${c.unread?`<span class="ks-badge">${c.unread}</span>`:''}${c.online?'<i class="ks-dot"></i>':''}</button>`).join('');
}

/* ---------- DISCOVER ---------- */
function ksUserRow(u){
 const reasons=u.reasons&&typeof u.reasons==='object'?Object.keys(u.reasons).map(k=>KS_REASON[k]).filter(Boolean).join(' · '):'';
 return `<div class="card ks-user" data-ks="profile" data-ks-id="${ksUid(u.id)}">${ksAva(u)}
  <div class="grow"><div>${esc(u.name||'Игрок')}</div><div class="mu ks-small">${u.username?'@'+esc(u.username):''}${reasons?' · '+esc(reasons):''}</div></div>
  <span class="mu ks-small">👥 ${u.followers_count||0}</span></div>`;
}
function viewKsDiscover(){
 if(!K.loaded.discover)return ksSkel();
 const tabs=[['popular','🔥 Популярные'],['active','⚡ Активные'],['new','🆕 Новые'],['recommended','✨ Для тебя']];
 const recsRow=`<div class="row ks-row"><span class="mu ks-small grow">Персональные рекомендации</span><button class="btn alt sm" data-ks="recs" data-ks-on="${K.disc.recs?0:1}">${K.disc.recs?'Включены':'Выключены'}</button></div>`;
 const comms=(K.disc.communities||[]).map(c=>`<div class="card ks-user" data-ks="comm-open-id" data-ks-id="${esc(c.id)}"><span class="ks-ava-g">🏘</span><div class="grow"><div>${esc(c.title)}</div><div class="mu ks-small">${c.members_count||0} участн.</div></div></div>`).join('');
 return `<div class="card"><input id="ks-disc-q" placeholder="Поиск по имени или @username" value="${esc(ksD('ks-disc-q'))}"></div>
  <div class="seg ks-seg">${tabs.map(([t,l])=>`<button class="${K.disc.tab===t?'on':''}" data-ks="disc" data-ks-v="${t}">${l}</button>`).join('')}</div>
  ${recsRow}${K.disc.err?ksErr(K.disc.err):''}${comms}
  ${(K.disc.users||[]).length?K.disc.users.map(ksUserRow).join(''):ksEmpty('Никого не нашли','Попробуй другой запрос или раздел.')}`;
}

/* ---------- ПРОФИЛЬ ---------- */
function ksPrivacyRows(p){
 return KS_PRIVACY.map(([k,l])=>`<div class="row ks-row"><span class="grow">${esc(l)}</span><button class="btn alt sm" data-ks="priv" data-ks-v="${k}" data-ks-on="${p[k]===false?1:0}">${p[k]===false?'Выкл':'Вкл'}</button></div>`).join('');
}
function viewKsProfile(){
 if(!K.loaded.profile)return ksSkel();
 const c=K.prof.card;
 if(!c)return ksErr(K.prof.err||'Профиль не найден');
 const me=ksMine(c);const rel=c.relation||{};const id=ksUid(c.id);
 const cover=c.cover_photo&&ksOk(c.cover_photo)?`background-image:url(data:${esc(c.cover_photo.mime)};base64,${esc(c.cover_photo.data)})`:'';
 const stats=[['followers_count','Подписчики','followers'],['following_count','Подписки','following'],['friends_count','Друзья','friends'],['posts_count','Посты','']];
 const statHtml=stats.map(([k,l,list])=>list?`<button class="ks-stat" data-ks="plist" data-ks-v="${list}"><b>${c[k]||0}</b><span>${l}</span></button>`:`<div class="ks-stat"><b>${c[k]||0}</b><span>${l}</span></div>`).join('');
 let actions='';
 if(me){
  actions=`<button class="btn alt sm" data-ks="edit-toggle">${K.prof.editing?'Закрыть':'✏️ Редактировать'}</button>`;
 }else if(rel.blocked_by_me){
  actions=`<button class="btn sm" data-ks="block" data-ks-id="${id}" data-ks-on="0">Разблокировать</button>`;
 }else{
  const req=(K.prof.requests||[]).find(x=>String(ksUid(x.user&&x.user.id))===id);
  actions=`<button class="btn sm" data-ks="dm" data-ks-id="${id}">✉ Написать</button>
   <button class="btn alt sm" data-ks="follow" data-ks-id="${id}" data-ks-on="${rel.following?0:1}">${rel.following?'Отписаться':'Подписаться'}</button>
   ${rel.friends?`<button class="btn alt sm" data-ks="friend-remove" data-ks-id="${id}">Удалить из друзей</button>`
    :rel.pending_out?`<button class="btn alt sm" disabled>Заявка отправлена</button>`
    :rel.pending_in&&req?`<button class="btn sm" data-ks="friend-accept" data-ks-id="${esc(req.request_id)}">Принять</button><button class="btn alt sm" data-ks="friend-reject" data-ks-id="${esc(req.request_id)}">Отклонить</button>`
    :`<button class="btn sm" data-ks="friend-req" data-ks-id="${id}">🤝 В друзья</button>`}
   <button class="btn alt sm" data-ks="block" data-ks-id="${id}" data-ks-on="1">🚫 Блок</button>`;
 }
 const common=!me&&K.prof.common&&K.prof.common.length?`<p class="mu ks-small">Общие друзья: ${K.prof.common.length} · ${K.prof.common.slice(0,4).map(x=>ksLink(x)).join(', ')}</p>`:'';
 const editForm=me&&K.prof.editing?`<div class="card">
   <label>О себе<textarea id="ks-bio" maxlength="300" rows="3">${esc(ksD('ks-bio'))}</textarea></label>
   <label>Username (латиница, цифры, _)<input id="ks-username" maxlength="32" value="${esc(ksD('ks-username'))}"></label>
   <label class="btn alt sm ks-file" style="margin-top:8px">🖼 Новый аватар<input id="ks-avatar-file" type="file" accept="image/jpeg,image/png" hidden></label>
   ${K.d.__avatar?'<span class="mu ks-small"> · выбран</span>':''}
   <div class="row" style="margin-top:10px"><span class="grow"></span><button class="btn sm" data-ks="profile-save">Сохранить</button></div>
   <div class="row ks-row"><span class="grow">📨 Соцсеть в ЛС бота</span><button class="btn alt sm" data-ks="tgpref" data-ks-on="${K.tgOn?0:1}">${K.tgOn?'Вкл':'Выкл'}</button></div>
   <h3 style="margin-top:16px">Приватность</h3>${ksPrivacyRows(c.privacy||{})}</div>`:'';
 const list=K.prof.list?`<div class="card"><h3>${esc(K.prof.listKind==='followers'?'Подписчики':K.prof.listKind==='following'?'Подписки':'Друзья')}</h3>${K.prof.list.length?K.prof.list.map(ksUserRow).join(''):'<p class="mu">Пусто</p>'}<button class="btn alt sm" data-ks="plist-close">Закрыть</button></div>`:'';
 const hidden=c.hidden&&!me?ksEmpty('Профиль закрыт','Владелец ограничил просмотр.'):'';
 return `<div class="ks-cover" style="${cover}"></div>
  <div class="card ks-profile"><div class="row ks-prof-head">${ksAva(c)}<div class="grow"><h2 class="ks-prof-name">${esc(c.name||'Игрок')}</h2>
   <div class="mu ks-small">${c.username?'@'+esc(c.username):''} ${c.custom_title?'· '+esc(c.custom_title):''}</div></div></div>
   ${c.bio?`<p class="ks-text">${esc(c.bio)}</p>`:''}
   <div class="ks-stats">${statHtml}</div>${common}
   <div class="row ks-actions" style="flex-wrap:wrap">${actions}${!me&&id?`<button class="btn alt sm" data-ks="legacy" data-ks-id="${id}">🎮 Игровой профиль</button>`:''}</div>
  </div>${hidden}${editForm}${list}`;
}

/* ---------- ДРУЗЬЯ ---------- */
function viewKsFriends(){
 if(!K.loaded.friends)return ksSkel();
 const rq=K.friends.req;
 const reqRow=(x,inc)=>`<div class="card ks-user">${ksAva(x.user)}<div class="grow"><div>${ksLink(x.user)}</div><div class="mu ks-small">${inc?'входящая':'исходящая'}</div></div>
  ${inc?`<button class="btn sm" data-ks="friend-accept" data-ks-id="${esc(x.request_id)}">Принять</button><button class="btn alt sm" data-ks="friend-reject" data-ks-id="${esc(x.request_id)}">✕</button>`:''}</div>`;
 return `<div class="card"><h3>Заявки в друзья · ${rq.incoming.length}</h3>${rq.incoming.length?rq.incoming.map(x=>reqRow(x,true)).join(''):'<p class="mu">Входящих заявок нет</p>'}</div>
  <div class="card"><h3>Исходящие · ${rq.outgoing.length}</h3>${rq.outgoing.length?rq.outgoing.map(x=>reqRow(x,false)).join(''):'<p class="mu">Нет</p>'}</div>
  <div class="card"><h3>Друзья · ${K.friends.list.length}</h3>${K.friends.list.length?K.friends.list.map(ksUserRow).join(''):ksEmpty('Друзей пока нет','Добавь кого-нибудь через Discover.')}</div>`;
}

/* ---------- СООБЩЕСТВА ---------- */
function ksCommCard(c){
 return `<div class="card ks-user" data-ks="comm-open-id" data-ks-id="${esc(c.id)}"><span class="ks-ava-g">🏘</span>
  <div class="grow"><div>${esc(c.title)} ${c.public?'':'🔒'}</div><div class="mu ks-small">${c.members_count||0} участн. · ${c.is_member?'вы в сообществе':c.pending_request?'заявка отправлена':''}</div></div></div>`;
}
function viewKsCommunities(){
 if(!K.loaded.communities)return ksSkel();
 if(K.comm.open)return viewKsCommDetail();
 const seg=`<div class="seg ks-seg"><button class="${K.comm.mode==='mine'?'on':''}" data-ks="comm-mode" data-ks-v="mine">Мои</button><button class="${K.comm.mode==='discover'?'on':''}" data-ks="comm-mode" data-ks-v="discover">Все</button></div>`;
 const create=K.comm.creating?`<div class="card"><input id="ks-c-title" maxlength="80" placeholder="Название" value="${esc(ksD('ks-c-title'))}">
  <textarea id="ks-c-desc" class="ks-ta" maxlength="500" rows="2" placeholder="Описание">${esc(ksD('ks-c-desc'))}</textarea>
  <div class="row ks-row"><label class="mu ks-small"><input type="checkbox" id="ks-c-public" ${ksD('ks-c-public')==='0'?'':'checked'} style="width:auto"> Публичное</label><span class="grow"></span><button class="btn sm" data-ks="comm-create">Создать</button></div></div>`
  :`<button class="btn alt" data-ks="comm-new" style="margin-bottom:12px">＋ Создать сообщество</button>`;
 return `${seg}${create}<input id="ks-comm-q" placeholder="Поиск сообществ" value="${esc(ksD('ks-comm-q'))}" style="margin-bottom:12px">
  ${K.comm.err?ksErr(K.comm.err):''}${K.comm.list.length?K.comm.list.map(ksCommCard).join(''):ksEmpty(K.comm.mode==='mine'?'Ты пока ни в одном сообществе':'Сообществ не найдено')}`;
}
function viewKsCommDetail(){
 const c=K.comm.card;
 if(!c)return `<button class="btn alt sm" data-ks="comm-back">← Назад</button>${ksErr(K.comm.err||'Не найдено')}`;
 const member=!!c.is_member;
 const action=member?`<button class="btn alt sm" data-ks="comm-leave" data-ks-id="${esc(c.id)}">Выйти</button>`:c.pending_request?'<span class="mu ks-small">Заявка отправлена</span>':`<button class="btn sm" data-ks="comm-join" data-ks-id="${esc(c.id)}">${c.public?'Вступить':'Подать заявку'}</button>`;
 const composer=member?`<div class="card"><textarea id="ks-cp-text" class="ks-ta" maxlength="2000" rows="2" placeholder="Пост в сообщество">${esc(ksD('ks-cp-text'))}</textarea><div class="row ks-row"><span class="grow"></span><button class="btn sm" data-ks="comm-post" data-ks-id="${esc(c.id)}">Опубликовать</button></div></div>`:'';
 const posts=K.comm.posts.map(p=>`<article class="card ks-post">${ksAva(p.author)}<div class="grow"><div>${ksLink(p.author)} ${p.pinned?'📌':''}</div><div class="mu ks-small">${ksTime(p.created)}</div><div class="ks-text">${esc(p.text||'')}</div>${(p.media||[]).map(ksMediaHtml).join('')}</div></article>`).join('');
 const mems=K.comm.members.map(m=>`<span class="ks-chip">${ksLink(m)}${m.role&&m.role!=='member'?` · ${esc(m.role)}`:''}</span>`).join('');
 return `<button class="btn alt sm" data-ks="comm-back">← Сообщества</button>
  <div class="card"><h2 style="margin:0">${esc(c.title)}</h2><p class="mu ks-small">${c.public?'Публичное':'Закрытое'} · ${c.members_count||0} участн. · ${c.posts_count||0} постов</p>
   ${c.description?`<p class="ks-text">${esc(c.description)}</p>`:''}<div class="row">${action}</div></div>
  ${composer}${K.comm.err?ksErr(K.comm.err):''}
  <div class="card"><h3>Участники</h3><div class="ks-chips">${mems||'<span class="mu">Нет данных</span>'}</div></div>
  ${posts||ksEmpty('Постов пока нет')}`;
}

/* ---------- ИСТОРИИ ---------- */
function viewKsStories(){
 if(!K.loaded.stories)return ksSkel();
 if(K.stor.story)return viewKsStoryViewer();
 const create=`<div class="card ks-compose"><h3 style="margin:0 0 8px">Новая история · 24 ч</h3>
  <textarea id="ks-story-text" class="ks-ta" maxlength="200" rows="2" placeholder="Подпись (необязательно)">${esc(ksD('ks-story-text'))}</textarea>
  <div class="row ks-row"><label class="btn alt sm ks-file">🖼 Фото<input id="ks-story-file" type="file" accept="image/jpeg,image/png" hidden></label>
  <span class="mu ks-small">${K.stor.file?'✓ фото выбрано':'Без фото — текстовая'}</span><span class="grow"></span>
  <button class="btn sm" data-ks="story-make">Опубликовать</button></div></div>`;
 const groups=K.stor.groups.length?K.stor.groups.map(g=>`<button class="card ks-user" data-ks="story-open" data-ks-id="${esc((g.stories[0]||{}).id||'')}">${ksAva(g.author)}<div class="grow"><div>${esc(g.author?.name||'Игрок')}</div><div class="mu ks-small">${g.stories.length} ист. ${g.all_viewed?'· просмотрено':'· новые'}</div></div></button>`).join(''):ksEmpty('Историй пока нет','Опубликуй первую — она исчезнет через 24 часа.');
 return `${create}${K.stor.err?ksErr(K.stor.err):''}${groups}`;
}
function viewKsStoryViewer(){
 const s=K.stor.story;
 const mine=ksMine(s.author);
 const idx=K.stor.flat.indexOf(s.id);
 const react=(r,i)=>`<button data-ks="story-react" data-ks-id="${esc(s.id)}" data-ks-v="${r}" data-ks-on="${s.my_reaction===r?0:1}" class="${s.my_reaction===r?'on':''}">${i} ${(s.reactions&&s.reactions[r])||0}</button>`;
 return `<div class="row"><button class="btn alt sm" data-ks="story-back">← Назад</button><span class="grow"></span>
  ${idx>0?`<button class="btn alt sm" data-ks="story-step" data-ks-v="-1">◀</button>`:''}${idx>=0&&idx<K.stor.flat.length-1?`<button class="btn alt sm" data-ks="story-step" data-ks-v="1">▶</button>`:''}</div>
  <div class="card ks-story"><div class="row ks-head">${ksAva(s.author)}<div class="grow">${ksLink(s.author)}<div class="mu ks-small">${ksTime(s.created_ts)} · до ${ksTime(s.expires_ts)}</div></div></div>
   ${s.media?ksMediaHtml(s.media):''}${s.text?`<p class="ks-text">${esc(s.text)}</p>`:''}
   <div class="row ks-actions">${react('like','❤️')}${react('fire','🔥')}${react('laugh','😂')}${mine?`<span class="mu ks-small grow">👁 ${s.views_count||0}</span><button data-ks="story-del" data-ks-id="${esc(s.id)}">🗑</button>`:'<span class="grow"></span>'}</div>
   ${mine?'':`<div class="row ks-row"><input id="ks-story-reply" placeholder="Ответить…" value="${esc(ksD('ks-story-reply'))}" style="flex:1"><button class="btn sm" data-ks="story-reply" data-ks-id="${esc(s.id)}">➤</button></div>`}
  </div>`;
}

/* ---------- главный вид ---------- */
function viewKumarSocial(){
 if(!S.me)return ksSkel();
 const nav=`<div class="ks-nav">${KS_NAV.map(([id,ic,t])=>`<button class="${K.sec===id?'on':''}" data-ks="sec" data-ks-v="${id}">${ic} ${t}</button>`).join('')}<button data-open-inbox="1">🔔 Уведомления</button></div>`;
 const views={feed:viewKsFeed,messages:viewKsMessages,discover:viewKsDiscover,profile:viewKsProfile,friends:viewKsFriends,communities:viewKsCommunities,stories:viewKsStories};
 return `<div class="ks-root"><div class="ks-hero"><h2>🌐 Kumar Social</h2><p class="mu">Лента, сообщения, друзья и сообщества. Всё хранится на сервере.</p></div>${nav}${(views[K.sec]||viewKsFeed)()}</div>`;
}

/* ---------- действия ---------- */
function ksReload(sec){
 if(K.loading[sec]){K.again=K.again||{};K.again[sec]=true;return}
 K.loaded[sec]=false;ksLoadAndRender(sec);
}
async function ksOpenConv(id){
 K.conv.open=id;K.conv.msgs=[];K.conv.replyTo=null;K.conv.editId=null;K.d['ks-chat-text']='';
 await ksLoadMsgs();await ksMarkRead();await ksLoadConvList();render();
}
async function ksSendMsg(extra){
 const cid=K.conv.open;if(!cid)return;
 const text=ksD('ks-chat-text').trim();
 if(K.conv.editId){
  if(!text)return toast('Текст пустой','err');
  const r=await ksWrite('messenger',{action:'edit',conv_id:cid,msg_id:K.conv.editId,text});
  if(r.ok){K.conv.editId=null;K.d['ks-chat-text']='';await ksLoadMsgs()}
  return render();
 }
 if(!text&&!extra)return;
 const body={action:'send',conv_id:cid,type:extra?extra.type:'text',text,idempotency_key:ksIdem()};
 if(extra)body.media=extra.media;
 if(K.conv.replyTo)body.reply_to=K.conv.replyTo;
 const r=await api('messenger',body);
 if(!r.ok)return toast(r.msg||'Не отправлено','err');
 K.d['ks-chat-text']='';K.conv.replyTo=null;
 if(r.message&&!K.conv.msgs.some(m=>m.id===r.message.id)){K.conv.msgs.push(r.message);K.conv.last=r.message.id}
 K.conv.scrollEnd=true;render();
}
async function ksConvSearch(){
 const q=ksD('ks-conv-q').trim();
 if(!q){K.conv.search=null;return render()}
 const r=await ksReq('messenger',{section:'search',q});
 if(r.ok)K.conv.search=r.results||[];else toast(r.msg||'Поиск не работает','err');
 render();
}
async function ksFeedPublish(){
 const text=ksD('ks-post-text').trim();const media=K.feed.files;
 if(!text&&!media.length)return toast('Напиши текст или добавь фото','err');
 const r=await ksWrite('feed',{action:'create',text,media},'Опубликовано');
 if(r.ok){K.d['ks-post-text']='';K.feed.files=[];ksReload('feed')}
}
async function ksPostOpen(id){
 K.feed.openPost=id;K.feed.post=null;K.feed.replyTo=null;render();
 await ksLoadPost(id);render();
}
async function ksStoryView(id){
 const r=await api('moments',{action:'view',id});
 if(!r.ok)return toast(r.msg||'История недоступна','err');
 K.stor.story=r.story;render();
}
async function ksSaveProfile(){
 const c=K.prof.card;const body={bio:ksD('ks-bio')};
 const un=ksD('ks-username').trim();
 if(un&&un!==(c.username||''))body.username=un;
 if(K.d.__avatar)body.avatar=K.d.__avatar;
 const r=await ksWrite('profile',body,'Профиль сохранён');
 if(r.ok){K.prof.editing=false;delete K.d.__avatar;ksReload('profile')}
}
async function ksSocial(body,okMsg){const r=await ksWrite('social',body,okMsg);if(r.ok)ksReload(K.sec==='profile'?'profile':'friends');return r}
async function ksCommAct(body,okMsg){const r=await ksWrite('communities',body,okMsg);if(r.ok)ksReload('communities');return r}

async function ksDispatch(a,id,v,on,el){
 switch(a){
  case 'sec':return ksGo(v);
  case 'profile':return ksOpenProfile(id);
  case 'mode':K.feed.mode=v;K.feed.posts=[];K.feed.cursor=null;K.feed.openPost=null;return ksReload('feed');
  case 'more':await ksLoadFeed(true);return render();
  case 'publish':return ksFeedPublish();
  case 'file-rm':K.feed.files.splice(Number(v),1);return render();
  case 'react':{const r=await api('feed',{action:'react',id,reaction:v,enabled:on});if(r.ok){ksReplacePost(r.post)}else toast(r.msg,'err');return render()}
  case 'save':{const r=await api('feed',{action:'save',id,enabled:true});toast(r.ok?'Сохранено в закладки':(r.msg||'Ошибка'),r.ok?'':'err');return}
  case 'repost':{const r=await ksWrite('feed',{action:'repost',id},'Репост опубликован');if(r.ok)ksReload('feed');return}
  case 'pdel':if(!confirm('Удалить пост?'))return;{const r=await ksWrite('feed',{action:'delete',id},'Пост удалён');if(r.ok)ksReload('feed');return}
  case 'comments':return ksPostOpen(id);
  case 'feed-back':K.feed.openPost=null;K.feed.post=null;return render();
  case 'reply-comment':K.feed.replyTo=id;return render();
  case 'reply-cancel':K.feed.replyTo=null;return render();
  case 'comment':{
   const text=ksD('ks-comment-text').trim();if(!text)return toast('Пустой комментарий','err');
   const body={action:'comment',id,text};if(K.feed.replyTo)body.reply_to=K.feed.replyTo;
   const r=await api('feed',body);
   if(r.ok){K.d['ks-comment-text']='';K.feed.replyTo=null;if(r.post)K.feed.post=r.post;}else toast(r.msg,'err');
   return render();
  }
  case 'conv':return ksOpenConv(id);
  case 'conv-back':K.conv.open=null;K.conv.msgs=[];K.conv.replyTo=null;K.conv.editId=null;return ksReload('messages');
  case 'send':return ksSendMsg();
  case 'mic':return ksMic();
  case 'mic-cancel':return ksMicCancel();
  case 'voice-play':return ksVoicePlay(id);
  case 'voice-seek':return ksVoiceSeek(id,K.lastEv,el);
  case 'msg-cancel':K.conv.replyTo=null;K.conv.editId=null;K.d['ks-chat-text']='';return render();
  case 'msg-reply':K.conv.replyTo=id;return render();
  case 'msg-edit':{const m=K.conv.msgs.find(x=>x.id===id);K.conv.editId=id;K.d['ks-chat-text']=m?.text||'';return render()}
  case 'msg-del':{if(!confirm('Удалить сообщение?'))return;const r=await api('messenger',{action:'delete',conv_id:K.conv.open,msg_id:id});if(!r.ok)toast(r.msg,'err');await ksLoadMsgs();return render()}
  case 'msg-react':{const r=await api('messenger',{action:'react',conv_id:K.conv.open,msg_id:id,reaction:v,enabled:on});if(!r.ok)toast(r.msg,'err');await ksLoadMsgs();return render()}
  case 'group-toggle':K.conv.creating=!K.conv.creating;return render();
  case 'group-make':{
   const title=ksD('ks-g-title').trim();
   const members=ksD('ks-g-members').split(/[\s,;]+/).map(ksUid).filter(Boolean).map(Number);
   if(!title)return toast('Введи название группы','err');
   const r=await api('messenger',{action:'create_group',title,members});
   if(!r.ok)return toast(r.msg,'err');
   K.conv.creating=false;K.d['ks-g-title']='';K.d['ks-g-members']='';
   return ksOpenConv(r.conversation.id);
  }
  case 'disc':K.disc.tab=v;return ksReload('discover');
  case 'recs':{const r=await ksWrite('privacy',{personalized_recs:on},'Настройка сохранена');if(r.ok){K.disc.recs=on;ksReload('discover')}return}
  case 'plist':{
   const kind=v;const r=await ksReq('social',{section:kind,target:Number(K.prof.card.id)});
   if(!r.ok)return toast(r.msg,'err');
   K.prof.listKind=kind;K.prof.list=r[kind]||[];return render();
  }
  case 'plist-close':K.prof.list=null;return render();
  case 'edit-toggle':{
   K.prof.editing=!K.prof.editing;
   if(K.prof.editing){K.d['ks-bio']=K.prof.card.bio||'';K.d['ks-username']=K.prof.card.username||'';delete K.d.__avatar}
   return render();
  }
  case 'profile-save':return ksSaveProfile();
  case 'tgpref':{const r=await api('notifications',{action:'prefs',telegram_social:on});if(r.ok){K.tgOn=on;toast(on?'Уведомления в ЛС бота включены':'Уведомления в ЛС бота выключены')}else toast(r.msg||'Не сохранено','err');return render()}
  case 'priv':{const r=await ksWrite('privacy',{[v]:on},'Сохранено');if(r.ok){K.prof.card.privacy=r.privacy||K.prof.card.privacy;render()}return}
  case 'dm':{
   const r=await api('messenger',{action:'open_dm',target:Number(id)});
   if(!r.ok)return toast(r.msg||'Нельзя написать этому пользователю','err');
   K.sec='messages';K.conv.open=r.conversation.id;K.conv.msgs=[];K.loaded.messages=false;
   return ksLoadAndRender('messages');
  }
  case 'follow':return ksSocial({action:'follow',target:Number(id),enabled:on});
  case 'friend-req':return ksSocial({action:'friend_request',target:Number(id)},'Заявка отправлена');
  case 'friend-accept':return ksSocial({action:'friend_accept',request_id:id},'Заявка принята');
  case 'friend-reject':return ksSocial({action:'friend_reject',request_id:id},'Заявка отклонена');
  case 'friend-remove':if(!confirm('Удалить из друзей?'))return;return ksSocial({action:'friend_remove',target:Number(id)},'Удалено из друзей');
  case 'block':if(on&&!confirm('Заблокировать пользователя?'))return;return ksSocial({action:on?'block':'unblock',target:Number(id)},on?'Заблокировано':'Разблокировано');
  case 'legacy':{
   const key='p:'+id;
   S.tab='profile';S.socialTarget=key;S.socialPanel='posts';S.socialPage=0;S.socialPostId='';S.socialReport=null;S.socialEditing=false;S.socialSearch='';S.data.social=null;S.socialLoading=false;S.gameProfile=null;
   render();await loadGameProfile(key);render();return;
  }
  case 'comm-mode':K.comm.mode=v;K.comm.open=null;return ksReload('communities');
  case 'comm-new':K.comm.creating=!K.comm.creating;return render();
  case 'comm-create':{
   const title=ksD('ks-c-title').trim();
   if(!title)return toast('Введи название','err');
   const pub=!!document.getElementById('ks-c-public')?.checked;
   const r=await api('communities',{action:'create',title,description:ksD('ks-c-desc'),public:pub});
   if(!r.ok)return toast(r.msg,'err');
   K.comm.creating=false;K.d['ks-c-title']='';K.d['ks-c-desc']='';
   K.comm.open=r.community.id;K.comm.card=null;K.loaded.communities=false;return ksLoadAndRender('communities');
  }
  case 'comm-open-id':K.comm.open=String(id);K.comm.card=null;K.comm.posts=[];K.loaded.communities=false;return ksLoadAndRender('communities');
  case 'comm-back':K.comm.open=null;K.comm.card=null;return ksReload('communities');
  case 'comm-join':{const r=await ksCommAct({action:'join',id},'');if(r.ok)toast(r.status==='requested'?'Заявка отправлена':'Вы вступили');return}
  case 'comm-leave':if(!confirm('Выйти из сообщества?'))return;return ksCommAct({action:'leave',id},'Вы вышли');
  case 'comm-post':{
   const text=ksD('ks-cp-text').trim();if(!text)return toast('Пустой пост','err');
   const r=await ksCommAct({action:'post',id,text},'Опубликовано');
   if(r.ok)K.d['ks-cp-text']='';return;
  }
  case 'story-open':return ksStoryView(id);
  case 'story-back':K.stor.story=null;return render();
  case 'story-step':{const i=K.stor.flat.indexOf(K.stor.story?.id)+Number(v);if(i>=0&&i<K.stor.flat.length)return ksStoryView(K.stor.flat[i]);return}
  case 'story-react':{const r=await api('moments',{action:'react',id,reaction:v,enabled:on});if(r.ok){K.stor.story=r.story;render()}else toast(r.msg,'err');return}
  case 'story-reply':{const text=ksD('ks-story-reply').trim();if(!text)return;const r=await ksWrite('moments',{action:'reply',id,text},'Ответ отправлен');if(r.ok)K.d['ks-story-reply']='';return render()}
  case 'story-make':{
   const text=ksD('ks-story-text').trim();
   if(!K.stor.file&&!text)return toast('Добавь фото или текст','err');
   const body={action:'create',type:K.stor.file?'image':'text',text,privacy:'followers'};
   if(K.stor.file)body.media=K.stor.file;
   const r=await ksWrite('moments',body,'История опубликована');
   if(r.ok){K.stor.file=null;K.d['ks-story-text']='';ksReload('stories')}
   return;
  }
  case 'story-del':if(!confirm('Удалить историю?'))return;{const r=await ksWrite('moments',{action:'delete',id},'Удалено');if(r.ok){K.stor.story=null;ksReload('stories')}return}
 }
}
function ksReplacePost(p){
 if(!p)return;
 K.feed.posts=K.feed.posts.map(x=>x.id===p.id?p:x);
 if(K.feed.post&&K.feed.post.id===p.id)K.feed.post={...K.feed.post,...p};
}

/* ---------- обработчики событий ---------- */
document.addEventListener('click',async e=>{
 const el=e.target.closest&&e.target.closest('[data-ks]');
 if(!el||el.disabled)return;
 K.lastEv=e;
 try{await ksDispatch(el.dataset.ks,el.dataset.ksId||'',el.dataset.ksV||'',el.dataset.ksOn==='1',el)}
 catch(err){console.error('[ks]',err);toast('Что-то пошло не так','err')}
});
document.addEventListener('input',e=>{
 const t=e.target;if(!t||!t.id||!t.id.startsWith('ks-'))return;
 K.d[t.id]=t.value;
 if(t.id==='ks-chat-text'){ksSyncAction();t.style.height='auto';t.style.height=Math.min(t.scrollHeight,120)+'px'}
 if(t.id==='ks-chat-text'&&K.conv.open&&Date.now()-K.typingAt>3000){K.typingAt=Date.now();api('messenger',{action:'typing',conv_id:K.conv.open})}
 if(t.id==='ks-disc-q'){clearTimeout(K.tDisc);K.tDisc=setTimeout(()=>ksReload('discover'),350)}
 if(t.id==='ks-comm-q'){clearTimeout(K.tComm);K.tComm=setTimeout(()=>ksReload('communities'),350)}
 if(t.id==='ks-conv-q'){clearTimeout(K.tConv);K.tConv=setTimeout(ksConvSearch,350)}
});
document.addEventListener('change',async e=>{
 const t=e.target;if(!t||!t.id||!t.id.startsWith('ks-')||!t.files||!t.files.length)return;
 const files=[...t.files];t.value='';
 try{
  if(t.id==='ks-post-files'){
   for(const f of files){if(K.feed.files.length>=4)break;K.feed.files.push({mime:'image/jpeg',data:await memeImage(f,800)})}
   return render();
  }
  if(t.id==='ks-chat-img'){const data=await memeImage(files[0],1024);return ksSendMsg({type:'image',media:{mime:'image/jpeg',data}})}
  if(t.id==='ks-avatar-file'){K.d.__avatar={mime:'image/jpeg',data:await memeImage(files[0],300)};toast('Аватар выбран, нажми «Сохранить»');return render()}
  if(t.id==='ks-story-file'){K.stor.file={mime:'image/jpeg',data:await memeImage(files[0],800)};return render()}
 }catch(err){toast(err.message||'Файл не подходит','err')}
});


const sample={
 feed:{ok:true,posts:[{id:'p1',author:{id:222,name:'Bob',avatar:'👤'},text:'hi <b>x</b>',created:1700000000,likes:1,reactions:{like:1},my_reaction:'like',comment_count:2,media:[{mime:'image/png',data:'iVBO'}],title:'T'}],next_cursor:'c1'},
 messenger:{ok:true,conversations:[{id:'c9',type:'dm',title:'Bob',peer:{id:222,name:'Bob'},unread:2,last_message:{type:'text',text:'yo'},online:true}],messages:[{id:'m1',author:{id:111,name:'Me'},text:'a',created:1700000000,status:'read',reactions:{'👍':1},my_reaction:'👍'},{id:'m2',author:{id:222,name:'Bob'},type:'voice',media:{mime:'audio/webm',data:'AAAA'},created:1700000001}],statuses:{m1:'read'},typing:[],has_more:false,conversation:{id:'c9'},results:[]},
 discover:{ok:true,users:[{id:333,name:'Ann',username:'ann',followers_count:4,reasons:{mutual_friends:1}}],communities:[{id:'cm1',title:'Club',members_count:3,public:true}]},
 profile:{ok:true,profile:{id:222,name:'Bob',username:'bob',bio:'b',relation:{following:false,friends:false,pending_in:true},followers_count:3,following_count:1,friends_count:2,posts_count:5,privacy:{personalized_recs:true}}},
 social:{ok:true,incoming:[{request_id:'r1',user:{id:444,name:'Cat'}}],outgoing:[],friends:[{id:555,name:'Dan'}],common_friends:[{id:555,name:'Dan'}]},
 communities:{ok:true,communities:[{id:'cm1',title:'Club',is_member:true,members_count:3,public:true}],community:{id:'cm1',title:'Club',is_member:true,members_count:3,public:true,description:'d'},members:[{id:222,name:'Bob',role:'owner'}],posts:[]},
 moments:{ok:true,groups:[{author:{id:222,name:'Bob'},stories:[{id:'s1',type:'text',text:'hey',media:null,author:{id:222,name:'Bob'}}],all_viewed:false}]},
};
(async()=>{
 const views=[['feed',viewKsFeed],['messages',viewKsMessages],['discover',viewKsDiscover],['profile',viewKsProfile],['friends',viewKsFriends],['communities',viewKsCommunities],['stories',viewKsStories]];
 for(const [sec] of views){ K.sec=sec; K.loaded[sec]=true; }
 // data-filled render pass
 K.feed.posts=sample.feed.posts;K.feed.cursor='c1';
 K.conv.list=sample.messenger.conversations;K.conv.open='c9';K.conv.msgs=sample.messenger.messages;K.conv.statuses={m1:'read'};K.conv.last='m2';K.loaded.messages=true;
 K.disc.users=sample.discover.users;K.disc.communities=sample.discover.communities;K.loaded.discover=true;
 K.prof.id=222;K.prof.card=sample.profile.profile;K.prof.requests=sample.social.incoming;K.prof.common=sample.social.common_friends;K.loaded.profile=true;
 K.friends.req={incoming:sample.social.incoming,outgoing:[]};K.friends.list=sample.social.friends;K.loaded.friends=true;
 K.comm.list=sample.communities.communities;K.comm.card=sample.communities.community;K.comm.members=sample.communities.members;K.loaded.communities=true;
 K.stor.groups=sample.moments.groups;K.stor.flat=['s1'];K.loaded.stories=true;
 const out={};
 for(const [sec,fn] of views){K.sec=sec;out[sec]=fn().length}
 K.conv.open=null;K.loaded.messages=true;out.convlist=viewKsMessages().length;
 K.conv.open='c9';K.feed.openPost='p1';K.feed.post=sample.feed.posts[0];out.postdetail=viewKsFeed().length;
 K.feed.openPost=null;K.comm.open='cm1';out.commdetail=viewKsCommunities().length;K.comm.open=null;
 K.stor.story={id:'s1',type:'text',text:'hey',author:{id:222,name:'Bob'},views_count:3,reactions:{like:2}};out.storyview=viewKsStories().length;K.stor.story=null;
 K.prof.id=111;K.prof.card={id:111,name:'Me',username:'me',privacy:{personalized_recs:true}};out.ownprofile=viewKsProfile().length;
 K.prof.editing=true;out.editform=viewKsProfile().length;
 console.log(JSON.stringify(out));
 // XSS: user text must be escaped
 console.log('escaped:', !viewKsFeed().includes('<b>x</b>'));
 K.conv.recording=null; const scr=viewKsMessages(); console.log('screen:', scr.includes('ks-screen'), 'voice:', scr.includes('ks-voice'), 'dock:', scr.includes('ks-dock'), 'action:', scr.includes('id="ks-action"'));
 // one click path: dispatch sec + react through api stub
 responses.feed={ok:true,post:{...sample.feed.posts[0],my_reaction:null,likes:0}};
 await ksDispatch('react','p1','like',false,null);
 console.log(calls.filter(c=>c[0]==='api').map(c=>c.join(' ')).slice(-1)[0]);
})().catch(e=>{console.error('FAIL',e);process.exit(1)});
