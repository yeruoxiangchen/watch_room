"""Compare rendered live frames in three browsers and check room isolation."""
import asyncio
import json
import math
import os
import sys
import time
from pathlib import Path
from playwright.async_api import async_playwright

DATA = Path(sys.argv[1])
SOURCE = "/api/live-clock/index.m3u8"
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")
PORTS = [os.getenv("WATCH_PORT_A", "19841"), os.getenv("WATCH_PORT_B", "19842")]

async def read_frames(pages):
    # The moving progress bar is encoded into the picture, with a 60s cycle.
    return await asyncio.gather(*(p.evaluate("""() => {
      const f=live.frame;
      if (!window.clockReadback) {
        const canvas=document.createElement('canvas');canvas.width=432;canvas.height=1;
        window.clockReadback=canvas.getContext('2d',{willReadFrequently:true});
      }
      const ctx=window.clockReadback;
      const measuredAt=performance.timeOrigin+performance.now();
      ctx.drawImage(film,24,165,432,1,0,0,432,1);
      const row=ctx.getImageData(0,0,432,1).data;
      let width=0;while(width<432 && row[width*4+1]>120)width++;
      return {program:f?.program, at:f?.at, measuredAt, visual:width*60/432, rate:film.playbackRate,
              seeks:live.seeks, member:party.member, node:document.querySelector('#room').dataset.node};
    }""") for p in pages))

async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=["--no-sandbox","--no-proxy-server",
            "--autoplay-policy=no-user-gesture-required","--disable-background-timer-throttling"])
        pages = [await browser.new_page() for _ in range(4)]
        api = pages[0].request
        base = "http://127.0.0.1:" + PORTS[0]
        async def room(label):
            r=await api.post(base+"/api/rooms",data={"source":SOURCE,"liveHls":True,"name":label})
            assert r.ok, await r.text()
            return (await r.json())["room"]
        primary,other=await room("时间码直播 · 同房最快端"),await room("独立时钟直播测试")
        for i,p in enumerate(pages):
            url=f"http://127.0.0.1:{PORTS[i%2]}/?room={other if i==3 else primary}"
            await p.goto(url,wait_until="domcontentloaded")
        playable="live.sample(timing.offset)?.program && live.target && film.currentTime-film.seekable.start(0)>3.4"
        try:
            await asyncio.gather(*(p.wait_for_function(playable,timeout=35000) for p in pages))
        except Exception:
            for p in pages:
                print(await p.evaluate("()=>[document.querySelector('#time').textContent,live.error,live.frame,live.target,film.readyState,film.currentTime,film.buffered.length,live.player?.latestLevelDetails?.fragments.length]"),flush=True)
            raise
        # Record which correction the application applies to the lagging viewer.
        # Let independently joined players converge before injecting the one fault.
        for _ in range(80):
            before=await read_frames(pages)
            offsets=[r["program"]-r["at"] for r in before[:3] if r["program"]]
            if len(offsets)==3 and max(offsets)-min(offsets)<180:
                break
            await asyncio.sleep(.15)
        else:
            raise AssertionError(("baseline did not converge",before))
        fastest=max(range(3),key=lambda i:offsets[i])
        follower=(fastest+1)%3
        previous=before[fastest]
        backwards=0
        minimum_rate=10
        began=time.monotonic()
        await asyncio.gather(*(pages[i].evaluate("film.currentTime-=3") for i in (follower,3)))
        await pages[follower].wait_for_function("!film.seeking && live.frame && live.frame.media<film.currentTime+.12")
        samples=[]
        recovered=None
        while time.monotonic()-began<12:
            rows=await read_frames(pages)
            if any(x["program"] is None for x in rows):continue
            offsets=[r["program"]-r["at"] for r in rows]
            gap=max(offsets[:3])-min(offsets[:3])
            # Independent pixel check; unwrap at second 59 -> 0.
            px=[(r["visual"]-rows[0]["visual"]-(r["measuredAt"]-rows[0]["measuredAt"])/1000+30)%60-30
                for r in rows[:3]]
            elapsed=time.monotonic()-began
            samples.append((elapsed,gap,(max(px)-min(px))*1000))
            if recovered is None and gap<250 and rows[follower]["seeks"]>before[follower]["seeks"]:
                recovered=elapsed
            minimum_rate=min(minimum_rate,rows[fastest]["rate"])
            if rows[fastest]["program"] < previous["program"]-55:
                backwards+=1
            previous=rows[fastest]
            assert min(r["rate"] for r in rows)>=1
            await asyncio.sleep(.12)
        after=await read_frames(pages)
        assert recovered is not None,(before,after,samples[:4])
        assert after[3]["seeks"]==before[3]["seeks"],"different room followed this room"
        assert not backwards and minimum_rate>=1,(backwards,minimum_rate)
        print("fastest",fastest,"follower",follower,"recovery",recovered,flush=True)
        stable=[s for s in samples if s[0]>recovered+.4]
        def p95(column):
            nums=sorted(s[column] for s in stable)
            return round(nums[math.ceil(len(nums)*.95)-1],1)
        assert p95(1)<300 and p95(2)<450,(p95(1),p95(2))
        # The event must also pass the production comment gate and renderer.
        await pages[0].locator("#bullet-text").fill("时钟直播共看")
        await pages[0].locator("#bullet-send").click()
        await pages[1].locator("#bullet-layer").get_by_text("时钟直播共看",exact=True).first.wait_for(timeout=7000)
        result=dict(room=primary,source=SOURCE,viewers=3,isolated_viewers=1,
            nodes=[r["node"] for r in before],recovery_seconds=round(recovered,2),
            stable_samples=len(stable),frame_offset_p95_ms=p95(1),decoded_picture_p95_ms=p95(2),
            correction_seeks=[r["seeks"]-before[i]["seeks"] for i,r in enumerate(after)],
            original_fastest=fastest,delayed_client=follower,fastest_backward_jumps=backwards,
            fastest_min_playback_rate=minimum_rate,room_comment_received=True)
        (DATA/"checks").mkdir(exist_ok=True)
        (DATA/"checks/live-follow.json").write_text(json.dumps(result,indent=2))
        print(json.dumps(result,ensure_ascii=False),flush=True)
        await browser.close()
asyncio.run(main())
