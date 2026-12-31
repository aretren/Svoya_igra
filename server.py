"""Run: python server.py. Only Python 3.9+ standard library required."""
import argparse
import json
import mimetypes
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

from game import Room, GameError, need
from qr import svg
from lan import discover_networks, prepare_windows_firewall

BUNDLED=bool(getattr(sys,'frozen',False))
ROOT=Path(__file__).resolve().parent
# Static resources live in the bundle; user-owned media stays beside the executable.
APP_DIR=Path(sys.executable).resolve().parent if BUNDLED else ROOT
MEDIA_DIR=APP_DIR/'media'
DEMO=json.loads((ROOT/'packs/demo.json').read_text(encoding='utf-8'))
NEWYEAR={path.stem:json.loads(path.read_text(encoding='utf-8')) for path in sorted((ROOT/'packs').glob('newyear_*.json'))}
# All built-in variants are bundled in the portable executable.

ROOMS={}
LOCK=threading.Condition(threading.RLock())
MAX_BODY=1024*1024

def local_addresses():
    return [n['ip'] for n in discover_networks()]

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*a): pass # Never log player/host credentials.
    def headers_common(self, content_type, length=None):
        self.send_header('Content-Type',content_type)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if length is not None: self.send_header('Content-Length',str(length))
    def respond(self,status,payload,content_type='application/json; charset=utf-8'):
        if not isinstance(payload,bytes): payload=json.dumps(payload,ensure_ascii=False).encode()
        self.send_response(status); self.headers_common(content_type,len(payload)); self.end_headers(); self.wfile.write(payload)
    def address(self):
        server=self.server
        if server.advertise: return server.advertise
        host=self.headers.get('Host','')
        # Preserve the reachable name/IP typed by a LAN client, but replace loopback.
        if re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]+)?',host) and host.split(':')[0] not in ('localhost','127.0.0.1','0.0.0.0'):
            return 'http://'+host
        return 'http://'+(server.ips[0] if server.ips else '127.0.0.1')+':'+str(server.server_port)
    def do_GET(self):
        u=urlparse(self.path); path=u.path; query=parse_qs(u.query)
        get=lambda name,default='': query.get(name,[default])[0]
        if path=='/api/info':
            networks=getattr(self.server,'networks',[])
            port=self.server.server_port
            return self.respond(200,{'address':self.address(),'addresses':['http://'+x+':'+str(port) for x in self.server.ips],
                'networks':[{'address':'http://'+n['ip']+':'+str(port),'label':n['label'],'physical':n['physical'],'gateway':n['gateway']} for n in networks],
                'firewall':getattr(self.server,'firewall','not_required')})
        if path=='/api/events':
            return self.events(get('room').upper(),get('token'))
        if path=='/api/state':
            with LOCK:
                room=ROOMS.get(get('room').upper())
                if room is None: return self.respond(404,{'error':'Комната не найдена.'})
                data=room.snapshot(get('token'))
            return self.respond(200,data)
        if path=='/api/demo':
            # Packs contain answers; not needed by players and not served directly.
            return self.respond(403,{'error':'Редактор доступен ведущему в его комнате.'})
        if path=='/api/qr':
            room=get('room').upper()
            if not re.fullmatch(r'[A-Z2-9]{5}',room): return self.respond(400,{'error':'Неверный код комнаты'})
            address=get('address') or self.address()
            valid={self.address(),*['http://'+x+':'+str(self.server.server_port) for x in self.server.ips]}
            if address not in valid: return self.respond(400,{'error':'Неизвестный адрес'})
            try: data=svg(address+'/?room='+room).encode()
            except ValueError: return self.respond(404,{'error':'Длинный адрес. Используйте ссылку.'})
            return self.respond(200,data,'image/svg+xml')
        files={'/':ROOT/'static/index.html','/app.js':ROOT/'static/app.js','/style.css':ROOT/'static/style.css'}
        file=files.get(path)
        if path.startswith('/media/'):
            base=MEDIA_DIR.resolve()
            candidate=(base/unquote(path[len('/media/'):])).resolve()
            if candidate.is_relative_to(base) and candidate.suffix.lower() in ('.jpg','.jpeg','.png','.webp','.gif','.mp4','.webm','.mp3','.ogg','.wav','.m4a'): file=candidate
        if not file or not file.is_file(): return self.respond(404,{'error':'Файл не найден'})
        ctype=mimetypes.guess_type(str(file))[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype=='application/javascript': ctype+='; charset=utf-8'
        # Range support for mobile audio/video seeking.
        total=file.stat().st_size
        range_header=self.headers.get('Range','')
        start,end=0,max(0,total-1)
        if range_header:
            match=re.fullmatch(r'bytes=(\d*)-(\d*)',range_header)
            if not match or not total or (not match[1] and not match[2]):
                self.send_response(416); self.send_header('Content-Range',f'bytes */{total}'); self.send_header('Content-Length','0'); self.end_headers(); return
            if match[1]:
                start=int(match[1]); end=min(int(match[2]) if match[2] else total-1,total-1)
            else: start=max(0,total-int(match[2]))
            if start>end or start>=total:
                self.send_response(416); self.send_header('Content-Range',f'bytes */{total}'); self.send_header('Content-Length','0'); self.end_headers(); return
        size=end-start+1 if total else 0
        self.send_response(206 if range_header else 200); self.headers_common(ctype,size)
        self.send_header('Accept-Ranges','bytes')
        if range_header: self.send_header('Content-Range',f'bytes {start}-{end}/{total}')
        self.end_headers()
        try:
            with file.open('rb') as f:
                f.seek(start)
                while size:
                    chunk=f.read(min(size,65536))
                    if not chunk: break
                    self.wfile.write(chunk); size-=len(chunk)
        except (BrokenPipeError,ConnectionResetError): pass
    def do_POST(self):
        try:
            need(self.headers.get('Content-Type','').split(';')[0]=='application/json','Ожидается JSON.')
            origin=self.headers.get('Origin')
            need(not origin or urlparse(origin).netloc==self.headers.get('Host'),'Запрос с чужого сайта запрещён.')
            size=int(self.headers.get('Content-Length','0'))
            need(0<size<=MAX_BODY,'Слишком большой или пустой запрос.')
            data=json.loads(self.rfile.read(size))
            need(isinstance(data,dict),'Некорректный запрос.')
            path=urlparse(self.path).path
            with LOCK:
                if path=='/api/create':
                    need(len(ROOMS)<30,'Слишком много комнат. Перезапустите сервер.')
                    code=''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(5))
                    while code in ROOMS: code=''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(5))
                    mode=data.get('mode','host')
                    need(mode in ('host','tv','auto'),'Неизвестный режим создания комнаты.')
                    preset=secrets.choice(list(NEWYEAR)) if mode=='auto' and NEWYEAR else None
                    room=ROOMS[code]=Room(code,DEMO,screen_managed=mode in ('tv','auto'),automatic=mode=='auto',
                                          presets=NEWYEAR if mode=='auto' else None,preset_id=preset)
                    result={'room':code,'token':room.screen if mode in ('tv','auto') else room.host}
                else:
                    code=data.get('room','')
                    need(isinstance(code,str) and code.upper() in ROOMS,'Комната не найдена.')
                    room=ROOMS[code.upper()]
                    if path=='/api/join': result=room.join(data.get('name'),data.get('avatar'))
                    elif path=='/api/request-host': result=room.request_host(data.get('name'))
                    elif path=='/api/action':
                        token=data.get('token','')
                        need(isinstance(token,str),'Неверный токен.')
                        room.action(token,data); result={'ok':True}
                    else: return self.respond(404,{'error':'Неизвестный запрос.'})
                LOCK.notify_all()
            self.respond(200,result)
        except (GameError,ValueError,TypeError) as e:
            self.close_connection=True
            self.respond(400,{'error':str(e) if isinstance(e,GameError) else 'Некорректный запрос.'})
    def events(self,code,token):
        with LOCK:
            if code not in ROOMS: return self.respond(404,{'error':'Комната не найдена.'})
        self.send_response(200); self.headers_common('text/event-stream; charset=utf-8')
        self.send_header('Connection','close'); self.send_header('X-Accel-Buffering','no'); self.end_headers()
        self.close_connection=True
        revision=-1
        try:
            self.connection.settimeout(20)
            while True:
                payload=None
                with LOCK:
                    room=ROOMS[code]; room.tick()
                    if revision != room.rev:
                        payload=json.dumps(room.snapshot(token),ensure_ascii=False,separators=(',',':'))
                        revision=room.rev
                    else: LOCK.wait(timeout=1)
                if payload is not None:
                    self.wfile.write(('data: '+payload+'\n\n').encode())
                else: self.wfile.write(b': keepalive\n\n')
                self.wfile.flush()
        except (BrokenPipeError,ConnectionResetError,TimeoutError,OSError): pass

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True

