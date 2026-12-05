"""Exercise the fixed-room lifecycle on two nodes with independently stored browser credentials."""
import os
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

data = Path(os.environ.get("WATCH_DATA", "/data/zjr/watch_room"))
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")
os.environ.setdefault("FONTCONFIG_FILE", str(data / "cache/fonts.conf"))
nodes = ["http://127.0.0.1:" + os.environ.get(k, v) for k, v in
         [("WATCH_PORT_A", "19841"), ("WATCH_PORT_B", "19842")]]
with sync_playwright() as p:
    browser = p.chromium.launch(args=["--no-proxy-server", "--autoplay-policy=no-user-gesture-required"])
    owner = browser.new_context(viewport={"width":1440,"height":900})
    guest = browser.new_context(viewport={"width":390,"height":844})
    h, g = owner.new_page(), guest.new_page()
    h.goto(nodes[0])
    metrics = nodes[0] + "/internal/media-metrics"
    before = h.request.get(metrics).json()
    h.screenshot(path=data/"checks/fixed-lobby.jpg", type="jpeg")
    h.locator("#room-name").fill("周五放映室")
    h.locator("#create button[type=submit]").click()
    h.wait_for_function("state?.fixedRoom && isHost()")
    url = h.url
    # An empty room can also open. Selecting its first film should keep the screening open.
    h.locator("#start-show").click()
    h.wait_for_function("!state.gathering")
    for source, title in [("/media/sintel.mp4","Sintel"), ("/media/demo.webm","下一部")]:
        h.locator("#queue-source").fill(source)
        h.locator("#queue-title").fill(title)
        h.locator("#queue-form button").click()
        expect(h.locator("#now-playing" if title=="Sintel" else "#queue-items")).to_contain_text(title)
    h.locator("#toggle").click()
    h.wait_for_function("!film.paused && film.currentTime>0.2")
    h.evaluate("request('seek',12)")
    h.wait_for_function("film.currentTime>=12")
    g.goto(url.replace(nodes[0], nodes[1]))
    g.wait_for_function("state?.playing && !film.paused && film.currentTime>=12")
    assert abs(h.evaluate("film.currentTime")-g.evaluate("film.currentTime")) < 1.5
    expect(g.locator("#end-show")).to_be_hidden()
    g.evaluate("party.action=request('endShow',undefined,{instance:state.instance})")
    expect(g.locator("#party-message")).to_contain_text("主持人")
    h.evaluate("window.scrollTo(0,0)")
    h.screenshot(path=data/"checks/fixed-screening.jpg", type="jpeg")
    assert g.evaluate("document.documentElement.scrollWidth<=innerWidth")
    h.locator("#end-show").click()
    h.wait_for_function("state.gathering && film.paused")
    stopped = h.evaluate("state.position")
    g.wait_for_function("state.gathering && film.paused")
    g.evaluate("party.action=request('startShow',undefined,{instance:state.instance})")
    expect(g.locator("#party-message")).to_contain_text("主持人")
    g.goto(nodes[1])
    h.close()
    h = owner.new_page()  # no sessionStorage from the closed tab
    h.goto(nodes[0])
    h.locator("#recent-list a").first.click()
    h.wait_for_function("state?.gathering && isHost()")
    assert h.evaluate("state.position") == stopped
    expect(h.locator("#queue-items")).to_contain_text("下一部")
    h.locator("#start-show").click()
    h.wait_for_function("!film.paused && film.currentTime>=state.position")
    h.close()  # last viewer leaves during playback
    h = owner.new_page()
    h.goto(url)
    h.wait_for_function("state?.gathering && isHost() && film.paused")
    assert stopped <= h.evaluate("state.position") < stopped+4
    after = h.request.get(metrics).json()
    assert after["roomConnections"] >= before["roomConnections"]+3
    assert after["firstFrameSamples"] > before["firstFrameSamples"] or after["firstFrameSamples"]==256
    # Existing scheduled rooms can still carry a historical expected party size.
    legacy=h.request.post(nodes[0]+"/api/rooms",data={
        "partySize":8,"source":"/media/demo.webm","hostOnly":True}).json()
    h.evaluate("r=>sessionStorage.setItem('watch-control:'+r.room,r.controlToken)",legacy)
    for page,base in [(g,nodes[1]),(h,nodes[0])]:
        page.goto(base+"/?room="+legacy["room"])
    h.wait_for_function("isHost() && Object.keys(state.attendees).length===2")
    assert h.evaluate("state.partySize===8 && Object.values(state.attendees).every(p=>!p.confirmed)")
    h.locator("#start-show").click()
    g.wait_for_function("!state.gathering && !film.paused && film.currentTime>0")
    print("PASS solo start, empty room, late join, guest permissions, legacy 2/8 present and 0 ready, persisted queue, host in fresh tab, finish/resume, idle pause, mobile width and native first-frame metrics")
    browser.close()
