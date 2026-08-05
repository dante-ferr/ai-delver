"""Editor UI package.

``EditorApp`` is loaded lazily so ``from app.fonts`` / ``from app.theme``
(playtest GUI, overlays) do not pull in the full level editor + agent pages.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

__all__ = ["EditorApp"]

if TYPE_CHECKING:
    from .app import App as EditorApp


def __getattr__(name: str):
    if name == "EditorApp":
        from .app import App as EditorApp

        return EditorApp
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
