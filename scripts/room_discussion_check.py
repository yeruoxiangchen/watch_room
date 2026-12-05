"""Check named, isolated room messaging and voice inside native element fullscreen."""
import asyncio
import os
from pathlib import Path
from playwright.async_api import async_playwright, expect

data=Path(os.environ.get('WATCH_DATA','/data/zjr/watch_room'))
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH','/data/zjr/enterprise_kb_agent/cache/browsers')
if (data/'cache/fonts.conf').exists():os.environ.setdefault('FONTCONFIG_FILE',str(data/'cache/fonts.conf'))
base='https://10.102.33.100:19843'

async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(args=['--no-sandbox','--no-proxy-server','--autoplay-policy=no-user-gesture-required',
                                               '--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream'])
        a,b=[await browser.new_page(ignore_https_errors=True,permissions=['microphone'],viewport={'width':1440,'height':880}) for _ in range(2)]
        errors=[]
        for page in [a,b]:page.on('pageerror',lambda exc:errors.append(str(exc)))
        await a.goto(base)
        await a.screenshot(path=data/'checks/lobby-discussion.jpg',type='jpeg')
        reply=await a.request.post(base+'/api/rooms',data={'name':'周五放映室','source':'/media/demo.webm'})
        uid=(await reply.json())['room']
        for pg,name in [(a,'小林'),(b,'阿岚')]:
            await pg.add_init_script(f"sessionStorage.setItem('watch:nickname','{name}')")
            await pg.goto(base+'/?room='+uid)
        await a.wait_for_function("Object.values(state?.attendees||{}).some(p=>p.name==='阿岚')")
        await a.locator('#toggle').click()
        await b.wait_for_function('!film.paused && film.currentTime>0')
        await b.locator('#chat-text').fill('一起看下一幕')
        await b.locator('#chat-send').click()
        await expect(a.locator('.message-row').filter(has_text='一起看下一幕')).to_contain_text('阿岚')
        await a.locator('#fullscreen').click()
        await a.wait_for_function('document.fullscreenElement===theater')
        await a.locator('#fs-options').click()
        await a.locator('#bullet-text').fill('这个镜头很好看')
        await a.locator('#bullet-send').click()
        await expect(b.locator('.message-row').filter(has_text='这个镜头很好看')).to_contain_text('小林')
        await expect(b.locator('#bullet-layer')).to_contain_text('这个镜头很好看',timeout=8000)
        await a.locator('#chat-text').fill('看完再聊')
        await a.locator('#chat-send').click()
        await expect(b.locator('.message-row').filter(has_text='看完再聊')).to_contain_text('小林')
        await a.locator('#voice-join').click()
        await expect(a.locator('#voice-join')).to_have_text('退出语音')
        await b.locator('#voice-join').click()
        await a.wait_for_function('voice.peers.size===1 && [...voice.peers.values()][0].next>0')
        await a.locator('#voice-mute').click()
        assert not await a.evaluate('voice.stream.getAudioTracks()[0].enabled')
        await a.locator('#voice-mute').click()
        assert await a.evaluate('voice.stream.getAudioTracks()[0].enabled')
        await a.locator('#voice-join').click()
        assert await a.evaluate('document.fullscreenElement===theater && !voice.ctx')
        await a.locator('#settings-close').click()
        await a.locator('#fullscreen').click()
        await a.screenshot(path=data/'checks/room-discussion.jpg',type='jpeg')
        await b.reload()
        await expect(b.locator('.message-row')).to_have_count(3)
        await b.set_viewport_size({'width':390,'height':844})
        assert await b.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not errors,errors
        print('PASS named comments, fullscreen danmaku/send/chat, two-way controls on microphone, peer audio reception, refresh history and mobile width')
        await browser.close()

asyncio.run(main())
