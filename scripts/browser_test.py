"""Exercise the actual room controls across two servers and three isolated browser profiles."""
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape
from playwright.async_api import async_playwright, expect

data = Path(sys.argv[1])
out = data / "checks"
out.mkdir(exist_ok=True)
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")
font = Path("/data/zjr/enterprise_kb_agent/cache/fonts/NotoSansCJKsc-Regular.otf")
if font.is_file():
    config = data / "cache/fonts.conf"
    config.write_text('<fontconfig><include>/etc/fonts/fonts.conf</include><dir>' + escape(str(font.parent)) +
                      '</dir><cachedir>' + escape(str(data / "cache/fontconfig")) + '</cachedir></fontconfig>')
    os.environ.setdefault("FONTCONFIG_FILE", str(config))
a = "http://127.0.0.1:" + os.getenv("WATCH_PORT_A", "19841")
b = "http://127.0.0.1:" + os.getenv("WATCH_PORT_B", "19842")
def pct95(samples):
    return sorted(samples)[(95*len(samples)+99)//100-1]

async def test():
    errors = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--no-sandbox"])
        contexts = [await browser.new_context(viewport={"width":1100, "height":840}) for _ in range(3)]
        host, peer, late = pages = [await c.new_page() for c in contexts]
        for page in pages:
            page.on("pageerror", lambda error: errors.append(str(error)))
        await host.goto(a)
        await host.locator('input[name=start][value=link]').check()
        await host.locator('#source').fill('/media/demo.webm')
        await host.locator('#gather').uncheck()
        await host.locator("#create button").click()
        await host.wait_for_url("**/?room=*")
        invitation = "?" + urlsplit(host.url).query
        await peer.goto(b + "/" + invitation)
        await expect(host.locator("#toggle")).to_be_enabled()
        await host.locator("#toggle").click()
        await peer.wait_for_function("!film.paused && film.currentTime > 0.4")
        await late.goto(b + "/" + invitation)
        await late.wait_for_function("!film.paused && film.currentTime > 0.3")
        samples = []
        # Return the media position alongside sample time, compensating for CDP delivery skew.
        for _ in range(20):
            readings = await asyncio.gather(*(pg.evaluate("() => [performance.timeOrigin+performance.now(), film.currentTime]") for pg in pages))
            aligned = [pos*1000 - timestamp for timestamp, pos in readings]
            samples.append(round(max(aligned) - min(aligned), 2))
            await asyncio.sleep(.1)
        assert pct95(samples) < 500, samples
        await contexts[2].set_offline(True)
        await expect(late.locator("#status")).to_contain_text("连接中断")
        await host.locator("#timeline").evaluate("""el => { el.value = 20; el.dispatchEvent(new Event('change')); }""")
        await peer.wait_for_function("film.currentTime >= 19.9")
        await peer.locator("#toggle").click()
        await host.wait_for_function("film.paused && film.currentTime >= 19.9")
        before = time.monotonic()
        await contexts[2].set_offline(False)
        await late.wait_for_function("film.paused && film.currentTime >= 19.9 && document.querySelector('#status').textContent === '已同步'")
        reconnect_ms = round((time.monotonic()-before)*1000)
        positions = await asyncio.gather(*(pg.evaluate("film.currentTime") for pg in pages))
        assert max(positions)-min(positions) < .12, positions
        await host.screenshot(path=str(out/"room.png"))
        probe = await (await contexts[0].request.post(a+"/api/rooms", data={})).json()
        group = await host.evaluate("""async ({room}) => {
          // Use two same-origin pages for the UI test; for the timing probe all clients are on node A.
          const url = 'ws://' + location.host + '/ws/rooms/' + room;
          const sockets = [], n = 64, delays = [];
          try {
            await Promise.all(Array.from({length:n}, () => new Promise((resolve,reject) => {
              const w = new WebSocket(url); sockets.push(w); w.onerror=reject;
              w.onmessage = () => resolve();
            })));
            for (let i=0;i<8;i++) {
              const start = performance.now();
              const readings = sockets.map(w => new Promise((resolve,reject) => {
                const timeout = setTimeout(()=>reject(Error('missing broadcast')), 5000);
                w.onmessage = e => {
                  const msg = JSON.parse(e.data);
                  if (msg.state.version === i+2) { clearTimeout(timeout); resolve(performance.now()-start); }
                };
              }));
              sockets[0].send(JSON.stringify({op:'seek', version:i+1, position:i+2}));
              delays.push(...await Promise.all(readings));
            }
            return delays;
          } finally { sockets.forEach(w => w.close()); }
        }""", {"room": probe["room"]})
        # Simultaneous commands at a single expected version, issued on separate nodes.
        async def collide(pg, pos):
            return await pg.evaluate("""async ({id,pos}) => {
                const w = new WebSocket('ws://' + location.host + '/ws/rooms/' + id);
                try { return await new Promise((resolve,reject) => {
                    const deadline=setTimeout(()=>reject(Error('command timed out')),5000);
                    let sent=false;
                    w.onmessage = e => {
                        const m=JSON.parse(e.data);
                        if (!sent) { sent=true; w.send(JSON.stringify({op:'seek', version:9, position:pos, request:'cas'})); }
                        else if (m.request === 'cas') { clearTimeout(deadline); resolve([m.type,m.state.version,m.state.position]); }
                    };
                }); } finally { w.close(); }
            }""", {"id":probe["room"],"pos":pos})
        conflict = await asyncio.gather(collide(host, 10), collide(peer, 12))
        assert sorted(r[0] for r in conflict) == ["conflict","state"] and conflict[0][1:] == conflict[1][1:], conflict
        assert not errors, errors
        await browser.close()
        result = {"late_join_played":True, "browser_profiles":3, "java_nodes":2,
                  "playing_drift_samples":len(samples), "playing_drift_p95_ms":pct95(samples),
                  "reconnect_to_paused_frame_ms":reconnect_ms, "paused_positions_seconds":positions,
                  "same_version_two_node_commands":conflict, "local_loopback_consumer_sockets":64,
                  "fanout_commands":8, "broadcast_observations":len(group),
                  "local_browser_delivery_p95_ms":round(pct95(group),2)}
        (out/"browser.json").write_text(json.dumps(result, indent=2))
        print(json.dumps(result, ensure_ascii=False,indent=2))
asyncio.run(asyncio.wait_for(test(), timeout=90))
