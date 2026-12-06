"""Persistent recovery intents, dispatched only to the node that owns the reported session."""
import json
import time
import uuid
from contextlib import closing
from urllib import request

from incidents import connect
from probe import A, B
from store import DATA

ACTIONS={'resync':'对齐这位观众的进度','reload':'重载这位观众的片源','resume':'提示点击继续播放','signin':'提示重新登录播放平台'}
STATUS={'queued':'待送达','received':'设备已接收，正在验证','waiting_user':'等待用户操作','verified':'播放已验证恢复',
        'failed':'播放未恢复','unsupported':'当前播放方式不支持此操作','stale':'已换片','offline':'反馈设备已离线',
        'timeout':'超时，未验证恢复','busy':'该设备有其他恢复操作','node_error':'无法联系反馈节点'}
NODES={'node-a':A,'node-b':B}

def latest(c,case):
    return c.execute('SELECT id,action,status FROM recoveries WHERE incident=? ORDER BY rowid DESC LIMIT 1',(case,)).fetchone()

def enqueue(case,action,previous):
    with closing(connect()) as c,c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT state,detail FROM incidents WHERE id=?',(case,)).fetchone()
        if not row or row[0]=='resolved':raise ValueError('反馈已关闭')
        detail=json.loads(row[1])
        if detail.get('recovery')!='true' or detail.get('node') not in NODES:raise ValueError('此反馈未登记在线协助')
        last=latest(c,case)
        if (last[0] if last else '')!=previous:return
        if c.execute("SELECT 1 FROM recoveries WHERE member=? AND status IN ('queued','received','waiting_user')",(detail['member'],)).fetchone():
            raise ValueError('该设备已有恢复操作')
        now=time.time();rid=str(uuid.uuid4())
        c.execute('INSERT INTO recoveries VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (rid,case,detail['node'],detail['room'],detail['member'],detail['instance'],action,'queued',int((now+100)*1000),now))
        c.execute('UPDATE incidents SET updated=? WHERE id=?',(now,case))
        c.execute('INSERT INTO incident_log(incident,at,action) VALUES(?,?,?)',(case,now,ACTIONS[action]))

def advance(c,rid,case,old,new,evidence):
    now=time.time()
    if new==old:return
    if c.execute('UPDATE recoveries SET status=?,updated=? WHERE id=? AND status=?',(new,now,rid,old)).rowcount!=1:return
    c.execute('INSERT INTO incident_log(incident,at,action) VALUES(?,?,?)',(case,now,STATUS[new]))
    c.execute('UPDATE incidents SET updated=? WHERE id=?',(now,case))
    if new=='verified':
        if evidence:
            note=f"设备实测 · 播放位置 {evidence['positionMs']/1000:.2f} 秒，{evidence['windowMs']} ms 内播放前进 {evidence['advanceMs']} ms"
            if 'driftMs' in evidence:note+=f"，与目标相差 {abs(evidence['driftMs'])} ms"
            c.execute('INSERT INTO incident_log(incident,at,action) VALUES(?,?,?)',(case,now,note))
        c.execute("UPDATE incidents SET state='resolved' WHERE id=?",(case,))
        c.execute("INSERT INTO incident_log(incident,at,action) VALUES(?,?,'resolved')",(case,now))

def poll():
    with closing(connect()) as c:
        rows=c.execute("SELECT id,incident,node,room,member,instance,action,status,until FROM recoveries WHERE status IN ('queued','received','waiting_user')").fetchall()
        for rid,case,node,room,member,instance,action,old,until in rows:
            evidence={}
            try:
                payload=dict(id=rid,room=room,member=member,instance=instance,action=action,until=until)
                req=request.Request(NODES[node]+'/internal/recovery',data=json.dumps(payload).encode(),
                    headers={'Content-Type':'application/json','X-Watch-Recovery':(DATA/'run/recovery.key').read_text().strip()})
                with request.build_opener(request.ProxyHandler({})).open(req,timeout=1) as res:
                    result=json.load(res);status=result['status'];evidence=result.get('evidence',{})
                if status not in STATUS:raise ValueError(status)
            except (OSError,ValueError,KeyError):
                if time.time()*1000<until:continue
                status='node_error'
            with c:advance(c,rid,case,old,status,evidence)
