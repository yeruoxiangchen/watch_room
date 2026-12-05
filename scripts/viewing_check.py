"""Exercise real upload, playback and bidirectional microphone audio on isolated browser profiles."""
import asyncio
import json
import os
import sys
from pathlib import Path
from playwright.async_api import async_playwright,expect

data=Path(sys.argv[1])
base=os.getenv("WATCH_TEST_ORIGIN","http://127.0.0.1:"+os.getenv("WATCH_PORT","19840"))
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")
if (data/"cache/fonts.conf").exists():
    os.environ.setdefault("FONTCONFIG_FILE",str(data/"cache/fonts.conf"))

async def main():
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(args=["--no-sandbox","--no-proxy-server","--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--autoplay-policy=no-user-gesture-required"])
        clients=[await browser.new_context(permissions=["microphone"],ignore_https_errors=True) for _ in range(8)]
        pages=[await c.new_page() for c in clients]
        a,b,c=pages[:3]
        errors=[]
        for page in pages: page.on("pageerror",lambda e:errors.append(str(e)))
        await a.goto(base)
        await a.locator('input[value=upload]').check()
        asset=Path(os.environ.get("WATCH_TEST_VIDEO",str(data/"media/demo.webm")))
        await a.locator("#create-file").set_input_files(asset)
        await a.locator('#gather').uncheck()
        await a.locator("#create button").click()
        await a.wait_for_url("**/?room=*")
        await asyncio.gather(*(pg.goto(a.url) for pg in pages[1:]))
        await asyncio.gather(*(expect(pg.locator("#toggle")).to_be_enabled(timeout=12000) for pg in pages))
        nodes=await asyncio.gather(*(pg.locator("#room").get_attribute("data-node") for pg in pages))
        await a.locator("#toggle").click()
        await asyncio.gather(*(pg.wait_for_function("!film.paused && film.currentTime>.25") for pg in pages))
        await a.locator("#toggle").click()
        await a.wait_for_function("film.paused && !pending")
        await a.locator("#timeline").evaluate("e=>{e.value=12;e.dispatchEvent(new Event('change'));}")
        await asyncio.gather(*(pg.wait_for_function("film.paused && Math.abs(film.currentTime-12)<.12") for pg in pages))
        await a.locator("#volume").fill("24")
        assert await b.locator("#volume").input_value()=="80"
        await a.locator("#playback-settings > summary").click()
        for key,val in [("speed","1.75"),("size","28"),("opacity","50")]: await a.locator("#bullet-"+key).fill(val)
        for key,val in [("speed","1"),("size","20"),("opacity","100")]:
            assert await b.locator("#bullet-"+key).input_value()==val
        await a.locator("#fullscreen").click()
        await a.wait_for_function("document.fullscreenElement===document.getElementById('theater')")
        assert not await b.evaluate("!!document.fullscreenElement")
        await a.locator("#fs-options").click()
        await expect(a.locator("#voice-join")).to_be_visible()
        await a.locator("#fullscreen").click()
        for i,pg in enumerate([a,b,c]):
            await pg.locator("#voice-name").fill("ABC"[i])
            await pg.locator("#voice-join").click()
            await expect(pg.locator("#voice-join")).to_have_text("退出语音",timeout=12000)
        await asyncio.gather(*(pg.wait_for_function("voice.peers.size===2 && [...voice.peers.values()].every(p=>p.next>0)") for pg in [a,b,c]))
        # Sample two receive paths after gain, to check real signal rather than packet or UI state.
        async def hear(pg,who):
            return await pg.evaluate("""async who=>{
              const p=[...voice.peers.values()].find(p=>p.row.textContent.startsWith(who+' '));
              const scope=voice.ctx.createAnalyser(), values=new Float32Array(2048);
              p.gain.connect(scope);let peak=0;
              for(let i=0;i<28;i++){scope.getFloatTimeDomainData(values);for(const v of values)peak=Math.max(peak,Math.abs(v));
                await new Promise(r=>setTimeout(r,45));}
              p.gain.disconnect(scope);return peak;
            }""",who)
        strength=await asyncio.gather(hear(a,'B'),hear(b,'A'),hear(c,'B'))
        assert min(strength)>.001,strength
        await a.get_by_role("slider",name="B的语音音量").fill("0")
        levels=await asyncio.gather(hear(a,'B'),hear(c,'B'))
        assert levels[0]<.001 and levels[1]>.001,levels
        await b.locator("#voice-mute").click()
        assert not await b.evaluate("voice.stream.getAudioTracks()[0].enabled")
        await b.locator("#voice-join").click()
        await a.wait_for_function("voice.peers.size===1")
        assert not errors,errors
        result=dict(viewers=len(pages),java_nodes=nodes,uploaded_asset=await a.locator("#film").get_attribute("src"),
                    upload_name=asset.name,shared_play_pause_seek=True,fullscreen=True,voice_clients=3,synthetic_microphone_received_peaks=strength,
                    same_speaker_peaks_after_private_mute=levels,other_volume=await b.locator("#volume").input_value())
        (data/"checks").mkdir(exist_ok=True)
        (data/"checks/viewing.json").write_text(json.dumps(result,indent=2))
        print(result)
        await browser.close()
asyncio.run(main())
