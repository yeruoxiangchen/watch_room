"""Invite two isolated browsers on different nodes and screen a real public Bilibili video."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")
a,b=["http://127.0.0.1:"+os.getenv(k,v) for k,v in
     [("WATCH_PORT_A","19841"),("WATCH_PORT_B","19842")]]
with sync_playwright() as p:
    browser=p.chromium.launch(args=["--no-proxy-server","--autoplay-policy=no-user-gesture-required"])
    host,guest=[browser.new_page() for _ in range(2)]
    errors=[]
    for page in [host,guest]:
        page.on("pageerror", lambda e: errors.append(str(e)))
    host.goto(a)
    host.locator("#room-name").fill("周五看电影")
    host.locator("input[value=link]").check()
    host.locator("#hostOnly").check()
    host.locator("#source").fill("https://www.bilibili.com/video/BV1ZR1XzLE8t/")
    host.locator("#create button").click()
    expect(host.locator("#party-ready")).to_be_enabled(timeout=45000)
    host.locator("#party-ready").click()
    expect(host.locator("#start-show")).to_be_disabled()
    host.locator("#invite").click()
    invite=host.locator("#invite-url").input_value()
    assert host.locator("#invite-qr").evaluate("e=>e.complete && e.naturalWidth>80")
    host.locator("#close-invite").click()
    guest.goto(invite.replace(a,b))
    expect(guest.locator("#preview-name")).to_have_text("周五看电影")
    guest.locator("#join-name").fill("小林")
    guest.locator("#accept-invite button").click()
    expect(host.locator("#roster")).to_contain_text("小林")
    expect(guest.locator("#party-ready")).to_be_enabled(timeout=45000)
    assert host.evaluate("film.paused") and guest.evaluate("film.paused")
    assert guest.evaluate("!isHost()")
    guest.evaluate("party.action=request('startShow',undefined,{instance:state.instance})")
    expect(guest.locator("#party-message")).to_contain_text("主持人")
    host.evaluate("party.action=request('startShow',undefined,{instance:state.instance})")
    expect(host.locator("#party-message")).to_contain_text("未准备")
    guest.locator("#party-ready").click()
    expect(host.locator("#start-show")).to_be_enabled()
    host.get_by_role("button",name="转交主持").click()
    expect(guest.locator("#start-show")).to_be_visible()
    expect(host.locator("#start-show")).to_be_hidden()
    guest.locator("#start-show").click()
    for page in [host,guest]:
        page.wait_for_function("!film.paused && film.currentTime>.4",timeout=20000)
    guest.locator("#toggle").click()
    host.wait_for_function("film.paused && !state.playing")
    guest.evaluate("request('seek',20)")
    host.wait_for_function("Math.abs(film.currentTime-20)<.3")
    guest.wait_for_function("Math.abs(film.currentTime-20)<.3")
    assert host.evaluate("film.videoWidth>0") and guest.evaluate("film.videoWidth>0")
    src=guest.locator("#film").get_attribute("src")
    resp=guest.request.get(b+src,headers={"Range":"bytes=0-31"})
    assert resp.status==206 and len(resp.body())==32 and resp.body()[4:8]==b"ftyp"
    host.close()
    expect(guest.locator("#party-count")).to_contain_text("已到 1 人")
    guest.reload(wait_until="domcontentloaded")
    guest.wait_for_function("isHost() && !state.gathering && Math.abs(film.currentTime-20)<.3")
    assert not errors, errors
    print("PASS: invite + QR, named roster, early/guest start rejected, host handoff, real BV playback on two nodes, pause, seek, range and reconnect.")
    browser.close()
