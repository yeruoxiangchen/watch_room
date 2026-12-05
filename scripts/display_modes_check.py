"""Check local viewing modes with two viewers and inspect the live quality actually decoded."""
import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright, expect

os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH','/data/zjr/enterprise_kb_agent/cache/browsers')
origin = os.getenv('WATCH_TEST_ORIGIN', 'https://10.102.33.100:19843')
data = Path(os.getenv('WATCH_DATA', '/data/zjr/watch_room'))

async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=['--no-sandbox','--no-proxy-server','--autoplay-policy=no-user-gesture-required'])
        a, b = [await browser.new_page(ignore_https_errors=True) for _ in range(2)]
        errors = []
        a.on('pageerror', lambda error: errors.append(str(error)))
        result = {}
        async def create(source):
            response = await a.request.post(origin+'/api/rooms',data={'name':'显示模式检查','source':source})
            assert response.ok, response.status
            return origin+'/?room='+(await response.json())['room']
        url = await create('/media/demo.webm')
        await asyncio.gather(a.goto(url),b.goto(url))
        await a.locator('#toggle').click()
        for pg in (a,b):
            await pg.wait_for_function('!film.paused && film.currentTime>.1')
        await a.locator('#mini-toggle').click()
        await a.wait_for_function("getComputedStyle(document.querySelector('.screen')).position==='fixed'")
        assert not await b.locator('#theater').evaluate("e=>e.classList.contains('web-mini')")
        await a.locator('#mini-restore').click()
        await a.locator('#fullscreen').click()
        await a.wait_for_function("document.fullscreenElement?.id==='theater'")
        assert not await b.evaluate('!!document.fullscreenElement')
        bounds=await a.locator('#film').bounding_box()
        assert bounds['width']==await a.evaluate('innerWidth') and bounds['height']==await a.evaluate('innerHeight')
        await a.locator('#fs-options').click()
        await expect(a.locator('#viewer-settings')).to_be_visible()
        assert await a.locator('#film').bounding_box()==bounds
        await a.mouse.move(100,100)
        await a.wait_for_function("document.querySelector('#theater').classList.contains('controls-idle')",timeout=5500)
        await expect(a.locator('#viewer-settings')).to_be_hidden()
        await a.locator('#settings-edge').hover()
        await a.locator('#settings-edge').click()
        await expect(a.locator('#voice-join')).to_be_visible()
        await a.locator('#settings-close').click()
        await expect(a.locator('#viewer-settings')).to_be_hidden()
        assert await b.locator('#viewer-settings').is_visible()
        result['fullscreen_overlay_auto_hide']=True
        await a.locator('#fullscreen').click()
        await a.locator('#pip-toggle').click(timeout=5000)
        await a.wait_for_function('document.pictureInPictureElement===film',timeout=6000)
        assert not await b.evaluate('!!document.pictureInPictureElement')
        await a.locator('#pip-toggle').click()
        await a.wait_for_function('!document.pictureInPictureElement')
        result.update(mini=True,fullscreen=True,system_pip=True,isolated=True)
        url=await create('https://live.bilibili.com/6')
        await a.goto(url)
        await a.wait_for_function("film.videoWidth>0 && film.readyState>=2 && !document.querySelector('#live-quality-info').hidden",timeout=50000)
        options=await a.locator('#bili-quality option').evaluate_all("opts=>opts.map(o=>({key:o.value,label:o.text}))")
        assert len({o['key'] for o in options})==len(options)
        await expect(a.locator('#bili-account-status')).to_contain_text('游客')
        if len(options)==1:
            await expect(a.locator('#bili-quality')).to_be_hidden()
        size=await a.evaluate('[film.videoWidth,film.videoHeight]')
        await expect(a.locator('#live-quality-info')).to_contain_text(' × '.join(map(str,size)))
        await a.locator('#pip-toggle').click()
        await a.wait_for_function('document.pictureInPictureElement===film',timeout=6000)
        await a.locator('#pip-toggle').click()
        result.update(live_options=options,actual_live_size=size,live_pip=True)
        assert not errors,errors
        print(json.dumps(result,ensure_ascii=False))
        (data/'checks/display-modes.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        await browser.close()

asyncio.run(main())
