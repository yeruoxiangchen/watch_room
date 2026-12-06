"""Collect cross-node checks and persist Alertmanager deliveries on loopback."""
import hmac
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import console
from recovery import poll
from incidents import collect,receive_alert
from probe import A, B, entrance, verify
from store import OPS, db, event
from contextlib import closing

PORT=int(os.getenv('WATCH_OPS_PORT','19850'))
INTERVAL=int(os.getenv('WATCH_PROBE_INTERVAL','30'))
lock=threading.Lock()
samples={}

def check_lane(lane, writer, reader):
    while True:
        started=time.monotonic()
        try:
            latency=verify(writer,reader,lane)
            ok=True
        except Exception as exc:
            latency=0
            ok=False
            message=f'{type(exc).__name__}: {str(exc)[:120]}'
        with lock:
            previous=samples.get(lane)
            samples[lane]=(int(ok),latency,time.time())
        if not ok and (not previous or previous[0]):
            event('probe_failure',{'path':lane,'error':message})
        time.sleep(max(1,INTERVAL-(time.monotonic()-started)))

def metrics():
    lines=[]
    with lock:
        for lane,(ok,ms,stamp) in samples.items():
            for name,val in [('ok',ok),('control_ms',ms),('checked_timestamp',stamp)]:
                lines.append(f'watch_probe_{name}{{path="{lane}"}} {val}')
    try:
        with socket.create_connection(('127.0.0.1',int(os.getenv('WATCH_REDIS_PORT','19849'))),1) as s:
            s.sendall(b'*1\r\n$4\r\nPING\r\n');redis_ok=int(s.recv(8).startswith(b'+PONG'))
    except OSError:redis_ok=0
    lines.append(f'watch_redis_ok {redis_ok}')
    with closing(db()) as c:
        for kind in ('published','rollback','gate_failed'):
            timestamp=c.execute('SELECT COALESCE(MAX(at),0) FROM events WHERE kind=?',(kind,)).fetchone()[0]
            lines.append(f'watch_release_timestamp{{event="{kind}"}} {timestamp}')
    return ('\n'.join(lines)+'\n').encode()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.path.partition('?')[0]=='/admin':
            with lock: snapshot=samples.copy()
            return console.page(self,snapshot)
        if self.path!='/metrics':return self.send_error(404)
        data=metrics()
        self.send_response(200);self.send_header('Content-Type','text/plain; version=0.0.4')
        self.end_headers();self.wfile.write(data)
    def do_POST(self):
        if self.path=='/admin':return console.submit(self)
        token=(OPS/'secrets/inbox').read_text().strip()
        if not hmac.compare_digest(self.path,'/inbox/'+token):return self.send_error(404)
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=262144:return self.send_error(413)
            payload=json.loads(self.rfile.read(length))
            for alert in payload['alerts']:
                state=alert['status']
                if state not in ('firing','resolved'):raise ValueError()
                labels=alert['labels']
                detail={k:str(labels[k])[:120] for k in ('alertname','severity','instance','path','platform') if k in labels}
                detail.update(status=state,summary=str(alert.get('annotations',{}).get('summary',''))[:256],
                              startsAt=alert.get('startsAt',''),fingerprint=alert.get('fingerprint',''))
                receive_alert(detail)
                event('alert',detail)
        except (ValueError,KeyError,TypeError):return self.send_error(400)
        self.send_response(204);self.end_headers()

if __name__=='__main__':
    for lane,writer,reader in [('a_to_b',A,B),('b_to_a',B,A),('entrance',entrance(),entrance())]:
        threading.Thread(target=check_lane,args=(lane,writer,reader),daemon=True).start()
    def reports():
        while True:
            try:
                collect()
                poll()
            except (OSError, __import__('sqlite3').Error) as exc:print(f'playback report collection: {exc}',flush=True)
            time.sleep(2)
    threading.Thread(target=reports,daemon=True).start()
    ThreadingHTTPServer(('127.0.0.1',PORT),Handler).serve_forever()
