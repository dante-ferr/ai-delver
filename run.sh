#!/bin/bash
# One-command launcher: intelligence backend (Docker, background) + client GUI.
# The backend is stopped when the client exits (or on Ctrl+C).
#
# Overrides (environment variables):
#   AI_ARGS            extra args for run-ai-dev.sh
#                      (default: "--batch-size=16 --memory=8G --swap=10G --shm=2g")
#   AI_GPU             cpu (default) | gpu | auto
#   AI_HEALTH_TIMEOUT  seconds to wait for the backend (default: 1800; first run compiles Rust)
#   CLIENT_ENTRY       client entrypoint for client/run.sh: editor (default) | game | ai
#   CLIENT_TIMEOUT     if set, stop the client after N seconds (smoke tests)
#   KEEP_BACKEND=1     leave the backend running after the client exits
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

AI_ARGS="${AI_ARGS:---batch-size=16 --memory=8G --swap=10G --shm=2g}"
export AI_GPU="${AI_GPU:-cpu}"
export AI_HEALTH_TIMEOUT="${AI_HEALTH_TIMEOUT:-1800}"
CLIENT_ENTRY="${CLIENT_ENTRY:-editor}"
PYTHON_VERSION="3.13"

die() { echo "❌ $*" >&2; exit 1; }

# --- Requirements -----------------------------------------------------------
command -v docker >/dev/null || die "Docker is required (https://docs.docker.com/engine/install/)."
docker compose version >/dev/null 2>&1 || die "The Docker Compose plugin is required."
command -v cargo >/dev/null || die "Rust (cargo) is required to build the runtime extension: https://rustup.rs"
command -v curl >/dev/null || die "curl is required."

# --- Submodules (fresh clone without --recurse-submodules) -------------------
if [ ! -f pytiling-lib/pyproject.toml ] || [ ! -f pyglet-dragonbones-lib/pyproject.toml ]; then
  echo "🔁 Initializing git submodules..."
  git submodule update --init --recursive
fi

# --- Client environment (client/.venv) --------------------------------------
if [ ! -x client/.venv/bin/python ]; then
  echo "📦 Installing client dependencies into client/.venv ..."
  if command -v uv >/dev/null; then
    uv python install "$PYTHON_VERSION"
    PY="$(uv python find "$PYTHON_VERSION")"
    POETRY=(uvx poetry)
  elif command -v poetry >/dev/null; then
    PY="python$PYTHON_VERSION"
    POETRY=(poetry)
  else
    die "uv (https://docs.astral.sh/uv/) or Poetry is required to set up the client."
  fi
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
