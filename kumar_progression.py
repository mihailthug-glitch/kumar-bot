"""Persistent progression, accounting checkpoints and business development."""
from collections.abc import MutableMapping

BADGES = ['🌱','🤝','⭐','🔥','👑','💎','🐉']
THEMES = {'default': ('Район', '#b8f23c', 0), 'gold': ('Золото', '#ffd166', 500), 'violet': ('Неон', '#c792ea', 4000), 'ice': ('Лёд', '#70d6ff', 10000)}

def prepare(e):
    e.setdefault('ledger_checkpoint', [int(e.get('balance',0)), int(e.get('authority',0))])
    e.setdefault('ledger', [])
    e.setdefault('title_claims', [])
    e.setdefault('peak_authority', int(e.get('authority',0)))
    e.setdefault('profile_theme','default')

def entry(e, now, reason, money, authority):
    e['ledger'].append({'ts':now,'reason':reason,'money':money,'authority':authority,'balance':e['balance'],'total_authority':e['authority']})
    e['ledger']=e['ledger'][-200:]

def sync(e, titles, now, reason='Игровое действие'):
    prepare(e)
    previous=e['ledger_checkpoint']
    delta=[e['balance']-previous[0],e['authority']-previous[1]]
    if any(delta):entry(e,now,reason,*delta)
    e['peak_authority']=max(e['peak_authority'],e['authority'])
    for index,(threshold,title) in enumerate(titles[1:]):
        if threshold<=e['peak_authority'] and threshold not in e['title_claims']:
            reward=(index+1)*500
            e['title_claims'].append(threshold)
            e['balance']+=reward
            entry(e,now,f'🏆 Звание «{title}»: {BADGES[index]}',reward,0)
    e['ledger_checkpoint']=[e['balance'],e['authority']]

def upgrade_business(B, e):
    if not B.has_kebab_shop(e):raise ValueError('Сначала купи кебабную.')
    B.accrue_kebab_shops()  # settle previous hours at their original rate
    biz=e['kebab_shop']; level=int(biz.get('level',1))
    if level>=5:raise ValueError('Максимальный уровень кебабной — 5.')
    cost=level*20000
    if e['balance']<cost:raise ValueError(f'Нужно {cost} напасов.')
    e['balance']-=cost
    biz['level']=level+1
    return f'🥙 Кебабная: уровень {level+1}. +25% базового дохода за уровень.'

class PersistentDuels(MutableMapping):
    def __init__(self, root):self.root=root
    @property
    def data(self):return self.root().setdefault('duels',{})
    def __getitem__(self,k):return self.data[k]
    def __setitem__(self,k,v):self.data[k]=v
    def __delitem__(self,k):del self.data[k]
    def __iter__(self):return iter(self.data)
    def __len__(self):return len(self.data)
