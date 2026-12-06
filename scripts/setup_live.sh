#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
python3 -m venv "$DATA/tools/live-env"
"$DATA/tools/live-env/bin/python" -m pip install --disable-pip-version-check 'streamget==4.0.10'
