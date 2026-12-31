import concurrent.futures
import json
import threading
import time
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from game import GameError, Room, clean_pack
from qr import matrix
from server import Handler, Server, ROOMS, LOCK

PACK={'title':'Тест','rounds':[{'name':'Раунд','categories':[{'name':'Тема','questions':[
    {'value':100,'text':'Первый вопрос','answer':'Секрет'},
    {'value':200,'text':'Второй вопрос','answer':'Второй ответ','kind':'auction'}
]}]}], 'final':{'category':'Финал','text':'Финальный вопрос','answer':'Финальный ответ'}}

class GameTest(unittest.TestCase):
    def setUp(self):
        self.r=Room('ABCDE',PACK)
        self.a=self.r.join('Артём')
        self.b=self.r.join('Лера')
        self.host=self.r.host
    def action(self,token,cmd,**kwargs): self.r.action(token,{'turn':self.r.turn,'action':cmd,**kwargs})
    def test_complete_match(self):
        self.action(self.host,'start')
        with self.assertRaises(GameError): self.action(self.b['token'],'choose',category=0,question=0)
        self.action(self.a['token'],'choose',category=0,question=0)
        self.assertNotIn('answer',self.r.snapshot()['question'])
        self.assertNotIn('pack',self.r.snapshot(self.a['token']))
        self.action(self.host,'open')
        oldturn=self.r.turn
        self.action(self.a['token'],'buzz')
        with self.assertRaises(GameError): self.r.action(self.b['token'],{'action':'buzz','turn':oldturn})
        self.action(self.host,'wrong')
        self.assertEqual(self.r.players[self.a['id']]['score'],-100)
        with self.assertRaises(GameError): self.action(self.a['token'],'buzz')
        self.action(self.b['token'],'buzz')
        self.action(self.host,'correct')
        self.assertEqual(self.r.snapshot()['question']['answer'],'Секрет')
        self.assertEqual(self.r.selector,self.b['id'])
        self.action(self.host,'continue')
        self.action(self.b['token'],'choose',category=0,question=1)
        self.assertNotIn('text',self.r.snapshot()['question'])
        self.action(self.a['token'],'bid',value=200)
        self.action(self.b['token'],'bid',value=200)
        self.assertNotIn('bids',self.r.snapshot(self.b['token'])['auction'])
        self.action(self.host,'close_auction')
        self.assertEqual(self.r.auction_winner,self.a['id'])
        self.action(self.host,'open')
        self.assertEqual(self.r.responder,self.a['id'])
        self.action(self.host,'correct')
        self.action(self.host,'continue')
        self.assertEqual(self.r.phase,'round_end')
        self.action(self.host,'next_round')
        self.assertEqual(self.r.phase,'final_bet')
        self.assertNotIn('text',self.r.snapshot()['final'])
        self.action(self.a['token'],'final_bet',value=100)
        self.action(self.b['token'],'final_bet',value=50)
        self.action(self.host,'open_final')
        self.action(self.a['token'],'final_answer',value='Финальный ответ')
        self.action(self.b['token'],'final_answer',value='Нет')
        self.assertNotIn('answers',self.r.snapshot()['final'])
        self.action(self.host,'review_final')
        self.action(self.host,'judge_final',player=self.a['id'],correct=True)
        self.action(self.host,'judge_final',player=self.b['id'],correct=False)
        self.action(self.host,'finish')
        self.assertEqual(self.r.players[self.a['id']]['score'],200)
        self.assertEqual(self.r.players[self.b['id']]['score'],50)
        self.assertEqual(self.r.snapshot()['final']['answer'],'Финальный ответ')
        self.action(self.host,'reset')
        self.assertEqual(self.r.phase,'lobby')
        self.assertTrue(all(p['score']==0 for p in self.r.players.values()))
    def test_timeout_skip_and_validation(self):
        with self.assertRaises(GameError): self.r.join(' артём ')
        with self.assertRaises(GameError): self.action(self.a['token'],'start')
        self.action(self.host,'start')
        self.action(self.host,'choose',category=0,question=0)
        self.action(self.host,'open')
        self.r.deadline=time.time()-1
        self.r.tick()
        self.assertEqual(self.r.phase,'reveal')
        self.action(self.host,'continue')
        with self.assertRaises(GameError): self.action(self.host,'choose',category=0,question=0)
        self.assertEqual(self.r.role('не-токен'),('tv',None))
        with self.assertRaises(GameError): clean_pack({'title':'a','rounds':[]})
    def test_qr_shape(self):
        grid=matrix('http://192.168.0.1:8080/?room=ABCDE')
        self.assertEqual(len(grid),29)
        self.assertTrue(all(len(row)==29 and all(type(v) is bool for v in row) for row in grid))
        with self.assertRaises(ValueError): matrix('x'*54)

