"""Exercise deputy recovery through the browser, including host reconnect before and after transfer."""
import os
from playwright.sync_api import sync_playwright, expect

urls=["http://127.0.0.1:"+os.environ[k] for k in ("WATCH_PORT_A","WATCH_PORT_B")]
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")
with sync_playwright() as p:
    browser=p.chromium.launch(args=["--no-proxy-server"])
    host,deputy,guest=[browser.new_page() for _ in range(3)]
    room=host.request.post(urls[0]+"/api/rooms",data={"hostOnly":True,"partySize":2}).json()
    host.goto(urls[0]);host.evaluate("o=>sessionStorage.setItem('watch-control:'+o.room,o.controlToken)",room)
    for page,base in zip((host,deputy,guest),(urls[0],urls[1],urls[0])):
        page.goto(base+"/?room="+room["room"])
    deputy.locator("#party-name").fill("小林");deputy.locator("#party-name").press("Tab")
    row=host.locator("#roster li").filter(has_text="小林")
    row.get_by_text("设为副主持").click()
    expect(row.get_by_text("取消副主持")).to_be_visible()
    row.get_by_text("取消副主持").click()
    row.get_by_text("设为副主持").click()
    deputy.reload();deputy.wait_for_function("state?.deputyMember===party.member && party.member")
    guest.evaluate("party.action=request('claimHost')")
    expect(guest.locator("#party-message")).to_contain_text("主持人")
    deputy.evaluate("party.action=request('claimHost')")
    expect(deputy.locator("#party-message")).to_contain_text("重连")
    url=host.url
    host.goto(urls[0]);expect(deputy.locator("#claim-host")).to_be_visible()
    host.goto(url);expect(deputy.locator("#claim-host")).to_be_hidden()
    host.goto(urls[0]);expect(deputy.locator("#claim-host")).to_be_visible()
    expect(deputy.locator("#claim-host")).to_be_enabled(timeout=32000)
    deputy.locator("#claim-host").click()
    deputy.wait_for_function("isHost() && !state.deputyMember")
    host.goto(url);host.wait_for_function("party.member && state?.attendees?.[party.member]")
    assert not host.evaluate("isHost()")
    host.evaluate("party.action=request('nominateDeputy',undefined,{target:party.member})")
    expect(host.locator("#party-message")).to_contain_text("主持人")
    print("Passed deputy nomination, cancellation, both reconnect paths, early/outsider rejection and exclusive takeover.")
    browser.close()
