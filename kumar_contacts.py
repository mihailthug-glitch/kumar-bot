"""Persistent NPC relationships and contracts, shared by chat and WebApp.

Rules never await: a purchase, settlement or claim completes before persistence.
Dialogue is authored game dialogue; player messages cannot grant rewards.
"""
import math
import random
import uuid

from kumar_gameplay import RuleError, number

RNG = random.Random()
DAY = 86400

# ---- Разговор с персонажами: намерение фразы + настроение + память о поступках ----
TALK_INTENTS = [
    ('rude', ('туп', 'дебил', 'идиот', 'нахуй', 'пошёл', 'пошел', 'отстань', 'заткнись', 'ненавижу', 'сука', 'лох', 'урод')),
    ('apology', ('извин', 'прости', 'сорри', 'виноват')),
    ('memory', ('помнишь', 'помните', 'запомнил', 'помни ли')),
    ('thanks', ('спасибо', 'спс', 'благодар', 'мерси')),
    ('greet', ('привет', 'здарова', 'здорово', 'салют', 'добрый', 'как дела', 'хай', 'йо')),
    ('help', ('помоч', 'помог', 'помоги', 'выручи', 'одолж', 'выручал', 'выручил')),
    ('money', ('долг', 'деньг', 'напас', 'верн', 'отдам', 'займ', 'цена', 'дорого', 'скидк', 'плат')),
    ('job', ('работ', 'дело', 'дела', 'задани', 'заработ', 'что умеешь', 'чем занима', 'что можешь', 'что делаешь')),
    ('car', ('машин', 'тачк', 'бмв', 'бумер', 'авто', 'колес', 'мотор', 'сломал')),
    ('who', ('кто ты', 'ты кто', 'как зовут', 'представ')),
    ('advice', ('совет', 'подскаж', 'что делать', 'как быть', 'посоветуй')),
]

GENERIC = {
    'apology': ['Ладно, забыли. Что дальше?', 'Извинения приняты. Давай по делу.'],
    'thanks': ['Не за что. Держи слово — и будет тебе сдача.', 'Ок. Запомню.'],
    'rude': ['Полегче. Так со мной никто не разговаривает.', 'Остынь. Так разговор не начинают.'],
    'default': ['Понял. Говори конкретнее, что нужно.', 'Хм. Уточни, что тебя интересует.'],
    'repeat': ['Ты уже спрашивал об этом. Давай дальше.', 'Об этом говорили. Что нового?'],
    'memory': ['Помню всё. Помощей: {helped}, кидков: {betrayed}, дел выполнено: {completed}.'],
}