class AutoGameTest(unittest.TestCase):
    def setUp(self):
        self.r=Room('ABCDE',PACK,automatic=True)
        self.a=self.r.join('Артём')
        self.b=self.r.join('Лера')
    def act(self,token,cmd,**kwargs):
        self.r.action(token,{'turn':self.r.turn,'action':cmd,**kwargs})
    def expire(self):
        self.assertIsNotNone(self.r.deadline)
        self.r.deadline=time.time()-1
        self.r.tick()
    def test_complete_match_without_host(self):
        r=self.r;a=self.a;b=self.b;screen=r.screen
        self.assertIsNone(r.host)
        with self.assertRaises(GameError):r.request_host('Ведущий')
        self.act(screen,'start')
        self.act(a['token'],'choose',category=0,question=0)
        self.assertNotIn('answer',r.snapshot(screen)['question'])
        self.act(screen,'pause')
        with self.assertRaises(GameError):self.act(a['token'],'buzz')
        self.act(screen,'resume')
        self.expire()
        self.act(a['token'],'buzz')
        with self.assertRaises(GameError):self.act(b['token'],'show_answer')
        with self.assertRaises(GameError):self.act(a['token'],'self_judge',correct=True)
        self.act(a['token'],'show_answer')
        self.assertEqual(r.snapshot(a['token'])['question']['answer'],'Секрет')
        for token in (b['token'],screen,''):
            self.assertNotIn('answer',r.snapshot(token)['question'])
        with self.assertRaises(GameError):self.act(b['token'],'self_judge',correct=True)
        with self.assertRaises(GameError):self.act(a['token'],'self_judge',correct='true')
        self.act(a['token'],'self_judge',correct=False)
        self.assertEqual(r.players[a['id']]['score'],-100)
        self.assertNotIn('answer',r.snapshot(b['token'])['question'])
        self.assertNotIn('attempts',r.snapshot())
        self.act(b['token'],'buzz')
        self.act(b['token'],'show_answer')
        self.act(b['token'],'self_judge',correct=True)
        self.assertEqual(r.phase,'reveal')
        self.assertEqual(r.players[b['id']]['score'],100)
        self.assertTrue(r.attempts[1]['correct'])
        with self.assertRaises(GameError):self.act(b['token'],'self_judge',correct=True)
        self.expire()
        self.act(b['token'],'choose',category=0,question=1)
        self.act(a['token'],'bid',value=0)
        self.act(b['token'],'bid',value=200)
        self.assertEqual(r.phase,'reading')
        self.expire()
        self.act(b['token'],'show_answer')
        self.act(b['token'],'self_judge',correct=True)
        self.expire()
        self.expire()
        self.assertEqual(r.phase,'final_bet')
        self.act(a['token'],'final_bet',value=0)
        self.act(b['token'],'final_bet',value=100)
        self.assertEqual(r.phase,'final_answer')
        self.act(a['token'],'final_answer')
        self.assertNotIn('answer',r.snapshot(a['token'])['final'])
        self.act(b['token'],'final_answer')
        self.assertEqual(r.phase,'final_review')
        self.assertEqual(r.snapshot(a['token'])['final']['answer'],'Финальный ответ')
        self.act(a['token'],'final_self_judge',correct=False)
        with self.assertRaises(GameError):self.act(a['token'],'final_self_judge',correct=True)
        self.act(b['token'],'final_self_judge',correct=True)
        self.assertEqual(r.phase,'finished')
        self.assertEqual(r.players[b['id']]['score'],400)
        self.act(screen,'reset')
        self.assertEqual(r.phase,'lobby')
        self.assertTrue(all(p['score']==0 for p in r.players.values()))
    def test_timeouts(self):
        r=self.r
        self.act(r.screen,'start')
        self.expire()
        if r.phase=='auction':self.expire()
        self.assertEqual(r.phase,'reading')
        self.expire()
        if r.phase=='buzz':
            self.act(self.a['token'],'buzz')
        self.assertEqual(r.phase,'answering')
        self.expire()
        self.assertEqual(r.phase,'checking')
        self.expire()
        if r.phase=='buzz':self.expire()
        self.assertEqual(r.phase,'reveal')
    def test_final_timeouts(self):
        r=self.r
        r.players[self.a['id']]['score']=100
        r.players[self.b['id']]['score']=100
        r.transition('final_bet')
        self.act(self.a['token'],'final_bet',value=40)
        self.act(self.b['token'],'final_bet',value=50)
        self.act(self.a['token'],'final_answer')
        self.expire()
        self.assertEqual(r.phase,'final_review')
        with self.assertRaises(GameError):self.act(self.b['token'],'final_self_judge',correct=True)
        self.expire()
        self.assertEqual(r.phase,'finished')
        self.assertEqual(r.players[self.a['id']]['score'],60)
        self.assertEqual(r.players[self.b['id']]['score'],50)
    def test_aliases(self):
        from game import answer_matches
        self.assertTrue(answer_matches('  ЁЛКА! ',{'answer':'Ель','aliases':['елка']}))
        self.assertFalse(answer_matches('не ель',{'answer':'Ель'}))

