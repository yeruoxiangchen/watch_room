#!/usr/bin/env bash
# Unpack verified Linux amd64 tools without modifying system packages.
set -euo pipefail
source "$(dirname "$0")/../scripts/env.sh"
dest="$DATA/tools/operations"
mkdir -p "$dest"
exec 9>"$dest/install.lock"; flock 9
install_deb(){
  local name="$1" url="$2" hash="$3" tmp
  [[ -f "$dest/$name/$hash" ]] && return
  tmp=$(mktemp -d "$TMPDIR/ops-tool.XXXXXX")
  if curl -fsSL --retry 3 --max-time 300 "$url" -o "$tmp/tool.deb" &&
     echo "$hash  $tmp/tool.deb" | sha256sum -c - &&
     dpkg-deb -x "$tmp/tool.deb" "$tmp/tree"; then
    touch "$tmp/tree/$hash"
    mkdir -p "$dest/$name"; cp -a "$tmp/tree/." "$dest/$name/"
    rm -rf "$tmp"
  else rm -rf "$tmp"; return 1; fi
}
install_deb prometheus https://archive.ubuntu.com/ubuntu/pool/universe/p/prometheus/prometheus_2.31.2+ds1-1ubuntu1.22.04.3_amd64.deb e9cdd14fd49950215e10ca8b467ba678b7a80369e7df79ce79b913173f30a0e1 &
a=$!
install_deb alertmanager https://archive.ubuntu.com/ubuntu/pool/universe/p/prometheus-alertmanager/prometheus-alertmanager_0.23.0-4ubuntu0.3_amd64.deb 9e3f9e91bc93b21d42fe14f1a78b1adb9c16b78031a918d4d7195812cc243850 &
b=$!
install_deb grafana https://apt.grafana.com/pool/main/g/grafana/grafana_13.3.2_44555861735_linux_amd64.deb ab62d8122404cc7510778d4f1c8cd7e8414b95f781a7a3d13f89f07ebb9382a6 &
c=$!
fail=0; for p in "$a" "$b" "$c"; do wait "$p" || fail=1; done; exit "$fail"
