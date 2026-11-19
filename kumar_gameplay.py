"""Shared, synchronous game rules for Telegram and the mini app.

All state is JSON compatible and lives in the existing memory snapshot. Callers
persist after actions; no rule yields while moving balances between players.
"""
import random
import re
import uuid

BREEDS = {
    'street': {'name': 'Дворняга', 'rarity': 'Обычный', 'ability': 'Нюх: +1% к замуту', 'bonus': 1, 'guard': 0, 'price': 0},
    'shepherd': {'name': 'Овчарка', 'rarity': 'Редкий', 'ability': 'Охрана: −10% к шансу ограбления', 'bonus': 0, 'guard': 10, 'price': 1500},
    'fox': {'name': 'Лис', 'rarity': 'Эпический', 'ability': 'Хитрость: +3% к замуту', 'bonus': 3, 'guard': 0, 'price': 3000},
}
CLAN_TASKS = {
 'delivery':{'name':'📦 Доставка','cost':200,'reward':900,'auth':120,'level':1},
 'patrol':{'name':'🛡 Патруль','cost':500,'reward':1800,'auth':240,'level':2},
 'raid':{'name':'🚚 Караван','cost':1000,'reward':3200,'auth':400,'level':3},
}
ROLES = {'boss': 'Босс', 'deputy': 'Зам', 'fighter': 'Боец', 'recruit': 'Новобранец'}


class RuleError(ValueError):
    pass


def number(value, low=1, high=2**52):
    if isinstance(value, bool) or not re.fullmatch(r'\d{1,16}', str(value)):
        raise RuleError('Нужно целое положительное число.')
    n = int(value)
    if not low <= n <= high:
        raise RuleError(f'Допустимо от {low} до {high}.')
    return n


def pet_defaults(pet):
    if pet.get('breed') not in BREEDS:
        pet['breed'] = 'street'
    pet.setdefault('evolution', 0)
    pet.setdefault('contest_ts', 0)
    pet.setdefault('wins', 0)
    return pet


