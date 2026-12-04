"""Exercise short retention only on the private test instance created for this check."""
import os
import json
import time
import uuid
import subprocess
import urllib.request
from pathlib import Path
from urllib.error import HTTPError
from playwright.sync_api import sync_playwright

data=Path(os.environ["WATCH_DATA"]).resolve()
assert data.parent==Path("/data/zjr/watch_room/tmp") and data.name.startswith("ops-check.")
assert int(os.environ["WATCH_UPLOAD_GRACE_MS"])<=10000
root="http://127.0.0.1:"+os.environ["WATCH_PORT_A"]
other="http://127.0.0.1:"+os.environ["WATCH_PORT_B"]
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH","/data/zjr/enterprise_kb_agent/cache/browsers")
def redis(*args):
    return subprocess.check_output([os.getenv("REDIS_CLI","/data/zjr/video_clip_studio/tools/redis/src/redis-cli"),"-p",os.environ["WATCH_REDIS_PORT"],"--raw",*args],text=True).strip()
def post(path,payload,ctype):
    return json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(root+path,data=payload,headers={"Content-Type":ctype})))
def create(source):
    return post("/api/rooms",json.dumps({"source":source}).encode(),"application/json")["room"]
def wait(predicate):
    until=time.monotonic()+18
    while time.monotonic()<until:
        if predicate():return
        time.sleep(.2)
    raise AssertionError("Timed out waiting for retention transition")
source=post("/api/uploads",(data/"media/demo.webm").read_bytes(),"video/webm")["source"]
name=source.split("/")[-1]
file=data/"media/uploads"/name
one=create(source)
two=create("/media/demo.webm")
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-proxy-server"])
    page=b.new_page()
    page.goto(other+"/?room="+two)
    page.locator("#queue-source").fill(source)
    page.locator("#queue-form button").click()
    page.wait_for_function("state.queue?.length===1")
    redis("PEXPIRE","watch:v1:room:"+one,"1")
    time.sleep(int(os.environ["WATCH_UPLOAD_GRACE_MS"])/1000+2)
    assert file.is_file() and not redis("ZSCORE","watch:uploads:orphan-since",name)
    page.locator("#queue-items button").filter(has_text="移除").click()
    wait(lambda:redis("ZSCORE","watch:uploads:orphan-since",name))
    assert file.is_file()
    reattached=create(source)
    assert not redis("ZSCORE","watch:uploads:orphan-since",name)
    redis("PEXPIRE","watch:v1:room:"+reattached,"1")
    wait(lambda:not file.exists())
    try:create(source)
    except HTTPError as e:assert e.code==410
    else:raise AssertionError("Could reference deleted upload")
    b.close()
print("Passed cross-room queue retention, grace, reattachment, expiry and deletion.")
