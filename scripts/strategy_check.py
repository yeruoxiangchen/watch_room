"""Two actual browser origins for playback, control authority, and Redis channel membership."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from playwright.async_api import async_playwright

data = Path(sys.argv[1])
base = ["http://127.0.0.1:" + os.getenv(k, v) for k,v in (("WATCH_PORT_A","19841"),("WATCH_PORT_B","19842"))]
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")

async def slow_source(browser, mode):
    host = await browser.new_page()
    slow = await browser.new_page()
    unblocked = asyncio.Event()
    async def hold_video(route):
        await unblocked.wait()
        await route.continue_()
    try:
        created = await (await host.request.post(base[0]+"/api/rooms",data={"mode":mode})).json()
        suffix = "/?room="+created["room"]
        await slow.route("**/media/demo.webm",hold_video)
        await host.goto(base[0]+suffix)
        await slow.goto(base[1]+suffix,wait_until="domcontentloaded")
        await slow.wait_for_function("ready && state")
        await host.wait_for_function("!document.querySelector('#toggle').disabled")
        for page in (host,slow):
            await page.evaluate("""() => {
              window.framesSeen=[];
              function frame(now, meta) {
                if (meta.mediaTime>0) framesSeen.push([performance.timeOrigin+meta.expectedDisplayTime, meta.mediaTime]);
                if (framesSeen.length<90) film.requestVideoFrameCallback(frame);
              }
              film.requestVideoFrameCallback(frame);
            }""")
        start = time.time()*1000
        await host.locator("#toggle").click()
        await asyncio.sleep(1.5)
        advanced = await host.evaluate("film.currentTime")
        assert (advanced < .05 if mode=="friends" else advanced > .4), (mode,advanced)
        unblocked.set()
        for page in (host,slow):
            await page.wait_for_function("framesSeen.length>=3", timeout=12000)
        frames = [await page.evaluate("framesSeen[0]") for page in (host,slow)]
        assert mode!="friends" or frames[1][1]<.55, frames
        return {"held_media_ms":1500,"healthy_position_before_release_s":advanced,
                "healthy_first_moving_frame_from_click_ms":round(frames[0][0]-start),
                "first_moving_frame_gap_ms":round(abs(frames[0][0]-frames[1][0])),
                "slow_first_frame_media_time_s":frames[1][1]}
    finally:
        unblocked.set()
        await slow.close()
        await host.close()

async def boundaries(browser):
    # A host and a viewer on distinct nodes use the production wire protocol.
    raw = """async id => {
      window.inbox=new Map(); let n=0;
      const w=new WebSocket('ws://'+location.host+'/ws/rooms/'+id); window.w=w;
      window.call=(op,version,position,token)=>new Promise(resolve=>{
        const request=String(++n); inbox.set(request,resolve);
        w.send(JSON.stringify({op,version,position,request,token}));
      });
      await new Promise(resolve=>{w.onmessage=e=>{
        const msg=JSON.parse(e.data); window.latest=msg.state;
        if (msg.request && inbox.has(msg.request)) {inbox.get(msg.request)(msg); inbox.delete(msg.request);}
        resolve();
      }});
    }"""
    pages = [await browser.new_page() for _ in base]
    host, viewer = pages
    try:
        created = await (await host.request.post(base[0]+"/api/rooms",data={"mode":"friends","hostOnly":True})).json()
        rid, token = created["room"], created["controlToken"]
        async def op(pg, action, v=0, pos=0, key=""):
            return await pg.evaluate("args=>call(...args)",[action,v,pos,key])
        for page,origin in zip(pages,base):
            await page.goto(origin)
            await page.evaluate(raw,rid)
        def subscribers():
            cli = os.getenv("REDIS_CLI") or shutil.which("redis-cli") or "/data/zjr/video_clip_studio/tools/redis/src/redis-cli"
            result = subprocess.check_output([cli,"-p",os.getenv("WATCH_REDIS_PORT","19849"),
                "--raw","PUBSUB","NUMSUB","watch:v2:changes:"+rid],text=True)
            return int(result.splitlines()[-1])
        assert subscribers()==2
        assert (await op(viewer,"seek",1,3))["type"]=="forbidden"
        assert token not in json.dumps(await op(viewer,"sync"))
        first=(await op(host,"play",1,key=token))["state"]
        second=(await op(host,"seek",first["version"],18,token))["state"]
        await op(host,"ready",second["version"])
        stale=(await op(viewer,"ready",first["version"]))["state"]
        assert stale["version"]==second["version"] and stale["waitUntil"]
        cancel=(await op(host,"pause",second["version"],key=token))["state"]
        assert not (await op(viewer,"ready",second["version"]))["state"]["playing"]
        third=(await op(host,"play",cancel["version"],key=token))["state"]
        await op(host,"ready",third["version"])
        await viewer.evaluate("w.close()")
        await host.wait_for_function("latest.playing")
        await asyncio.sleep(2.3)
        assert subscribers()==1
        await viewer.evaluate(raw,rid)
        assert subscribers()==2
        # A mid-round join cannot extend the old cohort. The connected viewer never reports ready.
        fourth=(await op(host,"seek",(await op(host,"sync"))["state"]["version"],24,token))["state"]
        late=await browser.new_page()
        try:
            await late.goto(base[1]); await late.evaluate(raw,rid)
            await op(host,"ready",fourth["version"])
            assert (await op(viewer,"ready",fourth["version"]))["state"]["playing"]
            fifth=(await op(host,"seek",(await op(host,"sync"))["state"]["version"],28,token))["state"]
            await op(host,"ready",fifth["version"])
            await asyncio.sleep(6.1)
            last=(await op(host,"sync"))["state"]
            assert last["playing"] and last["at"] == fifth["waitUntil"] + 300
        finally:
            await late.close()
        return {"stale_ready_ignored":True,"manual_pause_preserved":True,"late_join_excluded":True,
                "disconnect_releases_cohort":True,"wait_timeout_seconds":6,"viewer_controls_rejected":True,
                "redis_subscribing_nodes_before_leave_after_grace_rejoin":[2,1,2]}
    finally:
        for page in pages: await page.close()

async def main():
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(args=["--no-sandbox"])
        try:
            result = {mode:await slow_source(browser, mode) for mode in ("screening","friends")}
            result["boundaries"]=await boundaries(browser)
        finally:
            await browser.close()
    out=data/"checks/strategy.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result,indent=2)+"\n")
    print(out.read_text())
asyncio.run(asyncio.wait_for(main(), 90))
