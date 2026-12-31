"""Server-authoritative game engine; callers serialize mutations under the server lock."""
import copy
import re
import secrets
import time
import unicodedata

COLORS = ['#52d9bf','#ffb45c','#8d9eff','#f27d9f','#e5dd72','#77bbff','#d89bff','#99d879']
AVATARS = ['◆','▲','●','✦','■','⬡','✳','◈']
MAX_PLAYERS = 20

class GameError(ValueError):
    pass

def need(ok, message):
    if not ok:
        raise GameError(message)

def string(value, label, maxlen=2000):
    need(isinstance(value, str) and 0 < len(value.strip()) <= maxlen, f'Проверьте поле «{label}».')
    return value.strip()

def integer(value, label, low, high):
    need(type(value) is int and low <= value <= high, f'Некорректное значение: {label}.')
    return value

def normalize_answer(value):
    value=unicodedata.normalize('NFKC',value).casefold().replace('ё','е').replace('́','')
    # Ignore punctuation and spacing, but keep whole words. Never accept substrings.
    return ' '.join(re.findall(r'[^\W_]+',value,flags=re.UNICODE))

def aliases_of(raw):
    aliases=raw.get('aliases',[])
    need(isinstance(aliases,list) and len(aliases)<=40,'Допустимо не более 40 вариантов ответа.')
    return [string(a,'вариант ответа',500) for a in aliases]

def answer_matches(value,question):
    normalized=normalize_answer(value)
    if not normalized:return False
    answer=question['answer']
    variants=[answer,*question.get('aliases',[])]
    # Parenthetical alternatives are common in existing packs.
    if '(' in answer and answer.rstrip().endswith(')'):
        main,inside=answer.split('(',1)
        variants.extend([main,*inside.rsplit(')',1)[0].split(',')])
    return normalized in {normalize_answer(v) for v in variants}

def clean_pack(raw):
    need(isinstance(raw, dict), 'Пакет должен быть JSON-объектом.')
    title = string(raw.get('title'), 'название', 80)
    rounds = raw.get('rounds')
    need(isinstance(rounds, list) and 1 <= len(rounds) <= 8, 'Нужно от 1 до 8 раундов.')
    result = {'title': title, 'rounds': []}
    for r in rounds:
        need(isinstance(r, dict), 'Некорректный раунд.')
        cats = r.get('categories')
        need(isinstance(cats, list) and 1 <= len(cats) <= 8, 'Нужно от 1 до 8 тем в раунде.')
        new = {'name': string(r.get('name'), 'раунд', 60), 'categories': []}
        for c in cats:
            need(isinstance(c, dict), 'Некорректная тема.')
            qs = c.get('questions')
            need(isinstance(qs, list) and 1 <= len(qs) <= 6, 'Нужно от 1 до 6 вопросов в теме.')
            questions = []
            values = set()
            for q in qs:
                need(isinstance(q, dict), 'Некорректный вопрос.')
                value = integer(q.get('value'), 'цена вопроса', 1, 100000)
                need(value not in values, 'Цены вопросов в одной теме должны отличаться.')
                values.add(value)
                item = {'value': value, 'text': string(q.get('text'), 'вопрос'), 'answer': string(q.get('answer'), 'ответ')}
                note = q.get('note', '')
                if note: item['note'] = string(note, 'комментарий', 1000)
                kind = q.get('kind', 'normal')
                need(kind in ('normal', 'auction'), 'Неизвестный тип вопроса.')
                item['kind'] = kind
                item['aliases'] = aliases_of(q)
                media = q.get('media')
                if media:
                    need(isinstance(media, dict) and media.get('type') in ('image','video','audio'), 'Некорректное медиа.')
                    src = string(media.get('src'), 'путь к медиа', 400)
                    need(re.fullmatch(r'/media/[^?#\\]+', src) and '..' not in src.split('/'), 'Медиа должно лежать в папке media/.')
                    item['media'] = {'type': media['type'], 'src': src}
                questions.append(item)
            new['categories'].append({'name': string(c.get('name'), 'тема', 70), 'questions':questions})
        result['rounds'].append(new)
    final = raw.get('final')
    if final:
        need(isinstance(final, dict), 'Некорректный финал.')
        result['final'] = {key: string(final.get(key), key, 100 if key == 'category' else 2000) for key in ('category','text','answer')}
        result['final']['aliases'] = aliases_of(final)
    return result

