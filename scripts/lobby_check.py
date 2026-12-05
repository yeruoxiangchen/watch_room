"""Check the lobby, independent rooms, shared uploads, platform URLs and viewer-local display options."""
import os
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

data = Path(sys.argv[1])
base = os.getenv("WATCH_TEST_ORIGIN", "http://127.0.0.1:" + os.getenv("WATCH_PORT", "19840"))
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")

if (data / "cache/fonts.conf").is_file():
    os.environ.setdefault("FONTCONFIG_FILE", str(data / "cache/fonts.conf"))

with sync_playwright() as p:
    browser = p.chromium.launch(args=["--no-sandbox", "--no-proxy-server"])
    first = browser.new_context()
    second = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
    pages = [first.new_page(), second.new_page(), browser.new_page()]
    host, friend, other = pages
    errors = []
    for page in pages:
        page.on("pageerror", lambda e: errors.append(str(e)))
        # External platform availability is independent of routing the right video in the room.
        for url in ["https://v.qq.com/**", "https://player.bilibili.com/**"]:
            page.route(url, lambda r: r.fulfill(body="<html></html>", content_type="text/html"))
    host.goto(base)
    expect(host.locator("#lobby")).to_be_visible()
    assert not host.locator("video").get_attribute("src")
    (data/"checks").mkdir(exist_ok=True)
    host.screenshot(path=str(data/"checks/lobby-desktop.png"))
    host.locator("#room-name").fill("校园观影")
    host.locator("#gather").uncheck()
    host.locator("#create button").click()
    host.wait_for_url("**/?room=*")
    room_url = host.url
    expect(host.locator("#empty-screen")).to_be_visible()
    expect(host.locator("#room-title")).to_have_text("校园观影")
    friend.goto(base)
    friend.locator("#invitation").fill(room_url)
    friend.locator("#join-room button").click()
    friend.locator("#join-name").fill("好友")
    friend.locator("#accept-invite button").click()
    expect(friend.locator("#room-title")).to_have_text("校园观影")
    other.goto(base)
    other.locator("#room-name").fill("隔壁放映室")
    other.locator('input[value=upload]').check()
    other.locator("#create-file").set_input_files(data/"media/demo.webm")
    other.locator("#gather").uncheck()
    other.locator("#create button").click()
    other.wait_for_url("**/?room=*")
    expect(other.locator("#toggle")).to_be_enabled()
    assert room_url != other.url
    expect(host.locator("#empty-screen")).to_be_visible()
    host.locator("#queue-file").set_input_files(data/"media/demo.webm")
    expect(friend.locator("#toggle")).to_be_enabled()
    source = friend.locator("#film").get_attribute("src")
    assert source.startswith("/media/uploads/")
    response = second.request.get(base+source, headers={"Range": "bytes=0-31"})
    assert response.status == 206 and len(response.body()) == 32
    host.locator("#toggle").click()
    friend.wait_for_function("!film.paused && film.currentTime > .15")
    assert other.locator("#film").evaluate("v => v.paused")
    host.locator("#playback-settings > summary").click()
    for key, value in [("speed", "1.5"), ("size", "26"), ("opacity", "55")]:
        host.locator("#bullet-"+key).fill(value)
    host.reload()
    expect(host.locator("#bullet-size")).to_have_value("26")
    expect(friend.locator("#bullet-size")).to_have_value("20")
    expect(friend.locator("#bullet-speed")).to_have_value("1")
    expect(friend.locator("#bullet-opacity")).to_have_value("100")
    assert host.locator("#bullet-layer").evaluate("e=>getComputedStyle(e).opacity") == "0.55"
    assert friend.locator("#bullet-layer").evaluate("e=>getComputedStyle(e).opacity") == "1"
    for title, url, embed in [
        ("B 站测试", "https://www.bilibili.com/video/BV1AD421K7Ha/?p=2", "/api/bilibili/BV1AD421K7Ha/2/media"),
        ("腾讯测试", "https://v.qq.com/x/page/u0010y55u3p.html", "vid=u0010y55u3p"),
    ]:
        host.locator("#queue-source").fill(url)
        host.locator("#queue-title").fill(title)
        host.locator("#queue-form button").click()
        expect(host.locator("#queue-next")).to_be_enabled()
        host.locator("#queue-next").click()
        expect(friend.locator("#now-playing")).to_contain_text(title)
        player=friend.locator("#film" if embed.startswith("/api/") else "#platform")
        expect(player).to_be_visible()
        assert embed in player.get_attribute("src")
        expect(other.locator("#platform")).to_be_hidden()
    friend.locator("#bullet-text").fill("换片成功")
    friend.locator("#bullet-send").click()
    expect(friend.locator("#bullet-status")).to_have_text("已发送")
    host.goto(base)
    expect(host.locator("#recent-list a")).to_have_attribute("href",room_url.removeprefix(base))
    assert not errors, errors
    browser.close()
    print("Passed: lobby, invitation, independent rooms, both upload paths, range playback, personal settings, platform selection and live comment")
