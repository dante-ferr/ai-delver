"""Shared helpers for procedural platforming unit tests."""

from __future__ import annotations

import math

from level.sketch.platforming_limits import compute_platforming_limits


def _to_local_fn(grid, pad: int, top_margin_tiles: int = 1):
    """Match ``finalize_sketch_dict`` sketch→local translation (x, y)."""
    limits = compute_platforming_limits()
    bottom_margin = max(5, math.ceil(limits.max_jump_height_tiles) + 1)
    dh = max(1, int(limits.delver_height_tiles))
    min_air = max(dh, 5)
    min_x, min_y, _max_x, _max_y = grid.bounds()
    top_margin = max(0, int(top_margin_tiles))
    if getattr(grid, "short_jump_ceilings", None):
        top_margin = max(top_margin, min_air - dh - max(0, int(pad)) + 2)
    min_y -= top_margin
    origin_x = min_x - pad
    origin_y = min_y - pad

    def to_local(x: int, y: int) -> tuple[int, int]:
        return x - origin_x + 1, y - origin_y + 1

    return to_local


def _registered_float_local_cells(gen) -> set[tuple[int, int]]:
    grid = getattr(gen, "last_grid", None)
    if grid is None or not grid.floating_platforms:
        return set()
    pad = int(gen.cfg.get("finalize_pad_tiles", 2))
    top = int(gen.cfg.get("top_margin_tiles", 1))
    to_local = _to_local_fn(grid, pad, top)
    cells: set[tuple[int, int]] = set()
    for x0, x1, y in grid.floating_platforms:
        for x in range(x0, x1):
            cells.add(to_local(x, y))
    return cells


def _contiguous_runs(xs: list[int]) -> list[list[int]]:
    if not xs:
        return []
    runs: list[list[int]] = [[xs[0]]]
    for x in xs[1:]:
        if x == runs[-1][-1] + 1:
            runs[-1].append(x)
        else:
            runs.append([x])
    return runs
