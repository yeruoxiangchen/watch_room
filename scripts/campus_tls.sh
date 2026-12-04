#!/usr/bin/env bash
# Issue one campus-IP server certificate. Trust only the public CA on participating devices.
set -euo pipefail
source "$(dirname "$0")/env.sh"
addr=$(cat "$DATA/campus-address")
python3 -c 'import ipaddress,sys; assert ipaddress.IPv4Address(sys.argv[1]).is_private' "$addr"
dest="$DATA/tls"
mkdir -p "$dest"
chmod 700 "$dest"
umask 077
exec 9>"$dest/issue.lock"; flock 9
if [[ -s "$dest/gateway.pem" && -s "$dest/watch-room-ca.crt" ]]; then
  openssl x509 -in "$dest/gateway.pem" -checkip "$addr" -checkend 86400 -noout
  exit
fi
temp=$(mktemp -d "$dest/issue-XXXXXX")
trap 'rm -rf -- "$temp"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 366 -sha256 -subj '/CN=Watch Room Campus Local CA' \
 -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
 -addext "nameConstraints=critical,permitted;IP:$addr/255.255.255.255,excluded;DNS:." \
 -keyout "$temp/ca.key" -out "$temp/ca.crt" 2>/dev/null
openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$addr" -keyout "$temp/leaf.key" -out "$temp/leaf.csr" 2>/dev/null
cat > "$temp/extensions" <<EXT
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:$addr
EXT
openssl x509 -req -in "$temp/leaf.csr" -CA "$temp/ca.crt" -CAkey "$temp/ca.key" -CAcreateserial -days 365 -sha256 -extfile "$temp/extensions" -out "$temp/leaf.crt"
cat "$temp/leaf.crt" "$temp/leaf.key" > "$temp/gateway.pem"
mv "$temp/ca.crt" "$dest/watch-room-ca.crt"
mv "$temp/gateway.pem" "$dest/gateway.pem"
openssl x509 -in "$dest/watch-room-ca.crt" -noout -fingerprint -sha256
