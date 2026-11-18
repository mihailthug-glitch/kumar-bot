"""Shared Kumreddit state; public identities are separate from Telegram authentication."""
import asyncio
import json
import random
import uuid
from kumar_gameplay import RuleError

RNG = random.Random()
GEN_LOCK = asyncio.Lock()
TOPICS = [
 ('Урлоп на сегодня', 'Взял урлоп на сегодня. Район подождёт, а диван уже забронировал.', ['Поддерживаю, отдых тоже работа.', 'Я пока согласовываю с начальником собственного дивана.', 'Не забудь вернуться с историей!']),
 ('Кто ещё устал работать?', 'Смена закончилась, а ощущение, будто ещё одну сверху накинули. Как проводите вечер?', ['Кебаб, душ и никаких подвигов.', 'Зашёл проверить питомца и завис в районе.', 'Я сегодня даже в гонках пассажир.']),
 ('Как вы хапаете напасы в игре?', 'Копите на кебабную или сначала берёте машину? Хочется толковый маршрут развития.', ['Сначала считаю расходы, потом уже кручу дела.', 'Бизнес приносит доход, но питомца тоже кормить надо.', 'Я за машину, если часто ходишь на замут.']),
 ('Саня опять нашёл тачку', 'Предлагает такой аппарат, что даже двор притих. Брать за вид или смотреть на характеристики?', ['Смотри на скорость и бонусы, а не только название.', 'Тысячу на ремонт я бы оставил.', 'Скидка приятная, но баланс тоже жалко.']),
 ('Соус решает?', 'Рамиль нахваливает новый соус. Есть тут владельцы кебабных, кто считал выручку?', ['Пять часов — самое время для большой смены.', 'Не забудьте зарплату работнику учесть.', 'Я пока работаю дегустатором за спасибо.']),
 ('Борода дал в долг', 'Взял на развитие, теперь поставил напоминание вернуть. Кто как планирует бюджет?', ['Сутки пролетают быстрее, чем кажется.', 'Чужие напасы в казино не ношу.', 'У меня отдельная заметка: сколько должен и когда вернуть.']),
 ('Малой сегодня на смене', 'Нанял помощника и наконец выдохнул. А вы всё сами делаете или доверяете поручения?', ['Проверяю договор, а потом иду отдыхать.', 'На дуэль всё равно отправлять страшновато.', 'Лишь бы вернулся с хорошими историями.']),
 ('Бригада ищет движ', 'На районе спокойно. Что интереснее сегодня: общая задача или укреплять точки?', ['Без команды любая точка скучная.', 'Новичков сначала научите, потом зовите в бой.', 'Я за казну и план, а не за суету.']),
 ('Урлоп без чувства вины', 'Весь день ничего не планирую. Сложнее всего оказалось перестать проверять рабочий чат.', ['Уведомления выключил — уже полдела.', 'Я свой выходной назвал техническим обслуживанием.', 'Главное, чтоб питомец не объявил голодовку.']),
]


def text(value, limit):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise RuleError(f'Текст должен содержать от 1 до {limit} символов.')
    return value.strip()


def player_key(uid):
    return 'p:' + str(int(uid))


