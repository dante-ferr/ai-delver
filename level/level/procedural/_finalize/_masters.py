"""Spike-trap master direction helpers."""

from __future__ import annotations

def _master_directions(
    pos: tuple[int, int], platforms: set[tuple[int, int]]
) -> set[tuple[int, int]]:
    """Directions of platform cells adjacent to ``pos`` (an AttachedTile's masters)."""
    x, y = pos
    return {
        d
        for d in ((0, -1), (0, 1), (-1, 0), (1, 0))
        if (x + d[0], y + d[1]) in platforms
    }
