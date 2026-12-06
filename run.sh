#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/scripts/env.sh"
case "${1:-status}" in
  admin) shift; exec bash "$ROOT/ops/admin.sh" "$@" ;;
  release) shift; exec 9>"$DATA/run/lifecycle.lock"; flock 9; WATCH_DATA="$DATA" exec python3 -B "$ROOT/ops/release.py" "$@" ;;
  setup-live) exec bash "$ROOT/scripts/setup_live.sh" ;;
  live-follow)
    python3 "$ROOT/scripts/live_clock.py" "$DATA/media"
    exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/live_follow_check.py" "$DATA" ;;
  live-clock) exec python3 "$ROOT/scripts/live_clock.py" "$DATA/media" ;;
  build) exec bash "$ROOT/scripts/build.sh" ;;
  start)
    exec 9>"$DATA/run/lifecycle.lock"; flock 9
    [[ -s "$DATA/build/watch-room.jar" ]] || bash "$ROOT/scripts/build.sh"
    [[ -s "$DATA/media/demo.webm" && -s "$DATA/media/poster.jpg" ]] || python3 "$ROOT/scripts/demo.py" "$DATA/media"
    [[ -f "$DATA/media/live-clock/59.ts" ]] || python3 "$ROOT/scripts/live_clock.py" "$DATA/media"
    exec python3 "$ROOT/scripts/services.py" "$DATA" start ;;
  stop) exec 9>"$DATA/run/lifecycle.lock"; flock 9; exec python3 "$ROOT/scripts/services.py" "$DATA" stop ;;
  status) exec python3 "$ROOT/scripts/services.py" "$DATA" status ;;
  diagnose) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/playback_diagnostics_check.py" ;;
  strategy)
    py=${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}
    mkdir -p "$DATA/checks"
    node "$ROOT/scripts/sync_replay.cjs" | tee "$DATA/checks/sync-replay.json"
    "$py" "$ROOT/scripts/strategy_check.py" "$DATA"
    "$py" "$ROOT/scripts/jitter_check.py" "$DATA"
    exec "$py" "$ROOT/scripts/fanout_check.py" "$DATA" ;;
  youtube) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/youtube_check.py" "$DATA" ;;
  viewing) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/viewing_check.py" "$DATA" ;;
  tls-status) exec python3 "$ROOT/scripts/tls_status.py" "$DATA" ;;
  media-status)
    for port in "${WATCH_PORT_A:-19841}" "${WATCH_PORT_B:-19842}"; do
      curl --noproxy '*' -fsS "http://127.0.0.1:$port/internal/media-metrics"
      echo
    done ;;
  gather) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/gather_check.py" ;;
  lobby) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/lobby_check.py" "$DATA" ;;
  playlist) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/playlist_check.py" "$DATA" ;;
  danmaku) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/danmaku_check.py" "$DATA" ;;
  reliability) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/reliability.py" "$DATA" ;;
  test) exec "${PLAYWRIGHT_PYTHON:-/data/zjr/enterprise_kb_agent/venv/bin/python}" "$ROOT/scripts/browser_test.py" "$DATA" ;;
  *) echo "Usage: $0 {admin|release|build|live-clock|live-follow|start|status|test|diagnose|strategy|viewing|youtube|tls-status|media-status|gather|lobby|playlist|danmaku|reliability|stop}" >&2; exit 2 ;;
esac
