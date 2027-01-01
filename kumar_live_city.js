/* KUMAR LIVE Territory UI. Real original city coordinates, interactive
 * building dialogues, verified signal puzzles, animated clan HQ interior.
 * Functions share the existing Mini App shell/state; no background polling
 * when the player is not viewing LIVE.
 */
const TC={state:null,loading:false,error:'',busy:false,dialog:null,puzzle:null,timers:[],base:null,baseBusy:false,baseEpoch:0,baseLast:0,baseMove:null,basePoll:null,siteFilter:'all',rankTab:'influence',rankPage:0};
const TC_ROLE_NAMES={architect:'Разведчик',merchant:'Логист',organizer:'Связной'};
const TC_MODES={protect:'Крыша',own:'Закрепить владение',challenge:'Битва за здание'};
const TC_RESULT={won:'Захвачено',defended:'Защищено',failed:'Операция завершена',capacity:'Лимит зданий',cancelled:'Отмена',changed:'Статус изменился'};

function tcIcon(n){
 const icons={scan:'<circle cx="12" cy="12" r="7"/><path d="M12 2v4m0 12v4M2 12h4m12 0h4m-10 0 4-4"/>',supply:'<path d="m3 7 9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10"/>',radio:'<path d="M5 10a10 10 0 0 1 14 0M8 13a6 6 0 0 1 8 0m-5 3a2 2 0 0 1 2 0"/><circle cx="12" cy="19" r="1"/>',base:'<path d="M3 11 12 3l9 8v10H3zM9 21v-7h6v7"/>',board:'<path d="M4 4h16v16H4zM7 8h10M7 12h10M7 16h6"/>',vault:'<rect x="3" y="5" width="18" height="14" rx="3"/><circle cx="12" cy="12" r="3"/><path d="M12 9v2m3 1h2"/>',trophy:'<path d="M8 3h8v6a4 4 0 0 1-8 0V3zM8 5H4v2a4 4 0 0 0 4 4m8-6h4v2a4 4 0 0 1-4 4m-4 2v5m-4 3h8"/>',team:'<circle cx="9" cy="7" r="3"/><path d="M2 20v-3a7 7 0 0 1 14 0v3M16 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 4 5"/>'};
 return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(icons[n]||icons.scan)+'</svg>';
}
function tcCurrent(){return S.shell==='kumar'&&S.tab==='live'}
function tcSite(id){return TC.state?.buildings?.find(b=>b.id===id)}
function tcPanel(){const p=S.livePanel;return p==='hq'||p==='rank'?p:'map'}
function tcResetTimers(){for(const t of TC.timers)clearTimeout(t);TC.timers=[]}
function tcCloseDialog(){tcResetTimers();TC.dialog=null;TC.puzzle=null;sheet('')}
function tcCloseIfSheet(){if(TC.dialog){tcResetTimers();TC.dialog=null;TC.puzzle=null}}
function tcDialogHtml(title,sub,content,portrait=true){
 return '<section class="tc-dialog" role="dialog" aria-modal="true" aria-label="'+esc(title)+'"><header class="tc-dialog-head">'+(portrait?'<span class="tc-portrait"><img src="/launcher-photo" alt=""></span>':'<span class="tc-portrait tc-icon">'+tcIcon('radio')+'</span>')+'<span class="grow"><small>'+esc(sub)+'</small><b>'+esc(title)+'</b></span><button class="tc-close" data-tc-close="1" aria-label="Закрыть">×</button></header>'+content+'</section>';
}
function tcSpeech(who,text){return '<div class="tc-speech"><small>'+esc(who)+'</small><p>'+esc(text)+'</p></div>'}
function tcBtn(label,action,attrs='',cls=''){return '<button type="button" class="tc-btn '+cls+'" data-tc-action="'+action+'" '+attrs+'>'+label+'</button>'}
function tcShow(kind,html){TC.dialog=kind;sheet(html)}
function tcOpen(panel='map'){
 if(NY_PREVIEW)return;
 if(TC.base)tcExitBase();
 S.prevTab=S.tab==='live'?'district':S.tab;S.shell='kumar';S.tab='live';S.livePanel=panel;S.liveError='';TC.error='';
 scrollTo(0,0);header();tabs();render();tcRefresh(true);
}
async function tcRefresh(force=false,silent=false){
 if(NY_PREVIEW||TC.loading||(!force&&TC.state))return;
 TC.loading=true;const snapshot=TC.state;
 const r=await api('live_city');
 TC.loading=false;
 if(TC.state!==snapshot){
  if(!TC.state&&tcCurrent())return tcRefresh(true);
  return;
 }
 if(r.ok&&r.city){TC.state=r.city;TC.error=''}else TC.error=r.msg||'Город недоступен. Попробуй ещё раз.';
 if(tcCurrent()&&!TC.base&&(!TC.dialog||TC.dialog.kind==='radar')&&!silent&&!window.KumarCity?.isInteracting?.())render();
 if(tcCurrent()&&TC.dialog?.kind==='radar')tcRadar(TC.dialog.filter);
 if(TC.dialog?.kind==='site'&&r.ok&&r.city&&tcCurrent())tcShowSite(TC.dialog.site);
}
async function tcRefreshProgress(){
 const r=await api('live',{_view:true,token:S.liveInvite||'',search:S.liveSearch||''});
 if(r.ok&&r.live)S.live=r.live;
}
function tcEnterPanel(panel){
 if(TC.base||TC.baseBusy)tcExitBase();
 tcCloseDialog();S.livePanel=panel;scrollTo(0,0);render();
 if(panel==='map'||panel==='rank')tcRefresh(true);
}
function tcClaimText(b){
 if(!b.claimable)return 'Общественная зона';
 if(b.operation)return 'Идёт операция';
 if(!b.control)return 'Свободно';
 return (b.control.kind==='owned'?'Владение':'Крыша')+' · '+(b.control.clan?.name||'Бригада')+(b.control.clan?.ai?' · ИИ':'');
}
function tcBrief(){
 const s=TC.state;return s?.briefing?.scene||'Районы ждут команды. Выбери здание на карте: проверь влияние, открой операцию или зайди в штаб.';
}
function tcSide(s,op){
 const id=s.team?.id;
 if(!id||!op)return '';
 return op.attacker?.id===id?'attack':op.defender?.id===id?'defense':'';
}
function tcBattleInfo(s,b){
 const op=b.operation,side=tcSide(s,op),stats=op[side];
 const missing=stats?s.roles.filter(r=>!stats.role_counts?.[r.id]).map(r=>r.label):[];
 const wait=op.ends_at<=Date.now()/1000+S.skew;
 const reason=wait?'Подводим итоги':!side?'Битва других бригад':op.mine?'Твой вклад засчитан':
  !s.supports_left?'Лимит вкладов на сегодня исчерпан':stats.people>=s.max_side_votes?'Команда в сборе':!op.can_support?'Вклад недоступен':'';
 const hint=!stats?'':!stats.qualified&&side==='attack'?'Для захвата нужны два игрока в разных ролях':
  side==='defense'?'При равном счёте здание остаётся у защиты':'Условие по ролям выполнено';
 return {side,reason,missing,hint,priority:!reason?0:side?1:2};
}
function tcRadarRows(s,filter){
 if(filter==='free')return s.buildings.filter(b=>b.claimable&&!b.control&&!b.operation)
  .sort((a,b)=>b.hourly_income-a.hourly_income);
 return s.buildings.filter(b=>b.operation&&(filter==='all'||tcSide(s,b.operation)))
  .map(b=>({b,p:tcBattleInfo(s,b).priority})).sort((a,b)=>a.p-b.p||a.b.operation.ends_at-b.b.operation.ends_at).map(x=>x.b);
}
function tcRadar(filter='team'){
 const s=TC.state;if(!s)return;
 if(!s.team&&filter==='team')filter='all';
 const tabs=[...(s.team?[['team','Наши']]:[]),['all','Все битвы'],['free','Свободно']];
 const nav=tabs.map(([id,label])=>'<button class="tc-tab '+(id===filter?'active':'')+'" data-tc-action="radar-filter" data-filter="'+id+'">'+label+'</button>').join('');
 const rows=tcRadarRows(s,filter).map(b=>{
  const op=b.operation,info=op&&tcBattleInfo(s,b);
  const title=op?(info.side==='attack'?'Атака':info.side==='defense'?'Защита':'Битва')+' · '+fmt(op.attack.score)+' – '+fmt(op.defense.score):'+'+fmt(b.hourly_income)+' /ч';
  const note=op?(info.reason||'Нужен твой вклад')+(info.side&&info.missing.length?' · Свободные роли — '+info.missing.join(', '):''):'Доход всей бригады';
  return '<button class="tc-target'+(op&&!info.reason?' hot':'')+'" data-tc-site="'+esc(b.id)+'"><span>'+esc(b.emoji)+'</span><span class="grow"><b>'+esc(b.name)+'</b><small>'+esc(note)+'</small></span><span><b>'+title+'</b>'+(op?cd(op.ends_at):'')+'</span></button>';
 }).join('');
 const t=s.team;
 const summary=t?'<div class="tc-notice">Доход бригады <b>+'+fmt(t.hourly_income||0)+' /ч</b> · Вкладов осталось '+fmt(s.supports_left)+(t.officer?' · Стартов '+fmt(t.starts_left):'')+'</div>':'';
 tcShow({kind:'radar',filter},tcDialogHtml('Радар района','KUMAR LIVE / СВОДКА',summary+'<nav class="tc-tabs">'+nav+'</nav>'+
  (TC.error?'<div class="tc-notice">Связь прервалась. Данные могут устареть.</div>':'')+
  (rows||'<p class="mu">'+(filter==='free'?'Все точки заняты.':filter==='team'?'У бригады пока нет битв. Проверь свободные здания.':'На карте тихо. Битв пока нет.')+'</p>')+
  tcBtn('Обновить сводку','radar-refresh','','secondary'),false));
 tick();
}
function tcPractice(role){
 if(TC.busy||!tcCurrent())return;
 if(!role){
  const cards=TC.state.roles.map(r=>tcBtn(esc(r.label)+' · '+({merchant:'Маршрут',architect:'Память',organizer:'Обратный сигнал'}[r.id]||'Сигнал'),'practice','data-role="'+esc(r.id)+'"','secondary')).join('');
  return tcShow({kind:'practice'},tcDialogHtml('Тренировка','KUMAR LIVE / СВЯЗЬ','<p class="mu">Репетируй любую роль без лимита. Тренировка не тратит вклады и не даёт очков.</p>'+cards,false));
 }
 const route=role==='merchant',seq=[];
 while(seq.length<(route?4:3)){
  const prev=seq.at(-1),choices=Array.from({length:9},(_,i)=>i).filter(i=>!seq.includes(i)&&(!route||!seq.length||Math.abs(i%3-prev%3)+Math.abs(Math.floor(i/3)-Math.floor(prev/3))===1));
  seq.push(choices[Math.floor(Math.random()*choices.length)]);
 }
 TC.puzzle={practice:true,role,sequence:seq,rule:route?'route':role==='organizer'?'reverse':'repeat',taps:[],phase:'watch'};
 tcPuzzleSheet();tcReplay();
}
function tcGradePractice(p){
 const answer=p.rule==='reverse'?[...p.sequence].reverse():p.sequence;
 const won=answer.every((v,i)=>p.taps[i]===v);
 tcResetTimers();TC.puzzle=null;
 const line=values=>values.map(v=>v+1).join(' → ');
 tcShow({kind:'practice'},tcDialogHtml(won?'Чистый сигнал':'Сигнал сбился','ТРЕНИРОВКА / '+TC_ROLE_NAMES[p.role],
  '<div class="tc-notice">Твой маршрут · '+line(p.taps)+'<br>Верный маршрут · '+line(answer)+'</div>'+
  tcBtn('Ещё раунд','practice','data-role="'+esc(p.role)+'"','primary')+tcBtn('Сменить роль','practice','','secondary'),false));
 hap(won?'win':'err');
}
function tcMap(){
 const s=TC.state;
 if(TC.base)return tcBaseView();
 if(!s)return '<section class="tc-map-loading"><div class="live-eyebrow">KUMAR LIVE / ГОРОД</div><h2>Подключаем карту</h2><p class="mu">'+esc(TC.error||'Дон Кумар собирает информацию о районах…')+'</p>'+tcBtn('Обновить','refresh','','secondary')+'</section>';
 const t=s.team,p=S.live?.personal;
 const active=s.buildings.filter(b=>b.operation).length;
 const own=s.buildings.filter(b=>b.control?.mine);
 const quick=tcRadarRows(s,'team').slice(0,3);
 const ownHTML=own.map(b=>'<button class="tc-quick" data-tc-site="'+esc(b.id)+'"><span>'+esc(b.emoji)+'</span><b>'+esc(b.name)+'</b><small>'+esc(tcClaimText(b))+'</small></button>').join('');
 const battleHTML=quick.map(b=>'<button class="tc-quick active" data-tc-site="'+esc(b.id)+'"><span>!</span><b>'+esc(b.name)+'</b><small>'+cd(b.operation.ends_at)+'</small></button>').join('');
 return '<section class="tc-hud"><div><small>БРИГАДА</small><b>'+esc(t?.name||'Вольный игрок')+'</b></div><div><small>ЗДАНИЯ</small><b>'+fmt(t?.control_count||0)+'/'+fmt(s.max_control)+'</b></div><div><small>БИТВЫ</small><b>'+fmt(active)+'</b></div></section>'+
 '<section class="tc-city-scene"><div id="city-map" class="tc-map-canvas" aria-label="Интерактивная карта зданий Кумар LIVE"></div><div class="tc-map-top"><span class="tc-map-chip" data-stale="'+!!TC.error+'"><i></i> '+(TC.error?'НЕТ СВЯЗИ':'ГОРОД · ОНЛАЙН')+'</span><span class="tc-map-zoom"><button type="button" data-tc-action="zoom-out" class="tc-map-icon" aria-label="Уменьшить карту">−</button><button type="button" data-tc-action="zoom-in" class="tc-map-icon" aria-label="Приблизить карту">+</button><button type="button" data-tc-action="fit" class="tc-map-icon" aria-label="Обзор всей карты">⤢</button></span></div><div class="tc-map-bottom"><span>◈ Крыша · ◆ Владение · ★ База · ! Битва</span><button data-tc-action="sites" class="tc-map-small">Здания</button></div></section>'+
 '<div class="tc-operations"><button class="tc-brief" data-tc-action="brief"><span class="tc-portrait small"><img src="/launcher-photo" alt=""></span><span class="grow"><small>ДОН КУМАР · НА СВЯЗИ</small><b>'+esc(s.daily_done?'Патруль завершён':'Дело на сегодня')+'</b><span>'+esc(s.daily_done?'Ищи битвы на карте':'Сигнальная операция')+'</span></span>'+k2Icon('arrow')+'</button>'+
 (t?.base?'<button class="tc-base-shortcut" data-tc-action="enter-base">'+tcIcon('base')+'<span>Войти в базу</span></button>':'<button class="tc-base-shortcut" data-live-panel="hq">'+tcIcon('team')+'<span>'+(t?'Штаб':'Найти бригаду')+'</span></button>')+'</div>'+
 '<div class="tc-radar-strip">'+tcBtn('◎ Радар · '+active,'radar','','secondary')+tcBtn('Тренировка','practice','','secondary')+'</div>'+
 (TC.error?'<div role="status" class="tc-notice">Не удалось обновить карту. Показаны последние данные.</div>':'')+
 (battleHTML?'<div class="tc-quick-list">'+battleHTML+'</div>':'')+(ownHTML?'<div class="tc-quick-list">'+ownHTML+'</div>':'')+
 '<div class="tc-footerline"><span>Сегодня: '+(s.daily_done?'✓ участие засчитано':'патруль доступен')+'</span><span>Вкладов в битвы: '+fmt(s.supports_left)+'</span></div>'+(s.don?'<button class="tc-don-link" data-tc-action="don-profile"><span>🤖</span><b>Дон Кумар · ИИ</b><small>Профиль и действия →</small></button>':'');
}
function tcRank(){
 const s=TC.state,d=S.live;
 if(!s)return '<div class="card"><h2>Лидеры района</h2>'+tcBtn('Загрузить','refresh','','secondary')+'</div>';
 const tab=TC.rankTab, tabs=[['influence','Влияние'],['weekly','Неделя'],['history','История']];
 const options=tabs.map(([id,label])=>'<button type="button" class="tc-tab '+(tab===id?'active':'')+'" data-tc-action="rank-tab" data-rank-tab="'+id+'">'+label+'</button>').join('');
 const rows=tab==='influence'?s.ranks:tab==='weekly'?(d?.map||[]).filter(x=>x.week_score>0):s.history;
 const size=6,page=Math.max(0,Math.min(TC.rankPage,Math.max(0,Math.ceil(rows.length/size)-1)));TC.rankPage=page;
 const current=rows.slice(page*size,(page+1)*size);
 const content=current.map((t,i)=>{
  if(tab==='history')return '<div class="tc-rank-row"><span class="grow"><b>'+esc(tcSite(t.site)?.name||t.site)+'</b><small>'+esc(TC_RESULT[t.outcome]||'Итог')+' · '+esc(t.winner?.name||t.attacker?.name||'Бригада')+'</small></span><b>'+fmt(t.attack_score)+':'+fmt(t.defense_score)+'</b></div>';
  const n=page*size+i+1;
  return '<'+(t.ai?'button data-tc-action="don-profile" type="button"':'div')+' class="tc-rank-row '+(t.ai?'tc-ai-rank':'')+'"><span class="tc-rank-no">'+(n<=3?['🥇','🥈','🥉'][n-1]:fmt(n))+'</span><span class="grow"><b>'+clanBadge(t.badge||{emoji:t.emoji})+esc(t.name)+(t.ai?' <span class="tc-ai-tag">ИИ</span>':'')+'</b><small>'+(tab==='influence'?fmt(t.controlled)+' зданий · '+fmt(t.owned)+' владений · '+fmt(t.wins)+' побед':'Недельные очки')+'</small></span><b>'+fmt(tab==='influence'?t.influence:t.week_score)+'</b></'+(t.ai?'button':'div')+'>';
 }).join('');
 const past=(d?.last_week||[]).slice(0,3).map(t=>'<div class="tc-rank-row"><span>🏆</span><span class="grow">'+esc(t.name)+'</span><b>'+fmt(t.week_score)+'</b></div>').join('');
 const rules=tab==='influence'?'Крыша — 1, владение — 3, база — ещё 2 очка влияния.':'Патрули и битвы засчитывают дневное участие. Разные роли дают командные очки. Награду получают до 15 наиболее активных игроков каждой бригады, помогавших минимум в двух успешно завершённых днях. Один приз в неделю по Польше.';
 return '<section class="card tc-panel tc-dense-panel"><h2>'+(tab==='influence'?'Самые сильные бригады':tab==='weekly'?'Недельный рейтинг':'Последние операции')+'</h2><nav class="tc-tabs">'+options+'</nav>'+(tab==='weekly'?'<div class="tc-prize-strip">🏆 25 000 · 15 000 · 10 000</div>':'')+(content||'<p class="mu">Пока нет результатов.</p>')+(rows.length>size?'<div class="tc-pagination"><button data-tc-action="rank-page" data-page="'+(page-1)+'" '+(page===0?'disabled':'')+'>‹</button><small>'+fmt(page+1)+' / '+fmt(Math.ceil(rows.length/size))+'</small><button data-tc-action="rank-page" data-page="'+(page+1)+'" '+((page+1)*size>=rows.length?'disabled':'')+'>›</button></div>':'')+(tab==='weekly'&&past?'<details class="tc-details"><summary>Лидеры прошлой недели</summary>'+past+'</details>':'')+(tab!=='history'?'<details class="tc-details"><summary>Как считается рейтинг</summary><p class="mu">'+esc(rules)+'</p></details>':'')+'</section>';
}
function tcDonProfile(){
 const d=TC.state?.don;if(!d)return;
 const role={boss:'Босс',deputy:'Заместитель',fighter:'Боец'},source={ai:'ИИ',rules:'Правила',system:'Система'};
 const history=(d.history||[]).map(h=>'<div class="tc-log-row"><span class="grow"><b>'+esc(h.text)+'</b><small>'+esc(new Date(h.at*1000).toLocaleString('ru-RU'))+'</small></span><span class="tc-ai-tag">'+esc(source[h.source]||'ИИ')+'</span></div>').join('');
 const roster=(d.members||[]).map(m=>'<div class="live-roster-row"><span class="grow"><b>'+clanBadge(d.clan?.badge)+esc(m.name)+'</b><small>'+esc(role[m.role]||m.role)+'</small></span></div>').join('');
 tcShow({kind:'don'},tcDialogHtml('Дон Кумар','АВТОНОМНЫЙ ИИ-ИГРОК','<div class="tc-team-title">'+clanBadge(d.clan?.badge,true)+'<div class="grow"><h2>'+esc(d.clan?.name||'Бригада Дона')+'</h2><p>Виртуальный аккаунт · без недельных призов</p></div><span class="tc-ai-tag">ИИ</span></div><div class="tc-metric-grid"><div><small>Вирт. баланс</small><b>'+fmt(d.wallet)+'</b></div><div><small>Решения</small><b>'+fmt(d.decisions)+'</b></div><div><small>Здания</small><b>'+fmt(d.controlled)+'</b></div><div><small>Владения</small><b>'+fmt(d.owned)+'</b></div></div><div class="tc-notice">Следующее действие: '+cd(d.next_at)+(d.base?' · База: '+esc(tcSite(d.base)?.name||d.base):'')+'</div><div class="tc-footerline"><span>ИИ-решений: '+fmt(d.ai_decisions||0)+'</span><span>Патрулей: '+fmt(d.patrols||0)+'</span><span>Снабжение: '+fmt(d.supplies||0)+'</span></div><details class="tc-details"><summary>Участники ИИ-бригады</summary><div class="tc-roster-grid">'+roster+'</div></details><div class="tc-don-history"><b>Последние действия</b>'+(history||'<p class="mu">Дон готовится к игре.</p>')+'</div><p class="mu">Стратегию выбирает ИИ из разрешённых игровых действий, все ходы проверяются сервером.</p>'+tcBtn('Обновить','don-refresh','','secondary'),true));
}
function tcShowSite(site){
 const b=tcSite(site),s=TC.state;if(!b||!s)return;
 const t=s.team, op=b.operation, ctl=b.control;
 let content=tcSpeech('Дон Кумар',b.claimable?(ctl?'У этой точки уже есть своё влияние.':'Эта точка пока свободна. Собери людей и заяви о районе.'):'Это общественное здание. Здесь можно выполнить патруль, но нельзя забирать городские службы.');
 content+='<div class="tc-site-status"><span>'+esc(b.emoji+' '+b.name)+'</span><b>'+esc(tcClaimText(b))+'</b></div>';
 if(b.claimable&&b.hourly_income){const n=ctl?.income_members||0,low=n?Math.floor(b.hourly_income/n):0,high=n?Math.ceil(b.hourly_income/n):0;content+='<div class="tc-income-card"><span>Доход здания</span><b>+'+fmt(b.hourly_income)+' /ч</b>'+(ctl?.clan?.ai?'<small>Доход поступает только в виртуальный баланс ИИ</small>':ctl&&n?'<small>'+fmt(n)+' участников · '+fmt(low)+(high!==low?'–'+fmt(high):'')+' каждому /ч</small>':'<small>Делится поровну между участниками бригады</small>')+(ctl?.mine&&ctl.income_next?'<small>Следующее начисление: '+cd(ctl.income_next)+'</small>':'')+'</div>'}

 if(op){
  content+='<div class="tc-battle-score"><div><small>'+esc((op.attacker?.name||'Атака')+(op.attacker?.ai?' · ИИ':''))+'</small><b>'+fmt(op.attack.score)+'</b><span>'+fmt(op.attack.people)+' участников / '+fmt(op.attack.roles)+' ролей</span></div><strong>VS</strong><div><small>'+esc((op.defender?.name||'Нейтральная зона')+(op.defender?.ai?' · ИИ':''))+'</small><b>'+fmt(op.defense.score)+'</b><span>'+fmt(op.defense.people)+' участников / '+fmt(op.defense.roles)+' ролей</span></div></div><div class="tc-clockline">До итога: '+cd(op.ends_at)+'</div>';
  const info=tcBattleInfo(s,b);
  if(info.side)content+='<div class="tc-notice">'+esc(info.hint)+(info.missing.length?'<br>Свободные роли — '+esc(info.missing.join(', ')):'')+'</div>';
  if(op.mine)content+='<div class="tc-notice">✓ Твой вклад в битву уже засчитан.</div>';
  else if(!info.reason)content+=tcBtn('Внести вклад в битву','battle','data-site="'+esc(site)+'"','primary');
  else if(!t)content+=tcBtn('Найти свою бригаду','hq','','secondary');
  else content+='<div class="tc-notice">'+esc(info.reason)+'</div>';
 }else{
  const now=Date.now()/1000+S.skew,blocked=ctl&&ctl.locked_until>now,bshield=b.shield_until>now;
  if(blocked||bshield)content+='<div class="tc-notice">Защита: '+cd(Math.max(ctl?.locked_until||0,b.shield_until||0))+'</div>';
  if(b.claimable&&t&&t.officer){
   const mode=!ctl?'protect':ctl.mine&&ctl.kind==='protected'?'own':!ctl.mine?'challenge':'';
   const full=mode==='own'?t.owned_count>=s.max_owned:t.control_count>=s.max_control;
   if(mode&&!blocked&&(!bshield||ctl?.mine)&&(!t.starts_left||full))content+='<div class="tc-notice">'+(!t.starts_left?'Операции на сегодня закончились':mode==='own'?'Достигнут лимит владений':'Достигнут лимит зданий')+'</div>';
   else if(mode&&!blocked&&(!bshield||ctl?.mine)&&t.starts_left>0)content+=tcBtn(esc(TC_MODES[mode]),'confirm-start','data-site="'+esc(site)+'"','primary');
   if(ctl?.mine&&ctl.kind==='owned'&&!b.base)content+=tcBtn('Назначить базой бригады','confirm-base','data-site="'+esc(site)+'"','secondary');
   if(ctl?.mine)content+=tcBtn('Освободить здание','confirm-release','data-site="'+esc(site)+'"','small');
  }
  if(!t&&b.claimable)content+=tcBtn('Найти свою бригаду','hq','','secondary');
 }
 if(b.base&&ctl?.mine)content+=tcBtn('Войти внутрь базы','enter-base','','primary');
 if(!s.daily_done)content+=tcBtn('Патруль на этой точке','patrol','data-site="'+esc(site)+'"','secondary');
 tcShow({kind:'site',site},tcDialogHtml(b.name,'ДОН КУМАР / ГОРОДСКАЯ СВЯЗЬ',content));
}
function tcConfirm(site,action){
 const b=tcSite(site),s=TC.state;if(!b||!s)return;
 const mode=!b.control?'protect':b.control.mine?'own':'challenge';
 const text=action==='start'?'Командная операция длится '+Math.round(s.battle_seconds/3600)+' часов. Нужны два участника с разными ролями. При равном счёте здание остаётся у обороны.':action==='set_base'?'Здесь появится доступная только вашей бригаде база. Если здание будет потеряно, вход в базу закроется.':'Здание вернётся в свободный район. Если это база, она закроется. Старые личные активы не затрагиваются.';
 const label=action==='start'?TC_MODES[mode]:action==='set_base'?'Открыть базу':'Освободить здание';
 tcShow({kind:'confirm',site},tcDialogHtml(b.name,'ПОДТВЕРЖДЕНИЕ',tcSpeech('Дон Кумар',text)+tcBtn(esc(label),'run','data-site="'+esc(site)+'" data-command="'+action+'"','primary')+tcBtn('Назад','site','data-site="'+esc(site)+'"','secondary')));
}
function tcShowBrief(){
 const s=TC.state;if(!s)return tcRefresh(true);
 const b=s.buildings.find(b=>b.claimable&&!b.operation)||s.buildings[0];
 const p=S.live?.personal;
 const prize=p?.prize?'<div class="tc-notice success">🏆 '+esc(p.prize.title)+' · +'+fmt(p.prize.amount)+' напасов за прошлую неделю</div>':'';
 tcShow({kind:'brief'},tcDialogHtml('На связи, братан','ДОН КУМАР / СЕГОДНЯ',tcSpeech('Кумар',tcBrief())+prize+(s.daily_done?'<div class="tc-notice success">✓ Сегодня ты уже выполнил патруль. Можешь участвовать в битвах на карте.</div>':tcBtn('Начать сигнальный патруль','patrol','data-site="'+esc(b.id)+'"','primary'))+tcBtn('Вернуться к карте','close','','secondary')));
}
function tcSiteTile(b){
 const status=b.operation?'Битва':b.base?'База':b.control?.mine?'Наше':b.control?'Занято':b.claimable?'Свободно':'Общее';
 const tone=b.operation?'battle':b.control?.mine?'mine':b.claimable?'claim':'public';
 return '<button type="button" class="tc-site-tile '+tone+'" data-tc-site="'+esc(b.id)+'" aria-label="'+esc(b.name+' — '+tcClaimText(b))+'"><span>'+esc(b.emoji)+'</span><b>'+esc(b.name)+'</b><small>'+esc(status)+'</small></button>';
}
function tcShowSites(filter=TC.siteFilter){
 const s=TC.state;if(!s)return;TC.siteFilter=['all','claim','mine','battle'].includes(filter)?filter:'all';
 const tabs=[['all','Все'],['claim','Захват'],['mine','Наши'],['battle','Битвы']].map(([id,label])=>'<button class="tc-tab '+(TC.siteFilter===id?'active':'')+'" data-tc-action="site-filter" data-filter="'+id+'">'+label+'</button>').join('');
 const list=s.buildings.filter(b=>TC.siteFilter==='all'||TC.siteFilter==='claim'&&b.claimable||TC.siteFilter==='mine'&&b.control?.mine||TC.siteFilter==='battle'&&b.operation).map(tcSiteTile).join('');
 tcShow({kind:'sites'},tcDialogHtml('Все здания','КАРТА / ЛОКАЦИИ','<nav class="tc-tabs">'+tabs+'</nav><div class="tc-site-grid">'+(list||'<p class="mu">Пока нет таких зданий.</p>')+'</div>',false));
}
function tcRoles(site,kind){
 const b=tcSite(site),s=TC.state;if(!b||!s)return;
 const side=kind==='battle'&&b.operation?.[tcSide(s,b.operation)];
 const roles=s.roles.map(r=>'<button type="button" class="tc-role" data-tc-role="'+esc(r.id)+'" data-site="'+esc(site)+'" data-kind="'+kind+'"><span class="tc-role-icon">'+tcIcon(r.icon)+'</span><span><b>'+esc(r.label)+'</b><small>'+esc(r.description)+(side?' · '+((side.role_counts?.[r.id]||0)?fmt(side.role_counts[r.id])+' в роли':'нужна роль'):'')+'</small></span>'+k2Icon('arrow')+'</button>').join('');
 tcShow({kind:'roles',site},tcDialogHtml(b.name,kind==='battle'?'КОМАНДНАЯ ОПЕРАЦИЯ':'ЛИЧНОЕ ДЕЛО',tcSpeech('Кумар','Выбери свою роль. Разные участники и роли делают бригаду сильнее.')+'<div class="tc-role-list">'+roles+'</div>'+tcBtn('Назад','site','data-site="'+esc(site)+'"','secondary')));
}
async function tcChallenge(site,kind,role){
 if(TC.busy||!tcCurrent())return;TC.busy=true;
 const dialog=TC.dialog;
 const r=await api('live_city',{action:'challenge',site,kind,role});TC.busy=false;
 if(!tcCurrent()||TC.dialog!==dialog)return;
 if(!r.ok||!r.challenge){toast(r.msg||'Операция недоступна','err');return}
 TC.puzzle={...r.challenge,taps:[],phase:'watch'};
 tcPuzzleSheet();tcReplay();
}
function tcPuzzleSheet(){
 const p=TC.puzzle;if(!p)return;
 const grid=Array.from({length:9},(_,i)=>'<button type="button" class="tc-cell" data-tc-cell="'+i+'" aria-label="Узел '+(i+1)+'"><span class="tc-cell-ring"></span>'+(p.practice?'<small class="tc-node-no">'+(i+1)+'</small>':'')+'<b></b></button>').join('');
 const title=p.practice?'Тренировка':tcSite(p.site)?.name||'Район',count=p.sequence.length,task=p.rule==='route'?'Запомни маршрут':p.rule==='reverse'?'Обратный сигнал':'Запомни сигналы';
 const slots=Array.from({length:count},(_,i)=>'<i>'+(i+1)+'</i>').join('');
 tcShow({kind:'puzzle',site:p.site},tcDialogHtml(title,'СИГНАЛЬНАЯ ОПЕРАЦИЯ / '+esc(TC_ROLE_NAMES[p.role]||'РОЛЬ'),'<div class="tc-puzzle-status"><b id="tc-puzzle-title">'+esc(task)+'</b><small id="tc-puzzle-hint">'+count+' узла загорятся по очереди.</small></div><div class="tc-puzzle-grid" id="tc-puzzle-grid">'+grid+'</div><div class="tc-puzzle-slots" id="tc-puzzle-slots">'+slots+'</div><div class="tc-puzzle-tools"><button data-tc-action="replay" class="tc-btn secondary sm">Повторить</button><button data-tc-action="reset" class="tc-btn secondary sm">Сбросить</button></div><button data-tc-action="submit" class="tc-btn primary" id="tc-submit" disabled>Закрепить сигнал</button>'));
}
function tcUpdateGrid(){
 const p=TC.puzzle;if(!p)return;
 document.querySelectorAll('#tc-puzzle-grid .tc-cell').forEach((el,i)=>{
  const n=p.taps.indexOf(i);el.classList.toggle('picked',n>=0);el.querySelector('b').textContent=n>=0?String(n+1):'';el.setAttribute('aria-pressed',String(n>=0));el.disabled=p.phase!=='input';
 });
 document.querySelectorAll('#tc-puzzle-slots i').forEach((el,i)=>{el.classList.toggle('filled',p.taps.length>i);el.textContent=p.taps.length>i?'✓':String(i+1)});
 const btn=$('#tc-submit');if(btn)btn.disabled=p.phase!=='input'||p.taps.length!==p.sequence.length||TC.busy;
}
function tcReplay(){
 const p=TC.puzzle;if(!p||TC.busy)return;tcResetTimers();p.phase='watch';p.taps=[];tcUpdateGrid();
 const title=$('#tc-puzzle-title'),hint=$('#tc-puzzle-hint');if(!title)return;
 title.textContent=p.rule==='route'?'Запомни маршрут':p.rule==='reverse'?'Обратный сигнал':'Запомни сигналы';hint.textContent=p.rule==='reverse'?'Запомни порядок, затем повтори наоборот.':'Смотри на порядок вспышек.';
 const reduced=S.reduceMotion||window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
 const cells=Array.from(document.querySelectorAll('#tc-puzzle-grid .tc-cell'));
 cells.forEach(el=>el.classList.remove('lit'));
 const beginInput=()=>{if(TC.puzzle!==p)return;cells.forEach(el=>{el.classList.remove('lit');el.querySelector('b').textContent=''});p.phase='input';title.textContent='Твой ход';hint.textContent=p.rule==='reverse'?'Повтори узлы в обратном порядке.':'Коснись узлов в том же порядке.';tcUpdateGrid()};
 if(reduced){p.sequence.forEach((v,i)=>{cells[v].classList.add('lit');cells[v].querySelector('b').textContent=i+1});TC.timers.push(setTimeout(beginInput,p.sequence.length*750))}
 else{p.sequence.forEach((v,i)=>{TC.timers.push(setTimeout(()=>{if(TC.puzzle!==p)return;cells[v].classList.add('lit');cells[v].querySelector('b').textContent=i+1},i*620));TC.timers.push(setTimeout(()=>{if(TC.puzzle!==p)return;cells[v].classList.remove('lit');cells[v].querySelector('b').textContent=''},i*620+490))});TC.timers.push(setTimeout(beginInput,p.sequence.length*620+190))}
}
function tcTapCell(v){
 const p=TC.puzzle;if(!p||p.phase!=='input'||TC.busy||v<0||v>8)return;
 const i=p.taps.indexOf(v);if(i>=0)p.taps.splice(i,1);else if(p.taps.length<p.sequence.length)p.taps.push(v);
 hap();tcUpdateGrid();
}
async function tcSubmit(){
 const p=TC.puzzle;if(!p||p.phase!=='input'||p.taps.length!==p.sequence.length||TC.busy)return;
 if(p.practice)return tcGradePractice(p);
 TC.busy=true;tcUpdateGrid();
 const r=await api('live_city',{action:'submit',token:p.token,sequence:[...p.taps]});TC.busy=false;
 if(r.ok&&r.valid&&r.city){TC.state=r.city;TC.error=''}
 if(TC.puzzle!==p||!tcCurrent()){if(tcCurrent()&&r.valid){render();tcRefreshProgress()}return}
 if(!r.ok){toast(r.msg||'Связь потеряна','err');tcUpdateGrid();return}
 if(!r.valid){p.taps=[];const hint=$('#tc-puzzle-hint');if(hint)hint.textContent=r.msg;hap('err');if(r.expired){TC.puzzle=null;tcRoles(p.site,p.kind);toast(r.msg,'err')}else tcUpdateGrid();return}
 tcResetTimers();TC.puzzle=null;
 if(tcCurrent())render();tcRefreshProgress().then(()=>{if(tcCurrent())render()});
 tcShow({kind:'result',site:p.site},tcDialogHtml('Связь установлена','ОПЕРАЦИЯ ВЫПОЛНЕНА', '<div class="tc-success-symbol">✓</div>'+tcSpeech('Кумар',r.msg||'Твой вклад засчитан.')+(r.daily_counted?'<div class="tc-notice success">Дневной вклад в рейтинг записан.</div>':'')+tcBtn('Проверить здание','site','data-site="'+esc(p.site)+'"','primary')+tcBtn('На карту','close','','secondary')));
 hap('win');
}
async function tcRun(action,site){
 if(TC.busy||!tcCurrent())return;TC.busy=true;
 const dialog=TC.dialog;
 const r=await api('live_city',{action,site,confirm:true});TC.busy=false;
 if(!tcCurrent())return;
 if(r.ok&&r.city){TC.state=r.city;TC.error='';render();if(r.msg)toast(r.msg,'win');if(TC.dialog===dialog)tcShowSite(site)}
 else{toast(r.msg||'Действие недоступно','err');await tcRefresh(true)}
}
function tcBaseArtwork(b){
 const palettes={lounge:['#594139','#33242a','#d2a067'],industrial:['#3c454e','#222931','#efb45a'],office:['#34465b','#18283b','#8cb7e5'],loft:['#4a3e45','#2c2632','#d9a6b8'],arena:['#294843','#172f30','#9ccf8e']};
 const [floor,shade,accent]=palettes[b.theme]||palettes.office;
 return '<svg viewBox="0 0 360 260" role="img" aria-label="Интерьер штаба бригады"><defs><linearGradient id="tc-floor" x2="0" y2="1"><stop stop-color="'+floor+'"/><stop offset="1" stop-color="'+shade+'"/></linearGradient><pattern id="tc-grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0H0V24" fill="none" stroke="#92bbad" opacity=".09"/></pattern></defs><rect x="8" y="8" width="344" height="244" rx="14" fill="#09161d" stroke="'+accent+'" stroke-width="3"/><rect x="21" y="21" width="318" height="218" rx="7" fill="url(#tc-floor)"/><rect x="21" y="21" width="318" height="218" fill="url(#tc-grid)"/><path d="M21 21H339V50H21z" fill="#1b3439"/><rect x="119" y="25" width="122" height="18" rx="5" fill="#0b151d" stroke="#77b5ad"/><text x="180" y="38" text-anchor="middle" fill="'+accent+'" font-size="9" font-weight="700">'+esc((b.clan.name||'ШТАБ').slice(0,18))+'</text><rect x="31" y="65" width="60" height="58" rx="8" fill="#20343a" stroke="#59756e"/><rect x="40" y="74" width="42" height="39" rx="5" fill="#132529" stroke="#86a4a0"/><circle cx="61" cy="94" r="11" fill="#1f3a3b" stroke="#7ea69f" stroke-width="2"/><path d="M61 86v16m-8-8h16" stroke="#93d0c0" stroke-width="2"/><rect x="269" y="65" width="60" height="58" rx="8" fill="#2c3b38" stroke="#b09b6b"/><path d="M277 78h44m-44 13h44m-44 13h44" stroke="#bd9e5d" stroke-width="3"/><rect x="117" y="111" width="126" height="60" rx="26" fill="#3c4843" stroke="#88a59a" stroke-width="2"/><rect x="127" y="120" width="106" height="42" rx="20" fill="#233b3d"/><path d="M142 130h30v20h-30zM187 130h30v20h-30z" fill="#49736e" stroke="#a2c6b8" stroke-opacity=".4"/><g fill="#647b76" stroke="#263b40"><rect x="130" y="96" width="30" height="14" rx="5"/><rect x="199" y="96" width="30" height="14" rx="5"/><rect x="130" y="171" width="30" height="14" rx="5"/><rect x="199" y="171" width="30" height="14" rx="5"/></g><path d="M30 166h75v30H30z" fill="#263e3c" stroke="#648c86"/><path d="M31 159h75v14H31zM30 175h14v21H30zM92 175h14v21H92z" fill="#47756c"/><rect x="264" y="166" width="62" height="42" rx="7" fill="#27373b" stroke="#749a8e"/><path d="M273 177h44m-44 10h44" stroke="#8ab6a7" stroke-width="2"/><path d="M150 239h60v13h-60z" fill="#d0af67"/><path d="M150 239h60" stroke="#f8dfa4" stroke-width="3"/><g fill="#b9ede2" opacity=".6"><circle cx="30" cy="30" r="3"/><circle cx="330" cy="30" r="3"/><circle cx="30" cy="229" r="3"/><circle cx="330" cy="229" r="3"/></g></svg>';
}
function tcBaseView(){
 const b=TC.base;if(!b)return tcMap();
 const stations=b.stations.map(s=>'<button type="button" class="tc-station" data-tc-station="'+esc(s.id)+'" style="left:'+Number(s.x)+'%;top:'+Number(s.y)+'%" aria-label="'+esc(s.label)+'">'+tcIcon(s.icon)+'</button>').join('');
 const actors=(b.actors||[]).map(a=>'<span data-actor-id="'+esc(a.id)+'" class="tc-actor '+(a.me?'mine':'')+'" style="left:'+Number(a.x)+'%;top:'+Number(a.y)+'%"><i>'+esc((a.name||'У')[0])+'</i><small>'+esc((b.clan?.badge?.emoji||'🏴')+' '+(a.me?'Ты':a.name))+'</small></span>').join('');
 return '<div class="tc-base-head"><div class="grow"><small class="live-eyebrow">ПРИВАТНЫЙ ШТАБ · '+esc(b.clan.name)+'</small><h2>'+esc(b.title)+'</h2></div>'+tcBtn('Выйти','exit-base','','secondary sm')+'</div><div class="tc-base-scene" id="tc-base-scene">'+tcBaseArtwork(b)+stations+'<div id="tc-base-actors">'+actors+'</div></div><div class="tc-base-caption">Коснись пола, чтобы переместиться. Значки — станции.</div><div class="tc-base-status"><b>Внутри: '+fmt(b.actors?.length||1)+'</b><span>Только участники бригады</span></div><div class="tc-base-actions">'+tcBtn('Доска операций','station','data-station="board"','secondary')+tcBtn('Казна','station','data-station="vault"','secondary')+tcBtn('Трофеи','station','data-station="trophies"','secondary')+tcBtn('Состав','station','data-station="table"','secondary')+'</div>';
}
async function tcEnterBase(){
 if(TC.baseBusy||!tcCurrent())return;TC.baseBusy=true;const epoch=++TC.baseEpoch;
 const r=await api('live_city',{action:'enter_base'});if(epoch!==TC.baseEpoch)return;TC.baseBusy=false;
 if(!tcCurrent())return;
 if(!r.ok||!r.base){toast(r.msg||'База недоступна','err');return}
 tcCloseDialog();S.livePanel='map';TC.base=r.base;TC.baseLast=Date.now();TC.baseMove=null;scrollTo(0,0);render();
}
function tcExitBase(){
 if(!TC.base&&!TC.baseBusy)return;
 TC.baseEpoch++;TC.baseRetry=false;TC.base=null;TC.baseMove=null;TC.baseBusy=false;tcCloseDialog();
 api('live_city',{action:'leave_base'});if(tcCurrent())render();
}
function tcUpdateBaseActors(){
 if(!TC.base)return;
 const wrap=$('#tc-base-actors');if(!wrap)return;
 const actors=TC.base.actors||[],existing=new Map(Array.from(wrap.children).map(el=>[el.dataset.actorId,el]));
 for(const a of actors){
   const id=String(a.id);let el=existing.get(id);
   if(!el){el=document.createElement('span');el.dataset.actorId=id;el.append(document.createElement('i'),document.createElement('small'));wrap.append(el)}
   existing.delete(id);el.className='tc-actor '+(a.me?'mine':'');
   const pos=a.me&&TC.baseMove?TC.baseMove:a;el.style.left=Number(pos.x)+'%';el.style.top=Number(pos.y)+'%';
   el.children[0].textContent=(a.name||'У')[0];el.children[1].textContent=(TC.base?.clan?.badge?.emoji||'🏴')+' '+(a.me?'Ты':a.name);
 }
 for(const el of existing.values())el.remove();
 const status=$('.tc-base-status b');if(status)status.textContent='Внутри: '+fmt(TC.base.actors?.length||1);
}
async function tcSyncBase(){
 if(!TC.base||TC.baseBusy||!tcCurrent()||document.hidden)return;
 TC.baseBusy=true;const epoch=TC.baseEpoch,p=TC.baseMove||TC.base.position;
 const r=await api('live_city',{action:'base_sync',x:p.x,y:p.y});if(epoch!==TC.baseEpoch)return;TC.baseBusy=false;
 if(!TC.base||!tcCurrent())return;
 if(r.networkError&&!TC.baseRetry){
  TC.baseRetry=true;TC.baseLast=Date.now();
  const status=$('.tc-base-status b');if(status)status.textContent='Восстанавливаем связь…';
  return;
 }
 TC.baseRetry=false;
 if(r.ok&&r.base){TC.base=r.base;if(TC.baseMove===p)TC.baseMove=null;TC.baseLast=Date.now();tcUpdateBaseActors()}
 else{toast(r.msg||'База недоступна','err');tcExitBase()}
}
function tcMoveBase(x,y){
 if(!TC.base)return;
 const p={x:Math.min(91,Math.max(9,x)),y:Math.min(90,Math.max(12,y))};TC.baseMove=p;
 const el=$('#tc-base-actors .mine');if(el){el.style.left=p.x+'%';el.style.top=p.y+'%'}
 if(!TC.baseRetry&&Date.now()-TC.baseLast>2500)tcSyncBase();
}
function tcStation(id){
 const b=TC.base;if(!b)return;
 const station=b.stations.find(s=>s.id===id);if(station)tcMoveBase(station.x,Math.min(90,station.y+10));
 if(id==='board'){const owned=TC.state?.buildings.filter(x=>x.operation?.can_support||x.control?.mine)||[];
   tcShow({kind:'station'},tcDialogHtml('Доска операций','ШТАБ',tcSpeech('Связной','Здесь активные точки твоей бригады.')+(owned.map(x=>'<button class="tc-site-row" data-tc-site="'+esc(x.id)+'"><b>'+esc(x.emoji+' '+x.name)+'</b><small>'+esc(tcClaimText(x))+'</small></button>').join('')||'<p class="mu">Открытых операций нет.</p>')+tcBtn('Вернуться на улицу','exit-base','','secondary'),false))}
 if(id==='vault')tcShow({kind:'station'},tcDialogHtml('Казна бригады','ШТАБ',tcSpeech('Казначей','В общей казне '+fmt(b.treasury)+' напасов. Баланс и полномочия прежней бригады сохранены.')+tcBtn('Управлять казной','manage','data-section="treasury"','primary'),false));
 if(id==='trophies')tcShow({kind:'station'},tcDialogHtml('Трофеи бригады','ШТАБ',tcSpeech('Кумар','Недельных трофеев: '+fmt(b.trophies)+'. Боритесь за влияние и участвуйте в делах.')+tcBtn('Лидеры города','rank','','secondary'),false));
 if(id==='table'){const roster=(S.live?.team?.roster||[]).map(u=>'<div class="live-roster-row"><b>'+esc(u.name)+'</b><span class="mu">'+(u.participated?'✓ В деле':'Ожидает')+'</span></div>').join('');tcShow({kind:'station'},tcDialogHtml('Команда','ШТАБ',roster+tcBtn('Управление бригадой','manage','','secondary'),false))}
}
function tcAction(action,d){
 if(action==='radar'||action==='radar-filter')return tcRadar(d.filter);
 if(action==='radar-refresh')return tcRefresh(true);
 if(action==='practice')return tcPractice(d.role);
 if(action==='music')return Player.togglePanel(true);
 if(action==='refresh')return Promise.all([tcRefresh(true),loadLive(true)]);
 if(action==='fit')return window.KumarCity?.fit();
 if(action==='zoom-in')return window.KumarCity?.zoom?.(1.3);
 if(action==='zoom-out')return window.KumarCity?.zoom?.(1/1.3);
 if(action==='brief')return tcShowBrief();
 if(action==='don-profile')return tcDonProfile();
 if(action==='don-refresh')return tcRefresh(true,true).then(()=>{if(tcCurrent()&&TC.dialog?.kind==='don')tcDonProfile()});
 if(action==='sites')return tcShowSites('all');
 if(action==='site-filter')return tcShowSites(d.filter);
 if(action==='rank-tab'){TC.rankTab=d.rankTab;TC.rankPage=0;render();return}
 if(action==='rank-page'){TC.rankPage=Math.max(0,Number(d.page)||0);render();return}
 if(action==='hq-detail'){if(d.detail==='directory')TC.directoryPage=0;return liveHQDetail(d.detail)}
 if(action==='directory-search')return tcDirectorySearch();
 if(action==='directory-page'){TC.directoryPage=Math.max(0,Number(d.page)||0);return liveHQDetail('directory')}
 if(action==='clan-detail')return tcClanDetail(d.clanId);
 if(action==='brand-edit')return tcBrandEdit(true);
 if(action==='brand-pick')return tcBrandEdit(false,d.emblem);
 if(action==='brand-save')return tcBrandSave();
 if(action==='site')return tcShowSite(d.site);
 if(action==='close')return tcCloseDialog();
 if(action==='hq'){tcCloseDialog();return tcCurrent()?tcEnterPanel('hq'):tcOpen('hq')}
 if(action==='rank'){tcExitBase();return tcEnterPanel('rank')}
 if(action==='manage'){tcCloseDialog();return tcManage(d.section||'members')}
 if(action==='manage-donate'){const amount=Number($('#tc-donation')?.value);if(!Number.isSafeInteger(amount)||amount<1||amount>Number(S.me.balance))return toast('Укажи сумму в пределах баланса','err');return tcManageConfirm('clan_donate',{amount},'Внести '+fmt(amount)+' напасов из личного баланса в казну?')}
 if(action==='manage-role'){const member=TC.management?.clan?.members.find(m=>String(m.id)===d.target);const role=$('#tc-role-'+d.target)?.value;if(!member||!['recruit','fighter','deputy'].includes(role))return;return tcManageConfirm('clan_role',{target:member.id,role},'Назначить '+member.name+': '+(TC.management.roles[role]||role)+'?')}
 if(action==='manage-confirm')return tcManageRun();
 if(action==='patrol'||action==='battle')return tcRoles(d.site,action);
 if(action==='confirm-start')return tcConfirm(d.site,'start');
 if(action==='confirm-base')return tcConfirm(d.site,'set_base');
 if(action==='confirm-release')return tcConfirm(d.site,'release');
 if(action==='run')return tcRun(d.command,d.site);
 if(action==='replay')return tcReplay();
 if(action==='reset'){if(!TC.busy&&TC.puzzle?.phase==='input'){TC.puzzle.taps=[];tcUpdateGrid()}return}
 if(action==='submit')return tcSubmit();
 if(action==='enter-base')return tcEnterBase();
 if(action==='exit-base')return tcExitBase();
 if(action==='station')return tcStation(d.station);
 if(action==='legacy')return tcLegacy();
}
async function tcManage(section='members'){
 if(!tcCurrent())return;
 const mark={kind:'manage',section};tcShow(mark,tcDialogHtml('Управление бригадой','ШТАБ','<p class="mu">Получаем данные штаба…</p>',false));
 const g=await api('gameplay');
 if(!tcCurrent()||TC.dialog!==mark)return;
 if(!g.ok||!g.clan){tcCloseDialog();return toast(g.msg||'Ты не в бригаде','err')}
 TC.management=g;const c=g.clan,labels={recruit:'Новобранец',fighter:'Боец',deputy:'Заместитель',officer:'Заместитель',member:'Участник',leader:'Босс',boss:'Босс',...g.roles};
 const me=String(S.me.id),owner=String(c.owner_id)===me;
 const rows=c.members.map(m=>'<div class="tc-manage-member"><div class="live-roster-row"><span class="grow"><b>'+esc(m.name)+'</b><small>'+esc(labels[m.role]||'Участник')+' · вклад '+fmt(m.contribution||0)+'</small></span></div>'+(owner&&String(m.id)!==me?'<div class="row"><select aria-label="Должность" id="tc-role-'+esc(m.id)+'">'+['recruit','fighter','deputy'].map(role=>'<option value="'+role+'" '+((m.role===role||(m.role==='officer'&&role==='deputy')||(m.role==='member'&&role==='recruit'))?'selected':'')+'>'+esc(labels[role])+'</option>').join('')+'</select>'+tcBtn('Назначить','manage-role','data-target="'+esc(m.id)+'"','secondary sm')+'</div>':'')+'</div>').join('');
 const body=section==='treasury'?'<div class="tc-notice success">Казна: <b>'+fmt(c.balance)+' напасов</b></div><p class="mu">Взнос переводится из твоего личного баланса. Перед списанием будет подтверждение.</p><input id="tc-donation" type="number" min="1" max="'+Number(S.me.balance)+'" placeholder="Сумма" inputmode="numeric">'+tcBtn('Внести в казну','manage-donate','','primary'):'<h3>Состав и должности</h3>'+rows;
 tcShow(mark,tcDialogHtml('Управление бригадой','ШТАБ · '+c.name,'<div class="tc-base-actions">'+tcBtn('Состав','manage','data-section="members"',section==='members'?'primary':'secondary')+tcBtn('Казна','manage','data-section="treasury"',section==='treasury'?'primary':'secondary')+'</div>'+body,false));
}
function tcManageConfirm(action,args,summary){
 TC.managePending={action,args};tcShow({kind:'manage-confirm'},tcDialogHtml('Подтвердить действие','ШТАБ',tcSpeech('Кумар',summary)+tcBtn('Подтверждаю','manage-confirm','','primary')+tcBtn('Отмена','manage','','secondary'),false));
}
async function tcManageRun(){
 const p=TC.managePending;if(TC.busy||!p||TC.dialog?.kind!=='manage-confirm')return;
 TC.managePending=null;TC.busy=true;const r=await api('gameplay',{action:p.action,...p.args});TC.busy=false;
 if(!tcCurrent())return;
 if(!r.ok){toast((r.msg||'Нет подтверждения')+' Проверь обновлённые данные перед повтором.','err');return tcManage(p.action==='clan_donate'?'treasury':'members')}
 toast(r.msg||'Готово','win');
 await Promise.all([tcRefreshProgress(),tcRefresh(true,true)]);
 if(tcCurrent()){if(TC.base)tcSyncBase();render();tcManage(p.action==='clan_donate'?'treasury':'members')}
}
async function tcLegacy(){
 // Old private ownership and market investments remain accessible read-only;
 // no new development or city upgrades on the unified territory map.
 const r=await api('evolution');if(!tcCurrent())return;if(!r.ok)return toast(r.msg||'Архив недоступен','err');
 const p=r.portfolio||{},items=(p.items||[]).map(i=>'<div class="tc-log-row"><div class="grow"><b>'+esc(i.emoji+' '+i.name)+'</b><small>Вложено ранее: '+fmt(i.invested)+' · '+fmt(i.hour_napas)+' /ч</small></div>'+(i.is_owner?'<span>Владелец</span>':'')+'</div>').join('');
 tcShow({kind:'legacy'},tcDialogHtml('Архив личных активов','ДО ПЕРЕХОДА НА LIVE',tcSpeech('Кумар','Старые вклады и права не удалены. Эта карточка только для просмотра; городская борьба бригад ведётся отдельно.')+(items||'<p class="mu">Старых вложений нет.</p>')+tcBtn('Закрыть','close','','secondary'),false));
}
function tcMount(){
 if(!tcCurrent())return;
 if(!TC.base&&tcPanel()==='map'&&TC.state&&$('#city-map')){
  window.__KUMAR_EVO_SEL=null;
  window.KumarCity?.mount?.({...TC.state,pick:'territory'});
 }
 const room=$('#tc-base-scene');
 if(room&&!room.dataset.bound){
  room.dataset.bound='1';
  room.addEventListener('pointerup',e=>{if(e.target.closest('button'))return;const r=room.getBoundingClientRect();tcMoveBase((e.clientX-r.left)/r.width*100,(e.clientY-r.top)/r.height*100)});
 }
}
function tcTick(){
 if(document.hidden||!tcCurrent())return;
 if(TC.base&&!TC.baseBusy&&Date.now()-TC.baseLast>8000)tcSyncBase();
}
