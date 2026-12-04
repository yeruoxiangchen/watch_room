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
        host = await browser.new_page(user_agent="Chromium WatchRoomDesktop/1.0", **options)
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
        result = dict(room=room, drag_upload=True, invite_preview=True, bidirectional_controls=True,
                      synthetic_voice_received_both_ways=True, client='Chromium with desktop UA + mobile viewport')
        dest = data/'checks/desktop-room.json'
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(json.dumps(result, indent=2))
        print(result)
        await browser.close()


asyncio.run(main())
