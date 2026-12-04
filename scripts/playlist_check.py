"""Two independent browsers, two Java nodes and the actual video element, including racing film endings."""
import asyncio
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from playwright.async_api import async_playwright, expect

data = Path(sys.argv[1])
out = data / "checks"
out.mkdir(exist_ok=True)
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")
if (data / "cache/fonts.conf").exists():
    os.environ.setdefault("FONTCONFIG_FILE", str(data / "cache/fonts.conf"))
a, b = ["http://127.0.0.1:" + os.getenv(k,default) for k,default in
        [("WATCH_PORT_A","19841"),("WATCH_PORT_B","19842")]]

# Hold only the browsers' outgoing film-end notifications until both have reached the actual end.
probe = """(() => {
    window.commentAcks = new Map(); window.held = []; window.holdEnd = false; window.receipts = new Map();
    const Native = WebSocket;
    window.WebSocket = class extends Native {
      constructor(...args) {
        super(...args);
        this.addEventListener('message',e => {
          const msg = JSON.parse(e.data); if (msg.request) receipts.set(msg.request, msg); if(msg.type==='comment_ack') commentAcks.set(msg.id,msg.result);
        });
      }
      send(body) {
        if (holdEnd && JSON.parse(body).op === 'ended') { held.push(JSON.parse(body)); return; }
        super.send(body);
      }
    };
})()"""

async def rpc(page, op, **args):
    req = 'probe-'+str(uuid4())
    await page.evaluate("""([op,args,request])=>socket.send(JSON.stringify({
        version:state.version,instance:state.instance,queueVersion:state.queueVersion,op,request,...args}))""",
        [op,args,req])
    await page.wait_for_function("key=>receipts.has(key)",arg=req)
    return await page.evaluate("key=>receipts.get(key)",req)

async def add(page,title,source):
    await page.locator("#queue-source").fill(source)
    await page.locator("#queue-title").fill(title)
    await page.locator("#queue-form button").click()
    await expect(page.locator("#queue-source")).to_have_value("")

