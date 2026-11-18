"""Shared neighbourhood social activities; all state is JSON serializable."""
import base64
import binascii
import random
import uuid
from datetime import datetime, timezone
from kumar_gameplay import RuleError, number

FURNITURE={'sofa':('🛋 Диван',1200),'tv':('📺 Телевизор',2500),'plant':('🪴 Растение',600),'arcade':('🕹 Приставка',4000)}
COLLECTIBLES={'cassette':'📼 Старая кассета','lighter':'✨ Золотая зажигалка','key':'🗝 Ключ от подвала','sticker':'🐸 Редкий стикер'}
MAX_IMAGE=150_000

def clean(value, length):
    value=' '.join(str(value or '').split())
    if not 1<=len(value)<=length:raise RuleError(f'Нужно от 1 до {length} символов.')
    return value

def week(now):
    return datetime.fromtimestamp(now,timezone.utc).isocalendar()[:2]

def news(B, text):
    d=B.get_global_data().setdefault('district_fun',{})
    items=d.setdefault('news',[])
    items.append({'text':text[:240],'ts':B.now_local().timestamp()})
    del items[:-40]

def lucky_find(B, uid):
    if random.random() >= .05:return None
    key=random.choice(list(COLLECTIBLES))
    e=B.get_user_economy(uid); found=e.setdefault('collectibles',{})
    found[key]=int(found.get(key,0))+1
    return COLLECTIBLES[key]

def image_data(value):
    try:
        data=base64.b64decode(str(value),validate=True)
    except (ValueError,binascii.Error):raise RuleError('Неверный файл картинки.')
    if not 1<=len(data)<=MAX_IMAGE:raise RuleError('Картинка должна быть не больше 150 КБ.')
    if data.startswith(b'\xff\xd8\xff'): mime='image/jpeg'
    elif data.startswith(b'\x89PNG\r\n\x1a\n'): mime='image/png'
    else:raise RuleError('Нужна картинка JPEG или PNG.')
    return mime,base64.b64encode(data).decode('ascii')

