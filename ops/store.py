import json
import os
import sqlite3
import time
from pathlib import Path
from contextlib import closing

DATA=Path(os.environ.get('WATCH_DATA','/data/zjr/watch_room'))
OPS=DATA/'operations'

def db():
    OPS.mkdir(mode=0o700,parents=True,exist_ok=True)
    conn=sqlite3.connect(OPS/'events.sqlite',timeout=5)
    conn.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, at REAL, kind TEXT, detail TEXT)")
    return conn

def event(kind,detail):
    with closing(db()) as c,c:
        c.execute('INSERT INTO events(at,kind,detail) VALUES(?,?,?)',(time.time(),kind,json.dumps(detail,ensure_ascii=False)))
        c.execute('DELETE FROM events WHERE at<?',(time.time()-90*86400,))

def recent(limit=25):
    with closing(db()) as c:
        return [dict(at=at,kind=k,detail=json.loads(d)) for at,k,d in c.execute(
            'SELECT at,kind,detail FROM events ORDER BY id DESC LIMIT ?', (limit,))]

def atomic(file,value):
    tmp=file.with_suffix(file.suffix+'.new')
    with tmp.open('w') as f:
        json.dump(value,f);f.flush();os.fsync(f.fileno())
    os.replace(tmp,file)
