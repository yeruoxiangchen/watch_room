"""Exercise the shipped comment UI, actual video frames and both Redis-backed nodes."""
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
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")
if (data / "cache/fonts.conf").exists():
    os.environ.setdefault("FONTCONFIG_FILE", str(data / "cache/fonts.conf"))
nodes = ["http://127.0.0.1:" + os.getenv(key, default)
         for key, default in [("WATCH_PORT_A", "19841"), ("WATCH_PORT_B", "19842")]]

async def create(page, mode="friends"):
    response = await page.request.post(nodes[0] + "/api/rooms", data={"mode": mode, "hostOnly": True})
    assert response.ok
    return await response.json()

async def join(page, node, room):
    await page.goto(nodes[node] + "/?room=" + room, wait_until="domcontentloaded")
    await page.wait_for_function("ready && !!state")
    await page.evaluate("""() => {
        window.shown = [];
        new MutationObserver(records => {
          for (const record of records) for (const node of record.addedNodes) {
            if (node.nodeType === 1 && node.childNodes.length === 1 &&
                node.firstChild.nodeType === 3) shown.push({text:node.textContent, frame:film.currentTime});
          }
        }).observe(document.getElementById('bullet-layer'), {subtree:true, childList:true});
    }""")

async def send(page, text):
    await page.locator("#bullet-text").fill(text)
    await page.locator("#bullet-send").click()
    await expect(page.locator("#bullet-text")).to_have_value("")
    await expect(page.locator("#bullet-status")).to_have_text("已发送")

async def visible(page, text):
    await page.wait_for_function("text => shown.some(item => item.text === text)", arg=text)
    return await page.evaluate("text => shown.filter(item => item.text === text)", text)

async def seek(page, position):
    await page.locator("#timeline").evaluate("""(el, pos) => {
        el.value = pos; el.dispatchEvent(new Event('change'));
    }""", position)
    await page.wait_for_function("p => !pending && !film.seeking && Math.abs(film.currentTime - p) < .05", arg=position)

async def ui(browser):
    host, guest, slow, elsewhere = [await browser.new_page() for _ in range(4)]
    release = asyncio.Event()
    async def hold(route):
        await release.wait()
        await route.continue_()
    try:
        room = await create(host)
        await host.goto(nodes[0])
        await host.evaluate("r => sessionStorage.setItem('watch-control:' + r.room, r.controlToken)", room)
        await join(host, 0, room["room"])
        await join(guest, 1, room["room"])
        await slow.route("**/media/demo.webm", hold)
        await join(slow, 0, room["room"])
        await join(elsewhere, 1, (await create(elsewhere))["room"])
        await seek(host, 9)
        await guest.wait_for_function("bullets.mediaPosition() >= 8.95")
        await expect(guest.locator("#timeline")).to_be_disabled()
        first = "你看，太阳刚好落在山脊上。"
        await send(guest, first)
        for page in (host, guest):
            assert len(await visible(page, first)) == 1
        await slow.wait_for_function("t => bullets.queue.some(e=>e.text===t)", arg=first)
        assert await slow.evaluate("shown.length === 0 && film.readyState === 0")
        await asyncio.sleep(1.7)
        await host.screenshot(path=out/"danmaku-room.png", full_page=True)
        release.set()
        observed = await visible(slow, first)
        assert len(observed) == 1 and abs(observed[0]["frame"] - 9) < .1, observed
        assert await elsewhere.evaluate("shown.length === 0")
        await host.locator("#bullet-visible").uncheck()
        await send(guest, "<b>只在开启弹幕的一端显示</b>")
        await visible(guest, "<b>只在开启弹幕的一端显示</b>")
        assert await guest.locator("#bullet-layer b").count() == 0
        await host.locator("#bullet-visible").check()
        await seek(host, 2)
        await guest.wait_for_function("state.position === 2 && !film.seeking")
        assert await guest.locator("#bullet-layer").inner_text() == ""
        await seek(host, 9)
        await guest.wait_for_function("bullets.mediaPosition() >= 8.95")
        # Reconnect, then verify a new broadcast crosses the new connection.
        await guest.evaluate("window.oldSocket = socket; socket.close()")
        await guest.wait_for_function("socket !== oldSocket && ready && socket.readyState === 1")
        await send(host, "重连后收到这一条")
        await visible(guest, "重连后收到这一条")
        await visible(host, "重连后收到这一条")
        host_texts = [r["text"] for r in await host.evaluate("shown")]
        assert host_texts == [first, "重连后收到这一条"], host_texts
        assert [r["text"] for r in await guest.evaluate("shown")].count(first) == 1
        await host.locator("#toggle").click()
        await guest.wait_for_function("!film.paused && bullets.mediaPosition() > 9.25")
        await send(guest, "播放中也能发")
        await visible(host, "播放中也能发")
        return {"mode": "friends, host-only controls", "sender_node": "node-b", "receiver_node": "node-a",
                "blocked_viewer_before_media": 0, "first_shown_after_media_s": observed[0]["frame"],
                "sender_copies": 1, "isolated_room_copies": 0, "hide_seek_reconnect": "passed",
                "paused_and_playing": "passed", "plain_text_rendering": "passed"}
    finally:
        release.set()
        for page in (host, guest, slow, elsewhere):
            await page.close()

