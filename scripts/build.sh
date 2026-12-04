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
exec "$mvn" -B -ntp "${args[@]}" -Dmaven.repo.local="$DATA/cache/maven" -Dbuild.output="${WATCH_BUILD_OUTPUT:-$DATA/build}" package