class NewYearPackTest(unittest.TestCase):
    def test_all_presets_are_full_and_unique(self):
        from server import NEWYEAR
        self.assertEqual(len(NEWYEAR),3)
        questions=[]
        for pack in NEWYEAR.values():
            cleaned=clean_pack(pack)
            self.assertEqual(len(cleaned['rounds']),2)
            for r in cleaned['rounds']:
                self.assertEqual(len(r['categories']),5)
                for c in r['categories']:
                    self.assertEqual(len(c['questions']),4)
                    questions.extend(q['text'] for q in c['questions'])
            self.assertTrue(cleaned.get('final'))
            questions.append(cleaned['final']['text'])
        self.assertEqual(len(questions),123)
        self.assertEqual(len(set(questions)),123)

    def test_preset_switches_on_replay_and_never_leaks_pack(self):
        from server import NEWYEAR
        r=Room('ABCDE',PACK,automatic=True,presets=NEWYEAR,preset_id='newyear_1')
        p=r.join('Игрок')
        def screen(cmd,**kwargs):
            r.action(r.screen,{'turn':r.turn,'action':cmd,**kwargs})
        self.assertEqual(len(r.snapshot(r.screen)['presetOptions']),3)
        self.assertNotIn('presetOptions',r.snapshot(p['token']))
        self.assertNotIn('pack',r.snapshot(p['token']))
        with self.assertRaises(GameError):
            r.action(p['token'],{'turn':r.turn,'action':'preset','preset':'newyear_2'})
        seen=[]
        for _ in range(3):
            seen.append(r.preset_id)
            screen('start')
            with self.assertRaises(GameError):screen('preset',preset='newyear_2')
            r.transition('finished')
            screen('reset')
            self.assertEqual(r.phase,'lobby')
            self.assertEqual(len(r.players),1)
        self.assertEqual(len(set(seen)),3)
        self.assertNotEqual(seen[-1],r.preset_id)
        screen('preset',preset='newyear_1')
        self.assertEqual(r.preset_id,'newyear_1')
        screen('pack',pack=PACK)
        self.assertIsNone(r.preset_id)

