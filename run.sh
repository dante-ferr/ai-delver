#!/bin/bash
# One-command launcher: intelligence backend (Docker, background) + client GUI.
# The backend is stopped when the client exits (or on Ctrl+C).
#
# Overrides (environment variables):
#   AI_ARGS            extra args for run-ai-dev.sh
#                      (default: batch size = env_batch_size from
#                      intelligence/config.toml; memory/swap/shm sized from free RAM)
#   AI_GPU             auto (default: GPU if usable, else CPU) | gpu | cpu
#   AI_HEALTH_TIMEOUT  seconds to wait for the backend (default: 1800; first run compiles Rust)
#   CLIENT_ENTRY       client entrypoint for client/run.sh: editor (default) | game | ai
#   CLIENT_TIMEOUT     if set, stop the client after N seconds (smoke tests)
#   KEEP_BACKEND=1     leave the backend running after the client exits
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

# Default backend sizes. Memory is a cap: the RAM free at launch minus 2 GB for
# the client and desktop, kept within 4-16 GB;
# swap (total) adds a quarter on top, and shm is a quarter of it (at most 4 GB).
default_ai_args() {
  local batch free_gb mem shm
  batch="$(sed -nE 's/^env_batch_size *= *([0-9]+).*/\1/p' intelligence/config.toml)"
  free_gb="$(awk '/^MemAvailable:/ { printf "%d", $2 / 1048576 }' /proc/meminfo)"
  mem=$((free_gb - 2))
  if [ "$mem" -lt 4 ]; then mem=4; elif [ "$mem" -gt 16 ]; then mem=16; fi
  shm=$((mem / 4))
  if [ "$shm" -gt 4 ]; then shm=4; fi
  echo "--batch-size=${batch:-38} --memory=${mem}G --swap=$((mem + mem / 4))G --shm=${shm}g"
}
AI_ARGS="${AI_ARGS:-$(default_ai_args)}"
export AI_GPU="${AI_GPU:-auto}"
export AI_HEALTH_TIMEOUT="${AI_HEALTH_TIMEOUT:-1800}"
CLIENT_ENTRY="${CLIENT_ENTRY:-editor}"
PYTHON_VERSION="3.13"

die() { echo "❌ $*" >&2; exit 1; }

# --- Requirements -----------------------------------------------------------
command -v docker >/dev/null || die "Docker is required (https://docs.docker.com/engine/install/)."
docker compose version >/dev/null 2>&1 || die "The Docker Compose plugin is required."
command -v cargo >/dev/null || die "Rust (cargo) is required to build the runtime extension: https://rustup.rs"
command -v curl >/dev/null || die "curl is required."

# --- GPU detection -----------------------------------------------------------
# A card alone is not enough: the Docker override needs the "nvidia" runtime.
if [ "$AI_GPU" = "auto" ]; then
  AI_GPU=cpu
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
    if [[ "$(docker info --format '{{range $name, $_ := .Runtimes}}{{$name}} {{end}}' 2>/dev/null)" == *nvidia* ]]; then
      AI_GPU=gpu
    else
      echo "⚠️  NVIDIA GPU found, but Docker has no nvidia runtime; using CPU. Install the NVIDIA Container Toolkit to train on the GPU."
    fi
  fi
fi

# --- Submodules (fresh clone without --recurse-submodules) -------------------
if [ ! -f pytiling-lib/pyproject.toml ] || [ ! -f pyglet-dragonbones-lib/pyproject.toml ]; then
  echo "🔁 Initializing git submodules..."
  git submodule update --init --recursive
fi

