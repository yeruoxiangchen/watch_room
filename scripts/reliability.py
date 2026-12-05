"""Run failover only against a private, temporary pair of JVMs and a separate Redis."""
import asyncio
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

root = Path(__file__).resolve().parents[1]
data = Path(sys.argv[1]).resolve()
reports = data / "checks"
reports.mkdir(exist_ok=True)
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/data/zjr/enterprise_kb_agent/cache/browsers")

def verify_outbox():
    java = Path(os.getenv("JAVA_HOME", "/data/zjr/open_schedule/tools/temurin25")) / "bin/java"
    cmd = [java, f"-Dloader.path={data}/build/test-classes", "-Dloader.main=lab.watch.OutboxCheck",
           "-cp", data / "build/watch-room.jar", "org.springframework.boot.loader.launch.PropertiesLauncher"]
    output = subprocess.check_output(cmd, text=True)
    return json.loads(output)

async def failover(private, ports):
    gateway = f"http://127.0.0.1:{ports[2]}"
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=["--no-sandbox"])
        try:
            first = await browser.new_page()
            await first.goto(gateway)
            await first.locator('input[name=start][value=link]').check()
            await first.locator('#source').fill('/media/demo.webm')
            await first.locator('#gather').uncheck()
            await first.locator("#create button").click()
            await first.wait_for_url("**/?room=*")
            await expect(first.locator("#toggle")).to_be_enabled()
            await first.locator("#toggle").click()
            await first.wait_for_function("!film.paused && film.currentTime > 0.2")
            room_url = first.url
            victim = await first.locator("#room").get_attribute("data-node")
            assert victim in ("node-a","node-b")
            survivor = "node-b" if victim == "node-a" else "node-a"
            # Keep one controller on the surviving backend to issue edits during failover.
            witness = await browser.new_page()
            await witness.goto(f"http://127.0.0.1:{ports[1 if victim == 'node-a' else 0]}/?{urlsplit(room_url).query}")
            await witness.wait_for_function("!film.paused && film.currentTime > 0.2")
            viewers = [first]
            for _ in range(7):
                page = await browser.new_page()
                await page.goto(room_url)
                await page.wait_for_function("!film.paused && film.currentTime > 0.2")
                if await page.locator("#room").get_attribute("data-node") == victim:
                    viewers.append(page)
            # Transitions captured inside the browser; the page is neither reloaded nor redirected.
            for page in viewers:
                await page.evaluate("""() => {
                  window.recovery = {disconnected:false};
                  new MutationObserver(() => {
                    if (document.querySelector('#status').textContent.includes('中断')) recovery.disconnected = true;
                    if (recovery.disconnected && !recovery.at && document.querySelector('#status').textContent === '已同步')
                      recovery.at = performance.timeOrigin + performance.now();
                  }).observe(document.querySelector('#status'), {childList:true,subtree:true});
                }""")
            record = json.loads((private/"run"/(victim+".json")).read_text())
            pid = record["pid"]
            fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
            assert fields[19] == record["ticks"]
            assert Path(f"/proc/{pid}/cwd").resolve() == private
            killed_at = time.time_ns()/1e6
            os.kill(pid, signal.SIGKILL)
            await witness.locator("#timeline").evaluate("el => { el.value=27; el.dispatchEvent(new Event('change')); }")
            await witness.wait_for_function("film.currentTime >= 26.9")
            await witness.locator("#toggle").click()
            await witness.wait_for_function("film.paused && film.currentTime >= 26.9 && !pending")
            final_version = await witness.locator("#room").get_attribute("data-version")
            position = await witness.evaluate("state.position")
            async def recovered(pg):
                await pg.wait_for_function("""({node,version,pos}) => recovery.at && room &&
                    document.querySelector('#room').dataset.node === node && String(state.version) === version &&
                    film.paused && Math.abs(film.currentTime-pos) < .12""",
                    arg={"node":survivor,"version":final_version,"pos":position}, timeout=15000)
                await pg.wait_for_function("""node=>diagnostics.recovery?.node===node &&
                    diagnostics.events.some(e=>e.kind==='disconnect')""",arg=survivor)
                assert pg.url == room_url
                return await pg.evaluate("() => [recovery.at,film.currentTime]")
            readings = await asyncio.gather(*(recovered(pg) for pg in viewers))
            # Measure working controls through the same public URL, following reconnection.
            await first.locator("#toggle").click()
            await witness.wait_for_function("!film.paused && film.currentTime > state.position")
            latencies = sorted(round(at-killed_at,1) for at,_ in readings)
            return {"entry":"HAProxy HTTP/WebSocket","gateway_viewers":8,"affected_viewers":len(viewers),
                    "killed":victim,"survivor":survivor,"private_node_exit":"SIGKILL",
                    "unchanged_room_url":True,"recovered_controls":True,"diagnostic_recorded_reconnect":True,"final_paused_version":int(final_version),
                    "max_paused_error_ms":round(max(abs(pos-position)*1000 for _,pos in readings),2),
                    "kill_to_first_synced_snapshot_ms":latencies,
                    "kill_to_first_synced_snapshot_p95_ms":latencies[math.ceil(.95*len(latencies))-1]}
        finally:
            await browser.close()

def main():
    result = {"slow_viewer":verify_outbox()}
    with tempfile.TemporaryDirectory(prefix="failover-",dir=data/"tmp") as tmp:
        private = Path(tmp)
        for path in ("logs","run","redis","tmp","cache"):
            (private/path).mkdir()
        for path in ("media","build"):
            (private/path).symlink_to(data/path, target_is_directory=True)
        sockets = [socket.socket() for _ in range(4)]
        for s in sockets:
            s.bind(("127.0.0.1",0))
        ports = [s.getsockname()[1] for s in sockets]
        for s in sockets:
            s.close()
        env = dict(os.environ, WATCH_DATA=str(private), WATCH_PORT_A=str(ports[0]), WATCH_PORT_B=str(ports[1]),
                   WATCH_PORT=str(ports[2]), WATCH_REDIS_PORT=str(ports[3]),
                   WATCH_PROXY_ROOT=os.getenv("WATCH_PROXY_ROOT",str(data/"tools/haproxy")))
        service = [sys.executable, str(root/"scripts/services.py"), str(private)]
        try:
            subprocess.run(service+["start"],env=env,check=True)
            result["node_failure"] = asyncio.run(asyncio.wait_for(failover(private,ports),timeout=110))
            # Reuse the original browser suite on the same implementation in isolation.
            subprocess.run(service+["start"],env=env,check=True)
            subprocess.run([sys.executable, str(root/"scripts/browser_test.py"), str(private)],env=env,check=True)
            result["original_browser_suite"] = json.loads((private/"checks/browser.json").read_text())
        except Exception:
            import shutil
            shutil.copytree(private/"logs", reports/"failover-error-logs",dirs_exist_ok=True)
            raise
        finally:
            subprocess.run(service+["stop"],env=env,check=True)
    result_path = reports/"reliability.json"
    result_path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(result_path)
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__ == "__main__":
    main()