class LanTest(unittest.TestCase):
    def test_physical_adapter_beats_virtual_and_vpn(self):
        from lan import rank_networks
        records=[
            {'ip':'192.168.0.1','label':'vEthernet (Default Switch)'},
            {'ip':'172.23.96.1','label':'WSL'},
            {'ip':'10.8.0.2','label':'WireGuard VPN','gateway':True,'metric':1},
            {'ip':'192.168.0.105','label':'Wi-Fi','physical':True,'gateway':True,'metric':25},
            {'ip':'192.168.137.1','label':'Ethernet','physical':True,'gateway':False},
            {'ip':'127.0.0.1','label':'loopback','physical':True,'gateway':True}
        ]
        result=rank_networks(records,'10.8.0.2')
        self.assertEqual(result[0]['ip'],'192.168.0.105')
        self.assertEqual(result[1]['ip'],'192.168.137.1')
        self.assertNotIn('127.0.0.1',[r['ip'] for r in result])
    def test_firewall_rule_is_restricted_to_game_and_local_subnet(self):
        from lan import firewall_command,firewall_rule_name
        exe=r"C:\Games\Efir's game.exe"
        name=firewall_rule_name(exe,8080)
        cmd=firewall_command(exe,8080,name)
        self.assertIn('-LocalPort 8080 -RemoteAddress LocalSubnet',cmd)
        self.assertIn("-Program 'C:\\Games\\Efir''s game.exe'",cmd)
        self.assertIn('-EdgeTraversalPolicy Block',cmd)
        self.assertNotEqual(name,firewall_rule_name(exe,8081))
        self.assertNotIn('Set-NetFirewallProfile',cmd)

