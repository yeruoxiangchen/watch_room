"""Run with scripts/env.sh sourced. Use an isolated Redis and a fixture login provider."""
import base64
import contextlib
import http.server
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import zipfile
from urllib.parse import parse_qs, urlsplit

import requests

ROOT=Path(__file__).resolve().parents[1]
DATA=Path(os.environ['TMPDIR']).parent
expired=False
polled=False
seen=set()
class Provider(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def platform_token(self, fields, platform):
        key = 'client_id' if platform == 'huya' else 'client_key'
        assert fields[key] == [platform] and fields['client_secret'] == ['fixture']
        ok = fields['code'] == ['approved']
        data = {'open_id':'fixture-viewer', 'access_token':'fixture-token'} if ok else {}
        if platform == 'huya':
            reply = {'code':0 if ok else 1, 'data':data}
        else:
            assert fields['grant_type'] == ['authorization_code']
            reply = {'data':{**data, 'error_code':0 if ok else 1}}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(reply).encode())

    def do_POST(self):
        assert self.path == '/oauth/access_token/'
        assert self.headers['Content-Type'] == 'application/x-www-form-urlencoded'
        self.platform_token(parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode()), 'douyin')

    def do_GET(self):
        global polled
        path=self.path.split('?',1)[0]
        if path == '/open/oauth/accessToken':
            return self.platform_token(parse_qs(urlsplit(self.path).query), 'huya')
        authorized='SESSDATA=fixture-only' in self.headers.get('Cookie','')
        self.send_response(200)
        if path.endswith('/generate'):
            data={'qrcode_key':'fixture-only-key','url':'https://passport.bilibili.com/fixture'}
        elif path.endswith('/poll'):
            data={'code':0};polled=True
            self.send_header('Set-Cookie','SESSDATA=fixture-only; Path=/; Secure')
        elif path.endswith('/nav'):
            data={'uname':'fixture-user'}
        elif path=='/sample':
            assert not authorized
            self.send_header('Content-Length','4');self.end_headers();self.wfile.write(b'test');return
        elif path.endswith('/getRoomPlayInfo'):
            available=[10000,250] if authorized else [250]
            requested=int(parse_qs(urlsplit(self.path).query)['qn'][0])
            q=requested if requested in available else available[-1]
            codec={'codec_name':'avc','current_qn':q,'accept_qn':available,'base_url':'/playlist?quality='+str(q),'url_info':[{'host':'https://test.bilivideo.com','extra':''}]}
            data={'live_status':1,'playurl_info':{'playurl':{'stream':[{'protocol_name':'http_hls','format':[{'codec':[codec]}]}]}}}
        elif path=='/playlist':
            self.end_headers();self.wfile.write(b'#EXTM3U\n#EXT-X-PROGRAM-DATE-TIME:2026-12-04T12:00:00Z\n');return
        elif path.endswith('/view'):
            data={'pages':[{'cid':123},{'cid':456}]}
        elif path.endswith('/playurl'):
            seen.add(authorized)
            q=80 if authorized else 64
            track={'id':q,'width':1920,'height':1080,'codecid':7,'mimeType':'video/mp4','codecs':'avc1.640033','bandwidth':1000000,
                   'SegmentBase':{'indexRange':'20-40','Initialization':'0-19'},'baseUrl':'https://test.bilivideo.com/sample'}
            audio={**track,'mimeType':'audio/mp4','codecs':'mp4a.40.2','id':30280,'codecid':0}
            data={'format':'mp4','quality':q,'durl':[{'url':'https://test.bilivideo.com/sample','size':4}],
                  'timelength':60000,'dash':{'video':[track],'audio':[audio]}}
        else:raise AssertionError(path)
        self.end_headers()
        self.wfile.write(json.dumps({'code':-101 if expired and path.endswith('/nav') else 0,'data':data}).encode())

def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]

