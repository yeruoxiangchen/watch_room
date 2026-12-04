"""Attempt real YouTube playback and report separately from the deterministic API contract run."""
import asyncio,json,os,sys
from pathlib import Path
from playwright.async_api import async_playwright

data=Path(sys.argv[1]); base=os.getenv("WATCH_TEST_ORIGIN","http://127.0.0.1:"+os.getenv("WATCH_PORT","19840"))
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")
async def main():
 async with async_playwright() as p:
    browser=await p.chromium.launch(args=["--no-sandbox","--no-proxy-server","--autoplay-policy=no-user-gesture-required"])
    mode=os.getenv('WATCH_YT_TEST','live')
    result={'mode':mode,'origin':base}
    try:
        pages=[await browser.new_page(ignore_https_errors=True) for _ in range(2)]
        if mode=='contract':
            script=Path(__file__).with_name('youtube_fixture.js').read_text()
            for page in pages: await page.route('https://www.youtube.com/iframe_api',lambda r:r.fulfill(content_type='application/javascript',body=script))
        host,guest=pages
        room=await host.request.post(base+'/api/rooms',data={'source':'https://youtu.be/M7lc1UVf-VE','hostOnly':True})
        info=await room.json()
        assert info['source']=='https://www.youtube.com/watch?v=M7lc1UVf-VE'
        await host.goto(base);await host.evaluate("s=>sessionStorage.setItem('watch-control:'+s.room,s.controlToken)",info)
        await asyncio.gather(*(pg.goto(base+'/?room='+info['room'],wait_until='domcontentloaded') for pg in pages))
        retries=[]
        async def await_player(pg):
            for attempt in range(2):
                await pg.wait_for_function("yt.ready && yt.duration()>0 || yt.failed",timeout=50000)
                if not await pg.evaluate("yt.failed"): return
                if attempt==0:
                    retries.append(await pg.locator("#yt-error").inner_text())
                    await pg.locator("#yt-retry").click()
        await asyncio.gather(*(await_player(pg) for pg in pages))
        result["retry_messages"]=retries
        if any(await asyncio.gather(*(pg.evaluate("yt.failed") for pg in pages))):
            raise RuntimeError(' / '.join(await asyncio.gather(*(pg.locator('#yt-error').inner_text() for pg in pages))))
        assert await guest.locator('#toggle').is_disabled()
        await host.locator('#toggle').click()
        await guest.wait_for_function("yt.position()>.4 && yt.player.getPlayerState()===1",timeout=18000)
        await host.locator('#toggle').click()
        await guest.wait_for_function("yt.player.getPlayerState()===2",timeout=9000)
        await host.locator('#timeline').evaluate("e=>{e.value=9;e.dispatchEvent(new Event('change'));}")
        await guest.wait_for_function("Math.abs(yt.position()-9)<.7 && !state.playing",timeout=9000)
        result.update(passed=True,duration=await guest.evaluate("yt.duration()"),guest_position=await guest.evaluate("yt.position()"))
    except Exception as e:
        result.update(passed=False,error=str(e))
        result['players']=await asyncio.gather(*(pg.evaluate("({ready:yt.ready,error:document.querySelector('#yt-error').textContent,code:yt.player?.getPlayerState?.(),duration:yt.duration()})") for pg in pages))
        raise
    finally:
        (data/'checks').mkdir(exist_ok=True)
        (data/'checks'/('youtube-'+mode+'.json')).write_text(json.dumps(result,indent=2,ensure_ascii=False))
        print(result);await browser.close()
asyncio.run(main())
