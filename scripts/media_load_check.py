"""Compare two and eight real Bilibili players. Run on a dedicated two-node instance."""
import asyncio
import json
import math
import os
import sys
from pathlib import Path
from playwright.async_api import async_playwright

urls = ["http://127.0.0.1:"+os.environ[k] for k in ("WATCH_PORT_A","WATCH_PORT_B")]
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")

async def measure(browser, api, count):
    async def counters():
        return [await (await api.get(url+"/internal/media-metrics")).json() for url in urls]
    before=await counters()
    room=await (await api.post(urls[0]+"/api/rooms",data={"source":"https://www.bilibili.com/video/BV1ZR1XzLE8t/"})).json()
    pages=await asyncio.gather(*(browser.new_page() for _ in range(count)))
    try:
        await asyncio.gather(*(pg.goto(urls[i%2]+"/?room="+room["room"],wait_until="domcontentloaded") for i,pg in enumerate(pages)))
        await asyncio.gather(*(pg.wait_for_function("firstFrameMs!==null && film.readyState>=2",timeout=45000) for pg in pages))
        first=await asyncio.gather(*(pg.evaluate("firstFrameMs") for pg in pages))
        await pages[0].locator("#toggle").click()
        await asyncio.gather(*(pg.wait_for_function("!film.paused && film.currentTime>.5 && film.videoWidth>0") for pg in pages))
        await asyncio.gather(*(pg.evaluate("request('sync')") for pg in pages))
        for _ in range(30):
            active=await counters()
            if sum(row["playingClients"] for row in active)==count:break
            await asyncio.sleep(.2)
        assert sum(row["playingClients"] for row in active)==count, active
        # Browser clocks use performance.timeOrigin, all test browsers run on the same host.
        for pg in pages:
            await pg.evaluate("""() => {window.seekAt=new Promise(resolve=>{
                function frame(now,meta){if(meta.mediaTime>=20)resolve(performance.timeOrigin+now);
                else film.requestVideoFrameCallback(frame);}film.requestVideoFrameCallback(frame);});}""")
        sent=await pages[0].evaluate("() => {const t=performance.timeOrigin+performance.now();request('seek',20);return t;}")
        presented=await asyncio.wait_for(asyncio.gather(*(pg.evaluate("seekAt") for pg in pages)),20)
        await asyncio.gather(*(pg.close() for pg in pages))
        for _ in range(30):
            after=await counters()
            if not any(row["activeMediaRequests"] or row["playingClients"] for row in after):break
            await asyncio.sleep(.2)
        def delta(key):return sum(row[key] for row in after)-sum(row[key] for row in before)
        return {"clients":count,"first_frame_ms":first,"first_frame_p95_ms":sorted(first)[math.ceil(.95*count)-1],
            "seek_to_last_frame_ms":round(max(presented)-sent),"upstream_bytes":delta("upstreamMediaBytes"),
            "response_hits":delta("completeResponseHits"),"joined_responses":delta("joinedMediaResponses"),
            "media_requests":delta("mediaRequests"),"busy_responses":delta("busyResponses"),
            "playing_clients_by_node":[r["playingClients"] for r in active]}
    finally:
        await asyncio.gather(*(pg.close() for pg in pages if not pg.is_closed()))

async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(args=["--no-proxy-server","--autoplay-policy=no-user-gesture-required",
            "--disable-backgrounding-occluded-windows","--disable-renderer-backgrounding"])
        api=await p.request.new_context()
        rows=[]
        for count in (2,8):
            rows.append(await measure(browser,api,count))
            print(json.dumps(rows[-1]),flush=True)
        dest=Path(sys.argv[1])/"checks"/"bili-media-load.json"
        dest.parent.mkdir(exist_ok=True);dest.write_text(json.dumps(rows,indent=2))
        await browser.close()
asyncio.run(main())
