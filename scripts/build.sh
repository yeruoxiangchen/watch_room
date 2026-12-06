#!/usr/bin/env bash
set -eu
source "$(dirname "$0")/env.sh"
cd "$ROOT"
export JAVA_HOME=${JAVA_HOME:-/data/zjr/open_schedule/tools/temurin25}
mvn=${MAVEN_BIN:-$(command -v mvn || echo /data/zjr/video_clip_studio/tools/maven/bin/mvn)}
args=()
mirror=/data/zjr/video_clip_studio/cache/maven
if [[ -d "$mirror" ]]; then
  echo "<settings><mirrors><mirror><id>workspace</id><mirrorOf>*</mirrorOf><url>file://$mirror</url></mirror></mirrors></settings>" > "$DATA/cache/settings.xml"
  args=(-s "$DATA/cache/settings.xml")
fi
export MAVEN_OPTS="-Djava.io.tmpdir=$TMPDIR -Duser.home=$DATA"
# Bundle the unpacked extension from the same driver version as the room page.
out=${WATCH_BUILD_OUTPUT:-$DATA/build}
mkdir -p "$out/classes/static"
python3 -B - "$ROOT/desktop/live-extension" "$out/classes/static/live-extension.zip" <<'PYZIP'
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import sys
with ZipFile(sys.argv[2],"w",ZIP_DEFLATED) as z:
    for f in sorted(Path(sys.argv[1]).glob("*")):
        if f.is_file(): z.write(f,f.name)
PYZIP
exec "$mvn" -B -ntp "${args[@]}" -Dmaven.repo.local="$DATA/cache/maven" -Dbuild.output="${WATCH_BUILD_OUTPUT:-$DATA/build}" package
