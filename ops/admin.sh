#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/../scripts/env.sh"
export WATCH_DATA="$DATA"
unit=watch-room-ops.service
case "${1:-status}" in
  install) exec bash "$ROOT/ops/install.sh" ;;
  start)
    py=$(command -v python3)
    "$py" -B "$ROOT/ops/stack.py" configure
    unitdir="$HOME/.config/systemd/user"
    mkdir -p "$unitdir"
    cat > "$unitdir/$unit" <<EOF
[Unit]
Description=Watch Room private operations
After=network.target
[Service]
ExecStart=$py -B "$ROOT/ops/stack.py" serve
Environment="WATCH_DATA=$DATA" "TMPDIR=$DATA/tmp" "XDG_CACHE_HOME=$DATA/cache" "PYTHONDONTWRITEBYTECODE=1"
Restart=on-failure
RestartSec=4
UMask=0077
NoNewPrivileges=yes
[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable --now "$unit"
    ;;
  restart|stop) exec systemctl --user "$1" "$unit" ;;
  backup|stage-restore) exec python3 -B "$ROOT/ops/backup.py" "$@" ;;
  incidents|trace|ack|close) exec python3 -B "$ROOT/ops/incidents.py" "$@" ;;
  probe) shift; exec python3 -B "$ROOT/ops/probe.py" "$@" ;;
  status|events|alerts|watch) exec python3 -B "$ROOT/ops/stack.py" "${1:-status}" ;;
  *) echo 'admin {install|start|restart|stop|status|events|alerts|watch|probe}'; exit 2 ;;
esac
