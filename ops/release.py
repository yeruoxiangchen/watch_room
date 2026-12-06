"""Canary B, then A; roll back node pointers and binaries together on any failed gate."""
import argparse
import csv
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from probe import A,B,DATA,http,verify
from store import atomic,event
import json

ROOT=Path(__file__).resolve().parents[1]
PATH=DATA/'releases'
JOURNAL=PATH/'in-progress.json'
STABLE=PATH/'stable.json'
URL={'node-a':A,'node-b':B}
SERVICE=[sys.executable,'-B',str(ROOT/'scripts/services.py'),str(DATA)]

def package(jar,resolver,label):
    if not re.fullmatch('[a-zA-Z0-9_-]{1,60}',label):raise ValueError('invalid version label')
    PATH.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=PATH) as tmp:
        tmp=Path(tmp);stage=tmp/'bundle';stage.mkdir();h=hashlib.sha256()
        for src,name in ((jar,'watch-room.jar'),(resolver,'live_sources.py')):
            target=stage/name;shutil.copyfile(src,target)
            with target.open('rb') as f:h.update(hashlib.file_digest(f,'sha256').digest())
        dest=PATH/(label+'-'+h.hexdigest()[:12])
        if not dest.exists():stage.rename(dest)
    return dest.name

def ptr(node,version):
    tmp=PATH/(node+'.next')
    tmp.unlink(missing_ok=True);tmp.symlink_to(version);tmp.replace(PATH/node)

def proxy(command):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(3);s.connect(str(DATA/'run/haproxy.sock'));s.sendall((command+'\n').encode());s.shutdown(socket.SHUT_WR)
        with s.makefile() as f:return f.read()

def route(node,mode):
    result=proxy(f'set server room_nodes/{node} state {mode}')
    if result.strip():raise RuntimeError(result[:160])

def switch(node,version):
    route(node,'drain')
    end=time.monotonic()+float(os.getenv('WATCH_DRAIN_SECONDS','8'))
    while time.monotonic()<end:
        lines=proxy('show stat').lstrip('# ').splitlines()
        rows=[r for r in csv.DictReader(lines) if r['pxname']=='room_nodes' and r['svname']==node]
        if rows and rows[0]['scur']=='0':break
        time.sleep(.25)
    subprocess.run(SERVICE+['stop-'+node],check=True)
    ptr(node,version)
    subprocess.run(SERVICE+['start-'+node],check=True)
    http(URL[node]+'/internal/ready')

def gate(node):
    peer='node-a' if node=='node-b' else 'node-b'
    verify(URL[node],URL[peer],'release')
    verify(URL[peer],URL[node],'release')

def restore(journal):
    errors=[]
    for node in reversed(journal['touched']):
        try:
            switch(node,journal['before'][node])
            route(node,'ready')
        except Exception as e:errors.append((node,str(e)))
    if not errors:
        for node in journal['touched']:gate(node)
    if errors:raise RuntimeError('rollback needs recovery: '+str(errors))
    if 'before_stable' in journal:atomic(STABLE,journal['before_stable'])
    event('rollback',{'version':journal['target'],'nodes':journal['touched'],'reason':journal.get('reason','operator recovery')})
    JOURNAL.unlink(missing_ok=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['deploy','rollback','recover','status'])
    parser.add_argument('--jar',type=Path,default=DATA/'build/watch-room.jar')
    parser.add_argument('--resolver',type=Path,default=ROOT/'scripts/live_sources.py')
    parser.add_argument('--label',default='build')
    a=parser.parse_args()
    if a.action=='status':
        print(STABLE.read_text() if STABLE.exists() else 'legacy')
        if JOURNAL.exists():print('unfinished:',JOURNAL.read_text())
        return
    if a.action=='recover':
        if JOURNAL.exists():restore(json.loads(JOURNAL.read_text()))
        return
    if JOURNAL.exists():raise RuntimeError('unfinished release; run release recover first')
    if not STABLE.exists():
        old=package(DATA/'build/watch-room.jar',ROOT/'scripts/live_sources.py','baseline')
        for node in URL:ptr(node,old)
        atomic(STABLE,{'current':old,'previous':None})
    stable=json.loads(STABLE.read_text())
    version=package(a.jar,a.resolver,a.label) if a.action=='deploy' else stable['previous']
    if not version:raise ValueError('no preceding version')
    if version==stable['current']:return
    journal=dict(before_stable=stable,before={node:(PATH/node).resolve().name for node in URL},target=version,touched=[])
    atomic(JOURNAL,journal)
    try:
        for node,peer in [('node-b','node-a'),('node-a','node-b')]:
            http(URL[peer]+'/internal/ready')
            journal['touched'].append(node);atomic(JOURNAL,journal)
            event('canary' if node=='node-b' else 'promote',{'node':node,'version':version})
            switch(node,version)
            gate(node)
            route(node,'ready')
        verify(A,B,'release')
        atomic(STABLE,dict(current=version,previous=stable['current']))
        event('published',{'version':version});JOURNAL.unlink()
    except (Exception,KeyboardInterrupt) as e:
        journal['reason']=type(e).__name__+': '+str(e)[:180];atomic(JOURNAL,journal)
        event('gate_failed',{'version':version,'node':journal['touched'][-1] if journal['touched'] else None,'reason':journal['reason']})
        restore(journal);raise
if __name__=='__main__':main()