def main():
    global expired
    java=Path(os.getenv('JAVA_HOME','/data/zjr/open_schedule/tools/temurin25'))/'bin'
    with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as tmp, contextlib.ExitStack() as stack:
        root=Path(tmp)
        with zipfile.ZipFile(Path(os.environ.get('WATCH_BUILD_OUTPUT',DATA/'build'))/'watch-room.jar') as z:z.extractall(root)
        cp=f"{root}/BOOT-INF/classes:{root}/BOOT-INF/lib/*:{root}"
        subprocess.run([java/'javac','-cp',cp,'-d',root,ROOT/'src/test/java/lab/watch/BiliAccountFixture.java'],check=True)
        provider=http.server.ThreadingHTTPServer(('127.0.0.1',0),Provider)
        threading.Thread(target=provider.serve_forever,daemon=True).start()
        stack.callback(provider.server_close);stack.callback(provider.shutdown)
        log=stack.enter_context((DATA/"logs"/"bili-fixture-services.log").open("w"))
        def start(args,env=None):
            p=subprocess.Popen(args,env=env,cwd=root,stdout=log,stderr=subprocess.STDOUT)
            def stop():
                p.terminate()
                try:p.wait(5)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            stack.callback(stop)
            return p
        rp=port()
        start([shutil.which('redis-server') or '/data/zjr/video_clip_studio/tools/redis/src/redis-server','--bind','127.0.0.1','--port',str(rp),'--save','','--appendonly','no'])
        env={**os.environ,'WATCH_BILI_KEY':base64.b64encode(secrets.token_bytes(32)).decode(),'TEST_BILI_PORT':str(provider.server_port)}
        origin='https://room.example'
        env['WATCH_OAUTH_ORIGIN']=origin
        for site in ('huya','douyin'):
            env['WATCH_'+site.upper()+'_CLIENT_ID']=site
            env['WATCH_'+site.upper()+'_CLIENT_SECRET']='fixture'
        ports=[port(),port()]
        for i,app in enumerate(ports):
            start([java/'java','-Xmx160m','-XX:ActiveProcessorCount=2','-cp',cp,'lab.watch.BiliAccountFixture',
                   '--server.port='+str(app),'--watch.redis=redis://127.0.0.1:'+str(rp),'--watch.media='+tmp+'/media','--watch.node=test'+str(i)],env)
        sessions=[requests.Session(),requests.Session()]
        for s in sessions:s.trust_env=False
        host,guest=sessions
        def request(session,path,method='GET',node=0,**kwargs):
            headers={'X-Forwarded-Host':'room.example','X-Forwarded-Port':'443','X-Forwarded-Proto':'https','X-Watch-Account':'1',**kwargs.pop('headers',{})}
            # The test listeners are loopback HTTP. Simulate the secure-cookie
            # transport normally supplied by the TLS gateway and browser.
            headers['Cookie']='; '.join(c.name+'='+c.value for c in session.cookies)
            return session.request(method,'http://127.0.0.1:'+str(ports[node])+path,headers=headers,timeout=8,**kwargs)
        for i in range(2):
            for _ in range(120):
                try:
                    if request(guest,'/internal/ready',node=i).ok:break
                except requests.ConnectionError:pass
                time.sleep(.2)
            else:raise RuntimeError('fixture node not ready')
        for site in ('huya','douyin'):
            api='/api/live-account/'+site
            def begin():
                r=request(host,api+'/authorize','POST',headers={'Origin':origin},allow_redirects=False)
                assert r.status_code==303
                dest=urlsplit(r.headers['Location'])
                assert dest.hostname == {'huya':'udbapi.huya.com','douyin':'open.douyin.com'}[site]
                params=parse_qs(dest.query)
                assert params['redirect_uri']==[origin+api+'/callback'] and 'client_secret' not in params
                return {'state':params['state'][0],'code':'approved'}
            assert request(host,api+'/status').json()=={'configured':True,'bound':False}
            assert request(host,api+'/authorize','POST',headers={'Origin':'https://elsewhere.example'}).status_code==403
            params=begin()
            assert request(host,api+'/callback',params={**params,'code':'denied'}).status_code==502
            params=begin()
            assert request(guest,api+'/callback',params=params).status_code==400
            assert request(host,api+'/callback',node=1,params=params).status_code==200
            assert request(host,api+'/callback',params=params).status_code==400
            assert request(host,api+'/status').json()['bound']
            assert not request(guest,api+'/status').json()['bound']
            assert request(host,api+'/unlink','POST',headers={'Origin':origin},node=1).status_code==204
            assert not request(host,api+'/status').json()['bound']
            print(site,'web authorization, rejected code, isolated session, cross-node callback, replay and unlink passed',flush=True)
        prefix='/api/bilibili/account'
        video='/api/bilibili/BV1ZR1XzLE8t/1/choices'
        def bind():
            assert request(host,prefix+'/qr','POST').ok
            assert request(guest,prefix+'/poll','POST',1).json()['state']=='expired'
            r=request(host,prefix+'/poll','POST',1)
            assert r.json()['state']=='bound' and polled
            assert request(host,prefix,node=0).json()['bound']
            assert request(host,video,node=1).json()[0]['quality']==80
            assert request(guest,video,node=0).json()[0]['quality']==64
        bind()
        r=request(host,'/api/rooms','POST',json={'source':'https://www.bilibili.com/video/BV1ZR1XzLE8t/'})
        rid=r.json()['room'];control={'X-Watch-Host':r.json()['controlToken']}
        setting=prefix+'/share/'+rid;body={'enabled':True,'instance':rid}
        assert request(host,setting,headers=control).json()['canManage']
        assert not request(host,setting).json()['canManage']
        assert not request(guest,setting).json()['canManage']
        assert request(guest,setting,'POST',json=body).status_code==403
        assert request(host,setting,'POST',headers=control,json=body).ok
        shared='?sharedRoom='+rid+'&instance='+rid
        assert request(guest,video+shared,node=1).json()[0]['quality']==80
        manifest=video.replace('/choices','/manifest.mpd')+shared+'&audio=a-30280-0&video=v-80-7'
        assert 'sharedRoom='+rid+'&amp;instance='+rid in request(guest,manifest,node=1).text
        track=video.replace('/choices','/track/v-80-7')+shared
        assert request(guest,track).content==b'test'
        assert request(guest,video.replace('/choices','/track/v-80-7')).status_code==404
        live='/api/bilibili/live/6'
        def check_choices(session,params,identity,expected):
            res=request(session,live+'/choices'+params)
            assert res.headers['X-Watch-Playback-Identity']==identity
            assert [r['quality'] for r in res.json()]==expected
        check_choices(host,'','self',[10000,250])
        check_choices(guest,'','guest',[250])
        for quality in (10000,250):
            res=request(host,live+'/index.m3u8?quality='+str(quality),allow_redirects=False)
            assert res.is_redirect and res.headers['Location'].endswith('quality='+str(quality))
        assert request(guest,live+'/index.m3u8?quality=10000').status_code==409
        live_room=request(host,'/api/rooms','POST',json={'source':'https://live.bilibili.com/6'}).json()
        uid=live_room['room']
        assert request(host,prefix+'/share/'+uid,'POST',headers={'X-Watch-Host':live_room['controlToken']},
                       json={'enabled':True,'instance':uid}).ok
        check_choices(guest,'?sharedRoom='+uid+'&instance='+uid,'host',[10000,250])
        for path in (video.replace('/1/','/2/')+shared, video+shared+'-stale', video.replace('LE8t','LE8u')+shared):
            assert request(guest,path).status_code==403
        assert request(host,setting,'POST',headers=control,json={**body,'enabled':False}).ok
        assert request(guest,video+shared).status_code==403
        assert request(guest,track,node=1).status_code==403
        assert request(host,prefix+'/logout','POST').ok
        assert request(host,video,node=0).json()[0]['quality']==64
        bind();expired=True
        assert request(host,prefix,node=1).json()['expired']
        assert request(host,video,node=0).json()[0]['quality']==64
        assert seen=={True,False}
        print('PASS two nodes: QR confirmation, private account, restricted room grant, revocation, logout, provider expiry and guest fallback')

if __name__=='__main__':main()