PERSONA_TALK = {
    'sanya': {
        'greet': ['Здорово. Чего хотел — тачку или разговор?', 'О, живой. Машина ждёт, но минуту найду.'],
        'greet:warm': ['Братан, рад видеть. Тачки в порядке?', 'Заходи, для своих у меня скидка есть.'],
        'greet:cold': ['Ну что тебе? Помнишь, как ты со мной поступил.'],
        'money': ['По деньгам разговор короткий: слово дороже. Что по сделке?'],
        'money_debt': ['Ты мне должен {debt}. Закрой долг — и поговорим нормально.'],
        'job': ['Дела у меня по машинам: найди тачку и поедем. Работы хватает.', 'Заглядывай в предложения, там всё по делу.'],
        'car': ['Тачка — здоровье района. Если сломана, жми «Починить».', 'Про машину? Предложение раз в сутки, смотри внимательно.'],
        'help': ['Помогу, если ты не кинешь. Помоги мне — и разговор пойдёт.', 'Помощь у меня записана: {helped} раз ты выручал.'],
        'who': ['Саня. Чиню тачки и держу слово. Остальное — по делам.'],
        'advice': ['Не ставь на машину то, что не потянешь починить.', 'Не лезь в дело, которое не отобьёшь.'],
        'rude': ['Полегче. Тачки и я не любим, когда на них орут.'],
        'thanks': ['Не за что. Держи слово — и будет тебе сдача.', 'Ок. Слово запомню.'],
        'question': ['Вопрос по делу? Спрашивай конкретно: что за тачка или что за дело.'],
        'default': ['Понял. Если по машине — говори модель, остальное раскидаю.', 'Хм. Давай про дело: тачка, работа или долг.'],
    },
    'boroda': {
        'greet': ['Здорово. Долги помню, но и поболтать можно.', 'А, это ты. Что надо — дело, займ или просто языком почесать?'],
        'greet:warm': ['О, свой. Для своих у меня всегда найдётся дело.'],
        'greet:cold': ['Смотри на меня спокойно. Ты в списке должников, сам знаешь.'],
        'money': ['Займ до 50 000 на сутки, без процентов. Долгов сейчас нет — можно занять.'],
        'money_debt': ['Сейчас висит {debt}. Верни — и разговор другой.'],
        'job': ['Дела у меня на доверии. Докажи, что не кинешь, — тогда дам дело.'],
        'car': ['Машины — не моё. Иди к Сане, у него всё по тачкам.'],
        'help': ['Помочь могу делом. Помощь записываю: уже {helped}.', 'Выручишь — запомню. Кинешь — тоже запомню.'],
        'who': ['Борода. Мутки, займы и долги. Всё, что держит район на плаву, через меня.'],
        'advice': ['Отдавай долги в срок. Просрочка — самая дорогая вещь на районе.'],
        'rude': ['Ты на кого голос поднимаешь? Могу напомнить про долг с процентами.'],
        'thanks': ['Не благодари, верни — вот это благодарность.'],
        'question': ['Если по займу — сумму и срок скажи. Если так — смотри спокойно.'],
        'default': ['Мутки и долги — мои темы. Что интересует?', 'Говори конкретнее: займ, дело или долг.'],
    },
    'ramil': {
        'greet': ['Брат, привет! Кебаб горячий, разговор тоже.', 'Здорово. Соус сегодня огонь, будешь пробовать?'],
        'greet:warm': ['Братан, для тебя всегда лучшая порция.'],
        'greet:cold': ['Сдачу забери и иди. Как клиент ты мне сейчас не нравишься.'],
        'money': ['Цены честные: соус за 500 даёт +30% дохода на пять часов.'],
        'job': ['Работа в кебабной — это ты и соус. Смотри, что даёт доход.'],
        'car': ['Тачку не знаю, я по кебабу. Если хочешь быстрее — соус.'],
        'help': ['Помочь могу порцией. Ты уже выручал {helped} раз — ценю.'],
        'who': ['Рамиль. Кебаб, соус и хороший бизнес. Остальное мимо.'],
        'advice': ['Не экономь на соусе. Качество вернётся.'],
        'rude': ['Такие слова в мою кебабную не несут. Остынь — тогда поговорим.'],
        'thanks': ['Приходи ещё, брат. Соус ждёт.'],
        'question': ['Вопрос про кебаб или про дело? Спрашивай, отвечу.'],
        'default': ['Ясно. Хочешь поднять доход — соус, остальное по делу.'],
    },
    'maloy': {
        'greet': ['Здарова! Я тут, готов на найм.', 'О, привет. Говори, что надо, я на связи.'],
        'greet:warm': ['Старший, ты лучший. Найм — только свистни.'],
        'greet:cold': ['Ну ты чё... Я обиделся, но работать могу.'],
        'money': ['Найм стоит 9 000 на десять часов. Дорого, но я стою каждой копейки.'],
        'job': ['Могу поработать за тебя на дуэли и по поручениям. Спроси, что надо.'],
        'car': ['Тачки не моё, я на пешке. Но за тебя съезжу куда надо.'],
        'help': ['Помочь — это я могу. Ты уже {helped} раз просил — говори, что нужно.'],
        'who': ['Малой. Поручения и замена на дуэли. Что скажешь — сделаю.'],
        'advice': ['Не спорь с тем, кто сильнее, и не трать всё сразу.'],
        'rude': ['Эй, полегче! Я же стараюсь.'],
        'thanks': ['Ты красава, старший. Зови, если что.'],
        'question': ['Спрашивай, отвечу. Если не знаю — скажу честно.'],
        'default': ['Понял. Могу поработать, поручить или просто поболтать.'],
    },
    'old': {
        'greet': ['Здравствуй. Садись, поговорим.', 'А, пришёл. Что на душе?'],
        'greet:warm': ['Вижу, ты стал человеком района. Говори.'],
        'greet:cold': ['Я тебя помню. Исправишься — тогда и поговорим.'],
        'money': ['Деньги приходят и уходят. Не в них вопрос.'],
        'money_debt': ['Долг висит на {debt}. Вернёшь — легче станет и тебе, и мне.'],
        'job': ['Редкое дело дам, когда доверие созреет. Сейчас — рано.'],
        'job:warm': ['Тебе уже можно доверить редкое дело. Смотри в списке.'],
        'car': ['Машина — ответственность. Не гони, когда разбит.'],
        'help': ['Помощь помню. Твоих поступков уже {helped} — это о многом говорит.'],
        'who': ['Старый. Смотрю на поступки и говорю, что вижу.'],
        'advice': ['Торопиться можно, забывать последствия — нельзя. Запомни.', 'Сначала подумай, потом делай. Иначе будет больно.'],
        'rude': ['Крик не делает тебя сильнее. Подумай над этим.'],
        'thanks': ['Не за что. Помни: слово дороже денег.'],
        'question': ['Спрашивай. Но ответ тебе придётся выстрадать самому.'],
        'default': ['Интересно. Говори дальше, я слушаю.', 'Понимаю. Поступки скажут больше слов.'],
    },
}

