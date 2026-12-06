"""Run browser acceptance against two isolated Java nodes and a real operator inbox."""
import json
import os
import shutil
import socket
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=Path(os.getenv('WATCH_DATA','/data/zjr/watch_room'))
def ports():
    for port in range(25200,26000,10):
        sockets=[]
        try:
            for n in range(6):
                s=socket.socket();sockets.append(s);s.bind(('127.0.0.1',port+n))
            return port
        except OSError:pass
        finally:
            for s in sockets:s.close()
    raise RuntimeError('no local port block')

with tempfile.TemporaryDirectory(dir=BASE/'tmp',prefix='viewer-recovery-') as root:
    d=Path(root);port=ports()
    os.environ.update(WATCH_DATA=root,WATCH_PORT=str(port),WATCH_PORT_A=str(port+1),WATCH_PORT_B=str(port+2),
        WATCH_REDIS_PORT=str(port+3),WATCH_OPS_PORT=str(port+4),WATCH_LAN_IP='',WATCH_PROXY_ROOT=str(BASE/'tools/haproxy'),
        TMPDIR=str(d/'tmp'),WATCH_PROBE_URL=f'http://127.0.0.1:{port}',PYTHONDONTWRITEBYTECODE='1')
    from configure import configure
    for f in ('build','tmp','run','logs','media','redis'):(d/f).mkdir()
    shutil.copyfile(sys.argv[1],d/'build/watch-room.jar')
    shutil.copyfile(BASE/'media/demo.webm',d/'media/demo.webm')
    shutil.copytree(BASE/'media/live-clock',d/'media/live-clock')
    configure();monitor=None;tls=None
    cmd=[sys.executable,'-B',str(ROOT/'scripts/services.py'),d]
    try:
        subprocess.run(cmd+['start'],check=True)
        # A loopback TLS origin exercises the real QR dialog without querying the live provider.
        key=d/'tmp/key';crt=d/'tmp/cert';pem=d/'tmp/tls.pem';cfg=d/'tmp/tls.cfg'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost',
                        '-keyout',key,'-out',crt],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        pem.write_bytes(key.read_bytes()+crt.read_bytes())
        cfg.write_text(f'defaults\n  mode http\n  timeout connect 3s\n  timeout client 2m\n  timeout server 2m\nlisten fixture\n  bind 127.0.0.1:{port+5} ssl crt {pem}\n  http-request set-header X-Forwarded-Proto https\n  http-request set-header X-Forwarded-Port %[dst_port]\n  server b 127.0.0.1:{port+2}\n')
        proxy=Path(os.environ['WATCH_PROXY_ROOT'])
        tls=subprocess.Popen([proxy/'usr/sbin/haproxy','-db','-f',cfg],env=dict(os.environ,LD_LIBRARY_PATH=str(proxy/'usr/lib'/sysconfig.get_config_var('MULTIARCH'))))
        os.environ['WATCH_CHECK_TLS']=f'https://127.0.0.1:{port+5}'
        monitor=subprocess.Popen([sys.executable,'-B',str(ROOT/'ops/monitor.py')])
        subprocess.run([os.getenv('PLAYWRIGHT_PYTHON','/data/zjr/enterprise_kb_agent/venv/bin/python'),'-B',
            str(ROOT/'scripts/viewer_recovery_check.py')],check=True,timeout=230)
        (BASE/'checks').mkdir(exist_ok=True)
        report='viewer-recovery-platform.json' if os.getenv('WATCH_RECOVERY_PLATFORM_ONLY') else 'viewer-recovery.json'
        shutil.copyfile(d/'result.json',BASE/'checks'/report)
    finally:
        if tls:tls.terminate();tls.wait(8)
        if monitor:monitor.terminate();monitor.wait(8)
        subprocess.run(cmd+['stop'],check=True)