class DistrictFun:
    def __init__(self,B):self.B=B
    @property
    def now(self):return self.B.now_local().timestamp()
    @property
    def data(self):
        d=self.B.get_global_data().setdefault('district_fun',{})
        for k,v in [('furniture',[]),('wall',[]),('news',[]),('cases',[]),('memes',[])]:d.setdefault(k,v)
        return d
    def player(self,uid):return self.B.get_user_economy(uid)
    def name(self,uid):return self.B.resolve_user_display_name(str(uid))[:40]
    def settle(self):
        d=self.data; now=self.now
        for case in d['cases']:
            if case['status']!='open' or now<case['ends']:continue
            a=sum(1 for vote in case['votes'].values() if vote==str(case['a']))
            b=sum(1 for vote in case['votes'].values() if vote==str(case['b']))
            case['status']='done';case['winner']=case['a'] if a>b else case['b'] if b>a else None
            if case['winner'] is not None:
                e=self.player(case['winner']);e['court_wins']=int(e.get('court_wins',0))+1
                news(self.B,f"⚖️ Суд района решил спор в пользу {self.name(case['winner'])}.")
        current=list(week(now)); old=d.get('meme_week')
        if old is None:d['meme_week']=current
        elif old!=current:
            candidates=d['memes']; ranked=sorted(candidates,key=lambda m:(-len(m['votes']),m['created']))
            winner=ranked[0] if ranked and ranked[0]['votes'] else None
            # The winning meme remains visible for the immediately following week only.
            previous=datetime.fromtimestamp(now,timezone.utc).date().toordinal() - datetime.fromisocalendar(*old,1).date().toordinal()
            d['meme_winner']=winner if 7<=previous<14 else None
            if winner:news(self.B,f"😂 Мем недели от {self.name(winner['author'])}: {winner['caption']}")
            from kumar_social import Kumreddit
            game = Kumreddit(self.B)
            game.data['meme_flair'] = ({'author':'p:'+str(winner['author']),
                'until':datetime.fromisocalendar(*current,1).replace(tzinfo=timezone.utc).timestamp()+604800}
                if d['meme_winner'] else {})
            game.invalidate()
            d['memes']=[];d['meme_week']=current
    def view(self,uid):
        self.settle();d=self.data;e=self.player(uid)
        return {'furniture':d['furniture'],'catalog':FURNITURE,'wall':d['wall'][-20:][::-1],
          'news':d['news'][-30:][::-1],'cases':d['cases'][-20:][::-1],'memes':d['memes'],
          'meme_winner':d.get('meme_winner'),'collectibles':e.get('collectibles',{}),'collectible_names':COLLECTIBLES,'court_wins':e.get('court_wins',0)}
    def act(self,uid,action,body):
        self.settle();d=self.data;e=self.player(uid);now=self.now;name=self.name(uid)
        if action=='furniture':
            key=str(body.get('item',''))
            if key not in FURNITURE:raise RuleError('Неизвестная мебель.')
            if key in d['furniture']:raise RuleError('Эта мебель уже в общей хате.')
            price=FURNITURE[key][1]
            if e['balance']<price:raise RuleError('Не хватает напасов.')
            e['balance']-=price;d['furniture'].append(key)
            news(self.B,f"🏠 {name} обставляет общую хату: {FURNITURE[key][0]}.")
            return '🏠 Мебель установлена в общей хате.'
        if action=='wall':
            text=clean(body.get('text'),160)
            if now-float(e.get('wall_post_ts',0))<60:raise RuleError('Записку можно оставить раз в минуту.')
            e['wall_post_ts']=now;d['wall'].append({'name':name,'text':text,'ts':now});d['wall']=d['wall'][-40:]
            return '📝 Записка на стене.'
        if action=='case_create':
            target=number(body.get('target'))
            if target==uid or str(target) not in self.B.get_global_data()['economy']:raise RuleError('Выбери другого игрока.')
            text=clean(body.get('text'),160)
            if any(c['status']=='open' and uid in (c['a'],c['b']) for c in d['cases']):raise RuleError('Сначала заверши открытый спор.')
            if sum(c['status']=='open' for c in d['cases'])>=20:raise RuleError('Суд занят, попробуй позже.')
            d['cases'].append({'id':uuid.uuid4().hex[:10],'a':uid,'b':target,'a_name':name,'b_name':self.name(target),'text':text,'ends':now+86400,'votes':{},'status':'open'})
            d['cases']=d['cases'][-100:]
            return '⚖️ Спор открыт на 24 часа. Остальные игроки голосуют.'
        if action=='case_vote':
            case=next((c for c in d['cases'] if c['id']==str(body.get('id','')) and c['status']=='open'),None)
            if not case:raise RuleError('Спор завершён или не найден.')
            if uid in (case['a'],case['b']):raise RuleError('Участники не голосуют в своём споре.')
            choice=number(body.get('choice'))
            if choice not in (case['a'],case['b']):raise RuleError('Выбери сторону спора.')
            if str(uid) in case['votes']:raise RuleError('Ты уже проголосовал.')
            case['votes'][str(uid)]=str(choice);return '⚖️ Голос принят.'
        if action=='meme_submit':
            if any(m['author']==uid for m in d['memes']):raise RuleError('Одна картинка от игрока в неделю.')
            if len(d['memes'])>=20:raise RuleError('На этой неделе приём мемов закрыт: 20 работ.')
            caption=clean(body.get('text'),100);mime,data=image_data(body.get('image'))
            d['memes'].append({'id':uuid.uuid4().hex[:10],'author':uid,'name':name,'caption':caption,'mime':mime,'image':data,'votes':[],'created':now})
            return '😂 Мем участвует в голосовании до понедельника.'
        if action=='meme_vote':
            meme=next((m for m in d['memes'] if m['id']==str(body.get('id',''))),None)
            if not meme:raise RuleError('Мем не найден.')
            if meme['author']==uid:raise RuleError('За свой мем голосовать нельзя.')
            if any(uid in m['votes'] for m in d['memes']):raise RuleError('Один голос на всю неделю.')
            meme['votes'].append(uid);return '😂 Голос принят.'
        raise RuleError('Неизвестное действие.')
