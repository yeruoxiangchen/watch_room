#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
url=https://download.blender.org/durian/trailer/sintel_trailer-1080p.mp4
hash=34bbd52a4b89fdf63c8ace50b268da26653a59508288100cd3c23de276db7931
part=$(mktemp "$TMPDIR/featured-XXXXXX")
trap 'rm -f "$part"' EXIT
if [[ -n "${1:-}" ]]; then cp "$1" "$part"; else curl --fail --location --max-time 120 "$url" -o "$part"; fi
printf '%s  %s\n' "$hash" "$part" | sha256sum -c -
ff=${FFMPEG:-$(command -v ffmpeg || echo /data/zjr/video_clip_studio/tools/ffmpeg/ffmpeg)}
"$ff" -y -loglevel error -ss 33.7 -i "$part" -frames:v 1 -vf 'crop=iw:ih*0.73,scale=1600:-2' -q:v 3 "$TMPDIR/featured.jpg"
install -m644 "$TMPDIR/featured.jpg" "$DATA/media/sintel.jpg"
install -m644 "$part" "$DATA/media/sintel.mp4"
