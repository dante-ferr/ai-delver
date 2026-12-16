"""Tie subscriptions on long-lived objects to the widget that made them.

State managers, loaders and the root window outlive the pages, which are
destroyed and rebuilt (session wipe, load, theme change). Anything a widget
registers on them has to be removed again when the widget goes away.
"""

from __future__ import annotations

import tkinter
from typing import Callable


def on_destroy(owner: tkinter.Misc, cleanup: Callable[[], None]) -> None:
    """Run ``cleanup`` once when ``owner`` is destroyed, itself or with a parent."""
    destroy = owner.destroy
    pending = True

    def destroy_and_clean_up() -> None:
        nonlocal pending
        if pending:
            pending = False
            cleanup()
        destroy()

    owner.destroy = destroy_and_clean_up


def subscribe(
    owner: tkinter.Misc,
    add: Callable,
    remove: Callable,
    *args,
) -> None:
    """Call ``add(*args)`` now and ``remove(*args)`` when ``owner`` is destroyed."""
    add(*args)
    on_destroy(owner, lambda: remove(*args))


def bind_while_alive(
    owner: tkinter.Misc,
    target: tkinter.Misc,
    sequence: str,
    callback: Callable,
) -> None:
    """Add a binding on ``target`` that is removed when ``owner`` is destroyed."""
    funcid = target.bind(sequence, callback, add="+")

    def unbind() -> None:
        # ``Misc.unbind(sequence, funcid)`` drops every binding before 3.13.
        lines = target.bind(sequence).split("\n")
        kept = "\n".join(line for line in lines if funcid not in line)
        target.tk.call("bind", str(target), sequence, kept)
        target.deletecommand(funcid)

    on_destroy(owner, unbind)
