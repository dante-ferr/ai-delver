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
