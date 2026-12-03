#!/usr/bin/env bash
# Install distro packages privately on Debian/Ubuntu machines without a system HAProxy.
set -euo pipefail
source "$(dirname "$0")/env.sh"
prefix="$DATA/tools/haproxy"
mkdir -p "$prefix"
for package in haproxy liblua5.3-0; do
  metadata=$(apt-cache --no-all-versions show "$package")
  path=$(awk '/^Filename:/ {print $2; exit}' <<<"$metadata")
  hash=$(awk '/^SHA256:/ {print $2; exit}' <<<"$metadata")
  [[ -n "$path" && -n "$hash" ]]
  file="$TMPDIR/$package.deb"
  if ! echo "$hash  $file" | sha256sum -c --status 2>/dev/null; then
    curl --fail --location --retry 2 --connect-timeout 5 --max-time 90 -o "$file" "${UBUNTU_MIRROR:-https://mirrors.aliyun.com/ubuntu}/$path"
  fi
  echo "$hash  $file" | sha256sum -c -
  dpkg-deb -x "$file" "$prefix"
done
export LD_LIBRARY_PATH="$prefix/usr/lib/$(dpkg-architecture -qDEB_HOST_MULTIARCH)${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$prefix/usr/sbin/haproxy" -v
