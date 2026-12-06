"""Exercise the same HTTP and WebSocket paths as a viewer, in a dedicated room."""
import argparse
import fcntl
import json
import os
import ssl
import time
import uuid
from contextlib import closing
from pathlib import Path
from urllib import request, error, parse

import websocket

DATA=Path(os.environ.get('WATCH_DATA','/data/zjr/watch_room'))
A='http://127.0.0.1:'+os.environ.get('WATCH_PORT_A','19841')
B='http://127.0.0.1:'+os.environ.get('WATCH_PORT_B','19842')
LOCAL='http://127.0.0.1:'+os.environ.get('WATCH_PORT','19840')

def entrance():
    if os.getenv('WATCH_PROBE_URL'):return os.environ['WATCH_PROBE_URL'].rstrip('/')
    for file in ('tls/public-host','campus-address'):
        if (DATA/file).exists() and (DATA/'tls/gateway.pem').exists():
            return 'https://'+(DATA/file).read_text().strip()+':'+os.environ.get('WATCH_TLS_PORT',str(int(os.getenv('WATCH_PORT','19840'))+3))
    return LOCAL

def tls():
    ctx=ssl.create_default_context()
    ca=os.getenv('WATCH_PROBE_CA',str(DATA/'tls/watch-room-ca.crt'))
    if Path(ca).exists():ctx.load_verify_locations(cafile=ca)
    return ctx

def http(url,body=None):
    op=request.build_opener(request.ProxyHandler({}),request.HTTPSHandler(context=tls()))
    r=request.Request(url,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
    with op.open(r,timeout=4) as res:return res.read()

def ws(url,room):
    host=parse.urlparse(url).hostname
    return websocket.create_connection(url.replace('http','ws',1)+'/ws/rooms/'+room,timeout=4,
        http_no_proxy=[host],sslopt={'context':tls()})

def receive(s,predicate):
    end=time.monotonic()+4
    while time.monotonic()<end:
        s.settimeout(max(.05,end-time.monotonic()))
        event=json.loads(s.recv())
        if predicate(event):return event
    raise TimeoutError('room event')

def verify(writer,reader,lane='release',directory=None):
    directory=directory or DATA/'operations'/'probes'
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (directory/(lane+'.lock')).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        f=directory/(lane+'.json')
        room=json.loads(f.read_text()) if f.exists() else None
        if room:
            try:http(writer+'/api/rooms/'+room['room']+'/preview')
            except error.HTTPError as e:
                if e.code!=404:raise
                room=None
        if not room:
            room=json.loads(http(writer+'/api/rooms',{'source':'/media/demo.webm','hostOnly':True,'name':'运维探测（专用）'}))
            tmp=f.with_suffix('.tmp')
            with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_TRUNC|os.O_CREAT,0o600),'w') as out:
                json.dump({k:room[k] for k in ('room','controlToken')},out)
            os.replace(tmp,f)
        with closing(ws(reader,room['room'])) as rx,closing(ws(writer,room['room'])) as tx:
            receive(rx,lambda e:'state' in e)
            state=receive(tx,lambda e:'state' in e)['state']
            # Never touch real viewer rooms; prove the owner check as well as the happy path.
            def command(sock,token,pos):
                rid=str(uuid.uuid4())
                sock.send(json.dumps(dict(op='seek',version=state['version'],position=pos,token=token,request=rid)))
                return receive(sock,lambda e:e.get('request')==rid)
            pos=9 if state['position']!=9 else 17
            if command(rx,'',pos)['type']!='forbidden':raise ValueError('viewer control permission')
            start=time.monotonic()
            reply=command(tx,room['controlToken'],pos)
            if reply['type']!='state' or reply['state']['version']!=state['version']+1:raise ValueError('owner control receipt')
            observed=receive(rx,lambda e:e.get('state',{}).get('version')==reply['state']['version'])
            if observed['state']['position']!=pos or observed['state'].get('queue',[])!=state.get('queue',[]):raise ValueError('peer snapshot mismatch')
            return round((time.monotonic()-start)*1000,1)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--writer',default=entrance());p.add_argument('--reader',default=entrance())
    p.add_argument('--lane',choices=['external','release'],default='external')
    a=p.parse_args();print(json.dumps({'ok':True,'control_ms':verify(a.writer,a.reader,a.lane)}))
