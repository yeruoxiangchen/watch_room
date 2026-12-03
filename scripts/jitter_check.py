"""Inject asymmetric WebSocket delay on one viewer; sample real video-frame callbacks on both."""
import asyncio
from bisect import bisect_right
import json
import math
import os
from pathlib import Path
import sys
from playwright.async_api import async_playwright

async def trial(browser, base):
    host, peer = await browser.new_page(), await browser.new_page()
    links = []
    async def bridge(ws):
        upstream = ws.connect_to_server()
        outgoing, incoming = asyncio.Queue(), asyncio.Queue()
        delays = [(10,12),(15,14),(230,12),(10,10),(10,270),(10,12),(13,14),(14,12)]
        by_id = {}
        count = 0
        def enqueue_request(text):
            nonlocal count
            msg=json.loads(text)
            delay=0
            if msg["op"]=="sync":
                delay,reply=delays[count%len(delays)]
                count+=1
                by_id[msg["request"]]=reply
            outgoing.put_nowait((text,delay))
        def enqueue_reply(text):
            msg=json.loads(text)
            incoming.put_nowait((text,by_id.pop(msg.get("request"),0)))
        async def deliver(q,target):
            while True:
                text,ms=await q.get()
                await asyncio.sleep(ms/1000)
                target.send(text)
        ws.on_message(enqueue_request)
        upstream.on_message(enqueue_reply)
        links.extend([asyncio.create_task(deliver(outgoing,upstream)),asyncio.create_task(deliver(incoming,ws))])
    try:
        await peer.route_web_socket("**/ws/rooms/*",bridge)
        created=await (await host.request.post(base+"/api/rooms",data={})).json()
        url=base+"/?room="+created["room"]
        for pg in (host,peer):
            await pg.goto(url)
            await pg.wait_for_function("ready && film.readyState>=3")
        await host.locator("#toggle").click()
        await peer.wait_for_function("film.currentTime>.5 && !film.paused")
        for pg in (host,peer):
            await pg.evaluate("""() => { window.shown=[];window.jumps=0;
              film.addEventListener('seeking',()=>jumps++);
              function cb(now,m){ shown.push([performance.timeOrigin+m.expectedDisplayTime,m.mediaTime]);
                if(shown.length<500)film.requestVideoFrameCallback(cb); }
              film.requestVideoFrameCallback(cb);
            }""")
        await peer.evaluate("() => {window.probes=setInterval(()=>request('sync'),500)}")
        await asyncio.sleep(12)
        await peer.evaluate("clearInterval(probes)")
        a,b=await asyncio.gather(*(pg.evaluate("shown") for pg in (host,peer)))
        assert len(a)>140 and len(b)>140,(len(a),len(b))
        end=min(a[-1][0],b[-1][0])
        start=max(a[0][0],b[0][0])+100
        times=[[t for t,_ in arr] for arr in (a,b)]
        delta=[]
        for t in range(math.ceil(start),int(end),100):
            positions=[arr[bisect_right(ts,t)-1][1] for arr,ts in zip((a,b),times)]
            delta.append(abs(positions[0]-positions[1])*1000)
        delta.sort()
        return {"clock_probe_interval_ms":500,"seconds":12,"frame_samples":len(delta),
                "viewer_frame_difference_p95_ms":round(delta[math.ceil(.95*len(delta))-1],2),
                "automatic_seeks":await peer.evaluate("jumps")}
    finally:
        for task in links: task.cancel()
        await asyncio.gather(*links,return_exceptions=True)
        await peer.close()
        await host.close()

async def main():
    data=Path(sys.argv[1])
    base="http://127.0.0.1:"+os.getenv("WATCH_PORT_A","19841")
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(args=["--no-sandbox"])
        try: result=await trial(browser,base)
        finally: await browser.close()
    path=data/"checks/jitter.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(result,indent=2)+"\n")
    print(result)
asyncio.run(asyncio.wait_for(main(),60))