class Kumreddit:
    def __init__(self, B): self.B = B
    @property
    def now(self): return self.B.now_local().timestamp()
    @property
    def data(self):
        d = self.B.get_global_data().setdefault('kumreddit', {})
        for k in ('virtual', 'following', 'interactions', 'activity'):
            d.setdefault(k, {})
        d.setdefault('posts', [])
        return d

    def seed(self):
        if self.data['virtual']: return
        adjectives = ['Сонный', 'Дворовый', 'Лунный', 'Отпускной', 'Тихий', 'Сменный', 'Ночной', 'Весёлый']
        nouns = ['Кебаб', 'Механик', 'Енот', 'Пельмень', 'Бумер', 'Диспетчер', 'Барсук', 'Пассажир']
        for i in range(24):
            key = 'v:' + uuid.uuid4().hex[:12]
            self.data['virtual'][key] = {'id': key, 'name': RNG.choice(adjectives) + RNG.choice(nouns) + str(RNG.randint(10, 999)),
                'avatar': RNG.choice(['🦝', '🌙', '🥙', '🚘', '🛋', '🧢']),
                'bio': RNG.choice(['Живу историями района.', 'Коллекционирую выходные и хорошие истории.', 'Смена кончилась — район начинается.'])}

    def account(self, key):
        if key in self.data['virtual']:
            return dict(self.data['virtual'][key], virtual=True, title='Житель Kumreddit')
        if isinstance(key, str) and key.startswith('p:') and key[2:].isdigit():
            e = self.B.get_global_data()['economy'].get(key[2:])
            if isinstance(e, dict):
                return {'id': key, 'name': self.B.resolve_user_display_name(key[2:])[:40], 'avatar': '👤',
                        'bio': 'Игрок района', 'virtual': False, 'title': self.B.get_title(e.get('authority', 0)),
                        'authority': e.get('authority', 0)}
        raise RuleError('Профиль не найден.')

    def touch(self, uid, target):
        key = player_key(uid)
        if key == target: return
        entries = self.data['interactions'].setdefault(key, {})
        old = entries.get(target, {'score': 0})
        entries[target] = {'score': min(1000, old['score'] + 1), 'last': self.now}
        if len(entries) > 100:
            keep = sorted(entries, key=lambda k: entries[k]['last'], reverse=True)[:100]
            self.data['interactions'][key] = {k: entries[k] for k in keep}

    def throttle(self, uid, action, seconds):
        activity = self.data['activity'].setdefault(player_key(uid), {})
        if self.now - activity.get(action, -1e12) < seconds:
            raise RuleError(f'Между такими действиями нужен перерыв {seconds} сек.')
        return activity

    def post(self, pid):
        found = next((p for p in self.data['posts'] if p['id'] == pid), None)
        if not found: raise RuleError('Пост удалён или не найден.')
        return found

    def pack(self, post, viewer):
        return {k: v for k, v in post.items() if k not in ('likes', 'comments')} | {
            'author': self.account(post['author']), 'likes': len(post['likes']), 'liked': viewer in post['likes'],
            'can_delete': viewer == post['author'] or self.B.is_admin(int(viewer[2:])),
            'comments': [dict(c, author=self.account(c['author'])) for c in post['comments']]}

    def trim(self):
        # Keep player content independently of the hourly fictional threads.
        for generated, cap in ((True, 120), (False, 500)):
            ids = [p['id'] for p in self.data['posts'] if p['generated'] == generated][-cap:]
            keep = set(ids)
            self.data['posts'] = [p for p in self.data['posts'] if p['generated'] != generated or p['id'] in keep]

    def view(self, uid, target=None):
        self.seed()
        viewer = player_key(uid)
        target = target or viewer
        account = self.account(target)
        following = self.data['following']
        own_following = following.get(viewer, [])
        accounts = [player_key(k) for k,e in self.B.get_global_data()['economy'].items() if str(k).isdigit() and isinstance(e,dict)] + list(self.data['virtual'])
        interactions = self.data['interactions'].get(viewer, {})
        recommended = [k for k in accounts if k != viewer and k not in own_following]
        recommended.sort(key=lambda k: (-(interactions.get(k,{}).get('score',0)), k.startswith('v:'), -interactions.get(k,{}).get('last',0), k))
        posts = sorted(self.data['posts'], key=lambda p:p['created'], reverse=True)
        wall = self.data.get('walls', {}).get(target, [])
        return {'feed': [self.pack(p,viewer) for p in posts[:40]],
            'profile': dict(account, following=viewer != target and target in own_following,
                post_count=sum(p['author']==target for p in posts),
                posts=[self.pack(p,viewer) for p in posts if p['author']==target],
                wall=[dict(w,author=self.account(w['author']),can_delete=viewer in (w['author'],target) or self.B.is_admin(uid)) for w in reversed(wall)],
                followers=[self.account(k) for k,v in following.items() if target in v],
                following_accounts=[self.account(k) for k in following.get(target, [])]),
            'recommendations': [self.account(k) for k in recommended[:20]],
            'next_topic': (int(self.now // 3600)+1)*3600, 'now':self.now}

    def act(self, uid, action, body):
        self.seed()
        viewer = player_key(uid)
        self.account(viewer)
        if action == 'profile':
            target = str(body.get('target',viewer))
            self.account(target)
            return target
        if action == 'post':
            title, content = text(body.get('title'),120), text(body.get('text'),2000)
            activity = self.throttle(uid,'post',60)
            self.data['posts'].append({'id':uuid.uuid4().hex[:12], 'author':viewer, 'title':title, 'text':content,
                'created':self.now,'generated':False,'source':'player','likes':[],'comments':[]})
            activity['post'] = self.now
            self.trim()
            return viewer
        if action == 'follow':
            target = str(body.get('target',''))
            self.account(target)
            if target == viewer: raise RuleError('На себя подписываться не нужно.')
            enabled = body.get('enabled')
            if not isinstance(enabled,bool): raise RuleError('Укажи состояние подписки.')
            follows = self.data['following'].setdefault(viewer,[])
            if enabled and target not in follows:
                follows.append(target)
                self.touch(uid,target)
            elif not enabled and target in follows: follows.remove(target)
            return target
        if action in ('wall','wall_delete'):
            target = str(body.get('target',''))
            self.account(target)
            walls = self.data.setdefault('walls',{})
            wall = walls.setdefault(target,[])
            if action == 'wall':
                content = text(body.get('text'),500)
                activity = self.throttle(uid,'wall',15)
                wall.append({'id':uuid.uuid4().hex[:12], 'author':viewer, 'text':content,'created':self.now})
                del wall[:-50]
                activity['wall']=self.now
                self.touch(uid,target)
            else:
                entry = next((w for w in wall if w['id']==body.get('id')),None)
                if not entry or (viewer not in (entry['author'],target) and not self.B.is_admin(uid)):
                    raise RuleError('Нельзя удалить эту запись.')
                wall.remove(entry)
            return target
        post = self.post(str(body.get('id','')))
        target = post['author']
        if action == 'like':
            enabled = body.get('enabled')
            if not isinstance(enabled,bool): raise RuleError('Укажи состояние лайка.')
            if enabled and viewer not in post['likes']:
                post['likes'].append(viewer)
                self.touch(uid,target)
            elif not enabled and viewer in post['likes']: post['likes'].remove(viewer)
        elif action == 'comment':
            content = text(body.get('text'),1000)
            if len(post['comments']) >= 100: raise RuleError('В этом обсуждении уже 100 комментариев.')
            parent = str(body.get('reply_to') or '')
            if parent and not any(c['id']==parent for c in post['comments']): raise RuleError('Комментарий для ответа не найден.')
            activity = self.throttle(uid,'comment',5)
            post['comments'].append({'id':uuid.uuid4().hex[:12],'author':viewer,'text':content,'created':self.now,'reply_to':parent})
            activity['comment']=self.now
            self.touch(uid,target)
            if parent:
                self.touch(uid,next(c['author'] for c in post['comments'] if c['id']==parent))
        elif action == 'delete':
            if target != viewer and not self.B.is_admin(uid): raise RuleError('Можно удалить только свой пост.')
            self.data['posts'].remove(post)
        else: raise RuleError('Неизвестное действие Kumreddit.')
        return target

    def publish_generated(self, payload, slot, source):
        title = text(payload.get('title'),120)
        content = text(payload.get('text'),2000)
        comments = payload.get('comments')
        if not isinstance(comments,list) or not 2 <= len(comments) <= 5:
            raise RuleError('Нужно от двух до пяти ответов персонажей.')
        comments = [text(c,1000) for c in comments]
        self.seed()
        authors = RNG.sample(list(self.data['virtual']),len(comments)+1)
        self.data['posts'].append({'id':uuid.uuid4().hex[:12],'author':authors[0],'title':title,'text':content,
            'created':self.now,'generated':True,'source':source,'likes':[],
            'comments':[{'id':uuid.uuid4().hex[:12],'author':key,'text':reply,'created':self.now,'reply_to':''} for key,reply in zip(authors[1:],comments)]})
        self.data['last_hour']=slot
        self.trim()


async def generate_hour(B):
    """One shared thread per UTC hour, with an authored fallback on provider failure."""
    game = Kumreddit(B)
    slot = int(game.now//3600)
    if game.data.get('last_hour',-1) >= slot or GEN_LOCK.locked(): return False
    async with GEN_LOCK:
        if game.data.get('last_hour',-1) >= slot: return False
        title, content, replies = RNG.choice(TOPICS)
        count = RNG.randint(2,5)
        payload = {'title':title,'text':content,'comments':RNG.sample(replies + ['Пойду почитаю, что район думает.', 'Такие истории надо в газету района.'],count)}
        source = 'scenario'
        models = getattr(B,'ACTIVE_MODELS',[])
        model = getattr(B,'LAST_WORKING_MODEL',None) or (models[0] if models else None)
        if model and getattr(B,'GEMINI_API_KEY',''):
            try:
                prompt = ('Напиши вымышленную ветку русскоязычного игрового форума Kumreddit. Тема: '+title+
                    '. Разговорные живые реплики: урлоп, усталость после работы, жизнь района, питомцы, машины, бригады или кебабная. '
                    'Напасы и хапать — вымышленные игровые механики: не давай инструкций по реальным наркотикам. '
                    'Не выдумывай новые правила наград. Без настоящих имён игроков, персональных данных и рекламы. '
                    'Верни только JSON: {"title":"заголовок до 120 символов","text":"пост до 2000 символов","comments":["ответ"]}. '
                    f'Нужно {count} разных коротких ответов, до 1000 символов каждый; отвечающие могут соглашаться, спорить и шутить.')
                response = await asyncio.wait_for(B.ai_client.aio.models.generate_content(model=model,contents=prompt,
                    config=B.genai_types.GenerateContentConfig(temperature=1.0,response_mime_type='application/json',max_output_tokens=2300)),timeout=25)
                generated = json.loads(response.text or '')
                if not isinstance(generated,dict): raise RuleError('Некорректная тема.')
                # Validate before changing any shared state.
                text(generated.get('title'),120);text(generated.get('text'),2000)
                cs = generated.get('comments')
                if not isinstance(cs,list) or not 2<=len(cs)<=5: raise RuleError('Некорректные ответы.')
                for c in cs: text(c,1000)
                payload,source = generated,'ai'
            except asyncio.CancelledError: raise
            except Exception:
                pass  # The feed remains usable when the model quota or network is unavailable.
        # Memory may have been restored by an admin while awaiting the provider.
        game = Kumreddit(B)
        if game.data.get('last_hour',-1) >= slot: return False
        game.publish_generated(payload,slot,source)
        await B.save_memory_to_storage(reason='Kumreddit: тема часа')
        return True


async def kumreddit_loop(B):
    while True:
        try:
            await generate_hour(B)
        except asyncio.CancelledError: raise
        except Exception:
            print('[Kumreddit] Не удалось сохранить тему; повтор при следующей проверке.')
        await asyncio.sleep(30)
