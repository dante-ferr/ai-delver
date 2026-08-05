import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))


def _prepend_sys_path(entry: str) -> None:
    """Insert ``entry`` at the front of ``sys.path`` if not already present.

    Paths are compared after ``realpath`` so ``…/src`` and ``…/src/../src``
    do not both appear — duplicate entries made Python load ``app`` twice and
    run ``fc-cache`` twice on every startup.
    """
    resolved = os.path.realpath(entry)
    existing = {os.path.realpath(p) for p in sys.path if p}
    if resolved in existing:
        return
    sys.path.insert(0, resolved)


_prepend_sys_path(os.path.join(PROJECT_ROOT, ".."))
_prepend_sys_path(os.path.join(PROJECT_ROOT, "..", "src"))
_prepend_sys_path(os.path.join(PROJECT_ROOT, "..", "src", "core"))
_prepend_sys_path(os.path.join(PROJECT_ROOT, "..", "src", "core", "state_managers"))

# Before CustomTkinter/Tk: expose assets/fonts to fontconfig (Linux).
from bundled_fonts import prepare_fontconfig

prepare_fontconfig()