class HttpTest(unittest.TestCase):
    def setUp(self):
        self.server=Server(('127.0.0.1',0),Handler)
        self.server.ips=['127.0.0.1']; self.server.advertise=None
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
        self.base=f'http://127.0.0.1:{self.server.server_port}'
    def tearDown(self):
        self.server.shutdown(); self.server.server_close()
        with LOCK: ROOMS.clear()
    def request(self,path,body=None):
        req=Request(self.base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'} if body is not None else {})
        with urlopen(req,timeout=4) as resp:
            return json.loads(resp.read())
    def test_screen_creates_room_and_pairs_host(self):
        created=self.request('/api/create',{'mode':'tv'})
        code,screen=created['room'],created['token']
        def state(token=''):return self.request('/api/state?room='+code+'&token='+token)
        def command(tok,cmd,**extra):return self.request('/api/action',{'room':code,'token':tok,'action':cmd,'turn':state()['turn'],**extra})
        self.assertEqual(state(screen)['role'],'screen')
        self.assertFalse(state()['hostReady'])
        self.assertNotIn('hostRequests',state())
        self.assertNotIn('pack',state(screen))
        a=self.request('/api/join',{'room':code,'name':'Игрок'})
        candidate=self.request('/api/request-host',{'room':code,'name':'Артём'})
        other=self.request('/api/request-host',{'room':code,'name':'Лера'})
        abandoned=self.request('/api/request-host',{'room':code,'name':'Отмена'})
        self.assertEqual(state(candidate['token'])['role'],'claimant')
        self.assertNotIn('pack',state(candidate['token']))
        command(abandoned['token'],'cancel_host')
        self.assertEqual(state(abandoned['token'])['role'],'tv')
        requests=state(screen)['hostRequests']
        self.assertEqual(len(requests),2)
        self.assertTrue(all('token' not in r for r in requests))
        rid=next(r['id'] for r in requests if r['name']=='Артём')
        with self.assertRaises(HTTPError): command(a['token'],'approve_host',request=rid)
        with self.assertRaises(HTTPError): command(candidate['token'],'start')
        with self.assertRaises(HTTPError): command(screen,'start')
        with urlopen(self.base+'/api/events?room='+code+'&token='+candidate['token'],timeout=5) as stream:
            def event():
                while True:
                    line=stream.readline().decode()
                    if line.startswith('data: '):return json.loads(line[6:])
                    if not line:raise AssertionError('SSE closed')
            self.assertEqual(event()['role'],'claimant')
            command(screen,'approve_host',request=rid)
            promoted=event()
            self.assertEqual(promoted['role'],'host')
            self.assertIn('pack',promoted)
        self.assertTrue(state()['hostReady'])
        self.assertEqual(state()['hostName'],'Артём')
        self.assertNotIn('pack',state(screen))
        self.assertEqual(state(other['token'])['role'],'tv')
        self.assertEqual(len(state()['players']),1)
        with self.assertRaises(HTTPError): self.request('/api/request-host',{'room':code,'name':'Другой'})
        command(screen,'release_host')
        self.assertFalse(state()['hostReady'])
        self.assertEqual(state(candidate['token'])['role'],'tv')
        new_host=self.request('/api/request-host',{'room':code,'name':'Лера'})
        command(screen,'approve_host',request=state(screen)['hostRequests'][0]['id'])
        command(new_host['token'],'start')
        self.assertEqual(state()['phase'],'board')
        command(new_host['token'],'choose',category=0,question=0)
        self.assertNotIn('answer',state(screen)['question'])
        self.assertIn('answer',state(new_host['token'])['question'])
        with self.assertRaises(HTTPError): command(screen,'release_host')

    def test_two_players_and_tv_sse(self):
        created=self.request('/api/create',{})
        code=created['room']; host=created['token']
        a=self.request('/api/join',{'room':code,'name':'Артём'})
        b=self.request('/api/join',{'room':code,'name':'Лера'})
        def state(token=''):return self.request('/api/state?room='+code+'&token='+token)
        def command(tok,cmd,**extra):return self.request('/api/action',{'room':code,'token':tok,'action':cmd,'turn':state()['turn'],**extra})
        self.assertEqual(len(state()['players']),2)
        self.assertNotIn('token',state()['players'][0])
        self.assertNotIn('pack',state())
        with self.assertRaises(HTTPError): self.request('/api/action',{'room':code,'token':'','action':'start','turn':0})
        command(host,'start')
        command(host,'choose',category=0,question=0)
        command(host,'open')
        t=state()['turn']
        # Two simultaneous network requests. Exactly one wins.
        def buzz(p):
            try:return self.request('/api/action',{'room':code,'token':p['token'],'action':'buzz','turn':t})['ok']
            except HTTPError:return False
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            result=list(pool.map(buzz,[a,b]))
        self.assertEqual(sum(result),1)
        tv=state()
        self.assertEqual(tv['phase'],'answering')
        self.assertIn(tv['responder'],[a['id'],b['id']])
        self.assertNotIn('answer',tv['question'])
        # A TV receives a full state, then a later change without polling.
        with urlopen(self.base+'/api/events?room='+code,timeout=5) as stream:
            def event():
                while True:
                    line=stream.readline().decode()
                    if line.startswith('data: '):return json.loads(line[6:])
                    if not line:raise AssertionError('SSE closed')
            first=event()
            self.assertEqual(first['phase'],'answering')
            command(host,'correct')
            second=event()
            self.assertEqual(second['phase'],'reveal')
            self.assertIn('answer',second['question'])
            self.assertEqual(sum(p['score'] for p in second['players']),100)
        # HTML and static paths work, while direct demo answers are not exposed.
        with urlopen(self.base+'/',timeout=4) as resp:self.assertIn(b'/app.js',resp.read())
        with urlopen(self.base+'/api/qr?room='+code,timeout=4) as resp:self.assertIn(b'<svg',resp.read())
        with self.assertRaises(HTTPError): urlopen(self.base+'/packs/demo.json',timeout=4)

if __name__=='__main__': unittest.main()
