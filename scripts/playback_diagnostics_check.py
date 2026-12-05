"""Delay only one viewer's media; then delay a control receipt while the media remains healthy."""
import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright, expect

data=Path(os.environ.get('WATCH_DATA','/data/zjr/watch_room'))
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH','/data/zjr/enterprise_kb_agent/cache/browsers')
base='http://127.0.0.1:'+os.environ.get('WATCH_PORT_A','19841')

async def check():
    async with async_playwright() as p:
        browser=await p.chromium.launch(args=['--no-proxy-server','--autoplay-policy=no-user-gesture-required'])
        host,peer=[await browser.new_page() for _ in range(2)]
        release=asyncio.Event()
        delayed=set()
        async def hold_media(route):
            await release.wait()
            await route.continue_()
        async def bridge(ws):
            upstream=ws.connect_to_server()
            def send(text):
                msg=json.loads(text)
                if msg.get('delayTest'):delayed.add(msg['request'])
                upstream.send(text)
            def receive(text):
                key=json.loads(text).get('request')
                if key in delayed:
                    delayed.remove(key)
                    asyncio.get_running_loop().call_later(1.6,ws.send,text)
                else:
                    ws.send(text)
            ws.on_message(send)
            upstream.on_message(receive)
        try:
            await peer.route('**/media/demo.webm',hold_media)
            await peer.route_web_socket('**/ws/rooms/*',bridge)
            room=await (await host.request.post(base+'/api/rooms',data={})).json()
            url=base+'/?room='+room['room']
            await host.goto(url)
            await peer.goto(url,wait_until='domcontentloaded')
            settings=peer.locator('#playback-settings > summary')
            entry=peer.locator('#diagnostics > summary')
            await expect(entry).to_be_hidden()
            await settings.click()
            await entry.click()
            await settings.click()
            await expect(entry).to_be_hidden()
            await settings.click()
            await expect(peer.get_by_role('button',name='保存诊断记录')).to_be_hidden()
            await entry.click()
            panel=peer.locator('#diagnostics')
            await expect(panel).to_have_attribute('data-finding','idle')
            await host.locator('#toggle').click()
            await expect(panel).to_have_attribute('data-finding','buffering')
            await host.wait_for_function('film.currentTime>0.3')
            slow=await peer.evaluate('diagnostics.sample')
            release.set()
            await expect(panel).to_have_attribute('data-finding','playing',timeout=12000)
            await peer.evaluate("request('sync',undefined,{delayTest:true})")
            await expect(panel).to_have_attribute('data-finding','controlSlow',timeout=7000)
            control=await peer.evaluate('diagnostics.sample')
            assert control['control']['rttMs']>=1400 and control['control']['serverMs']<500
            await peer.evaluate("request('sync')")
            await expect(panel).to_have_attribute('data-finding','playing')
            # Exercise the native quality API boundary with deterministic counters.
            # This is a simulated renderer, not a hardware benchmark.
            await peer.evaluate("""() => {const start=performance.now();
                film.getVideoPlaybackQuality=()=>({totalVideoFrames:Math.floor((performance.now()-start)/40),
                    droppedVideoFrames:Math.floor((performance.now()-start)/160)});}""")
            await expect(panel).to_have_attribute('data-finding','dropping',timeout=7500)
            async with peer.expect_download() as download:
                await panel.get_by_role('button',name='保存诊断记录').click()
            report=json.loads((await (await download.value).path()).read_text())
            codes={event.get('code') for event in report['events']}
            assert {'buffering','controlSlow','dropping'}<=codes and room['controlToken'] not in json.dumps(report)
            await peer.wait_for_function('sent.size===0')
            log=(data/'logs/node-a.log').read_text()[-80000:]
            assert 'playback_report node=node-a room='+room['room'] in log and 'member='+report['member'] in log
            await settings.click()
            await peer.locator('#fullscreen').click()
            await peer.wait_for_function("document.fullscreenElement===document.getElementById('theater')")
            await peer.locator('#fs-options').click()
            await expect(entry).to_be_hidden()
            await settings.click()
            await entry.click()
            await panel.get_by_role('button',name='保存诊断记录').scroll_into_view_if_needed()
            await expect(panel.get_by_role('button',name='保存诊断记录')).to_be_in_viewport()
            out={'media_hold':slow,'control_delay':control,'simulated_frame_drops':report['latest'],
                 'report_matched_node_log':True}
            (data/'checks/playback-diagnostics.json').write_text(json.dumps(out,indent=2)+'\n')
            print(json.dumps(out,indent=2))
        finally:
            release.set()
            await browser.close()

asyncio.run(asyncio.wait_for(check(),55))
