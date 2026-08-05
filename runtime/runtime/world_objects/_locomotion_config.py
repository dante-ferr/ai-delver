"""Config loading for animation-facing locomotion smoothing."""

from __future__ import annotations

from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore

_CONFIG_PATH = Path(__file__).resolve().parent / "locomotion.toml"


def load_locomotion_config() -> dict:
    with open(_CONFIG_PATH, "rb") as f:
        return tomllib.load(f)
