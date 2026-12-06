"""Exercise real room sockets, two independent extension bindings, and controlled provider players."""
import asyncio
import json
import os
import tempfile
from pathlib import Path
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
DATA=Path(os.getenv("WATCH_DATA","/data/zjr/watch_room"))
BASE=os.getenv("WATCH_CHECK_ORIGIN","http://127.0.0.1:19840")
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")
PLAYER="""<meta charset="utf-8"><title>WatchRoom controlled live</title><video muted autoplay style="width:640px;height:360px"></video><button id="quality" onclick="size(640)">高清</button><script>
const v=document.querySelector('video'), c=document.createElement('canvas');
function size(n){c.width=n;c.height=n*9/16;if(v.srcObject)v.srcObject.getTracks().forEach(t=>t.stop());v.srcObject=c.captureStream(15);v.play();}
size(320);setInterval(()=>{const ctx=c.getContext('2d');ctx.fillStyle='red';ctx.fillRect(0,0,50,50);ctx.fillText(Date.now(),60,50)},45)
</script>"""

PROVIDER_UI = {
    '虎牙': ('<div><a class="UserHd--example" title="viewer-a"></a></div>', '<ul class="player-videotype-list"><li>高清</li></ul>'),
    '斗鱼': ('<div class="Header-login-wrap"><span class="Header-userName">viewer-a</span></div>', '<ul class="tipList"><li>高清</li></ul>'),
    '抖音': ('<div id="douyin-header-menuCt"><a href="/user/viewer-a">viewer-a</a></div>', '<xg-definition><li>高清</li></xg-definition>'),
    'YouTube': ('<ytd-active-account-header-renderer><span id="account-name">viewer-a</span></ytd-active-account-header-renderer>', '<div class="ytp-quality-menu"><div class="ytp-menuitem">高清</div></div>'),
}

async def check():
    ext=str(ROOT/"desktop/live-extension")
    results={}
    async with async_playwright() as pw:
        with tempfile.TemporaryDirectory(dir=DATA/"tmp") as profile:
            ctx=await pw.chromium.launch_persistent_context(profile,channel="chromium",headless=True,args=[
                "--auto-select-tab-capture-source-by-title=WatchRoom controlled live","--disable-extensions-except="+ext,"--load-extension="+ext,"--no-sandbox","--no-proxy-server",
                "--disable-renderer-backgrounding","--disable-background-timer-throttling","--autoplay-policy=no-user-gesture-required"])
            try:
                for site in ("www.huya.com","www.douyu.com","live.douyin.com","www.youtube.com"):
                    await ctx.route("https://"+site+"/**",lambda r:r.fulfill(content_type="text/html",body=PLAYER))
                await ctx.route("**/api/public-live?*",lambda r:r.fulfill(json={"variants":[]}))
                await ctx.route("https://www.youtube.com/iframe_api",lambda r:r.fulfill(
                    content_type="text/javascript",path=str(ROOT/'scripts/youtube_fixture.js')))
                for site,url in [('虎牙','https://www.huya.com/485503'),('斗鱼','https://www.douyu.com/6979222'),
                                 ('抖音','https://live.douyin.com/335354047186'),('YouTube','https://www.youtube.com/live/abcdefghijk')]:
                    print("testing",site,flush=True)
                    res=await ctx.request.post(BASE+'/api/rooms',data={'source':url})
                    assert res.ok,await res.text()
                    item=await res.json();assert item['liveHls'] and item['source']==url
                    viewers=[];players=[]
                    for _ in range(2):
                        page=await ctx.new_page();viewers.append(page)
                        await page.goto(BASE+'/?room='+item['room'],wait_until='domcontentloaded')
                        await page.wait_for_function("ready && document.documentElement.dataset.liveBridge==='extension'")
                        if site=='YouTube':
                            await page.wait_for_function('yt.ready && yt.isLive')
                        await page.locator('#account-settings > summary').click()
                        async with ctx.expect_page() as opened: await page.locator('#personal-open').click()
                        player=await opened.value;players.append(player)
                        await player.route(url+'*',lambda r:r.fulfill(content_type='text/html; charset=utf-8',body=PLAYER))
                        await player.goto(url+'?controlled=1',wait_until='domcontentloaded')
                        try:await page.wait_for_function('personal.stats?.width===320',timeout=10000)
                        except Exception:
                            print("room",await page.evaluate("()=>[personal.started, personal.enabled, personal.stats, personal.bridge, document.querySelector('#personal-note').textContent]"),"player",player.url,await player.evaluate("()=>[document.title,document.querySelector('video')?.videoWidth,document.querySelector('video')?.paused]"),flush=True)
                            raise
                    await viewers[0].locator('#toggle').click()
                    await asyncio.gather(*(p.wait_for_function("document.querySelector('video').paused") for p in players))
                    await viewers[0].locator('#toggle').click()
                    await asyncio.gather(*(p.wait_for_function("!document.querySelector('video').paused") for p in players))
                    page, player = viewers[0], players[0]
                    refresh = page.locator('#account-refresh')
                    await refresh.click()
                    assert await page.locator('#account-bind').is_hidden()
                    identity, quality = PROVIDER_UI[site]
                    await player.evaluate('''([identity, quality]) => {
                        document.body.insertAdjacentHTML('beforeend', identity + quality);
                        const item=document.body.lastElementChild.firstElementChild;
                        item.onclick=()=>{size(640);item.setAttribute('aria-checked','true');};
                    }''',[identity, quality])
                    await refresh.click()
                    await page.locator('#account-bind').click()
                    await page.locator('#account-quality').select_option('高清')
                    await page.wait_for_function("document.querySelector('#account-status').textContent.includes('原站已选 高清')")
                    # Revalidate the saved binding when the same player reconnects.
                    await page.evaluate("personal.accountPanel.open(personal.source)")
                    await page.wait_for_function("!document.querySelector('#account-quality-label').hidden")
                    await player.evaluate("document.body.lastElementChild.previousElementSibling.remove()")
                    stale=await page.evaluate("personal.call('chooseQuality',{account:'viewer-a',label:'高清'})")
                    assert not stale.get('submitted') and stale.get('error')
                    await refresh.click()
                    await page.wait_for_function("document.querySelector('#account-status').textContent.includes('尚未验证')")
                    assert await page.locator('#account-quality-label').is_hidden()
                    await page.locator('#account-unbind').click()
                    assert await page.locator('#account-unbind').is_hidden()
                    await viewers[0].wait_for_function('personal.stats?.width===640')
                    assert await viewers[1].evaluate('personal.stats.width')==320
                    if site=='虎牙':
                        await viewers[0].bring_to_front()
                        await viewers[0].locator('#sharing-settings > summary').click()
                        await viewers[0].locator('#personal-mirror').click()
                        await viewers[0].wait_for_function("personal.stream && document.querySelector('#personal-screen').videoWidth>0",timeout=12000)
                        await viewers[0].locator('#personal-stop').click()
                        assert await viewers[0].evaluate("!personal.stream && !document.querySelector('#personal-screen').srcObject")
                    results[site]={'local_tab_preview_checked':site=='虎牙','room':True,'bind_reconnect_switch_verify_invalidate_unlink':True,'two_player_pause_resume':True,'local_quality_widths':[640,320]}
                    await asyncio.gather(*(p.close() for p in viewers+players))
            finally: await ctx.close()
    path=DATA/'checks/platform-live-controls.json';path.write_text(json.dumps({'source':'controlled provider pages; real Chromium extension and room backend','results':results},ensure_ascii=False,indent=2))
    print(results)
asyncio.run(check())
