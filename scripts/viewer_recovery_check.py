"""Use the real feedback, admin forms, WebSockets and video frames. Inject media faults in one browser only."""
import json
import os
import time
from urllib.parse import urlsplit
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

d=Path(os.environ['WATCH_DATA'])
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH','/data/zjr/enterprise_kb_agent/cache/browsers')
A='http://127.0.0.1:'+os.environ['WATCH_PORT_A']
B='http://127.0.0.1:'+os.environ['WATCH_PORT_B']
admin='http://127.0.0.1:'+os.environ['WATCH_OPS_PORT']+'/admin'
out={}
with sync_playwright() as p:
    browser=p.chromium.launch(args=['--no-proxy-server','--autoplay-policy=no-user-gesture-required'])
    host=browser.new_page();viewer=browser.new_page()
    ops=browser.new_context(http_credentials={'username':'admin','password':(d/'operations/secrets/console-password').read_text().strip()}).new_page()
    try:
        r=host.request.post(A+'/api/rooms',data={'hostOnly':True,'source':'/media/demo.webm'}).json()
        room=r['room']
        host.add_init_script(f"localStorage.setItem('watch-control:{room}','{r['controlToken']}')")
        host.goto(A+'/?room='+room)
        viewer.goto(B+'/?room='+room)
        host.wait_for_function('ready && film.readyState>=2')
        viewer.wait_for_function('ready && film.readyState>=2')
        ops.goto(admin+'?room='+room)
        def wait_admin(fn,seconds=18):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                ops.reload()
                value=fn()
                if value:return value
                ops.wait_for_timeout(300)
            raise AssertionError(ops.locator('main').inner_text()[-1800:])
        def report():
            old=set(ops.locator('article strong').all_text_contents())
            viewer.locator('#playback-settings').evaluate('e=>e.open=true')
            viewer.locator('#diagnostics').evaluate('e=>e.open=true')
            viewer.wait_for_function('!!diagnostics.sample')
            # The server rate-limits repeated user feedback on the same socket.
            viewer.wait_for_timeout(5100)
            with viewer.expect_download():
                viewer.get_by_role('button',name='保存诊断记录').click()
            title=wait_admin(lambda:next((v for v in ops.locator('article strong').all_text_contents() if v not in old),None))
            return ops.locator('article').filter(has=ops.get_by_text(title,exact=True))
        def result(case,text):wait_admin(lambda:text in case.inner_text())
        def act(case,action):
            case.get_by_role('button',name=action,exact=True).click()
            ops.goto(admin+'?room='+room)
        getstate='()=>({version:state.version,instance:state.instance,src:film.currentSrc,volume:film.volume})'
        original=host.evaluate(getstate)
        assert viewer.evaluate('party.member')!=host.evaluate('party.member')
        if not os.getenv('WATCH_RECOVERY_PLATFORM_ONLY'):
            # Force a persistent local offset until the command is actually handed to the player.
            case=report()
            viewer.evaluate("""()=>{const originalAlign=align;window.releaseDrift=()=>{align=originalAlign};
                align=()=>{if(viewerRecovery.job){releaseDrift();originalAlign()}};film.currentTime=8}""")
            viewer.wait_for_function('film.currentTime>7')
            act(case,'对齐这位观众的进度')
            result(case,'播放已验证恢复')
            assert abs(viewer.evaluate('film.currentTime')-host.evaluate('film.currentTime'))<=.35
            assert host.evaluate(getstate)==original
            out['resync']={'forced_offset_seconds':8,'verified_delta_seconds':abs(viewer.evaluate('film.currentTime')-host.evaluate('film.currentTime'))}
            case=report()
            host.evaluate("request('play')")
            host.wait_for_function('state.playing && film.currentTime>.5')
            viewer.wait_for_function('!film.paused && film.currentTime>.5')
            before=host.evaluate(getstate);pos=host.evaluate('film.currentTime')
            host.evaluate("film.addEventListener('loadstart',()=>window.hostReloads=(window.hostReloads||0)+1)")
            viewer.evaluate("film.pause();film.removeAttribute('src');film.load()")
            form=case.get_by_role('button',name='重载这位观众的片源').locator('..')
            submission=form.evaluate('e=>Object.fromEntries(new FormData(e))')
            denied=ops.request.post(admin,form={**submission,'token':'invalid'})
            assert denied.status==403
            # Replay the identical authenticated POST. A single recovery receipt should result.
            viewer.evaluate("film.addEventListener('loadstart',()=>window.viewerLoads=(window.viewerLoads||0)+1)")
            assert ops.request.post(admin,form=submission).ok
            assert ops.request.post(admin,form=submission).ok
            result(case,'播放已验证恢复')
            assert viewer.evaluate('window.viewerLoads')==1
            out['duplicate_operator_post']='one media load'
            out['invalid_operator_token_http']=denied.status
            assert host.evaluate(getstate)==before and host.evaluate('window.hostReloads||0')==0
            assert host.evaluate('film.currentTime')>pos
            assert viewer.evaluate('!film.paused && film.videoWidth>0 && film.currentTime>0')
            out['reload']={'other_viewer_reload_count':0,'room_version_unchanged':True,'decoded_and_advancing':True}
            case=report()
            viewer.evaluate("localPlayBlocked=true;film.pause()")
            act(case,'提示点击继续播放')
            result(case,'等待用户操作')
            expect(viewer.locator('#recovery-prompt button')).to_be_visible()
            expect(host.locator('#recovery-prompt')).to_be_hidden()
            viewer.locator('#recovery-prompt button').click()
            result(case,'播放已验证恢复')
            out['user_gesture']='waiting_user → verified'
            host.evaluate("request('pause')")
            viewer.wait_for_function('!state.playing')
            case=report()
            viewer.route('**/media/demo.webm',lambda route:route.abort())
            act(case,'重载这位观众的片源');result(case,'播放未恢复')
            assert '已关闭' not in case.locator('.row').first.inner_text()
            out['unavailable_media']='failed; incident remains open'
            viewer.unroute('**/media/demo.webm')
            case=report()
            act(case,'提示重新登录播放平台')
            result(case,'当前播放方式不支持此操作')
            assert '已关闭' not in case.locator('.row').first.inner_text()
            # Replace playback instance using the host's actual playlist operations.
            import uuid
            item=str(uuid.uuid4())
            host.evaluate("item=>request('enqueue',undefined,{item,title:'第二段',source:'/media/demo.webm'})",item)
            host.wait_for_function("state.queue?.length>0")
            host.evaluate("item=>playlist.command('playItem',{item})",item)
            viewer.wait_for_function("inst=>state.instance!==inst",arg=before['instance'])
            viewer.evaluate("request('sync')")
            act(case,'对齐这位观众的进度')
            result(case,'已换片')
            out['stale_source']='stale'
            case=report()
            viewer.close()
            act(case,'重载这位观众的片源')
            result(case,'反馈设备已离线')
            out['closed_session']='offline'
            assert host.request.post(B+'/internal/recovery',data={}).status==403
            out['unauthorized_node_dispatch_http']=403
        # An HLS live clock supplies real segments with programme timestamps.
        viewer=browser.new_page()
        r=host.request.post(A+'/api/rooms',data={'source':'/api/live-clock/index.m3u8','liveHls':True}).json()
        room=r['room'];viewer.goto(B+'/?room='+room)
        viewer.wait_for_function('film.videoWidth>0 && !film.paused')
        ops.goto(admin+'?room='+room)
        case=report();act(case,'重载这位观众的片源');result(case,'播放已验证恢复')
        out['live_hls']='decoded fresh frames after reload'
        viewer.close()
        # Only the upstream Bilibili responses are fixtures. Browser, account dialog,
        # decoder, operator and return path are the same code as a normal request.
        viewer=browser.new_context(ignore_https_errors=True).new_page()
        upstream={'login_polls':0,'qr_requests':0}
        r=host.request.post(A+'/api/rooms',data={'source':'https://www.bilibili.com/video/BV1ZR1XzLE8t/'}).json()
        room=r['room']
        def bili(route):
            path=urlsplit(route.request.url).path
            if path.endswith('/account/qr'):
                upstream['qr_requests']+=1;route.fulfill(json={'url':'https://example.org/fixture-qr'})
            elif path.endswith('/account/poll'):
                upstream['login_polls']+=1;route.fulfill(json={'state':'bound'})
            elif path.endswith('/account'):
                route.fulfill(json={'bound':bool(upstream['login_polls']),'name':'fixture'})
            elif '/account/share/' in path:
                route.fulfill(json={'enabled':False,'instance':room})
            elif path.endswith('/choices'):
                route.fulfill(json=[{'key':'mp4','quality':64}])
            elif path.endswith('/media'):
                route.fulfill(path=d/'media/demo.webm',content_type='video/webm')
            else:raise AssertionError(path)
        viewer.route('**/api/bilibili/**',bili)
        viewer.goto(os.environ['WATCH_CHECK_TLS']+'/?room='+room)
        viewer.wait_for_function('film.videoWidth>0')
        ops.goto(admin+'?room='+room)
        case=report();act(case,'提示重新登录播放平台')
        result(case,'等待用户操作')
        assert upstream['qr_requests']==0
        viewer.get_by_role('button',name='绑定我的 B 站账号').click()
        expect(viewer.locator('#bili-dialog')).to_be_visible()
        viewer.wait_for_function('biliPlayer.bound && film.videoWidth>0')
        result(case,'播放已验证恢复')
        assert upstream=={'login_polls':1,'qr_requests':1}
        out['bilibili_fixture']={'requires_user_click':True,'qr_and_poll':True,'local_video_verified':True}
        (d/'result.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
        print(json.dumps(out,ensure_ascii=False),flush=True)
    except Exception:
        if not viewer.is_closed():
            print('viewer at failure:',viewer.evaluate("()=>({ready,instance:state?.instance,media:film.readyState,error:film.error?.code,job:viewerRecovery.job?.action,ack:viewerRecovery.ack?.status,ws:socket?.readyState,notice:document.getElementById('notice').textContent})"),flush=True)
        print('completed cases:',json.dumps(out,ensure_ascii=False),flush=True)
        raise
    finally:browser.close()