def main():
    # Windows consoles and redirected streams may be configured with a legacy
    # code page that cannot represent Russian text. A log must never stop the game.
    for stream in (sys.stdout,sys.stderr):
        if stream is not None and hasattr(stream,'reconfigure'):
            try:
                stream.reconfigure(encoding='utf-8',errors='replace')
            except (OSError,ValueError):
                pass
    parser=argparse.ArgumentParser(description='Эфир — локальная викторина')
    browser=parser.add_mutually_exclusive_group()
    browser.add_argument('--open',dest='open',action='store_true',help='Открыть большой экран в браузере после запуска')
    browser.add_argument('--no-open',dest='open',action='store_false',help='Не открывать браузер автоматически')
    parser.set_defaults(open=BUNDLED)
    parser.add_argument('--port',type=int,default=None,help='Порт (по умолчанию первый свободный из 8080–8090)')
    parser.add_argument('--bind',default='0.0.0.0')
    parser.add_argument('--advertise',help='Например http://192.168.1.12:8080')
    args=parser.parse_args()
    candidates=[args.port] if args.port is not None else range(8080,8091)
    server=None
    last_error=None
    for port in candidates:
        try:
            server=Server((args.bind,port),Handler)
            break
        except OSError as error:
            last_error=error
    if server is None:
        print(f'Не удалось запустить сервер: {last_error}',flush=True)
        if BUNDLED and len(sys.argv)==1:
            try: input('Нажмите Enter, чтобы закрыть окно.')
            except EOFError: pass
        raise SystemExit(1)
    try: MEDIA_DIR.mkdir(exist_ok=True)
    except OSError: pass
    server.networks=discover_networks()
    server.ips=[n['ip'] for n in server.networks]
    server.firewall='not_required'
    if BUNDLED and sys.platform=='win32' and args.open and args.bind=='0.0.0.0':
        print('Настраиваем доступ к игре в локальной сети. Если Windows запросит разрешение, подтвердите его.',flush=True)
        server.firewall=prepare_windows_firewall(str(Path(sys.executable).resolve()),server.server_port)
        if server.firewall!='allowed':
            print('Доступ через брандмауэр не подтверждён. Если телефон не подключится, перезапустите игру и разрешите доступ.',flush=True)
    server.advertise=args.advertise.rstrip('/') if args.advertise else None
    print('\nЭФИР | Сервер запущен',flush=True)
    print(f'На этом компьютере: http://127.0.0.1:{server.server_port}',flush=True)
    for n in server.networks: print(f'Для телефонов и ТВ ({n["label"]}): http://{n["ip"]}:{server.server_port}',flush=True)
    print('Откройте страницу в браузере. Ctrl+C — остановка.\n',flush=True)
    if args.open:
        # Start browser after binding the port, without blocking the server loop.
        threading.Thread(target=lambda: webbrowser.open(f'http://127.0.0.1:{server.server_port}/?role=tv'),daemon=True).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
if __name__=='__main__': main()
