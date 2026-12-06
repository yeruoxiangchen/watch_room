"""Run candidate rollback, real alert delivery, and Redis persistence checks outside campus rooms."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=Path(os.environ.get('WATCH_DATA','/data/zjr/watch_room'))
JAR=Path(sys.argv[1]).resolve()
tools=BASE/'tools/operations'
def block_ports():
    for base in range(23410,27410,10):
        sockets=[]
        try:
            for port in range(base,base+10):
                sock=socket.socket();sockets.append(sock);sock.bind(('127.0.0.1',port))
            return base
        except OSError:pass
        finally:
            for sock in sockets:sock.close()
    raise RuntimeError('no available port block')

with tempfile.TemporaryDirectory(dir=BASE/'tmp',prefix='od-') as root:
    d=Path(root);port=block_ports()
    os.environ.update(WATCH_DATA=root,WATCH_PORT=str(port),WATCH_PORT_A=str(port+1),WATCH_PORT_B=str(port+2),
        WATCH_REDIS_PORT=str(port+3),WATCH_OPS_PORT=str(port+4),WATCH_OPS_TOOLS=str(tools),WATCH_PROBE_URL=f'http://127.0.0.1:{port}',
        WATCH_PROXY_ROOT=str(BASE/'tools/haproxy'),WATCH_LAN_IP='',WATCH_DRAIN_SECONDS='1',WATCH_PROBE_INTERVAL='2',
        WATCH_ALERT_WAIT='1s',WATCH_SCRAPE_INTERVAL='1s',WATCH_PROBE_HOLD='2s')
    import requests
    from contextlib import closing
    import uuid
    import re
    import probe
    from store import recent
    from configure import configure,addr,secret
    from incidents import list_cases
    def run(*args,check=True):
        return subprocess.run([str(a) for a in args],cwd=ROOT,check=check)
    def svc(action):run(sys.executable,'-B',ROOT/'scripts/services.py',d,action)
    def wait(fn,timeout=50):
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            try:
                if fn():return
            except (OSError,ValueError):pass
            time.sleep(.5)
        raise TimeoutError(str(fn))
    for sub in ('build','logs','tmp','redis','run','media'):(d/sub).mkdir()
    shutil.copyfile(JAR,d/'build/watch-room.jar')
    bad=d/'bad.jar'
    with zipfile.ZipFile(JAR) as src,zipfile.ZipFile(bad,'w') as target:
        for entry in src.infolist():
            raw=src.read(entry)
            if entry.filename=='BOOT-INF/classes/room.lua':
                marker=b'local function commit(playback)';assert marker in raw
                raw=raw.replace(marker,b"if op=='seek' and ARGV[6] ~= '' then return reply('conflict') end\n"+marker)
            target.writestr(entry,raw)
    proc=[];results={}
    try:
        svc('start')
        configure()
        # Monitor, Prometheus and Alertmanager use their actual deployment commands.
        ops=subprocess.Popen([sys.executable,'-B',str(ROOT/'ops/stack.py'),'serve'],cwd=ROOT)
        proc.append(ops)
        wait(lambda:probe.http('http://'+addr(2)+'/-/ready'))
        probe.verify(probe.A,probe.B,'continuity')
        cred=json.loads((d/'operations/probes/continuity.json').read_text())
        def state(sock):return probe.receive(sock,lambda e:'state' in e)['state']
        def op(sock,**args):
            rid=str(uuid.uuid4());sock.send(json.dumps(dict(request=rid,**args)))
            return probe.receive(sock,lambda e:e.get('request')==rid)
        with closing(probe.ws(probe.A,cred['room'])) as sock:
            initial=state(sock)
            queued=op(sock,op='enqueue',version=initial['version'],item=str(uuid.uuid4()),title='运维恢复检查',source='/media/demo.webm',token=cred['controlToken'])
            assert queued['type']=='state' and queued['state']['queue']
            queue=queued['state']['queue']
            op(sock,op='sync',diagnosticReport=True,finding='buffering')
        wait(lambda:list_cases(cred['room']))
        case=list_cases(cred['room'])[0]
        assert case['detail']['finding']=='buffering'
        admin='http://'+addr(0)+'/admin'
        client=requests.Session();client.trust_env=False
        assert client.get(admin,timeout=3).status_code==401
        client.auth=('admin',secret('console-password'))
        assert client.post(admin,data={'id':case['id'],'action':'ack','token':'invalid'},timeout=3).status_code==403
        for action in ('ack','close'):
            html=client.get(admin,params={'room':cred['room']},timeout=3).text
            match=re.search(r'name="action" value="'+action+r'"><input type="hidden" name="token" value="([a-f0-9]+)"',html)
            assert match
            resp=client.post(admin,data={'id':case['id'],'action':action,'token':match[1]},allow_redirects=False,timeout=3)
            assert resp.status_code==303
        assert list_cases(cred['room'])[0]['state']=='resolved'
        results['feedback_triage']=['websocket_report','room_search','authenticated_ack','close']
        results['unauthenticated_http']=401;results['invalid_form_token']=403
        path='/api/rooms/'+cred['room']+'/preview'
        before=probe.http(probe.B+path)
        cmd=['bash','run.sh','release','deploy','--label','bad','--jar',bad]
        assert run(*cmd,check=False).returncode!=0
        stable=json.loads((d/'releases/stable.json').read_text())['current']
        assert all((d/'releases'/n).resolve().name==stable for n in ('node-a','node-b'))
        assert probe.http(probe.A+path)==before
        probe.verify(probe.B,probe.A,'continuity')
        results['rollback']={'canary':'node-b','prior_room_and_owner_survived':True,
            'untouched_primary':not any(r['kind']=='promote' for r in recent())}
        assert results['rollback']['untouched_primary']
        def delivered():
            return {e['detail']['alertname'] for e in recent(120) if e['kind']=='alert' and e['detail']['status']=='firing'}
        wait(lambda:{'ReleaseGateFailed','ReleaseRolledBack'}<=delivered(),timeout=90)
        results['received_alerts']=sorted(delivered())
        run(sys.executable,'-B',ROOT/'ops/backup.py','backup')
        snap=next((d/'operations/backups').glob('*.rdb'))
        run(sys.executable,'-B',ROOT/'ops/backup.py','stage-restore',snap,d/'restored')
        # Only the isolated exercise switches Redis directories.
        ops.terminate();ops.wait(25);proc.clear()
        svc('stop')
        original=d/'redis';original.rename(d/'original');(d/'restored').rename(original)
        svc('start')
        assert probe.http(probe.A+path)==before
        probe.verify(probe.A,probe.B,'continuity')
        with closing(probe.ws(probe.A,cred['room'])) as sock:assert state(sock)['queue']==queue
        results['restored_room_queue_and_owner_control']=True
        out=BASE/'checks';out.mkdir(exist_ok=True)
        (out/'admin-drill.json').write_text(json.dumps(results,indent=2)+'\n')
        print(json.dumps(results))
    finally:
        for p in proc:
            p.terminate();p.wait(25)
        svc('stop')
