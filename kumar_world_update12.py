"""Kumar World Update 12: shop checkout, consumables, police workflow and player ledger.
All mutations are server-side and reuse the existing napas economy and world save.
"""
from __future__ import annotations
import kumar_world as KW
import kumar_world_economy as KWE
from kumar_tx import debit, credit, TxError

CATALOG = {
    'food_burger': {'title':'🍔 Бургер','category':'food','price':180,'hunger':30,'energy':5,'health':0,'effect':None},
    'food_pizza': {'title':'🍕 Пицца','category':'food','price':260,'hunger':45,'energy':8,'health':0,'effect':None},
    'food_apple': {'title':'🍎 Яблоко','category':'food','price':60,'hunger':12,'energy':2,'health':2,'effect':None},
    'drink_water': {'title':'💧 Вода','category':'drinks','price':40,'hunger':0,'energy':5,'health':0,'effect':None},
    'drink_energy': {'title':'⚡ Энергетик','category':'drinks','price':150,'hunger':0,'energy':25,'health':0,'effect':{'name':'Бодрость','duration':300}},
    'drink_coffee': {'title':'☕ Кофе','category':'drinks','price':100,'hunger':0,'energy':15,'health':0,'effect':{'name':'Фокус','duration':180}},
}
MAX_CART_LINES=12

def _world(root):
    w=KW._root(root); w.setdefault('police_wanted',{}); w.setdefault('police_fines',[]); w.setdefault('stats',{}); w.setdefault('history',[]); w.setdefault('service_txs',[])
    return w

def _record(w, uid, kind, **data):
    row={'uid':KW._key(uid),'kind':kind,**data}
    w['history'].append(row); del w['history'][:-1000]
    s=w['stats'].setdefault(KW._key(uid),{'spent':0,'earned':0,'purchases':0,'fines':0,'items_used':0})
    if kind in ('purchase','fine'): s['spent']+=int(data.get('amount',0))
    if kind=='purchase': s['purchases']+=1
    if kind=='fine': s['fines']+=1
    if kind=='consume': s['items_used']+=1

def checkout(root, st, econ, uid, cart, tx_id, now):
    tx=KWE._check_tx(root,tx_id); w=_world(root)
    if KWE._seen(root,tx,uid,'cart_checkout'): return {'duplicate':True,'total':0}
    if not isinstance(cart,list) or not cart or len(cart)>MAX_CART_LINES: raise ValueError('Корзина пуста или содержит слишком много позиций.')
    clean=[]; total=0
    bag=w['inventory'].get(KW._key(uid),{})
    for line in cart:
        item=str(line.get('item') or ''); qty=line.get('qty')
        if item not in CATALOG or isinstance(qty,bool) or not isinstance(qty,int) or not 1<=qty<=20: raise ValueError('Некорректный товар или количество.')
        if item not in bag and len(bag)+len(clean)>=KW.MAX_SLOTS: raise ValueError('Инвентарь полон.')
        total+=CATALOG[item]['price']*qty; clean.append((item,qty))
    if total>1_000_000: raise ValueError('Сумма корзины превышает лимит.')
    try: debit(econ,total,reason='Kumar World: касса супермаркета',now=now)
    except TxError as e: raise ValueError(str(e)) from e
    for item,qty in clean: bag[item]=bag.get(item,0)+qty
    KWE._to_treasury(st,now,total,'Kumar World: касса супермаркета')
    KWE._record(root,tx,now,'cart_checkout',uid,total=total,items=[{'item':i,'qty':q} for i,q in clean])
    _record(w,uid,'purchase',amount=total,items=[{'item':i,'qty':q} for i,q in clean],ts=int(now))
    return {'duplicate':False,'total':total,'items':clean}

def consume(root, uid, item, now):
    if item not in CATALOG: raise ValueError('Этот предмет нельзя использовать.')
    w=_world(root); bag=w['inventory'].get(KW._key(uid),{})
    if bag.get(item,0)<1: raise ValueError('Предмет отсутствует в инвентаре.')
    ch=KW._char(root,uid); spec=CATALOG[item]
    needs={'hunger':int(ch.get('hunger',100)),'energy':int(ch.get('energy',100))}
    for k in ('hunger','energy'):
        needs[k]=min(100,max(0,needs[k]+int(spec.get(k,0))))
    ch.update(needs)
    if spec.get('health'): ch['health']=min(100,int(ch.get('health',100))+spec['health'])
    if spec.get('effect'): ch['active_effect']={**spec['effect'],'until':int(now)+spec['effect']['duration']}
    bag[item]-=1
    if bag[item]<=0: del bag[item]
    _record(w,uid,'consume',item=item,ts=int(now))
    return {'item':item,'hunger':ch['hunger'],'energy':ch['energy'],'health':ch.get('health',100),'effect':ch.get('active_effect')}

def police_action(root, actor, action, target, now, amount=0, reason=''):
    w=_world(root); uid=KW._key(target); ch=w['chars'].get(uid)
    if not ch: raise ValueError('Игрок не найден в Kumar World.')
    if action=='wanted_add':
        reason=' '.join(str(reason).split())
        if len(reason)<3: raise ValueError('Укажи причину розыска.')
        w['police_wanted'][uid]={'reason':reason,'by':KW._key(actor),'ts':int(now)}
    elif action=='wanted_remove': w['police_wanted'].pop(uid,None)
    elif action=='fine':
        if isinstance(amount,bool) or not isinstance(amount,int) or not 1<=amount<=100000: raise ValueError('Штраф должен быть от 1 до 100 000.')
        try: debit_for_fine = amount
        except Exception: raise
        return {'fine_amount':debit_for_fine,'target':uid}
    else: raise ValueError('Неизвестное действие полиции.')
    return {'target':uid,'wanted':w['police_wanted'].get(uid)}

def fine(root, econ, actor, target, amount, reason, now):
    w=_world(root); uid=KW._key(target); reason=' '.join(str(reason or '').split())
    if len(reason)<3: raise ValueError('Укажи причину штрафа.')
    if isinstance(amount,bool) or not isinstance(amount,int) or not 1<=amount<=100000: raise ValueError('Штраф должен быть от 1 до 100 000.')
    try: debit(econ,amount,reason=f'Kumar World: штраф полиции ({reason})',now=now)
    except TxError as e: raise ValueError(str(e)) from e
    row={'uid':uid,'by':KW._key(actor),'amount':amount,'reason':reason,'ts':int(now)}
    w['police_fines'].append(row); del w['police_fines'][:-500]
    _record(w,target,'fine',amount=amount,reason=reason,ts=int(now))
    return row

def resolve_report(root, actor, report_id, status, response=''):
    if status not in ('in_progress','resolved','rejected'): raise ValueError('Некорректный статус обращения.')
    w=_world(root); report=next((r for r in w.get('police_reports',[]) if r.get('id')==str(report_id)),None)
    if report is None: raise ValueError('Обращение не найдено.')
    report['status']=status; report['handled_by']=KW._key(actor)
    response=' '.join(str(response or '').split())
    if len(response)>300: raise ValueError('Ответ слишком длинный.')
    if response: report['response']=response
    return dict(report)

def player_stats(root, uid):
    w=_world(root); key=KW._key(uid)
    return {'stats':dict(w['stats'].get(key,{})),'history':[x for x in reversed(w['history']) if x.get('uid')==key][:30],
            'wanted':w['police_wanted'].get(key),'fines':[x for x in reversed(w['police_fines']) if x.get('uid')==key][:20]}