NPCS = {
    'sanya': {'name': 'Саня Механик', 'emoji': '🔧', 'role': 'Транспорт и ночные дела',
              'hello': 'Здорово. Машины любят уход, а я — людей, которые держат слово.'},
    'boroda': {'name': 'Борода', 'emoji': '🧔', 'role': 'Мутки, ограбления и займы',
               'hello': 'У меня всё на доверии. Могу дать дело или до 50 000 на сутки. Долги помню.'},
    'ramil': {'name': 'Рамиль', 'emoji': '🥙', 'role': 'Кебабный бизнес',
              'hello': 'Секрет в соусе, брат. За 500 твоя кебабная получает +30% чистого дохода на пять часов.'},
    'maloy': {'name': 'Малой', 'emoji': '🧢', 'role': 'Поручения и замена на дуэли',
              'hello': 'За 9 000 работаю десять часов: каждый полный час +1 500 напасов и +175 авторитета. На входящую дуэль отправляй отдельной кнопкой.'},
    'old': {'name': 'Старый', 'emoji': '🧓', 'role': 'Редкие задания и советы',
            'hello': 'Смотрю на поступки. Поможешь району — найду для тебя редкую работу.'},
}
LEGACY_CARS = {
    'bmw_e39': {'id': 'bmw_e39', 'name': 'BMW E39', 'wait': 2, 'auth': 40, 'chance': 0, 'profit': 0, 'rarity': 'Магазин'},
    'boomer': {'id': 'boomer', 'name': 'Бумер', 'wait': 1, 'auth': 60, 'chance': 0, 'profit': 0, 'rarity': 'Магазин'},
}
CAR_TIERS = [
    ('Тарантайка', 'Обычная', (4000, 9000), (2, 3), (28, 38), (0, 2), (2, 7)),
    ('Дворовой седан', 'Редкая', (16000, 28000), (1, 2), (40, 58), (1, 4), (6, 13)),
    ('Спорткупе', 'Эпическая', (40000, 70000), (1, 1), (65, 90), (3, 6), (12, 22)),
    ('Суперспорт', 'Легендарная', (110000, 180000), (1, 1), (95, 140), (5, 8), (25, 40)),
]
JOBS = {
    'race': ('sanya', 'Ночная гонка', 30, 600, 3600, 1000, 5000, 250, .70, 2000),
    'cargo': ('sanya', 'Запретный груз', 45, 1800, 21600, 2000, 18000, 600, .65, 50000),
    'robbery': ('boroda', 'Ограбление склада', 20, 1200, 21600, 1000, 7000, 350, .70, 5000),
    'collect': ('boroda', 'Забрать долг', 20, 600, 10800, 500, 3000, 200, .85, 1500),
    'delivery': ('ramil', 'Большой заказ', 20, 900, 14400, 300, 2200, 150, .90, 500),
    'relic': ('old', 'По следам прошлого', 35, 3600, 172800, 1000, 12000, 900, .80, 2000),
}


