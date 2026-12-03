ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DATA=${WATCH_DATA:-/data/zjr/watch_room}
export TMPDIR="$DATA/tmp" TORCH_HOME="$DATA/cache/torch" HF_HOME="$DATA/cache/huggingface"
export HF_HUB_CACHE="$HF_HOME/hub" TORCH_EXTENSIONS_DIR="$DATA/cache/torch_extensions" MPLCONFIGDIR="$DATA/cache/matplotlib"
export XDG_CACHE_HOME="$DATA/cache" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$TMPDIR" "$DATA"/{cache,logs,media,redis,run}
