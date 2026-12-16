"""Repaint widgets that X11 leaves blank after a layout change.

On Linux (seen under XWayland), Tk widgets that are resized or moved can stay
black until something else redraws them, e.g. hovering. Once the layout changes,
send every mapped widget an ``<Expose>`` event so it draws itself again.
"""

from __future__ import annotations

import sys
import tkinter

_DELAY_MS = 120


def apply_repaint_patch(root: tkinter.Tk) -> None:
    if not sys.platform.startswith("linux"):
        return

    pending = False

    def repaint() -> None:
        nonlocal pending
        pending = False
        paths = [str(root)]
        while paths:
            path = paths.pop()
            try:
                paths.extend(map(str, root.tk.splitlist(root.tk.call("winfo", "children", path))))
                if root.tk.getboolean(root.tk.call("winfo", "ismapped", path)):
                    # Canvases only redraw the area the event names.
                    root.tk.call(
                        "event", "generate", path, "<Expose>",
                        "-width", root.tk.call("winfo", "width", path),
                        "-height", root.tk.call("winfo", "height", path),
                    )
            except tkinter.TclError:
                pass  # Destroyed while walking the tree.

    def schedule(_event: tkinter.Event) -> None:
        # Throttle instead of debounce, so constant changes cannot postpone it.
        nonlocal pending
        if not pending:
            pending = True
            root.after(_DELAY_MS, repaint)

    root.bind_all("<Configure>", schedule, add="+")
    root.bind_all("<Map>", schedule, add="+")
