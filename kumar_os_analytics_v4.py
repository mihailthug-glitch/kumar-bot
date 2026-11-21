"""Aggregated, privacy-minimal OS analytics."""
import time
def record(econ,event,detail=''):
 m=econ.setdefault('os_v4_metrics',{'events':{},'recent':[]});m['events'][event]=int(m['events'].get(event,0))+1;m['recent'].append({'event':str(event)[:40],'detail':str(detail)[:80],'ts':time.time()});m['recent']=m['recent'][-200:]
def snapshot(app):
 g=app.get_global_data();users=[e for e in (g.get('economy') or {}).values() if isinstance(e,dict)];now=time.time();recent=[];infected=0;active=0;apps={};commands={};automations=0
 for e in users:
  if float(e.get('last_active_ts',0) or 0)>now-86400:active+=1
  infected+=bool(e.get('os_viruses'))
  for aid in e.get('os_installed_apps',[]):apps[aid]=apps.get(aid,0)+1
  for h in (e.get('os_terminal') or {}).get('history',[]):
   if now-float(h.get('ts',0))<86400:
    cmd=str(h.get('cmd','')).split(' ',1)[0];commands[cmd]=commands.get(cmd,0)+1
  automations+=sum(1 for x in e.get('os_v4_metrics',{}).get('recent',[]) if x.get('event')=='automation_run' and now-float(x.get('ts',0))<86400)
  recent.extend((e.get('os_v4_metrics') or {}).get('recent',[]))
 return {'users_total':len(users),'active_24h':active,'infected':infected,'events_24h':sum(1 for x in recent if now-float(x.get('ts',0))<86400),'automations_24h':automations,'top_apps':sorted(apps.items(),key=lambda x:x[1],reverse=True)[:10],'top_commands':sorted(commands.items(),key=lambda x:x[1],reverse=True)[:10]}
