"""SSH-only administrator inbox, with form tokens and an auditable incident timeline."""
import base64
from datetime import datetime,timezone
import hashlib
import hmac
from html import escape
import json
from urllib.parse import parse_qs,urlsplit
from recovery import ACTIONS,STATUS,enqueue,latest
from incidents import list_cases,change,connect
from contextlib import closing
from configure import PORT,secret
from store import recent

STYLE="""body{margin:0;background:#111419;color:#e5e8ed;font:15px/1.55 system-ui,sans-serif}main{max-width:1040px;margin:auto;padding:36px 24px}header,.row,nav{display:flex;align-items:center;gap:16px;flex-wrap:wrap}header{justify-content:space-between;border-bottom:1px solid #393f48;padding-bottom:16px}h1{font-size:24px;margin:0}h2{font-size:17px;margin:28px 0 10px}a{color:#96cbff}input,button{border:1px solid #495360;border-radius:5px;padding:6px 10px;background:#232a34;color:inherit}button{cursor:pointer}article{padding:14px 0;border-bottom:1px solid #343941}small,time{color:#adb5c0}.row{gap:10px}p{margin:4px 0}code{overflow-wrap:anywhere}"""
def stamp(s):
    return datetime.fromtimestamp(s,timezone.utc).strftime('%m-%d %H:%M UTC')
def auth(handler):
    value='Basic '+base64.b64encode(('admin:'+secret('console-password')).encode()).decode()
    if hmac.compare_digest(value.encode(),handler.headers.get('Authorization','').encode()):return True
    handler.send_response(401);handler.send_header('WWW-Authenticate','Basic realm="Watch Room Operations"')
    handler.end_headers();return False
def token(i,action):
    return hmac.new(secret('console-key').encode(),f'{i}:{action}'.encode(),hashlib.sha256).hexdigest()
def form(i,action,text):
    return f'<form method="post" action="/admin"><input type="hidden" name="id" value="{i}"><input type="hidden" name="action" value="{action}"><input type="hidden" name="token" value="{token(i,action)}"><button>{text}</button></form>'
def page(h,samples):
    if not auth(h):return
    q=parse_qs(urlsplit(h.path).query);room=q.get('room',[''])[0][:64]
    bits=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>观影房 · 管理员</title><style>'+STYLE+'</style><main>',
        f'<header><h1>观影房运维</h1><nav><a href="http://127.0.0.1:{PORT+3}/d/watchroom/">趋势面板</a><a href="/admin">刷新</a></nav></header>',
        '<h2>播放链路</h2><div class="row">']
    for path,label in [('entrance','校园入口'),('a_to_b','节点 A → B'),('b_to_a','节点 B → A')]:
        row=samples.get(path)
        status='等待首轮检查' if not row else ('通过' if row[0] else '异常')+' · '+stamp(row[2])
        bits.append(f'<span>{label} <small>{status}</small></span>')
    bits.extend(['</div><h2>故障与播放反馈</h2>',f'<form method="get"><input aria-label="房间 ID" name="room" placeholder="按房间 ID 筛选" value="{escape(room)}"> <button>查询</button></form>'])
    rows=list_cases(room or None)
    if not rows:bits.append('<p>暂无匹配记录。</p>')
    labels={'open':'待处理','acknowledged':'已接手','resolved':'已关闭'}
    refreshing=False
    with closing(connect()) as c:
        for r in rows:
            i=r['id'];s=r['state'];d=r['detail']
            bits.append(f'<article><div class="row"><strong>#{i} {escape(r["title"])}</strong><span>{labels[s]}</span><time>{stamp(r["updated"])}</time></div>')
            if d.get('summary'):bits.append('<p>'+escape(d['summary'])+'</p>')
            bits.append('<small>'+escape(' · '.join(f'{k}={v}' for k,v in d.items() if k in ('node','room','instance','finding','snapshotReadMs','version','path','platform','severity')))+'</small>')
            hist=c.execute('SELECT at,action FROM incident_log WHERE incident=? ORDER BY id',(i,)).fetchall()
            bits.append('<details><summary>处理记录</summary>'+escape(' → '.join(stamp(t)+' '+labels.get(a,a) for t,a in hist))+'</details><div class="row">')
            if s=='open':bits.append(form(i,'ack','接手'))
            last=latest(c,i)
            active=last and last[2] in ('queued','received','waiting_user')
            if active:refreshing=True
            if last:bits.append('<span>'+escape(ACTIONS[last[1]]+' · '+STATUS[last[2]])+'</span>')
            if s!='resolved' and not active:
                if d.get('recovery')=='true':
                    for action,label in ACTIONS.items():
                        bits.append(form(i,action+'@'+(last[0] if last else ''),label))
                bits.append(form(i,'close','关闭'))
            bits.append('</div></article>')
    bits.append('<h2>最近发布</h2>')
    for row in [r for r in recent(150) if r['kind'] in ('published','gate_failed','rollback','canary','promote')][:12]:
        bits.append('<p><time>'+stamp(row['at'])+'</time> '+escape(row['kind'])+' <code>'+escape(json.dumps(row['detail'],ensure_ascii=False))+'</code></p>')
    if refreshing:bits[0]=bits[0].replace('<title>', '<meta http-equiv="refresh" content="4"><title>')
    body=(''.join(bits)+'</main></html>').encode()
    h.send_response(200);h.send_header('Content-Type','text/html; charset=utf-8');h.send_header('Cache-Control','no-store')
    h.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
    h.end_headers();h.wfile.write(body)
def submit(h):
    if not auth(h):return
    try:
        n=int(h.headers.get('Content-Length','0'))
        if not 0<n<512:raise ValueError()
        fields=parse_qs(h.rfile.read(n).decode())
        i=int(fields['id'][0]);action=fields['action'][0]
        if not hmac.compare_digest(fields['token'][0],token(i,action)):
            return h.send_error(403)
        name,sep,previous=action.partition('@')
        if sep and name in ACTIONS:enqueue(i,name,previous)
        elif action in ('ack','close'):change(i,action)
        else:return h.send_error(400)
    except (ValueError,KeyError):return h.send_error(400)
    with closing(connect()) as c:
        row=c.execute("SELECT json_extract(detail,'$.room') FROM incidents WHERE id=?",(i,)).fetchone()
    from urllib.parse import urlencode
    location='/admin'+('?'+urlencode({'room':row[0]}) if row and row[0] else '')
    h.send_response(303);h.send_header('Location',location);h.end_headers()