def pet_bonus(pet):
    pet_defaults(pet)
    if int(pet.get('hunger', 0)) >= 100:
        return 0
    base = max(0, 5 - int(pet.get('hunger', 0)) // 25)
    # Legacy level-one pets keep their original +5%; levels now add a real bonus.
    breed = BREEDS[pet['breed']]['bonus'] - 1
    return min(15, base + (int(pet.get('level', 1)) - 1) // 2 + int(pet['evolution']) * 2 + breed)


def pet_xp(pet, amount):
    pet['xp'] += amount
    while pet['xp'] >= pet['level'] * 50:
        pet['xp'] -= pet['level'] * 50
        pet['level'] += 1


class Gameplay:
    def __init__(self, bot):
        self.B = bot

    @property
    def now(self):
        return self.B.now_local().timestamp()

    @property
    def data(self):
        return self.B.get_global_data().setdefault('gameplay', {'wars': [], 'bounties': [], 'jobs': [], 'alliances': []})

    def econ(self, uid):
        return self.B.get_user_economy(int(uid))

    def target(self, uid, value):
        target = number(value)
        if target == uid or str(target) not in self.B.get_global_data()['economy']:
            raise RuleError('Выбери другого существующего игрока.')
        return target, self.econ(target)

    def clan(self, uid):
        e = self.econ(uid)
        c = self.B.get_clan(e.get('clan_id'))
        if not c or uid not in c.get('members', []):
            raise RuleError('Сначала вступи в бригаду.')
        self.clan_defaults(c)
        return c

    def clan_defaults(self, c):
        for key, value in [('level', 1), ('roles', {}), ('contributions', {}), ('history', []), ('war_ready_ts', 0)]:
            c.setdefault(key, value)
        c['roles'] = {str(uid): c['roles'].get(str(uid), 'recruit') for uid in c['members']}
        c['roles'][str(c['owner_id'])] = 'boss'
        return c

    def officer(self, c, uid):
        if c['roles'].get(str(uid)) not in ('boss', 'deputy'):
            raise RuleError('Это может сделать только босс или зам.')

    def spend(self, e, amount):
        if e['balance'] < amount:
            raise RuleError(f'Нужно {amount} напасов.')
        e['balance'] -= amount

    def cooldown(self, e, key, seconds):
        left = int(float(e.get(key, 0)) + seconds - self.now)
        if left > 0:
            raise RuleError(f'Подожди ещё {left // 60} мин {left % 60} сек.')

    def friendly(self, uid, target):
        a, b = self.econ(uid), self.econ(target)
        return bool(a.get('clan_id') and a.get('clan_id') == b.get('clan_id')) or any(
            x['status'] == 'active' and x['ends_ts'] > self.now and {x['a'], x['b']} == {uid, target}
            for x in self.data['alliances'])

    def settle(self):
        for war in self.data['wars']:
            if war['status'] != 'active' or war['ends_ts'] > self.now:
                continue
            a, d = (self.B.get_clan(war[k]) for k in ('attacker', 'defender'))
            point = self.B._territories().get(war.get('point'))
            if not a or not d or (point and point.get('clan_id') != war['defender']):
                war['status'] = 'cancelled'
                if a:
                    a['balance'] += 300
                continue
            def power(c, side):
                self.clan_defaults(c)
                members = [u for u in war[side] if u in c['members'] and c['roles'].get(str(u)) != 'recruit']
                return 10 + c['level'] * 3 + len(members) * 8
            ap, dp = power(a, 'attackers'), power(d, 'defenders') + 8
            won = random.random() < ap / (ap + dp)
            winner, loser = (a, d) if won else (d, a)
            loot = min(500, max(0, int(loser['balance'])) // 10)
            loser['balance'] -= loot
            winner['balance'] += loot
            winner['authority'] = int(winner.get('authority', 0)) + 50
            if won and point:
                point.update(clan_id=a['id'], captured_ts=self.now, last_tick_ts=self.now)
            war.update(status='done', winner=winner['id'], loot=loot)
            for c in (a, d):
                c['history'].append({'id': war['id'], 'won': c is winner, 'opponent': (d if c is a else a)['name'], 'ts': self.now, 'loot': loot})
                c['history'] = c['history'][-30:]
        for c in self.B.get_global_data().get('clans',{}).values():
            for task in c.get('tasks',[]):
                if task['status']=='pending' and task['ends_ts']<=self.now:
                    for member in task['members']:self.econ(member)['balance']+=CLAN_TASKS[task['key']]['cost']
                    task['status']='expired'
            c['tasks']=[t for t in c.get('tasks',[]) if t['ends_ts']>self.now-86400]
        for job in self.data['jobs']:
            if job['status'] == 'pending' and job['ends_ts'] <= self.now:
                self.econ(job['a'])['balance'] += 100
                job['status'] = 'expired'
        self.data['wars'] = [w for w in self.data['wars'] if w['status'] == 'active' or w['ends_ts'] > self.now - 7 * 86400]
        self.data['jobs'] = [j for j in self.data['jobs'] if j['ends_ts'] > self.now - 86400]
        self.data['alliances'] = [a for a in self.data['alliances'] if a['ends_ts'] > self.now]

    def view(self, uid):
        self.settle()
        e = self.econ(uid)
        p = self.B._pet_defaults(e)
        c = self.B.get_clan(e.get('clan_id'))
        mine = None
        if c:
            self.clan_defaults(c)
            mine = dict(c, members=[{'id': u, 'name': self.B.resolve_user_display_name(str(u)), 'role': c['roles'][str(u)], 'contribution': c['contributions'].get(str(u), 0)} for u in c['members']])
        players = [{'id': int(u), 'name': self.B.resolve_user_display_name(u), 'relation': e.get('relations', {}).get(u, ''), 'friendly': self.friendly(uid, int(u))} for u in self.B.get_global_data()['economy'] if str(u).isdigit() and int(u) != uid]
        return {'pet': {**p, **BREEDS[p['breed']], 'breed_name': BREEDS[p['breed']]['name'], 'name': p['name'], 'bonus': pet_bonus(p)},
                'clan_tasks': CLAN_TASKS, 'breeds': BREEDS, 'clan': mine, 'roles': ROLES, 'players': players,
                'wars': [w for w in self.data['wars'] if c and c['id'] in (w['attacker'], w['defender'])][-20:],
                'bounties': [b for b in self.data['bounties'] if b['status'] == 'open'][-50:],
                'jobs': [j for j in self.data['jobs'] if uid in (j['a'], j['b']) and j['status'] == 'pending'],
                'alliances': [a for a in self.data['alliances'] if uid in (a['a'], a['b'])],
                'contest_ready_ts': p['contest_ts'] + 3600, 'rob_ready_ts': e.get('rob_ts', 0) + 3600,
                'job_ready_ts': e.get('job_ts', 0) + 3600}

    def act(self, uid, action, body):
        self.settle()
        e = self.econ(uid)
        p = self.B._pet_defaults(e)
        if action == 'pet_breed':
            breed = str(body.get('breed', ''))
            if breed not in BREEDS or breed == p['breed']:
                raise RuleError('Выбери другую породу.')
            self.spend(e, BREEDS[breed]['price'])
            p['breed'] = breed
            return '🐾 Порода изменена, уровень и XP сохранены.'
        if action == 'pet_evolve':
            stage = p['evolution']
            if stage >= 2 or p['level'] < (stage + 1) * 5:
                raise RuleError('Эволюция доступна на уровнях 5 и 10, максимум две.')
            self.spend(e, (stage + 1) * 500)
            p['evolution'] += 1
            return '✨ Питомец эволюционировал! Ещё +2% к замуту.'
        if action == 'pet_contest':
            target, other = self.target(uid, body.get('target'))
            self.cooldown(p, 'contest_ts', 3600)
            opponent = self.B._pet_defaults(other)
            if p['hunger'] >= 75 or opponent['hunger'] >= 75:
                raise RuleError('Для соревнования голод обоих питомцев должен быть ниже 75.')
            self.spend(e, 60)
            p['contest_ts'] = self.now
            score = lambda x: x['level'] * 3 + x['evolution'] * 5 + (100 - x['hunger']) / 10
            won = random.random() < score(p) / (score(p) + score(opponent))
            pet_xp(p, 25 if won else 10)
            if won:
                p['wins'] += 1
                e['balance'] += 100
            return '🏆 Победа! +100 напасов и +25 XP.' if won else '🐾 Поражение. Утешение: +10 XP.'
        if action.startswith('clan_'):
            return self.clan_act(uid, action[5:], body)
        target, other = self.target(uid, body.get('target'))
        if action == 'relation':
            relation = str(body.get('relation', ''))
            if relation not in ('enemy', 'ally', ''):
                raise RuleError('Неизвестное отношение.')
            e.setdefault('relations', {})[str(target)] = relation
            return '🤝 Личная отметка обновлена. Для взаимного союза отправь предложение.'
        if action == 'alliance':
            if any({a['a'], a['b']} == {uid, target} for a in self.data['alliances']):
                raise RuleError('Предложение или союз уже есть.')
            self.data['alliances'].append({'a': uid, 'b': target, 'status': 'pending', 'ends_ts': self.now + 86400})
            return '🤝 Предложен союз на 24 часа. Второй игрок должен принять.'
        if action == 'alliance_accept':
            a = next((a for a in self.data['alliances'] if a['a'] == target and a['b'] == uid and a['status'] == 'pending'), None)
            if not a:
                raise RuleError('Нет предложения союза.')
            a.update(status='active', ends_ts=self.now + 86400)
            return '🤝 Союз на 24 часа: ограбления между вами запрещены.'
        if action == 'job':
            self.cooldown(e, 'job_ts', 3600)
            if any(j['status'] == 'pending' and uid in (j['a'], j['b']) for j in self.data['jobs']):
                raise RuleError('Сначала заверши текущее задание.')
            self.spend(e, 100)
            e['job_ts'] = self.now
            self.data['jobs'].append({'a': uid, 'b': target, 'status': 'pending', 'ends_ts': self.now + 600})
            return '📦 Приглашение отправлено на 10 минут. Взнос 100 удержан; при истечении вернётся.'
        if action == 'job_accept':
            job = next((j for j in self.data['jobs'] if j['a'] == target and j['b'] == uid and j['status'] == 'pending'), None)
            if not job:
                raise RuleError('Нет активного приглашения.')
            self.cooldown(e, 'job_ts', 3600)
            self.spend(e, 100)
            e['job_ts'] = self.now
            job['status'] = 'done'
            won = random.random() < 0.7
            if won:
                for player in (e, other):
                    player['balance'] += 700
                    player['authority'] += 100
            return '📦 Доставка удалась: каждому +700 напасов и +100 авторитета.' if won else '📦 Засада! Оба потеряли взнос 100.'
        if action == 'bounty':
            amount = number(body.get('amount'), 100, 100000)
            self.spend(e, amount)
            self.data['bounties'].append({'id': uuid.uuid4().hex[:10], 'sponsor': uid, 'target': target, 'amount': amount, 'status': 'open'})
            return f'🎯 Награда {amount} в залоге. Её получит другой игрок за успешное ограбление цели.'
        if action == 'rob':
            if self.friendly(uid, target):
                raise RuleError('Нельзя грабить союзника или свою бригаду.')
            self.cooldown(e, 'rob_ts', 3600)
            self.cooldown(other, 'robbed_ts', 3600)
            if other['balance'] < 100:
                raise RuleError('У цели должно быть хотя бы 100 напасов.')
            self.spend(e, 100)
            e['rob_ts'] = self.now
            guard = self.B._pet_defaults(other)
            chance = .45 - (BREEDS[guard['breed']]['guard'] / 100 if guard['hunger'] < 75 else 0)
            if random.random() >= chance:
                other['balance'] += 100
                return '🚨 Тебя поймали: 100 напасов компенсации ушли цели.'
            loot = min(500, other['balance'] // 10)
            other['balance'] -= loot
            other['robbed_ts'] = self.now
            e['balance'] += 100 + loot
            try:
                self.B.adjust_wanted(e, 8)
                self.B.adjust_wanted(other, 3)
            except Exception:
                e['wanted'] = min(100, int(e.get('wanted', 0) or 0) + 8)
            reward = 0
            for b in self.data['bounties']:
                if b['status'] == 'open' and b['target'] == target and b['sponsor'] != uid and not self.friendly(uid, b['sponsor']):
                    b.update(status='claimed', hunter=uid)
                    reward += b['amount']
            e['balance'] += reward
            return f'💰 Добыча: {loot}. Награды за охоту: {reward} напасов.'
        raise RuleError('Неизвестное действие.')

    def clan_act(self, uid, action, body):
        if action == 'create':
            ok, msg = self.B.create_clan(uid, str(body.get('name', '')))
            if not ok:
                raise RuleError(msg)
            return '🏴 Бригада создана.'
        if action == 'join':
            ok, msg = self.B.join_clan(uid, str(body.get('clan', '')))
            if not ok:
                raise RuleError(msg)
            return '🏴 Ты в бригаде.'
        c = self.clan(uid)
        if action == 'task':
            key=str(body.get('task','')); spec=CLAN_TASKS.get(key)
            if spec is None:raise RuleError('Неизвестное задание.')
            if c['level']<spec['level']:raise RuleError('Недостаточный уровень бригады.')
            stamps=c.setdefault('task_stamps',{}); stamp=str(uid)+':'+key
            if stamps.get(stamp,0)+86400>self.now:raise RuleError('Это задание доступно раз в сутки.')
            self.spend(e:=self.econ(uid),spec['cost'])
            stamps[stamp]=self.now
            tasks=c.setdefault('tasks',[])
            task=next((t for t in tasks if t['key']==key and t['status']=='pending'),None)
            if task is None:
                tasks.append({'key':key,'members':[uid],'status':'pending','ends_ts':self.now+600})
                return '📦 Взнос принят. Второй участник должен выбрать это задание в течение 10 минут. При истечении взнос вернётся.'
            if uid in task['members']:raise RuleError('Ты уже участвуешь.')
            task['members'].append(uid);task['status']='done'
            for member in task['members']:
                player=self.econ(member)
                player['balance']+=spec['reward'];player['authority']+=spec['auth']
            c['balance']+=spec['cost']
            return f"{spec['name']}: дело завершено вдвоём! Каждому +{spec['reward']} напасов, +{spec['auth']} авторитета; половина взносов поступила в казну."
        if action == 'donate':
            amount = number(body.get('amount'))
            self.spend(self.econ(uid), amount)
            c['balance'] += amount
            c['contributions'][str(uid)] = c['contributions'].get(str(uid), 0) + amount
            return f'💰 В казну внесено {amount}.'
        if action == 'role':
            if c['owner_id'] != uid:
                raise RuleError('Должности назначает только босс.')
            target = number(body.get('target'))
            role = str(body.get('role', ''))
            if target == uid or target not in c['members'] or role not in ('deputy', 'fighter', 'recruit'):
                raise RuleError('Выбери участника и должность: deputy, fighter, recruit.')
            c['roles'][str(target)] = role
            return '🏴 Должность обновлена.'
        if action in ('attack', 'upgrade'):
            self.officer(c, uid)
        if action == 'upgrade':
            if c['level'] >= 10:
                raise RuleError('Максимальный уровень — 10.')
            cost = c['level'] * 1000
            self.spend(c, cost)
            c['level'] += 1
            return '🏗 Бригада прокачана: +3 силы в войне.'
        if action == 'attack':
            d = self.B.get_clan(str(body.get('clan', '')))
            if not d or d['id'] == c['id']:
                raise RuleError('Выбери другую бригаду.')
            if c['war_ready_ts'] > self.now or self.clan_defaults(d)['war_ready_ts'] > self.now:
                raise RuleError('После начала войны действует часовой перерыв для обеих бригад.')
            if any(w['status'] == 'active' and (c['id'] in (w['attacker'], w['defender']) or d['id'] in (w['attacker'], w['defender'])) for w in self.data['wars']):
                raise RuleError('Одна из бригад уже воюет.')
            point_id = str(body.get('point', ''))
            point = self.B._territories().get(point_id) if point_id else None
            if point_id and (not point or point.get('clan_id') != d['id']):
                raise RuleError('Эта территория не принадлежит противнику.')
            self.spend(c, 300)
            c['war_ready_ts'] = d['war_ready_ts'] = self.now + 3600
            self.data['wars'].append({'id': uuid.uuid4().hex[:10], 'attacker': c['id'], 'defender': d['id'], 'attack_name': c['name'], 'defend_name': d['name'], 'point': point_id, 'ends_ts': self.now + 600, 'status': 'active', 'attackers': [uid], 'defenders': []})
            return '⚔️ Война началась на 10 минут! Бойцы обеих сторон могут вступить. Защита получает +8 силы.'
        if action == 'support':
            if c['roles'][str(uid)] == 'recruit':
                raise RuleError('Новобранца сначала нужно повысить до бойца.')
            war = next((w for w in self.data['wars'] if w['id'] == body.get('war') and w['status'] == 'active' and c['id'] in (w['attacker'], w['defender'])), None)
            if not war:
                raise RuleError('Активная война не найдена.')
            side = war['attackers'] if c['id'] == war['attacker'] else war['defenders']
            if uid in side:
                raise RuleError('Ты уже участвуешь.')
            side.append(uid)
            return '⚔️ Ты в строю: +8 силы своей стороне.'
        raise RuleError('Неизвестное действие бригады.')
