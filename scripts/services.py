"""Start and stop only the local demo processes identified by PID + Linux start time."""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
import sysconfig
from urllib.request import build_opener, ProxyHandler

data, action = Path(sys.argv[1]), sys.argv[2]
java = Path(os.getenv("JAVA_HOME", "/data/zjr/open_schedule/tools/temurin25")) / "bin/java"
redis = os.getenv("REDIS_SERVER") or shutil.which("redis-server") or "/data/zjr/video_clip_studio/tools/redis/src/redis-server"
rp = int(os.getenv("WATCH_REDIS_PORT", "19849"))
ports = [int(os.getenv("WATCH_PORT_A", "19841")), int(os.getenv("WATCH_PORT_B", "19842"))]
public = int(os.getenv("WATCH_PORT", "19840"))
if len(set([rp, public, *ports])) != 4:
    raise SystemExit("Configure four distinct ports")
opener = build_opener(ProxyHandler({}))
def state(name):
    return data / "run" / (name + ".json")
def identity(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return None if fields[0] == "Z" else fields[19]
    except (OSError, IndexError):
        return None
def record(name):
    if state(name).exists():
        row = json.loads(state(name).read_text())
        if row.get("ticks") is not None and identity(row["pid"]) == row["ticks"]:
            return row
    return None
def stop(name):
    row = record(name)
    if row:
        os.kill(row["pid"], signal.SIGTERM)
        for _ in range(100):
            if not record(name):
                break
            time.sleep(.1)
        if record(name):
            raise RuntimeError(f"{name} did not stop")
    state(name).unlink(missing_ok=True)
def ready(name, port):
    try:
        if name == "redis":
            with socket.create_connection(("127.0.0.1", port), .5) as s:
                s.sendall(b"*1\r\n$4\r\nPING\r\n")
                return s.recv(32).startswith(b"+PONG")
        with opener.open(f"http://127.0.0.1:{port}/", timeout=1) as f:
            return f.status == 200 and b"room.js" in f.read()
    except OSError:
        return False
services = {"redis": (rp, [redis, "--bind", "127.0.0.1", "--port", str(rp), "--dir", str(data / "redis"),
                            "--appendonly", "yes", "--save", ""])}
for port, name in zip(ports, ["node-a", "node-b"]):
    services[name] = (port, [str(java), "-Xms48m", "-Xmx192m", "-XX:ActiveProcessorCount=2",
                             "-Djava.io.tmpdir=" + str(data / "tmp"), "-jar", str(data / "build/watch-room.jar"),
                             f"--server.port={port}", f"--watch.redis=redis://127.0.0.1:{rp}",
                             f"--watch.media={data}/media", f"--watch.node={name}"])
proxy_root = Path(os.getenv("WATCH_PROXY_ROOT", str(data / "tools/haproxy")))
proxy = os.getenv("HAPROXY_BIN") or shutil.which("haproxy") or str(proxy_root / "usr/sbin/haproxy")
proxy_config = data / "run/haproxy.cfg"
services["gateway"] = (public, [proxy, "-db", "-f", str(proxy_config)])
if action == "start":
    if not os.access(proxy, os.X_OK):
        raise SystemExit("Install HAProxy or run bash scripts/setup_proxy.sh before start")
    template = (Path(__file__).resolve().parents[1] / "config/haproxy.cfg.in").read_text()
    proxy_config.write_text(template.replace("@PUBLIC@", str(public)).replace("@A@", str(ports[0])).replace("@B@", str(ports[1])))
if action == "stop":
    for name in reversed(services):
        stop(name)
elif action == "status":
    for name, (port, _) in services.items():
        row = record(name)
        print(f"{name}: " + (f"pid={row['pid']} port={row['port']} ready={ready(name,row['port'])}" if row else "stopped"))
elif action == "start":
    fresh = []
    try:
        for name, (port, cmd) in services.items():
            row = record(name)
            if row:
                if row["port"] != port or not ready(name, port):
                    raise RuntimeError(f"Existing {name} is on a different port or is unhealthy")
                continue
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind(("127.0.0.1", port))
            with (data / "logs" / (name + ".log")).open("ab") as log:
                env = os.environ.copy()
                if name == "gateway" and Path(proxy).is_relative_to(proxy_root):
                    lib = str(proxy_root / "usr/lib" / sysconfig.get_config_var("MULTIARCH"))
                    env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [lib, env.get("LD_LIBRARY_PATH")]))
                process = subprocess.Popen(cmd, cwd=data, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=log)
            state(name).write_text(json.dumps({"pid":process.pid, "ticks":identity(process.pid), "port":port}))
            fresh.append(name)
            for _ in range(250):
                if process.poll() is not None:
                    break
                if ready(name, port):
                    print(f"{name} ready on {port}, pid={process.pid}")
                    break
                time.sleep(.2)
            else:
                raise RuntimeError(f"{name} startup timed out")
            if process.poll() is not None:
                raise RuntimeError(f"{name} exited, see {data}/logs/{name}.log")
    except BaseException:
        for name in reversed(fresh):
            stop(name)
        raise