def garage(e):
    """Legacy ownership is preserved; custom vehicles have their own saved IDs."""
    broken = e.get('broken_cars', [])
    cars = [dict(v, broken=k in broken) for k, v in LEGACY_CARS.items() if k in e.get('items', [])]
    cars += [dict(c, broken=c['id'] in broken) for c in e.get('cars', [])]
    return cars


def vehicle(e):
    cars = garage(e)
    selected = e.get('active_car')
    if selected == 'walk':
        return None
    found = next((c for c in cars if c['id'] == selected), None)
    return found or (min(cars, key=lambda c: (c['wait'], -c['auth'])) if cars else None)


def maloy_active(e, now):
    contract = e.get('maloy_contract')
    return bool(contract and contract['start'] <= now < contract['end'])


def sauce_seconds(biz, start, end):
    return sum(max(0, min(end, b) - max(start, a)) for a, b in biz.get('sauce_windows', []))


def sauce_bonus(biz, start, end, net):
    """30% of owner's net yield; keep fractions across hourly settlements."""
    millis = round(sauce_seconds(biz, start, end) * 1000)
    carry = biz.setdefault('sauce_carry', [0, 0])
    out = []
    for i, income in enumerate(net):
        total = carry[i] + max(0, income) * 3 * millis
        bonus, carry[i] = divmod(total, 36_000_000)
        out.append(bonus)
    biz['sauce_windows'] = [[a, b] for a, b in biz.get('sauce_windows', []) if b > end]
    return tuple(out)


