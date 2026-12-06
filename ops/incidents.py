"""Incident timelines and sanitized playback reports. Dashboard never opens room media."""
import json
import os
import re
import time
from contextlib import closing
from store import DATA,db

def connect():
    c=db()
    c.executescript('''
    CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
        state TEXT NOT NULL, opened REAL NOT NULL, updated REAL NOT NULL, detail TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS incident_log(id INTEGER PRIMARY KEY, incident INTEGER NOT NULL, at REAL NOT NULL, action TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS recoveries(id TEXT PRIMARY KEY,incident INTEGER NOT NULL,node TEXT NOT NULL,
        room TEXT NOT NULL,member TEXT NOT NULL,instance TEXT NOT NULL,action TEXT NOT NULL,status TEXT NOT NULL,
        until INTEGER NOT NULL,updated REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS recovery_by_state ON recoveries(status);
    CREATE INDEX IF NOT EXISTS recovery_by_case ON recoveries(incident);
    CREATE TABLE IF NOT EXISTS offsets(node TEXT PRIMARY KEY, inode INTEGER NOT NULL, position INTEGER NOT NULL);
    ''')
    return c

def record(c,key,title,info,resolved=False):
    now=time.time()
    row=c.execute('SELECT id,state FROM incidents WHERE key=?',(key,)).fetchone()
    state='resolved' if resolved else 'open'
    if row is None:
        i=c.execute('INSERT INTO incidents(key,title,state,opened,updated,detail) VALUES(?,?,?,?,?,?)',
            (key,title,state,now,now,json.dumps(info,ensure_ascii=False))).lastrowid
    else:
        i,old=row
        if old==state or old in ('acknowledged','resolved') and not resolved:return i
        c.execute('UPDATE incidents SET state=?,updated=? WHERE id=?',(state,now,i))
    c.execute('INSERT INTO incident_log(incident,at,action) VALUES(?,?,?)',(i,now,state))
    return i

def receive_alert(info):
    with closing(connect()) as c,c:
        key='am:'+info['fingerprint']+':'+info['startsAt']
        record(c,key,info['alertname'],info,info['status']=='resolved')

PATTERN=re.compile(rb'playback_report node=(node-[ab]) room=([a-f0-9-]{36}) instance=([a-f0-9-]{36}(?::[0-9]{1,20})?) member=([a-f0-9-]{36}) version=(\d+) snapshotReadMs=(\d+)(?: finding=([a-zA-Z]+))?(?: recovery=(true|false))?')
def collect():
    with closing(connect()) as c,c:
        for node in ('node-a','node-b'):
            path=DATA/'logs'/(node+'.log')
            if not path.is_file():continue
            with path.open('rb') as f:
                st=os.fstat(f.fileno())
                row=c.execute('SELECT inode,position FROM offsets WHERE node=?',(node,)).fetchone()
                if row is None:pos=max(0,st.st_size-65536)
                else:pos=row[1] if row[0]==st.st_ino and row[1]<=st.st_size else 0
                f.seek(pos)
                for _ in range(1024):
                    start=f.tell();line=f.readline()
                    if not line.endswith(b'\n'):
                        f.seek(start);break
                    match=PATTERN.search(line)
                    if match:
                        fields=dict(zip(('node','room','instance','member','version','snapshotReadMs','finding','recovery'),[x.decode() if x else 'unknown' for x in match.groups()]))
                        record(c,f'report:{node}:{st.st_ino}:{start}','用户播放反馈',fields)
                c.execute('INSERT OR REPLACE INTO offsets VALUES(?,?,?)',(node,st.st_ino,f.tell()))
        cutoff=time.time()-90*86400
        c.execute("DELETE FROM recoveries WHERE incident IN (SELECT id FROM incidents WHERE updated<? AND state='resolved')",(cutoff,))
        c.execute("DELETE FROM incident_log WHERE incident IN (SELECT id FROM incidents WHERE updated<? AND state='resolved')",(cutoff,))
        c.execute("DELETE FROM incidents WHERE updated<? AND state='resolved'",(cutoff,))

def list_cases(room=None,limit=80):
    with closing(connect()) as c:
        c.row_factory=__import__('sqlite3').Row
        sql='SELECT id,title,state,opened,updated,detail FROM incidents'
        args=[]
        if room:
            sql+=" WHERE json_extract(detail,'$.room')=?";args.append(room)
        rows=c.execute(sql+' ORDER BY updated DESC LIMIT ?',args+[limit])
        return [dict(dict(row),detail=json.loads(row['detail'])) for row in rows]

def change(case,action):
    state={'ack':'acknowledged','close':'resolved'}[action]
    with closing(connect()) as c,c:
        c.execute('BEGIN IMMEDIATE')
        if action=='close' and c.execute("SELECT 1 FROM recoveries WHERE incident=? AND status IN ('queued','received','waiting_user')",(case,)).fetchone():
            raise ValueError('恢复操作尚未结束')
        row=c.execute('SELECT state FROM incidents WHERE id=?',(case,)).fetchone()
        if not row:raise ValueError('unknown incident')
        if row[0]==state:return
        if row[0]=='resolved':raise ValueError('already resolved')
        now=time.time()
        c.execute('UPDATE incidents SET state=?,updated=? WHERE id=?',(state,now,case))
        c.execute('INSERT INTO incident_log(incident,at,action) VALUES(?,?,?)',(case,now,state))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=['incidents','trace','ack','close'])
    p.add_argument('value',nargs='?');a=p.parse_args()
    if a.action=='trace' and not a.value:p.error('trace requires a room UUID')
    if a.action in ('incidents','trace'):
        for r in list_cases(a.value if a.action=='trace' else None):print(json.dumps(r,ensure_ascii=False))
    else:
        if not a.value:p.error('an incident ID is required')
        change(int(a.value),a.action)
