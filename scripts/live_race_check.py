"""Open the deployed event room normally and hold one viewer for three seconds."""
import asyncio
import json
import math
import os
import sys
import time
from pathlib import Path
from playwright.async_api import async_playwright

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")

async def sample(page):
    return await page.evaluate("""() => ({
      program:live.frame?.program, display:live.frame?.at, wall:clock(), rate:film.playbackRate,
      jumps:live.seeks, node:document.querySelector('#room').dataset.node,
      width:film.videoWidth, height:film.videoHeight
    })""")

def offset(frame):
    return frame["program"] - frame["display"]

async def main(url, output):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=["--no-sandbox","--no-proxy-server"])
        pages = [await browser.new_page(ignore_https_errors=True) for _ in range(2)]
        for page in pages:
            await page.goto(url, wait_until="domcontentloaded")
        try:
            for page in pages:
                await page.wait_for_function("""state?.liveHls && !state.embed && !film.hidden &&
                  film.videoWidth > 0 && Number.isFinite(live.frame?.program) && live.target""", timeout=60000)
            for _ in range(160):
                baseline = await asyncio.gather(*(sample(p) for p in pages))
                if all(f["program"] and abs(f["wall"]-f["display"]) < 400 for f in baseline):
                    if abs(offset(baseline[0])-offset(baseline[1])) < 300:
                        break
                await asyncio.sleep(.125)
            else:
                raise RuntimeError("Two live players did not converge on startup")
            fastest = max(range(2), key=lambda i:offset(baseline[i]))
            delayed = 1-fastest
            # Suppress only the local player's autoplay for the duration of the fault.
            await pages[delayed].evaluate("()=>{film.play=()=>Promise.resolve();film.pause()}")
            try:
                await asyncio.sleep(3)
                held = await asyncio.gather(*(sample(p) for p in pages))
                induced = held[fastest]["program"] - held[delayed]["program"]
            finally:
                await pages[delayed].evaluate("()=>{delete film.play;return film.play()}")
            assert induced > 2200,held
            start=time.monotonic()
            recovered=None
            errors=[]
            previous=held[fastest]["program"]
            backwards=0
            min_rate=1
            while time.monotonic()-start < 12:
                frames=await asyncio.gather(*(sample(p) for p in pages))
                if all(f["program"] and abs(f["wall"]-f["display"]) < 400 for f in frames):
                    error=abs(offset(frames[0])-offset(frames[1]))
                    leader=frames[fastest]
                    backwards += int(leader["program"] < previous-70)
                    previous=leader["program"]
                    min_rate=min(min_rate,leader["rate"])
                    if recovered is None and error < 300 and frames[delayed]["jumps"] > held[delayed]["jumps"]:
                        recovered=time.monotonic()-start
                    elif recovered is not None:
                        errors.append(error)
                await asyncio.sleep(.12)
            assert recovered is not None and len(errors)>=20 and not backwards and min_rate>=1, (frames, recovered,len(errors),backwards,min_rate)
            p95=sorted(errors)[math.ceil(.95*len(errors))-1]
            assert p95 < 300,p95
            report=dict(url=url,nodes=[f["node"] for f in baseline],
                dimensions=[[f["width"],f["height"]] for f in baseline],injected_gap_ms=round(induced),
                recovery_seconds=round(recovered,2),p95_frame_gap_ms=round(p95,1),
                samples=len(errors),fast_viewer_backward_jumps=backwards,fast_viewer_min_rate=min_rate)
            Path(output).write_text(json.dumps(report,indent=2))
            print(json.dumps(report),flush=True)
        finally:
            await browser.close()

asyncio.run(main(*sys.argv[1:]))
