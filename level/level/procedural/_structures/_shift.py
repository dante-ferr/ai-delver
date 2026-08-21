"""Floor-height-shift structure (legacy wrapper)."""

from __future__ import annotations

from level.procedural._sketch_grid import SketchGrid

from ._placer import StructurePlacer
from ._types import PathHead

__all__ = ["try_floor_height_shift"]


def try_floor_height_shift(
    grid: SketchGrid,
    head: PathHead,
    *,
    delta_h: int,
    length: int,
    clearance_h: int,
    span_clearance_h: int,
    span_edge_overlap: int = 2,
) -> PathHead | None:
    return StructurePlacer(grid).floor_height_shift(
        head,
        delta_h=delta_h,
        length=length,
        clearance_h=clearance_h,
        span_clearance_h=span_clearance_h,
        span_edge_overlap=span_edge_overlap,
    )
