"""Three browser profiles: actual WebRTC playback, voluntary switching, host-only publishing."""
import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright

DATA=Path(os.environ.get("WATCH_DATA","/data/zjr/watch_room"))
A=os.environ.get("WATCH_CHECK_ORIGIN","http://127.0.0.1:19841")
B=os.environ.get("WATCH_CHECK_PEER_ORIGIN",A)
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")

async def run():
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(channel="chromium",ignore_default_args=["--mute-audio"],args=["--no-sandbox","--no-proxy-server",
            "--auto-select-tab-capture-source-by-title=WatchRoom broadcast test",
            "--autoplay-policy=no-user-gesture-required","--disable-renderer-backgrounding","--disable-background-timer-throttling"])
        try:
            contexts=[await browser.new_context() for _ in range(3)]
            host,viewer,own=[await ctx.new_page() for ctx in contexts]
            for p in (host,viewer,own):
                p.on('pageerror',lambda e:print('pageerror',e,flush=True))
            res=await host.request.post(A+"/api/rooms",data={"source":"/api/live-clock/index.m3u8","liveHls":True})
            assert res.ok
            room=await res.json()
            await host.goto(A);await host.evaluate("([r,t])=>localStorage.setItem('watch-control:'+r,t)",[room['room'],room['controlToken']])
            await asyncio.gather(*(p.goto(base+'/?room='+room['room']) for p,base in ((host,A),(viewer,B),(own,A))))
            await asyncio.gather(*(p.wait_for_function("ready && state.liveHls") for p in (host,viewer,own)))
            assert not await viewer.locator('#cast-start').is_visible()
            await viewer.evaluate("""()=>{socket.addEventListener('message',e=>{const m=JSON.parse(e.data);
                if(m.type==='cast_receipt')window.testCastReceipt=m.result;});
                cast.send('cast_start',roomUUID(),{token:party.secret});}""")
            await viewer.wait_for_function("window.testCastReceipt==='forbidden'")
            # An actual captured tab supplies video and an audible tone; it contains no platform credentials.
            player=await host.context.new_page()
            await player.goto(A+'/')
            await player.set_content("""<title>WatchRoom broadcast test</title><body style="background:#30f">
              <button>Play</button><script>document.querySelector('button').onclick=()=>{
                window.ctx=new AudioContext();const o=ctx.createOscillator(),g=ctx.createGain();g.gain.value=.15;
                o.connect(g).connect(ctx.destination);o.start();ctx.resume();
                setInterval(()=>document.body.style.backgroundColor='hsl('+(Date.now()/10%360)+' 80% 50%)',80);};</script>""")
            await player.locator('button').click()
            await host.bring_to_front()
            await host.locator('#sharing-settings > summary').click()
            await host.locator('#cast-input').select_option('tab')
            await host.locator('#cast-start').click()
            await viewer.wait_for_function("!!cast.available",timeout=15000)
            await viewer.locator('#cast-source').select_option('host')
            await viewer.wait_for_function("cast.video.videoWidth>0 && cast.video.currentTime>.3",timeout=22000)
            await viewer.locator('#sound').click()
            async def report(p):
                return await p.evaluate("""async()=>{let pc=[...cast.peers.values()][0];
                    return [...(await pc.getStats()).values()].filter(r=>r.type==='inbound-rtp').map(r=>({kind:r.kind,bytes:r.bytesReceived,frames:r.framesDecoded,energy:r.totalAudioEnergy}));}""")
            for _ in range(28):
                media=await report(viewer)
                if any(r['kind']=='audio' and (r['energy'] or 0)>0 for r in media):break
                await asyncio.sleep(.35)
            else:
                sender=await host.evaluate('async()=>{const pc=[...cast.peers.values()][0];return [...(await pc.getStats()).values()].filter(r=>r.type==="media-source").map(r=>[r.kind,r.audioLevel,r.totalAudioEnergy])}')
                raise AssertionError(('no received audio energy',media,sender,await player.evaluate('ctx.state')))
            assert await own.evaluate("!cast.watching && !film.hidden && !cast.peers.size")
            await viewer.locator('#cast-source').select_option('self')
            await host.wait_for_function("cast.peers.size===0")
            assert await viewer.evaluate("!cast.video.srcObject && !film.hidden")
            await asyncio.gather(*(p.locator('#cast-source').select_option('host') for p in (viewer,own)))
            await asyncio.gather(*(p.wait_for_function("cast.video.currentTime>.2 && cast.video.videoWidth>0") for p in (viewer,own)))
            await host.locator('#cast-stop').click()
            await asyncio.gather(*(p.wait_for_function("!cast.watching && !cast.available && !film.hidden") for p in (viewer,own)))
            assert await host.evaluate("!cast.stream && cast.peers.size===0")
            # A directly playable HLS stream can be shared without selecting a separate tab.
            await host.wait_for_function("film.videoWidth>0 && !film.paused",timeout=18000)
            await host.locator('#cast-input').select_option('current')
            await host.locator('#cast-start').click()
            await viewer.wait_for_function("!!cast.available",timeout=10000)
            await viewer.locator('#cast-source').select_option('host')
            await viewer.wait_for_function("cast.video.videoWidth>0 && cast.video.currentTime>.2",timeout=16000)
            await host.close()
            await viewer.wait_for_function("!cast.watching && film.videoWidth>0 && !film.paused",timeout=20000)
            result={"direct_hls_capture":True,"restored_after_publisher_disconnect":True,"inbound":media,"consumer_nodes":await asyncio.gather(*(p.locator('#room').get_attribute('data-node') for p in (viewer,own))),
                    "member_publish":"forbidden","independent_viewing":True,"two_receivers":True,"restored_on_stop":True}
            out=DATA/'checks/host-cast.json';out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2));print(result)
        finally:await browser.close()
asyncio.run(run())
