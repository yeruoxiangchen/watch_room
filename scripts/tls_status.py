"""Inspect the certificate actually presented by the campus gateway using system trust."""
import json
import os
import socket
import ssl
import sys
from pathlib import Path

data=Path(sys.argv[1]); addr=os.getenv("WATCH_LAN_IP") or (data/"campus-address").read_text().strip()
saved=data/"tls/public-host"
host=os.getenv("WATCH_TLS_HOST") or (saved.read_text().strip() if saved.exists() else addr)
port=int(os.getenv("WATCH_TLS_PORT",str(int(os.getenv("WATCH_PORT","19840"))+3)))
report={"url":f"https://{host}:{port}/"}
def check(context):
    with socket.create_connection((addr,port),timeout=4) as sock:
        with context.wrap_socket(sock,server_hostname=host) as tls:
            return tls.getpeercert()["notAfter"]
try:
    report["expires"]=check(ssl.create_default_context());report["system_trust"]=True
except ssl.SSLCertVerificationError as e:
    report.update(system_trust=False,reason=e.verify_message)
ca=data/"tls/watch-room-ca.crt"
if ca.exists() and not report.get("system_trust"):
    try:
        report["expires"]=check(ssl.create_default_context(cafile=str(ca)));report["project_ca_trust"]=True
    except ssl.SSLCertVerificationError:
        report["project_ca_trust"]=False
print(json.dumps(report,ensure_ascii=False,indent=2))