class Room:
    def __init__(self, code, pack, screen_managed=False, automatic=False, presets=None, preset_id=None):
        self.code = code
        self.automatic = automatic
        screen_managed = screen_managed or automatic
        self.screen = secrets.token_urlsafe(24) if screen_managed else None
        self.host = None if screen_managed else secrets.token_urlsafe(24)
        self.host_name = None
        self.host_requests = {}
        self.presets = {key:clean_pack(value) for key,value in (presets or {}).items()}
        self.preset_id = preset_id if preset_id in self.presets else None
        self.played_presets = set()
        self.pack = copy.deepcopy(self.presets[self.preset_id]) if self.preset_id else clean_pack(pack)
        self.players = {}
        self.phase = 'lobby'
        self.rev = 0
        self.turn = 0
        self.round = 0
        self.used = set()
        self.current = None
        self.selector = None
        self.responder = None
        self.blocked = set()
        self.deadline = None
        self.duration = None
        self.paused_remaining = None
        self.attempts = []
        self.last = None
        self.final_bets = {}
        self.final_answers = {}
        self.final_judgments = {}
        self.auction_bids = {}
        self.auction_winner = None
        self.auction_value = None
        self.settings = {'buzzSeconds': 20, 'answerSeconds': 25}
    def touch(self):
        self.rev += 1
    def transition(self, phase, seconds=None):
        self.phase = phase
        self.turn += 1
        self.paused_remaining = None
        if self.automatic and seconds is None:
            seconds = {'board':25,'auction':20,'reading':5,'checking':15,'reveal':12,'round_end':10,'final_bet':25,'final_answer':40,'final_review':20}.get(phase)
            if phase=='reading' and self.question():
                seconds=max(4,min(12,3+len(self.question()['text'])//35))
                if self.question().get('media'): seconds=max(seconds,10)
        self.duration = seconds
        self.deadline = time.time() + seconds if seconds else None
        self.touch()
    def role(self, token):
        if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_-]+',token): return 'tv',None
        if self.host and secrets.compare_digest(token, self.host): return 'host', None
        if self.screen and secrets.compare_digest(token, self.screen): return 'screen', None
        for request in self.host_requests.values():
            if secrets.compare_digest(token, request['token']): return 'claimant', None
        for pid, p in self.players.items():
            if token and secrets.compare_digest(token, p['token']): return 'player', pid
        return 'tv', None
    def request_host(self, name):
        need(not self.automatic,'В этой комнате все участвуют в игре, ведущий не нужен.')
        need(self.screen is not None, 'Эта комната создана ведущим. Присоединитесь как игрок.')
        need(self.host is None and self.phase == 'lobby', 'Ведущий уже назначен или игра началась.')
        need(len(self.host_requests) < 10, 'Слишком много запросов. Попросите удалить лишние на ТВ.')
        name = string(name, 'имя ведущего', 24)
        rid = secrets.token_hex(5)
        token = secrets.token_urlsafe(24)
        self.host_requests[rid] = {'id': rid, 'name': name, 'token': token}
        self.touch()
        return {'room': self.code, 'token': token}

    def screen_action(self, data):
        if self.automatic:
            self.automatic_screen_action(data)
            return
        cmd = data.get('action')
        need(self.phase == 'lobby', 'Настройка ведущего доступна в лобби.')
        if cmd in ('approve_host','reject_host'):
            rid = data.get('request')
            need(isinstance(rid, str) and rid in self.host_requests, 'Запрос уже обработан.')
            request = self.host_requests.pop(rid)
            if cmd == 'approve_host':
                need(self.host is None, 'Ведущий уже назначен.')
                self.host = request['token']
                self.host_name = request['name']
                self.host_requests.clear()
        elif cmd == 'release_host':
            need(self.host is not None, 'Ведущий не назначен.')
            self.host = None
            self.host_name = None
            self.host_requests.clear()
        else:
            raise GameError('С экрана можно только назначать ведущего.')
        self.touch()

    def select_preset(self, key):
        need(self.phase=='lobby','Набор можно сменить только до начала игры.')
        need(isinstance(key,str) and key in self.presets,'Набор не найден.')
        self.preset_id=key
        self.pack=copy.deepcopy(self.presets[key])
        self.touch()

    def next_preset(self):
        if not self.presets:return
        available=[key for key in self.presets if key not in self.played_presets and key!=self.preset_id]
        if not available:
            self.played_presets.clear()
            available=[key for key in self.presets if key!=self.preset_id] or list(self.presets)
        self.select_preset(secrets.choice(available))

    def start_game(self):
        need(self.phase=='lobby' and bool(self.players),'Нужен хотя бы один игрок.')
        self.selector = next(iter(self.players))
        if self.preset_id:self.played_presets.add(self.preset_id)
        self.attempts.clear()
        self.transition('board')

    def open_question(self):
        if self.auction_winner:
            self.responder=self.auction_winner
            self.transition('answering',self.settings['answerSeconds'])
        else:self.transition('buzz',self.settings['buzzSeconds'])

    def close_auction(self):
        bids=[(pid,value) for pid,value in self.auction_bids.items() if value>0]
        if bids:self.auction_winner,self.auction_value=max(bids,key=lambda x:x[1])
        else:self.auction_winner,self.auction_value=self.selector or next(iter(self.players)),self.question()['value']
        self.transition('reading')

    def continue_question(self):
        cats=self.pack['rounds'][self.round]['categories']
        self.current=None
        self.last=None
        self.attempts.clear()
        self.transition('round_end' if len(self.used)==sum(len(c['questions']) for c in cats) else 'board')

    def next_round(self):
        if self.round+1<len(self.pack['rounds']):
            self.round+=1
            self.used.clear()
            self.selector=min(self.players,key=lambda p:self.players[p]['score'])
            self.transition('board')
        elif self.pack.get('final'):self.transition('final_bet')
        else:self.transition('finished')

    def open_final(self):
        for pid in self.players:self.final_bets.setdefault(pid,0)
        self.transition('final_answer')

    def open_automatic_final_review(self):
        for pid in self.players:
            if pid not in self.final_answers:
                self.final_answers[pid]=''
                self.final_judgments[pid]=False
        self.transition('final_review')
        if len(self.final_judgments)==len(self.players):
            self.finish_automatic_final()

    def finish_automatic_final(self):
        for pid in self.players:
            correct=self.final_judgments.setdefault(pid,False)
            self.players[pid]['score']+=self.final_bets[pid]*(1 if correct else -1)
        self.transition('finished')

    def reset_game(self):
        for p in self.players.values():p['score']=0
        self.round=0;self.used.clear();self.current=None;self.selector=None;self.responder=None
        self.blocked.clear();self.last=None;self.attempts.clear()
        self.final_bets.clear();self.final_answers.clear();self.final_judgments.clear()
        self.auction_bids.clear();self.auction_winner=None;self.auction_value=None
        self.transition('lobby')
        if self.preset_id:self.next_preset()

    def automatic_screen_action(self,data):
        cmd=data.get('action')
        if cmd not in ('settings','pack','kick'):
            need(data.get('turn')==self.turn,'Состояние уже изменилось. Повторите действие.')
        if cmd=='start':self.start_game()
        elif cmd=='reset':
            need(self.phase=='finished','Новая партия доступна после завершения игры.')
            self.reset_game()
        elif cmd=='pack':
            need(self.phase=='lobby','Пакет можно изменить до начала игры.')
            self.pack=clean_pack(data.get('pack'));self.preset_id=None;self.touch()
        elif cmd=='preset':
            self.select_preset(data.get('preset'))
        elif cmd=='random_preset':
            need(self.phase=='lobby','Набор можно сменить только до начала игры.')
            self.next_preset()
        elif cmd=='settings':
            need(self.phase=='lobby','Настройки доступны до начала игры.')
            self.settings={'buzzSeconds':integer(data.get('buzzSeconds'),'время кнопки',5,120),'answerSeconds':integer(data.get('answerSeconds'),'время ответа',5,120)}
            self.touch()
        elif cmd=='kick':
            pid=data.get('player')
            need(self.phase=='lobby' and isinstance(pid,str) and pid in self.players,'Удалить игрока можно только в лобби.')
            del self.players[pid];self.touch()
        elif cmd=='pause':
            need(self.deadline is not None and self.paused_remaining is None,'Сейчас нечего приостанавливать.')
            self.paused_remaining=max(.1,self.deadline-time.time())
            self.deadline=None;self.touch()
        elif cmd=='resume':
            need(self.paused_remaining is not None,'Игра не на паузе.')
            self.deadline=time.time()+self.paused_remaining;self.paused_remaining=None;self.touch()
        elif cmd=='continue':
            need(self.phase=='reveal','Сначала завершите вопрос.')
            self.continue_question()
        else:raise GameError('Это действие недоступно в автоматической игре.')

    def join(self, name, avatar=None):
        need(self.phase == 'lobby', 'Игра уже началась. Дождитесь новой партии.')
        need(len(self.players) < MAX_PLAYERS, 'В комнате уже 20 участников.')
        name = string(name, 'имя', 24)
        need(not any(p['name'].casefold() == name.casefold() for p in self.players.values()), 'Такое имя уже занято.')
        if avatar not in AVATARS: avatar = AVATARS[len(self.players)%len(AVATARS)]
        pid = secrets.token_hex(5)
        token = secrets.token_urlsafe(24)
        self.players[pid] = {'id':pid,'name':name,'score':0,'avatar':avatar,'color':COLORS[len(self.players)%len(COLORS)],'token':token}
        self.touch()
        return {'token':token,'id':pid,'room':self.code}
    def question(self):
        if self.current is None: return None
        c, q = self.current
        return self.pack['rounds'][self.round]['categories'][c]['questions'][q]
    def choose(self, c, q):
        need(self.phase == 'board', 'Сейчас нельзя выбирать вопрос.')
        cats = self.pack['rounds'][self.round]['categories']
        need(type(c) is int and type(q) is int and 0 <= c < len(cats) and 0 <= q < len(cats[c]['questions']), 'Вопрос не найден.')
        need((c,q) not in self.used, 'Вопрос уже сыгран.')
        self.current = (c,q)
        self.responder = None
        self.blocked.clear()
        self.attempts.clear()
        self.last = None
        self.auction_bids.clear()
        self.auction_winner = self.auction_value = None
        self.transition('auction' if self.question()['kind'] == 'auction' else 'reading')
    def worth(self):
        return self.auction_value if self.auction_value is not None else self.question()['value']
    def reveal(self, reason):
        self.used.add(self.current)
        self.responder = None
        self.last = self.last or {'message':reason}
        self.transition('reveal')
    def judge(self, correct, submitted=None, timed_out=False):
        need(self.phase in ('answering','checking') and self.responder in self.players, 'Никто не отвечает.')
        pid = self.responder
        delta = self.worth() if correct else -self.worth()
        self.players[pid]['score'] += delta
        self.last = {'player':pid,'delta':delta,'message':'Верно!' if correct else 'Время вышло' if timed_out else 'Неверно'}
        if self.automatic:self.attempts.append({'player':pid,'correct':correct,'delta':delta,'timedOut':timed_out})
        self.responder = None
        if correct:
            self.selector = pid
            self.reveal('Верный ответ')
        else:
            self.blocked.add(pid)
            if self.auction_winner or not any(p not in self.blocked for p in self.players):
                self.reveal('Ответ не засчитан')
            else: self.transition('buzz', self.settings['buzzSeconds'])
    def tick(self):
        if self.deadline is None or time.time()<self.deadline:return
        if not self.automatic:
            if self.phase=='buzz':self.reveal('Время вышло')
            return
        if self.phase=='board':
            cats=self.pack['rounds'][self.round]['categories']
            remaining=[(ci,qi) for ci,c in enumerate(cats) for qi in range(len(c['questions'])) if (ci,qi) not in self.used]
            if remaining:self.choose(*secrets.choice(remaining))
        elif self.phase=='auction':self.close_auction()
        elif self.phase=='reading':self.open_question()
        elif self.phase=='buzz':self.reveal('Время вышло')
        elif self.phase=='answering':self.transition('checking')
        elif self.phase=='checking':self.judge(False,timed_out=True)
        elif self.phase=='reveal':self.continue_question()
        elif self.phase=='round_end':self.next_round()
        elif self.phase=='final_bet':self.open_final()
        elif self.phase=='final_answer':self.open_automatic_final_review()
        elif self.phase=='final_review':self.finish_automatic_final()
    def public_players(self):
        return [{k:v for k,v in p.items() if k != 'token'} for p in self.players.values()]
    def snapshot(self, token=''):
        self.tick()
        role, pid = self.role(token)
        cats = self.pack['rounds'][self.round]['categories']
        board = [{'name':c['name'],'questions':[{'value':q['value'],'used':(i,j) in self.used} for j,q in enumerate(c['questions'])]} for i,c in enumerate(cats)]
        s = {'room':self.code,'role':role,'me':pid,'phase':self.phase,'rev':self.rev,'turn':self.turn,'serverTime':time.time(),
             'deadline':self.deadline,'duration':self.duration,'paused':self.paused_remaining is not None,'automatic':self.automatic,'title':self.pack['title'],'roundName':self.pack['rounds'][self.round]['name'],
             'round':self.round+1,'roundCount':len(self.pack['rounds']),'players':self.public_players(),'board':board,
             'selector':self.selector,'responder':self.responder,'blocked':list(self.blocked),'last':self.last,'settings':self.settings,
             'current':list(self.current) if self.current is not None else None,'hasFinal':bool(self.pack.get('final')),
             'screenManaged':self.screen is not None,'hostReady':self.host is not None,'hostName':self.host_name}
        if role == 'screen' and not self.automatic:
            s['hostRequests'] = [{'id':r['id'],'name':r['name']} for r in self.host_requests.values()]
        q = self.question()
        if q:
            s['question'] = {'value':self.worth(),'category':cats[self.current[0]]['name'],'kind':q['kind']}
            if self.phase != 'auction' or role == 'host':
                s['question']['text'] = q['text']
                if 'media' in q: s['question']['media'] = q['media']
            if role == 'host' or self.phase == 'reveal' or (self.automatic and self.phase=='checking' and role=='player' and pid==self.responder):
                s['question']['answer'] = q['answer']
                s['question']['note'] = q.get('note','')
                if self.automatic:s['question']['aliases']=q.get('aliases',[])
        if self.phase=='reveal' and self.automatic:s['attempts']=copy.deepcopy(self.attempts)
        if self.phase == 'auction':
            s['auction'] = {'submitted':list(self.auction_bids), 'mine':self.auction_bids.get(pid), 'min':q['value'],
                            'max':max(q['value'],self.players[pid]['score']) if pid else q['value']}
            if role == 'host': s['auction']['bids'] = self.auction_bids.copy()
        if self.auction_winner: s['auctionWinner'] = self.auction_winner
        if self.phase.startswith('final_') or self.phase == 'finished':
            f = self.pack.get('final')
            if f:
                final = {'category':f['category'],'betSubmitted':list(self.final_bets),'answerSubmitted':list(self.final_answers),
                         'myBet':self.final_bets.get(pid),'myAnswer':self.final_answers.get(pid),
                         'maxBet':max(0,self.players[pid]['score']) if pid and pid not in self.final_bets else None}
                if self.phase != 'final_bet' or role == 'host': final['text'] = f['text']
                if self.automatic:
                    final['judged']=list(self.final_judgments)
                    final['myJudgment']=self.final_judgments.get(pid)
                    if self.phase=='final_review':
                        final['answer']=f['answer']
                        final['aliases']=f.get('aliases',[])
                if role == 'host' or self.phase == 'finished':
                    final.update(answer=f['answer'],bets=self.final_bets.copy(),answers=self.final_answers.copy(),judgments=self.final_judgments.copy())
                s['final'] = final
        if role == 'host' or (self.automatic and role=='screen' and self.phase=='lobby'):
            s['pack'] = copy.deepcopy(self.pack)
        if self.automatic and role=='screen' and self.phase=='lobby':
            s['presetId']=self.preset_id
            s['presetOptions']=[{'id':key,'title':value['title'],'played':key in self.played_presets} for key,value in self.presets.items()]
        return s
    def action(self, token, data):
        self.tick()
        role, pid = self.role(token)
        if role == 'screen':
            self.screen_action(data)
            return
        if role == 'claimant' and data.get('action') == 'cancel_host':
            rid = next(rid for rid,r in self.host_requests.items() if secrets.compare_digest(token,r['token']))
            del self.host_requests[rid]
            self.touch()
            return
        need(role in ('host','player'),'Нет прав на управление.')
        cmd = data.get('action')
        if self.automatic:need(self.paused_remaining is None,'Игра на паузе.')
        if cmd not in ('settings','pack','adjust','kick'):
            need(data.get('turn') == self.turn,'Состояние уже изменилось. Повторите действие.')
        if cmd == 'choose':
            need(role == 'host' or self.selector == pid,'Сейчас вопрос выбирает другой игрок.')
            self.choose(data.get('category'), data.get('question'))
        elif cmd == 'buzz':
            need(role == 'player' and self.phase == 'buzz' and pid not in self.blocked,'Кнопка сейчас недоступна.')
            self.responder = pid
            self.transition('answering', self.settings['answerSeconds'])
        elif cmd == 'show_answer':
            need(self.automatic and role=='player' and self.phase=='answering' and pid==self.responder,'Сейчас отвечает другой игрок.')
            self.transition('checking')
        elif cmd == 'self_judge':
            need(self.automatic and role=='player' and self.phase=='checking' and pid==self.responder,'Сейчас проверяет ответ другой игрок.')
            need(type(data.get('correct')) is bool,'Выберите верно или неверно.')
            self.judge(data['correct'])
        elif cmd == 'bid':
            need(role == 'player' and self.phase == 'auction' and pid not in self.auction_bids,'Ставка недоступна.')
            value = data.get('value')
            minimum = self.question()['value']
            integer(value,'ставка',0,max(minimum,self.players[pid]['score']))
            need(value == 0 or value >= minimum,'Ставка ниже номинала.')
            self.auction_bids[pid] = value
            if self.automatic and len(self.auction_bids)==len(self.players):self.close_auction()
            else:self.touch()
        elif cmd == 'final_bet':
            need(role == 'player' and self.phase == 'final_bet' and pid not in self.final_bets,'Ставка уже принята или недоступна.')
            self.final_bets[pid] = integer(data.get('value'),'ставка',0,max(0,self.players[pid]['score']))
            if self.automatic and len(self.final_bets)==len(self.players):self.open_final()
            else:self.touch()
        elif cmd == 'final_answer':
            need(role == 'player' and self.phase == 'final_answer' and pid not in self.final_answers,'Ответ уже принят или недоступен.')
            if self.automatic:
                self.final_answers[pid]='Готов'
                if len(self.final_answers)==len(self.players):self.open_automatic_final_review()
                else:self.touch()
            else:
                value = data.get('value')
                need(isinstance(value,str) and len(value)<=500,'Ответ слишком длинный.')
                self.final_answers[pid] = value.strip()
                self.touch()
        elif cmd=='final_self_judge':
            need(self.automatic and role=='player' and self.phase=='final_review' and bool(self.final_answers.get(pid)) and pid not in self.final_judgments,'Ответ уже проверен или не был дан.')
            need(type(data.get('correct')) is bool,'Выберите верно или неверно.')
            self.final_judgments[pid]=data['correct']
            if len(self.final_judgments)==len(self.players):self.finish_automatic_final()
            else:self.touch()
        else:
            need(role == 'host','Действие доступно только ведущему.')
            if cmd == 'start':
                need(self.phase == 'lobby' and bool(self.players),'Нужен хотя бы один игрок.')
                self.selector = next(iter(self.players))
                self.transition('board')
            elif cmd == 'open':
                need(self.phase == 'reading','Вопрос ещё не выбран.')
                if self.auction_winner:
                    self.responder = self.auction_winner
                    self.transition('answering',self.settings['answerSeconds'])
                else: self.transition('buzz', self.settings['buzzSeconds'])
            elif cmd == 'correct': self.judge(True)
            elif cmd == 'wrong': self.judge(False)
            elif cmd == 'skip':
                need(self.phase in ('reading','buzz','answering','auction'),'Вопрос уже закрыт.')
                self.reveal('Вопрос пропущен')
            elif cmd == 'close_auction':
                need(self.phase == 'auction','Нет активного аукциона.')
                bids = [(p,v) for p,v in self.auction_bids.items() if v>0]
                if bids:
                    # Equal bids: first confirmed by the server wins.
                    self.auction_winner,self.auction_value = max(bids,key=lambda x:x[1])
                else:
                    self.auction_winner = self.selector or next(iter(self.players))
                    self.auction_value = self.question()['value']
                self.transition('reading')
            elif cmd == 'continue':
                need(self.phase == 'reveal','Сначала завершите вопрос.')
                cats = self.pack['rounds'][self.round]['categories']
                self.current = None
                self.last = None
                if len(self.used) == sum(len(c['questions']) for c in cats):
                    self.transition('round_end')
                else: self.transition('board')
            elif cmd == 'next_round':
                need(self.phase == 'round_end','Раунд не закончен.')
                if self.round + 1 < len(self.pack['rounds']):
                    self.round += 1
                    self.used.clear()
                    self.selector = min(self.players,key=lambda p:self.players[p]['score'])
                    self.transition('board')
                elif self.pack.get('final'): self.transition('final_bet')
                else: self.transition('finished')
            elif cmd == 'open_final':
                need(self.phase == 'final_bet','Сейчас нет ставок финала.')
                for p in self.players: self.final_bets.setdefault(p,0)
                self.transition('final_answer')
            elif cmd == 'review_final':
                need(self.phase == 'final_answer','Финальный вопрос не открыт.')
                for p in self.players: self.final_answers.setdefault(p,'')
                self.transition('final_review')
            elif cmd == 'judge_final':
                need(self.phase == 'final_review','Нет ответов для проверки.')
                p = data.get('player')
                need(p in self.players and p not in self.final_judgments,'Ответ уже проверен.')
                correct = data.get('correct')
                need(type(correct) is bool,'Выберите результат.')
                self.final_judgments[p] = correct
                self.players[p]['score'] += self.final_bets[p]*(1 if correct else -1)
                self.touch()
            elif cmd == 'finish':
                need(self.phase == 'final_review' and len(self.final_judgments)==len(self.players),'Проверьте все ответы.')
                self.transition('finished')
            elif cmd == 'adjust':
                p = data.get('player')
                need(p in self.players,'Игрок не найден.')
                self.players[p]['score'] += integer(data.get('delta'),'изменение счёта',-100000,100000)
                self.touch()
            elif cmd == 'selector':
                need(self.phase == 'board' and data.get('player') in self.players,'Выбор игрока недоступен.')
                self.selector = data['player']; self.touch()
            elif cmd == 'kick':
                need(self.phase == 'lobby' and data.get('player') in self.players,'Удалить игрока можно только в лобби.')
                del self.players[data['player']]; self.touch()
            elif cmd == 'settings':
                need(self.phase == 'lobby','Настройки доступны до начала игры.')
                self.settings = {'buzzSeconds':integer(data.get('buzzSeconds'),'время кнопки',5,120),
                                 'answerSeconds':integer(data.get('answerSeconds'),'время ответа',5,120)}
                self.touch()
            elif cmd == 'pack':
                need(self.phase == 'lobby','Пакет можно изменить до начала игры.')
                self.pack = clean_pack(data.get('pack')); self.touch()
            elif cmd == 'reset':
                need(self.phase == 'finished','Новая партия доступна после завершения игры.')
                for p in self.players.values(): p['score']=0
                self.round=0; self.used.clear(); self.current=None; self.selector=None; self.responder=None
                self.blocked.clear(); self.last=None; self.final_bets.clear(); self.final_answers.clear(); self.final_judgments.clear()
                self.auction_bids.clear(); self.auction_winner=None; self.auction_value=None
                self.transition('lobby')
            else: raise GameError('Неизвестное действие.')
