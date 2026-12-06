"""Exercise real guest MP4/DASH, private QR polling, and independent quality across viewers."""
import asyncio
import json
import os
from playwright.async_api import async_playwright

BASE = os.environ.get("WATCH_TEST_ORIGIN","https://10.102.33.100:19843")
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")

async def main():
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(args=["--no-sandbox","--no-proxy-server"])
        a,b=[await browser.new_page(ignore_https_errors=True) for _ in range(2)]
        room=await a.request.post(BASE+"/api/rooms",data={"source":"https://www.bilibili.com/video/BV1ZR1XzLE8t/","name":"B站双端独立画质"})
        assert room.ok
        url=BASE+"/?room="+(await room.json())["room"]
        for p in (a,b):
            await p.goto(url,wait_until="domcontentloaded")
            await p.wait_for_function("film.videoHeight===720 && !document.querySelector('#bili-quality').disabled",timeout=60000)
        await a.locator("#toggle").click()
        await b.locator("#bili-quality").select_option("v-32-7")
        await b.wait_for_function("film.videoHeight===480 && !film.paused && film.currentTime>0.5",timeout=45000)
        await a.wait_for_function("film.videoHeight===720 && !film.paused")
        await a.locator("#toggle").click()
        for p in (a,b):
            await p.wait_for_function("film.paused && !state.playing")
        await b.wait_for_function("Math.abs(film.currentTime-state.position)<.15")
        await a.locator("#account-settings > summary").click()
        await a.locator("#bili-login").click()
        await a.wait_for_function("document.querySelector('#bili-code').getAttribute('src')?.startsWith('data:image/')")
        headers={"X-Watch-Account":"1"}
        result=await a.request.post(BASE+"/api/bilibili/account/poll",headers=headers)
        own=(await result.json())["state"]
        result=await b.request.post(BASE+"/api/bilibili/account/poll",headers=headers)
        other=(await result.json())["state"]
        assert (own,other)==("waiting","expired")
        await a.locator("#bili-login-close").click()
        print(json.dumps({"room":url,"dimensions":[await p.evaluate("[film.videoWidth,film.videoHeight]") for p in (a,b)],
                          "paused_at":[await p.evaluate("film.currentTime") for p in (a,b)],
                          "qr":[own,other]}))
        await browser.close()

asyncio.run(main())