# --- Client environment (client/.venv) --------------------------------------
# The GUI needs a Python whose Tk was built with Xft (anti-aliased TrueType
# fonts). uv's managed "python-build-standalone" builds ship a Tk without Xft:
# Tk then only sees the X11 core "fixed" bitmap font, so the UI renders with a
# tiny pixel font and jagged widget borders. Prefer a system/pyenv Python and
# only fall back to uv's managed one (with a warning).
tk_has_xft() {
  # Exit 0 if "$1" has a Tk that can see fontconfig families; 2 if unknown (no display).
  [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || return 2
  "$1" - <<'PY' >/dev/null 2>&1
import sys, tkinter, tkinter.font
root = tkinter.Tk(); root.withdraw()
fams = set(tkinter.font.families(root)); root.destroy()
sys.exit(0 if fams - {"fixed"} else 1)
PY
}

pick_python() {
  local cand
  for cand in "python$PYTHON_VERSION" \
              "$HOME/.pyenv/versions/$PYTHON_VERSION"*/bin/python \
              "$( (command -v uv >/dev/null && uv python find --python-preference only-system "$PYTHON_VERSION") 2>/dev/null)"; do
    [ -n "$cand" ] || continue
    cand="$(command -v "$cand" 2>/dev/null || true)"
    [ -n "$cand" ] && [ -x "$cand" ] || continue
    "$cand" -c "import tkinter" >/dev/null 2>&1 || continue
    if tk_has_xft "$cand"; then echo "$cand"; return 0; fi
  done
  return 1
}

if [ -x client/.venv/bin/python ]; then
  xft_status=0; tk_has_xft client/.venv/bin/python || xft_status=$?
  if [ "$xft_status" -eq 1 ] && pick_python >/dev/null; then
    echo "⚠️  client/.venv uses a Python whose Tk has no Xft font support (bitmap fonts). Recreating it..."
    rm -rf client/.venv
  fi
fi

if [ ! -x client/.venv/bin/python ]; then
  echo "📦 Installing client dependencies into client/.venv ..."
  if command -v uv >/dev/null; then
    POETRY=(uvx poetry)
  elif command -v poetry >/dev/null; then
    POETRY=(poetry)
  else
    die "uv (https://docs.astral.sh/uv/) or Poetry is required to set up the client."
  fi
  if ! PY="$(pick_python)"; then
    if command -v uv >/dev/null; then
      echo "⚠️  No system Python $PYTHON_VERSION with Xft-enabled Tk found; using uv's managed Python."
      echo "   The UI may render with bitmap fonts. Install python$PYTHON_VERSION + tk (e.g. 'pacman -S python tk', 'apt install python3.13-tk') or pyenv for proper fonts."
      uv python install "$PYTHON_VERSION"
      PY="$(uv python find "$PYTHON_VERSION")"
    else
      PY="python$PYTHON_VERSION"
    fi
  fi
  echo "🐍 Using $PY"
  (
    cd client
    export POETRY_VIRTUALENVS_IN_PROJECT=true
    "${POETRY[@]}" env use "$PY"
    "${POETRY[@]}" install --no-root
  )
fi

echo "🦀 Building the runtime Rust extension..."
(cd runtime && PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 ../client/.venv/bin/python build_rust.py)

# --- Backend ---------------------------------------------------------------
COMPOSE=(docker compose --project-directory "$ROOT" -f docker/docker-compose.yml -f docker/docker-compose.nvidia.yml)
[ "$AI_GPU" = "gpu" ] || COMPOSE=(docker compose --project-directory "$ROOT" -f docker/docker-compose.yml)

cleanup() {
  status=$?
  trap - EXIT INT TERM
  if [ "${KEEP_BACKEND:-0}" != "1" ]; then
    echo "🧹 Stopping the intelligence backend..."
    "${COMPOSE[@]}" down >/dev/null 2>&1 || true
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

echo "🧠 Starting the intelligence backend in the background (this can take a while on the first run)..."
# shellcheck disable=SC2086
./run-ai-dev.sh --detach $AI_ARGS

# --- Client ----------------------------------------------------------------
echo "🎮 Launching the client..."
chmod +x client/run.sh
if [ -n "${CLIENT_TIMEOUT:-}" ]; then
  (cd client && timeout "$CLIENT_TIMEOUT" ./run.sh "$CLIENT_ENTRY") || [ $? -eq 124 ]
else
  (cd client && ./run.sh "$CLIENT_ENTRY")
fi
