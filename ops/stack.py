import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from configure import addr,configure,secret,CONF
from probe import DATA,http
from store import OPS,recent

ROOT=Path(__file__).resolve().parent
TOOLS=Path(os.getenv('WATCH_OPS_TOOLS',str(DATA/'tools/operations')))
PROM=TOOLS/'prometheus/usr/bin'
AM=TOOLS/'alertmanager/usr/bin'
GRAF=TOOLS/'grafana/usr/share/grafana'

def serve():
    configure()
    env=dict(os.environ,GOMAXPROCS='2')
    for k,v in {'PATHS_DATA':OPS/'grafana','PATHS_LOGS':DATA/'logs','PATHS_PLUGINS':OPS/'plugins','PATHS_PROVISIONING':OPS/'provisioning',
        'SERVER_HTTP_ADDR':'127.0.0.1','SERVER_HTTP_PORT':addr(3).split(':')[1],
        'SECURITY_ADMIN_PASSWORD':secret('grafana-password'),'SECURITY_SECRET_KEY':secret('grafana-key'),'AUTH_ANONYMOUS_ENABLED':'false',
        'USERS_ALLOW_SIGN_UP':'false','ANALYTICS_REPORTING_ENABLED':'false','ANALYTICS_CHECK_FOR_UPDATES':'false',
        'ANALYTICS_CHECK_FOR_PLUGIN_UPDATES':'false','PLUGINS_PREINSTALL_DISABLED':'true'}.items():env['GF_'+k]=str(v)
    cmds={'monitor':[sys.executable,'-B',ROOT/'monitor.py'],
       'prometheus':[PROM/'prometheus','--config.file='+str(CONF/'prom.yml'),'--web.listen-address='+addr(1),
          '--storage.tsdb.path='+str(OPS/'prometheus'),'--storage.tsdb.retention.time=7d','--storage.tsdb.retention.size=128MB'],
       'alertmanager':[AM/'prometheus-alertmanager','--config.file='+str(CONF/'am.yml'),'--web.listen-address='+addr(2),
          '--template.default='+str(TOOLS/'alertmanager/usr/share/prometheus/alertmanager/default.tmpl'),
          '--web.ui-path='+str(TOOLS/'alertmanager/usr/share/prometheus/alertmanager/ui'),'--cluster.listen-address=','--storage.path='+str(OPS/'alertmanager')],
       'grafana':[GRAF/'bin/grafana','server','--homepath',GRAF]}
    processes={}
    def stop(*_):raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    try:
        for name,cmd in cmds.items():
            with (DATA/'logs'/('admin-'+name+'.log')).open('ab') as log:
                processes[name]=subprocess.Popen(cmd,env=env if name=='grafana' else dict(os.environ,GOMAXPROCS='2'),
                    stdout=log,stderr=log,cwd=OPS,stdin=subprocess.DEVNULL)
        while True:
            for name,p in processes.items():
                if p.poll() is not None:raise RuntimeError(f'{name} exited {p.returncode}, see admin-{name}.log')
            time.sleep(1)
    finally:
        for p in processes.values():
            if p.poll() is None:p.terminate()
        for p in processes.values():
            try:p.wait(8)
            except subprocess.TimeoutExpired:p.kill();p.wait()

def status():
    ok=True
    for name,i,path in [('probe',0,'/metrics'),('prometheus',1,'/-/ready'),('alertmanager',2,'/-/ready'),('grafana',3,'/api/health')]:
        try:
            data=http('http://'+addr(i)+path)
            print(name,'ready')
            if i==0:print('\n'.join(x for x in data.decode().splitlines() if x.startswith(('watch_probe_ok','watch_redis_ok'))))
        except OSError as e:print(name,str(e));ok=False
    return ok

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['serve','configure','status','alerts','events','watch'])
    a=p.parse_args().action
    if a=='serve':serve()
    elif a=='configure':configure()
    elif a=='status':sys.exit(0 if status() else 1)
    else:
        seen=None
        while True:
            rows=recent(150)
            for row in reversed(rows):
                if (seen is None or row['at']>seen) and (a!='alerts' or row['kind']=='alert'):
                    print(time.strftime('%F %T UTC',time.gmtime(row['at'])),row['kind'],json.dumps(row['detail'],ensure_ascii=False),flush=True)
            if a!='watch':break
            if rows:seen=rows[0]['at']
            time.sleep(2)
