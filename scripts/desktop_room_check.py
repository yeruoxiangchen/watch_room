"""Exercise the room flow shared by the desktop shell and a guest using the web."""
import asyncio
import base64
import json
import os
import hashlib
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from playwright.async_api import async_playwright, expect

data = Path(os.getenv("WATCH_DATA", "/data/zjr/watch_room"))
origin = os.getenv("WATCH_TEST_ORIGIN", "https://10.102.33.100:19843")
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")


async def main():
    async with async_playwright() as pw:
        pubkey = subprocess.check_output(["openssl", "x509", "-in", str(data/"tls/gateway.pem"), "-noout", "-pubkey"])
        der = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "der"], input=pubkey)
        pin = base64.b64encode(hashlib.sha256(der).digest()).decode()
        browser = await pw.chromium.launch(args=["--no-sandbox", "--no-proxy-server",
            "--ignore-certificate-errors-spki-list="+pin, "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
        options = dict(ignore_https_errors=True, permissions=["microphone"])
        host_context = await browser.new_context(user_agent="Chromium WatchRoomDesktop/1.1", **options)
        host = await host_context.new_page()
        guest = await browser.new_page(viewport={"width": 390, "height": 844}, **options)
        await host.goto(origin)
        await expect(host.locator("#desktop-download")).to_be_hidden()
        await host.evaluate("""content => {
            const binary = Uint8Array.from(atob(content), ch => ch.charCodeAt(0));
            const drop = new DataTransfer();
            drop.items.add(new File([binary], 'campus.webm', {type:'video/webm'}));
            document.body.dispatchEvent(new DragEvent('drop', {bubbles:true, dataTransfer: drop}));
        }""", base64.b64encode((data/"media/demo.webm").read_bytes()).decode())
        await expect(host.locator('#create [value=upload]')).to_be_checked()
        await expect(host.locator('#create-status')).to_contain_text('campus.webm')
        await host.locator('#gather').uncheck()
        await host.locator('#create button[type=submit]').click()
        await host.wait_for_url("**/?room=*")
        room = parse_qs(urlsplit(host.url).query)["room"][0]
        await host.locator('#invite').click()
        invitation = await host.locator('#invite-url').input_value()
        await host.locator('#close-invite').click()
        await guest.goto(invitation)
        await expect(guest.locator('#desktop-invite a')).to_have_attribute('href', 'watchroom://join/'+room)
        await guest.locator('#join-name').fill('手机访客')
        await guest.locator('#accept-invite button').click()
        await guest.wait_for_url(host.url)
        await expect(guest.locator('#toggle')).to_be_enabled()
        await host.locator('#toggle').click()
        await guest.wait_for_function('!film.paused && film.currentTime>0.2')
        await guest.locator('#toggle').click()
        await host.wait_for_function('film.paused && !pending')
        for page in [host, guest]:
            await page.locator('#voice-join').click()
            try:
                await expect(page.locator('#voice-join')).to_have_text('退出语音', timeout=12000)
            except AssertionError:
                print("Voice join:", await page.locator('#voice-status').inner_text(), flush=True)
                raise
        for page in [host, guest]:
            await page.wait_for_function('voice.peers.size===1 && [...voice.peers.values()][0].next>0')
        # Calling the desktop reconnect action on a healthy socket preserves the document and capture.
        await host.evaluate("""() => {
            window.savedTrack=voice.stream.getAudioTracks()[0];
            window.savedSocket=socket;
            if (!refreshRoomConnection() || savedSocket !== socket) throw Error('socket replaced');
        }""")
        await host.locator('#voice-mute').click()
        await host.evaluate("socket.close()")
        await host.wait_for_function("socket !== savedSocket && ready && !!voice.id && voice.peers.size===1")
        assert await host.evaluate("voice.stream.getAudioTracks()[0]===savedTrack && !savedTrack.enabled")
        await host.locator('#voice-mute').click()
        await guest.wait_for_function("id=>voice.peers.get(id)?.next>voice.ctx.currentTime", arg=await host.evaluate("voice.id"))
        # While offline the user can explicitly leave; a later reconnect must not reopen the mic.
        await host.context.set_offline(True)
        await host.wait_for_function("voice.reconnecting===true")
        await host.locator('#voice-join').click()
        assert await host.evaluate("savedTrack.readyState==='ended' && !voice.ctx")
        await host.context.set_offline(False)
        await host.wait_for_function("ready && !voice.ctx && socket.readyState===WebSocket.OPEN")
        # An unattended outage also releases capture after its grace period.
        await guest.evaluate("window.previousTrack=voice.stream.getAudioTracks()[0]")
        await guest.context.set_offline(True)
        await guest.wait_for_function("!voice.ctx && previousTrack.readyState==='ended'", timeout=40000)
        # A fresh window has empty sessionStorage, like a recreated WebView.
        owner = await host.evaluate("token")
        room_url = host.url
        await host.close()
        reopened = await host_context.new_page()
        await reopened.goto(room_url)
        await reopened.wait_for_function("ready && !!token")
        assert owner and await reopened.evaluate("token") == owner
        await reopened.close()
        result = dict(room=room, reconnect_preserved_track_and_mute=True, offline_exit_released_mic=True, prolonged_outage_released_mic=True,
                      reopened_owner_credential=True, drag_upload=True, invite_preview=True, bidirectional_controls=True,
                      synthetic_voice_received_both_ways=True, client='Chromium with desktop UA + mobile viewport')
        dest = data/'checks/desktop-room.json'
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(json.dumps(result, indent=2))
        print(result)
        await browser.close()


asyncio.run(main())