class Contacts:
    def __init__(self, B):
        self.B = B

    @property
    def now(self):
        return self.B.now_local().timestamp()

    def econ(self, uid):
        return self.B.get_user_economy(uid)

    def contact(self, e, key):
        if key not in NPCS:
            raise RuleError('Такого контакта нет.')
        contacts = e.setdefault('contacts', {})
        if key not in contacts:
            contacts[key] = {'trust': 20, 'relation': 0, 'debt': 0, 'helped': 0,
                             'betrayed': 0, 'completed': 0, 'defaults': 0, 'memory': [],
                             'chat': [{'who': 'npc', 'text': NPCS[key]['hello'], 'ts': self.now}]}
        return contacts[key]

    def say(self, c, text, who='npc'):
        c['chat'].append({'who': who, 'text': text, 'ts': self.now})
        c['chat'] = c['chat'][-120:]

    def npc_talk(self, c, key, text, e):
        """Ответ персонажа: учитывает смысл фразы, настроение, долг, историю и не повторяется."""
        low = text.lower().replace('ё', 'е')
        intent = next((name for name, words in TALK_INTENTS if any(w in low for w in words)), None)
        if intent is None:
            intent = 'question' if '?' in text else 'default'
        mood = 'warm' if c['relation'] >= 25 else 'cold' if c['relation'] <= -20 else ''
        lines = PERSONA_TALK[key]
        options = None
        if c.get('last_intent') == intent and intent not in ('greet', 'thanks', 'rude'):
            options = GENERIC['repeat']
        if options is None and intent == 'money' and c['debt'] > 0 and 'money_debt' in lines:
            options = lines['money_debt']
        if options is None and mood and f'{intent}:{mood}' in lines:
            options = lines[f'{intent}:{mood}']
        if options is None and intent == 'job' and mood == 'warm' and 'job:warm' in lines:
            options = lines['job:warm']
        if options is None:
            options = lines.get(intent) or GENERIC.get(intent) or lines['default']
        last_npc = next((m['text'] for m in reversed(c['chat']) if m['who'] == 'npc'), '')
        pool = [o for o in options if o != last_npc] or options
        line = RNG.choice(pool).format(debt=f"{c['debt']:,}".replace(',', ' '), helped=c['helped'],
                                       betrayed=c['betrayed'], completed=c['completed'], trust=c['trust'])
        if intent in ('question', 'default', 'advice') and c['memory'] and RNG.random() < .5:
            line += f" Помню: {c['memory'][-1]['text']}"
        c['last_intent'] = intent
        return line

    def remember(self, c, action, text, trust=0, relation=0):
        c['trust'] = max(0, min(100, c['trust'] + trust))
        c['relation'] = max(-100, min(100, c['relation'] + relation))
        c['memory'].append({'action': action, 'text': text, 'ts': self.now})
        c['memory'] = c['memory'][-80:]
        self.say(c, text)

    def spend(self, e, amount):
        if e['balance'] < amount:
            raise RuleError(f'Нужно {amount:,} напасов; у тебя {e["balance"]:,}.')
        e['balance'] -= amount

    def trusted(self, c, minimum=20):
        if c['trust'] < minimum or c['relation'] < -20:
            raise RuleError(f'Пока не доверяю: нужно доверие {minimum} и отношение не ниже −20. Помоги мне делом.')

    def settle(self, uid):
        e = self.econ(uid)
        loan = e.get('boroda_loan')
        if loan and loan['remaining'] and self.now >= loan['due'] and not loan.get('overdue'):
            loan['overdue'] = True
            loss = math.ceil(max(0, e.get('reputation', 0)) * .15)
            e['reputation'] = e.get('reputation', 0) - loss
            c = self.contact(e, 'boroda')
            c['defaults'] += 1
            self.remember(c, 'default', f'Сутки прошли. Долг {loan["remaining"]} не прощаю. Репутация −{loss} (15%); доверие −35. Вернёшь — поговорим.', -35, -45)
        contract = e.get('maloy_contract')
        if contract:
            hours = max(0, min(10, int((min(self.now, contract['end']) - contract['start']) // 3600)))
            count = hours - contract['paid']
            if count > 0:
                contract['paid'] = hours
                e['balance'] += count * 1500
                e['authority'] += count * 175
                c = self.contact(e, 'maloy')
                self.remember(c, 'work_paid', f'Отработал ещё {count} ч.: +{count * 1500} напасов, +{count * 175} авторитета. Оплачено {hours}/10 ч.')
        return e

    def settle_all(self):
        for uid, e in list(self.B.get_global_data()['economy'].items()):
            if str(uid).isdigit() and isinstance(e, dict) and (e.get('boroda_loan') or e.get('maloy_contract')):
                self.settle(int(uid))

    def departure(self, uid):
        """Called after reserving cooldown and before charging the trip."""
        e = self.econ(uid)
        car = vehicle(e)
        if not car:
            return ''
        if car['broken']:
            return '🔧 Машина сломана. Контакты → Саня Механик → ремонт за 1 000. Можно выбрать «Пешком» в гараже.'
        if RNG.random() < .03:
            e.setdefault('broken_cars', []).append(car['id'])
            c = self.contact(e, 'sanya')
            self.remember(c, 'breakdown', f'{car["name"]} сломалась на выезде. Привози: починю за 1 000 напасов. Контакты → Саня → Починить.')
            return '🔧 Машина сломалась (риск каждого выезда — 3%). Замут не оплачен. Напиши Сане Механику в «Контактах»: ремонт 1 000.'
        return ''

    def view(self, uid):
        e = self.settle(uid)
        sanya = self.contact(e, 'sanya')
        if (sanya['trust'] >= 30 and sanya['relation'] >= -20
                and 'first_help' in sanya and self.now - sanya['first_help'] >= 2 * DAY
                and self.now - sanya.get('offer_ts', -DAY) >= DAY
                and not (sanya.get('offer') and sanya['offer']['expires'] > self.now)):
            self.act(uid, 'sanya', 'offer', {})
        contacts = []
        for key, meta in NPCS.items():
            c = self.contact(e, key)
            contacts.append(dict(meta, id=key, **c))
        biz = e.get('kebab_shop') or {}
        return {'contacts': contacts, 'garage': garage(e), 'active_car': (vehicle(e) or {}).get('id', 'walk'),
                'loan': e.get('boroda_loan'), 'maloy': e.get('maloy_contract'),
                'maloy_active': maloy_active(e, self.now),
                'sauce_until': max([b for a, b in biz.get('sauce_windows', []) if a <= self.now < b] or [0]),
                'jobs': [dict(id=k, npc=v[0], name=v[1], trust=v[2], duration=v[3], cooldown=v[4],
                              cost=v[5], reward=v[6], authority=v[7], chance=round(v[8]*100), fine=v[9]) for k, v in JOBS.items()]}

    def act(self, uid, key, action, body):
        e = self.settle(uid)
        c = self.contact(e, key)
        if action == 'message':
            text = ' '.join(str(body.get('text', '')).split())
            if not 1 <= len(text) <= 500:
                raise RuleError('Сообщение: от 1 до 500 символов.')
            if self.now - c.get('message_ts', -DAY) < 2:
                raise RuleError('Погоди пару секунд перед следующим сообщением.')
            c['message_ts'] = self.now
            self.say(c, text, 'player')
            if key == 'boroda' and e.get('boroda_loan', {}).get('remaining'):
                answer = f'Долг сейчас {e["boroda_loan"]["remaining"]}. Срок: 24 часа с выдачи. Обещания в чате долг не гасят — жми «Вернуть».'
            elif key == 'sanya' and any(car['broken'] for car in garage(e)):
                answer = 'Вижу, тачка встала. Жми «Починить» рядом с машиной: 1 000, и поедет.'
            else:
                answer = self.npc_talk(c, key, text, e)
            self.say(c, answer)
            return answer
        if action in ('help', 'betray'):
            if self.now - c.get('favor_ts', -DAY) < DAY:
                raise RuleError('Личное поручение будет через 24 часа после прошлого.')
            if action == 'help':
                self.spend(e, 300)
                c.setdefault('first_help', self.now)
                c['helped'] += 1
                c['debt'] += 500
                out = f'Выручил меня на 300. Я должен тебе ещё 500; заберёшь кнопкой. Запомнил помощь №{c["helped"]}.'
                self.remember(c, 'help', out, 10, 10)
            else:
                e['balance'] += 300
                c['betrayed'] += 1
                out = 'Взял мои 300 и не выполнил обещание. Кидок запомнил. Доверие −30, отношение −40.'
                self.remember(c, 'betray', out, -30, -40)
            c['favor_ts'] = self.now
            return out
        if action == 'claim_debt':
            if c['debt'] <= 0:
                raise RuleError('Я тебе сейчас ничего не должен.')
            amount = c['debt']
            c['debt'] = 0
            e['balance'] += amount
            out = f'Вернул свои {amount} напасов. Спасибо, что выручил.'
            self.remember(c, 'favor_repaid', out)
            return out
        if action == 'equip':
            if uid in self.B.ACTIVE_ZAMUTS:
                raise RuleError('Дождись конца замута перед сменой транспорта.')
            car_id = str(body.get('car', ''))
            if car_id != 'walk' and not any(car['id'] == car_id for car in garage(e)):
                raise RuleError('В твоём гараже нет этой машины.')
            e['active_car'] = car_id
            return 'Активный транспорт изменён.'
        if action == 'repair' and key == 'sanya':
            car_id = str(body.get('car', (vehicle(e) or {}).get('id', '')))
            if not any(car['id'] == car_id and car['broken'] for car in garage(e)):
                raise RuleError('Эта машина не требует ремонта.')
            self.spend(e, 1000)
            e['broken_cars'].remove(car_id)
            self.remember(c, 'repair', 'Получил 1 000. Всё починил, можно ехать. Работу свою держу.', 2, 2)
            return '🔧 Машина отремонтирована за 1 000 напасов.'
        if action == 'offer' and key == 'sanya':
            self.trusted(c, 30)
            if self.now - c.get('first_help', self.now) < 2 * DAY:
                raise RuleError('После первой помощи должно пройти двое суток. Ищу машину для тебя.')
            offer = c.get('offer')
            if offer and offer['expires'] > self.now:
                return 'Предложение ещё действует — характеристики и цена в переписке и карточке ниже.'
            if self.now - c.get('offer_ts', -DAY) < DAY:
                raise RuleError('Новая машина будет через сутки после прошлого предложения.')
            tier = RNG.choices(CAR_TIERS, weights=[40, 33, 20, 7] if c['trust'] >= 60 else [65, 27, 7, 1])[0]
            name, rarity, price, wait, auth, chance, profit = tier
            market = RNG.randint(*price)
            offer = {'id': 'car_' + uuid.uuid4().hex[:12], 'name': name, 'rarity': rarity,
                     'market_price': market, 'price': market * (75 if c['trust'] >= 60 else 85) // 100,
                     'wait': RNG.randint(*wait), 'auth': RNG.randint(*auth), 'chance': RNG.randint(*chance),
                     'profit': RNG.randint(*profit), 'expires': self.now + DAY}
            c['offer'] = offer
            c['offer_ts'] = self.now
            out = f'Для тебя {name} ({rarity}) за {offer["price"]} вместо оценочных {market}. Замут {offer["wait"]} сек., +{offer["auth"]} авторитета, +{offer["chance"]}% к шансу, +{offer["profit"]}% к выплате. Действует 24 часа.'
            self.remember(c, 'offer', out)
            return out
        if action == 'buy_car' and key == 'sanya':
            self.trusted(c, 30)
            offer = c.get('offer')
            if not offer or offer['id'] != str(body.get('id', '')) or offer['expires'] <= self.now:
                raise RuleError('Предложение уже куплено или истекло. Попроси новое.')
            if uid in self.B.ACTIVE_ZAMUTS:
                raise RuleError('Дождись конца замута.')
            self.spend(e, offer['price'])
            car = {k: v for k, v in offer.items() if k != 'expires'}
            e.setdefault('cars', []).append(car)
            e['active_car'] = car['id']
            c['offer'] = None
            self.remember(c, 'car_bought', f'{car["name"]} теперь твоя. Записал в гараж и инвентарь.', 3, 3)
            return '🚘 Машина куплена и выбрана для замутов.'
        if action == 'loan' and key == 'boroda':
            self.trusted(c)
            if e.get('boroda_loan', {}).get('remaining'):
                raise RuleError('Сначала верни предыдущий долг.')
            amount = number(body.get('amount'), 1, 50000)
            e['boroda_loan'] = {'amount': amount, 'remaining': amount, 'issued': self.now, 'due': self.now + DAY, 'overdue': False}
            e['balance'] += amount
            out = f'Держи {amount}. Вернуть за 24 часа. При просрочке один раз снимется 15% положительной репутации, доверие −35, отношение −45. Долг останется.'
            self.remember(c, 'loan', out)
            return out
        if action == 'repay' and key == 'boroda':
            loan = e.get('boroda_loan')
            if not loan or not loan['remaining']:
                raise RuleError('Долга нет.')
            amount = number(body.get('amount') or loan['remaining'], 1, loan['remaining'])
            self.spend(e, amount)
            loan['remaining'] -= amount
            paid = loan['remaining'] == 0
            # A repeated loan/repaid loop must not farm trust for free.
            reward = paid and not loan['overdue'] and self.now - c.get('credit_reward_ts', -DAY) >= DAY
            if reward:
                c['credit_reward_ts'] = self.now
            out = f'Принял {amount}. Осталось {loan["remaining"]}.' + (' За просрочку сразу всё не забуду.' if loan['overdue'] else ' Слово держишь.' if paid else '')
            self.remember(c, 'repay', out, 5 if reward else 0, 5 if reward else 0)
            return out
        if action == 'sauce' and key == 'ramil':
            if not self.B.has_kebab_shop(e):
                raise RuleError('Соус нужен для своей кебабной. Сначала открой её.')
            self.trusted(c, 10)
            biz = e['kebab_shop']
            if any(a <= self.now < b for a, b in biz.get('sauce_windows', [])):
                raise RuleError('Соус ещё действует. Дождись конца пяти часов.')
            self.B.accrue_kebab_shops()
            self.spend(e, 500)
            biz.setdefault('sauce_windows', []).append([self.now, self.now + 18000])
            self.remember(c, 'sauce', 'Соус за 500: +30% твоего чистого дохода напасами и авторитетом следующие 5 часов. Зарплата работника прежняя. Время действия учитывается и вне игры.')
            return '🥙 Соус действует 5 часов: +30% чистого дохода кебабной.'
        if action == 'hire' and key == 'maloy':
            self.trusted(c, 10)
            if maloy_active(e, self.now):
                raise RuleError('Я ещё работаю по текущему найму.')
            self.spend(e, 9000)
            e['maloy_contract'] = {'start': self.now, 'end': self.now + 36000, 'paid': 0}
            self.remember(c, 'hire', 'Получил 9 000, работаю 10 часов. Доход начисляется за полные часы. На входящую дуэль жми «Отправить Малого»: ставка и последствия твои; шанс как без биты.')
            return '🧢 Малой нанят на 10 часов.'
        if action == 'advice' and key == 'old':
            out = 'Не бери груз, если не готов к штрафу до 50 000. Ремонт стоит 1 000. Долг Бороде — сутки. Старые поступки не стираются новыми словами.'
            if self.now - c.get('advice_ts', -DAY) < 3600:
                raise RuleError('Совет уже есть в переписке. Новый разговор через час.')
            c['advice_ts'] = self.now
            self.say(c, out)
            return out
        if action == 'job_start':
            job_id = str(body.get('job', ''))
            v = JOBS.get(job_id)
            if not v or v[0] != key:
                raise RuleError('У этого персонажа нет такого дела.')
            self.trusted(c, v[2])
            if c.get('job'):
                raise RuleError('Сначала закончи уже взятое дело.')
            if self.now < c.get('job_ready', {}).get(job_id, 0):
                raise RuleError('Это дело пока на перерыве. Срок виден в контакте.')
            self.spend(e, v[5])
            c['job'] = {'id': uuid.uuid4().hex, 'type': job_id, 'ready': self.now + v[3]}
            c.setdefault('job_ready', {})[job_id] = self.now + v[4]
            out = f'{v[1]}: взнос {v[5]}, готовность через {v[3]//60} мин. Шанс {round(v[8]*100)}%, выплата {v[6]} и {v[7]} авторитета; при провале штраф до {v[9]} сверх взноса (в пределах баланса).'
            self.remember(c, 'job_started', out)
            return out
        if action == 'job_claim':
            job = c.get('job')
            if not job or job['id'] != str(body.get('id', '')):
                raise RuleError('Это дело уже завершено или не твоё.')
            if self.now < job['ready']:
                raise RuleError('Дело ещё не закончено.')
            v = JOBS[job['type']]
            c['job'] = None
            if RNG.random() < v[8]:
                e['balance'] += v[6]
                e['authority'] += v[7]
                c['completed'] += 1
                out = f'{v[1]} прошло: +{v[6]} напасов, +{v[7]} авторитета. Успешных дел помню: {c["completed"]}.'
                self.remember(c, 'job_success', out, 5, 5)
            else:
                fine = min(e['balance'], v[9])
                e['balance'] -= fine
                out = f'{v[1]} сорвалось. Штраф {fine}; взнос не возвращается. Это риск дела — кидком тебя не считаю.'
                self.remember(c, 'job_failed', out, 1, 0)
            return out
        raise RuleError('У этого контакта нет такого действия.')