async def check():
    async with async_playwright() as pw:
        desktop, mobile = [await pw.chromium.launch() for _ in range(2)]
        try:
            host = await desktop.new_page(viewport={"width":1280,"height":900})
            peer = await mobile.new_page(**pw.devices["Pixel 7"])
            for pg in (host,peer):
                await pg.add_init_script(probe)
            await host.goto(a)
            await host.locator('#mode').select_option('friends')
            await host.locator('#hostOnly').check()
            await host.locator('input[name=start][value=link]').check()
            await host.locator('#source').fill('/media/demo.webm')
            await host.locator('#gather').uncheck()
            await host.locator('#create button').click()
            await host.wait_for_url('**/?room=*')
            await peer.goto(b+'/?'+host.url.split('?')[1])
            for pg in (host,peer):
                await pg.wait_for_function("ready && bullets.mediaPosition() !== null")
                await rpc(pg,'sync',viewer=await pg.evaluate("playlist.viewer"))
            original = await host.evaluate("state.instance")
            playlist_src = a+'/media/demo.webm?clip=shared'
            await add(peer, '片 B', playlist_src)
            await add(host, '片 C', playlist_src)
            await add(peer, '待移除', playlist_src)
            await expect(host.locator('#queue-items li')).to_have_count(3)
            await expect(peer.locator('#queue-next')).to_be_hidden()
            assert (await rpc(peer,'next'))['type']=='forbidden'
            assert (await rpc(peer,'enqueue',source='file:///tmp/file',title='bad',item=str(uuid4())))['type']=='invalid'
            # Duplicate add must still be acknowledged without appending a second copy.
            entry=await host.evaluate("state.queue[0]")
            assert (await rpc(peer,'enqueue',item=entry['id'],source=entry['source'],title=entry['title']))['type']=='state'
            row=host.locator('#queue-items li').filter(has_text='片 C')
            previous_queue = await host.evaluate("state.queueVersion")
            await row.get_by_role('button',name='上移').click()
            await expect(host.locator('#queue-items li').first).to_contain_text('片 C')
            assert (await rpc(host,'next',queueVersion=previous_queue,token=await host.evaluate('token')))['type']=='conflict'
            await row.get_by_role('button',name='下移').click()
            await expect(host.locator('#queue-items li').first).to_contain_text('片 B')
            await host.locator('#queue-items li').filter(has_text='待移除').get_by_role('button',name='移除').click()
            await expect(peer.locator('#queue-items li')).to_have_count(2)
            assert await host.evaluate("state.version") == 1, 'queue edits should preserve playback version'
            await host.screenshot(path=out/'playlist-room.png', full_page=True)
            for pg in (host,peer): await pg.evaluate("holdEnd=true")
            await host.locator('#timeline').evaluate("el=>{el.value=film.duration-1.2;el.dispatchEvent(new Event('change'))}")
            await host.wait_for_function("!pending && !film.seeking && film.currentTime>40")
            await host.locator('#toggle').click()
            await asyncio.gather(*(pg.wait_for_function("held.length>0") for pg in (host,peer)))
            events = [await pg.evaluate("held[0]") for pg in (host,peer)]
            assert all(e['instance']==original and e['duration']>40 for e in events)
            async def deliver(pg,event):
                await pg.evaluate("e=>{holdEnd=false;socket.send(JSON.stringify(e))}",event)
                await pg.wait_for_function("id=>receipts.has(id)",arg=event['request'])
                return await pg.evaluate("id=>receipts.get(id).type",event['request'])
            outcomes=await asyncio.gather(*(deliver(pg,e) for pg,e in zip((host,peer),events)))
            assert sorted(outcomes)==['conflict','state'], outcomes
            for pg in (host,peer):
                await pg.wait_for_function("state.title==='片 B' && state.playing && !film.paused && film.currentTime<10")
                assert await pg.evaluate("state.queue.map(i=>i.title)")==['片 C']
            stale=events[0]
            assert (await rpc(host,'ended',instance=original,version=stale['version'],duration=stale['duration']))['type']=='conflict'
            old_epoch = await host.evaluate("state.timeline-1")
            await host.evaluate("t => socket.send(JSON.stringify({op:'comment',id:'98765678-1234-4567-8000-123456789012',text:'上一片',position:0,timeline:t}))",old_epoch)
            # Observe the wire receipt explicitly (a stale broadcast should never reach the new film).
            await host.wait_for_function("commentAcks.get('98765678-1234-4567-8000-123456789012')==='moved'")
            await peer.reload()
            await peer.wait_for_function("ready && state.title==='片 B' && !film.paused && film.currentTime<12")
            await peer.locator('#queue-vote').tap()
            await expect(host.locator('#queue-ballot')).to_contain_text('1 / 需要 2')
            await peer.reload()
            await peer.wait_for_function("ready && film.readyState>=2")
            await peer.locator('#queue-vote').tap()
            await expect(peer.locator('#queue-status')).to_have_text('投票已处理。')
            assert await peer.evaluate("state.ballot.count===1 && state.title==='片 B'")
            b_instance=await peer.evaluate("state.instance")
            await host.locator('#queue-vote').click()
            for pg in (host,peer):
                await pg.wait_for_function("state.title==='片 C' && state.playing && film.currentTime<5")
                assert await pg.evaluate("state.instance") != b_instance
                await expect(pg.locator('#queue-empty')).to_be_visible()
            await host.locator('#timeline').evaluate("el=>{el.value=film.duration-.8;el.dispatchEvent(new Event('change'))}")
            await peer.wait_for_function("!state.playing && !state.waitUntil && state.position>40 && film.paused")
            # Empty queue stops cleanly; adding afterwards permits explicit next and selected-item play.
            await add(host,'片 D',playlist_src)
            await host.locator('#queue-next').click()
            await peer.wait_for_function("state.title==='片 D' && state.playing")
            await add(peer,'片 E',playlist_src)
            await add(peer,'片 F',playlist_src)
            await host.locator('#queue-items li').filter(has_text='片 F').get_by_role('button',name='立即播放').click()
            await peer.wait_for_function("state.title==='片 F' && state.queue[0].title==='片 E'")
            return {"nodes":[await pg.locator('#room').get_attribute('data-node') for pg in (host,peer)],
                    "devices":["desktop Chromium","Pixel 7 emulation"], "mode":"friends / host controls",
                    "end_reports":outcomes,"queue_after_race":["片 C"],"current_after_race":"片 B",
                    "same_source_new_instance":True,"votes_after_reload_and_revote":1,"votes_needed":2,
                    "reconnect_restored_playing_item":True,"empty_queue_stopped":True,
                    "add_reorder_remove_select_next_permissions":True}
        finally: await asyncio.gather(desktop.close(),mobile.close())

result = asyncio.run(asyncio.wait_for(check(),120))
(out/'playlist.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result,ensure_ascii=False,indent=2))
