"""Short-jump ceiling structure (legacy wrapper)."""

from __future__ import annotations

from level.procedural._sketch_grid import SketchGrid

from ._placer import StructurePlacer
from ._types import PathHead

__all__ = ["try_short_jump_ceiling"]


def try_short_jump_ceiling(
    grid: SketchGrid,
    head: PathHead,
    *,
    gap: int,
    landing_width: int,
    delver_height: int,
    strip_width: int,
    span_edge_overlap: int = 2,
) -> PathHead | None:
    return StructurePlacer(grid).short_jump_ceiling(
        head,
        gap=gap,
        landing_width=landing_width,
        delver_height=delver_height,
        strip_width=strip_width,
        span_edge_overlap=span_edge_overlap,
    )
