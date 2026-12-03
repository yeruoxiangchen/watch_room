#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/scripts/env.sh"
case "${1:-status}" in
  build) exec bash "$ROOT/scripts/build.sh" ;;
  start)
    exec 9>"$DATA/run/lifecycle.lock"; flock 9
    [[ -s "$DATA/build/watch-room.jar" ]] || bash "$ROOT/scripts/build.sh"
    [[ -s "$DATA/media/demo.webm" && -s "$DATA/media/poster.jpg" ]] || python3 "$ROOT/scripts/demo.py" "$DATA/media"
    exec python3 "$ROOT/scripts/services.py" "$DATA" start ;;
  stop) exec 9>"$DATA/run/lifecycle.lock"; flock 9; exec python3 "$ROOT/scripts/services.py" "$DATA" stop ;;
  status) exec python3 "$ROOT/scripts/services.py" "$DATA" status ;;
  strategy)
    py=${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}
    mkdir -p "$DATA/checks"
    node "$ROOT/scripts/sync_replay.cjs" | tee "$DATA/checks/sync-replay.json"
    "$py" "$ROOT/scripts/strategy_check.py" "$DATA"
    "$py" "$ROOT/scripts/jitter_check.py" "$DATA"
    exec "$py" "$ROOT/scripts/fanout_check.py" "$DATA" ;;
  playlist) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/playlist_check.py" "$DATA" ;;
  danmaku) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/danmaku_check.py" "$DATA" ;;
  reliability) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/reliability.py" "$DATA" ;;
  test) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/browser_test.py" "$DATA" ;;
  *) echo "Usage: $0 {build|start|status|test|strategy|playlist|danmaku|reliability|stop}" >&2; exit 2 ;;
esac
