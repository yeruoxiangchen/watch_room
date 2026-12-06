"""Start and stop only the local demo processes identified by PID + Linux start time."""
import ipaddress
import json
import os
import shutil
import base64
import secrets
import re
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
if action in ("start","reload-gateway"):
    if not os.access(proxy, os.X_OK):
        raise SystemExit("Install HAProxy or run bash scripts/setup_proxy.sh before start")
    template = (Path(__file__).resolve().parents[1] / "config/haproxy.cfg.in").read_text()
    stored_lan = data / "campus-address"
    lan = os.getenv("WATCH_LAN_IP", stored_lan.read_text().strip() if stored_lan.exists() else "")
    extra = ""
    if lan:
        addr = ipaddress.IPv4Address(lan)
        if not any(addr in ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
            raise ValueError("WATCH_LAN_IP must be a private IPv4 interface address")
        extra = f"    bind {addr}:{public}"
    tls = ""
    pem = data / "tls/gateway.pem"
    if lan and pem.is_file():
        https = int(os.getenv("WATCH_TLS_PORT", str(public+3)))
        if https in (rp,public,*ports): raise ValueError("WATCH_TLS_PORT must be a distinct port")
        configured = data / "tls/public-host"
        host = os.getenv("WATCH_TLS_HOST",configured.read_text().strip() if configured.exists() else "")
        if host:
            if not re.fullmatch(r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}",host):
                raise ValueError("Invalid campus TLS hostname")
            checked=subprocess.check_output(["openssl","x509","-in",str(pem),"-noout","-checkhost",host],text=True)
            if "does match certificate" not in checked:
                raise ValueError("Campus TLS hostname must match gateway.pem")
        else:
            host=str(addr)
        tls = f"    bind {addr}:{https} ssl crt {pem}\n    http-request redirect location https://{host}:{https}/?%[query] code 302 if {{ path /voice-secure }}"
        if host!=str(addr):
            tls+=f"\n    http-request redirect prefix https://{host}:{https} code 302 if !{{ ssl_fc }} {{ dst {addr} }}"
    template = template.replace("@LAN_BIND@",extra).replace("@TLS_BIND@",tls)
    proxy_config.write_text(template.replace("@SOCKET@",str(data/"run/haproxy.sock")).replace("@PUBLIC@", str(public)).replace("@A@", str(ports[0])).replace("@B@", str(ports[1])))
def proxy_env():
    env=dict(os.environ)
    if Path(proxy).is_relative_to(proxy_root):
        lib=str(proxy_root/"usr/lib"/sysconfig.get_config_var("MULTIARCH"))
        env["LD_LIBRARY_PATH"]=lib+os.pathsep+env.get("LD_LIBRARY_PATH","")
    return env

if action=="reload-gateway":
    old=record("gateway")
    if not old:raise SystemExit("gateway is not running")
    subprocess.run([proxy,"-c","-f",str(proxy_config)],env=proxy_env(),check=True)
    with (data/"logs/gateway.log").open("ab") as log:
        proc=subprocess.Popen(services["gateway"][1]+["-sf",str(old["pid"])],env=proxy_env(),
            cwd=data,stdout=log,stderr=log,stdin=subprocess.DEVNULL,start_new_session=True)
    time.sleep(.4)
    if proc.poll() is not None:raise SystemExit("gateway reload failed")
    state("gateway").write_text(json.dumps(dict(pid=proc.pid,ticks=identity(proc.pid),port=public)))
elif action in ("stop-node-a","stop-node-b"):
    stop(action[5:])
elif action == "stop":
    for name in reversed(services):
        stop(name)
elif action == "status":
    for name, (port, _) in services.items():
        row = record(name)
        print(f"{name}: " + (f"pid={row['pid']} port={row['port']} ready={ready(name,row['port'])}" if row else "stopped"))
elif action == "start" or action in ("start-node-a","start-node-b"):
    fresh = []
    try:
        for name, (port, cmd) in services.items():
            if action!="start" and action!="start-"+name:continue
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
                if name in ("node-a", "node-b"):
                    bundle=data/"releases"/name
                    if bundle.is_symlink():
                        bundle=bundle.resolve(strict=True)
                        cmd=list(cmd);cmd[cmd.index("-jar")+1]=str(bundle/"watch-room.jar")
                        env["WATCH_RELEASE"]=bundle.name
                    env["WATCH_RESOLVER_PY"] = str(data/"tools/live-env/bin/python")
                    env["WATCH_RESOLVER_SCRIPT"] = str(bundle/"live_sources.py") if bundle.is_dir() else str(Path(__file__).resolve().with_name("live_sources.py"))
                    recovery_key=data/"run/recovery.key"
                    if not recovery_key.exists():
                        with os.fdopen(os.open(recovery_key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as f:
                            f.write(secrets.token_urlsafe(32))
                    env["WATCH_RECOVERY_KEY"]=recovery_key.read_text().strip()
                    key_file = data / "run" / "bili-session.key"
                    if not key_file.exists():
                        with os.fdopen(os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as key:
                            key.write(secrets.token_bytes(32))
                    env["WATCH_BILI_KEY"] = base64.b64encode(key_file.read_bytes()).decode()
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
