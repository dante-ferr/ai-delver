"""Config loading for the visual-only Delver cloak."""

from __future__ import annotations

import tomllib
from pathlib import Path

_CONFIG_PATH = Path(__file__).resolve().parent / "delver_cloak.toml"


def load_cloak_config() -> dict:
    with open(_CONFIG_PATH, "rb") as f:
        return tomllib.load(f)
