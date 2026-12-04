#!/bin/bash

set -e
set -o pipefail

# Prefer the project venv directly — `poetry run` adds ~1s per launch.
CLIENT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -x "$CLIENT_DIR/.venv/bin/python" ]; then
    PYTHON="$CLIENT_DIR/.venv/bin/python"
else
    PYTHON="poetry run python"
fi

# uv-managed (python-build-standalone) Pythons ship a Tk without Xft: the UI then
# falls back to the X11 "fixed" bitmap font. Warn so the venv can be rebuilt.
if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && [ "$PYTHON" != "poetry run python" ] && \
   ! "$PYTHON" -c 'import tkinter,tkinter.font as f,sys;r=tkinter.Tk();r.withdraw();sys.exit(0 if set(f.families(r))-{"fixed"} else 1)' >/dev/null 2>&1; then
    echo "⚠️  client/.venv's Tk has no Xft font support (bitmap fonts, jagged boxes)."
    echo "   Rebuild it with a system/pyenv Python 3.13 + tk: rm -rf client/.venv && ./run.sh (repo root)"
fi

echo "🖥️ Running AI Delver's client application on the '$1' entrypoint..."
if [ "$1" == "game" ]; then
    PYTHONHASHSEED=0 $PYTHON src/direct_game.py
elif [ "$1" == "ai" ]; then
    PYTHONHASHSEED=0 $PYTHON src/direct_ai.py
elif [ "$1" == "editor" ]; then
    PYTHONHASHSEED=0 $PYTHON src/main.py
else
    PYTHONHASHSEED=0 $PYTHON src/main.py
fi