RAW = """async ({room, index, optIn}) => {
    window.clients ??= []; const ws = new WebSocket('ws://' + location.host + '/ws/rooms/' + room);
    const log = []; clients[index] = {ws,log};
    await new Promise((resolve, reject) => {
        ws.onerror = reject;
        ws.onopen = () => ws.send(JSON.stringify({op:'sync', comments:optIn, request:'registered'}));
        ws.onmessage = event => {
            const msg = JSON.parse(event.data); log.push(msg);
            if (msg.request === 'registered') resolve();
        };
    });
}"""

async def protocol(browser):
    page = await browser.new_page()
    await page.goto(nodes[0])
    room = await create(page, "screening")
    async def attach(index, opt_in=True):
        await page.evaluate(RAW, {"room":room["room"], "index":index, "optIn":opt_in})
    async def packet(index, msg):
        return await page.evaluate("""async ([i,m]) => {
            const {ws,log} = clients[i]; const start = log.length;
            ws.send(JSON.stringify(m));
            const end = performance.now() + 5000;
            while (performance.now() < end) {
                const got = log.slice(start).find(v => m.op === 'comment' ?
                    v.type === 'comment_ack' && v.id === m.id : v.request === m.request);
                if (got) return got;
                await new Promise(r => setTimeout(r, 5));
            }
            throw Error('missing response');
        }""", [index,msg])
    def comment(**fields):
        return dict({"op":"comment", "id":str(uuid4()), "text":"测试", "position":0, "timeline":0}, **fields)
    try:
        for i in range(13):
            await attach(i)
        await attach(13, False)
        original = comment()
        assert (await packet(0,original))["result"] == "accepted"
        assert (await packet(0,original))["result"] == "duplicate"
        for invalid in [comment(text=" "), comment(text="x"*81), comment(position=-1), comment(text="a\nb")]:
            assert (await packet(0,invalid))["result"] == "invalid"
        assert (await packet(0,comment(position=30)))["result"] == "moved"
        for _ in range(4):
            assert (await packet(0,comment()))["result"] == "accepted"
        assert (await packet(0,comment()))["result"] == "limited"
        # Other participants can still send until the independent room limit is hit.
        bursts = [[comment() for _ in range(5)] for _ in range(11)]
        await page.evaluate("""sets => sets.forEach((set,i) =>
            set.forEach(m => clients[i+1].ws.send(JSON.stringify(m))))""", bursts)
        await page.wait_for_function("clients.slice(0,12).every(c => c.log.filter(m => m.result === 'accepted').length === 5)")
        assert (await packet(12,comment()))["result"] == "limited"
        ack = await packet(0,{"op":"seek","position":3,"request":"control","version":1,"token":room["controlToken"]})
        assert ack["state"]["version"] == 2 and ack["state"]["timeline"] == 1
        assert (await packet(12,comment()))["result"] == "moved"
        await page.wait_for_function("clients.every(c => c.log.some(m=>m.state?.version===2))")
        assert await page.evaluate("clients[13].log.every(m=>!!m.state)")
        assert await page.evaluate("id=>clients[12].log.filter(m=>m.type==='comment' && m.id===id).length",original["id"]) == 1
        return {"accepted_in_burst_including_first":60,"client_limit_per_10s":5,"room_limit_per_10s":60,
                "seek_delivered_to_connections":14,"legacy_client_received_only_state":True,
                "dedup_invalid_and_stale_epoch":"passed"}
    finally:
        await page.close()

async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=["--no-sandbox"])
        try:
            results = {"ui":await ui(browser),"wire":await protocol(browser)}
        finally:
            await browser.close()
    target = out/"danmaku.json"
    target.write_text(json.dumps(results, ensure_ascii=False, indent=2)+"\n")
    print(target.read_text())

asyncio.run(asyncio.wait_for(main(), 100))
