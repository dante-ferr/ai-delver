"""Pit and floating-platform pit structures (legacy wrappers)."""

from __future__ import annotations

from level.procedural._sketch_grid import SketchGrid

from ._placer import StructurePlacer
from ._types import PathHead

__all__ = ["try_floating_platform_pit", "try_pit"]


def try_pit(
    grid: SketchGrid,
    head: PathHead,
    *,
    gap: int,
    delta_h: int,
    landing_width: int,
    clearance_h: int,
    span_clearance_h: int,
    span_edge_overlap: int = 2,
) -> PathHead | None:
    return StructurePlacer(grid).pit(
        head,
        gap=gap,
        delta_h=delta_h,
        landing_width=landing_width,
        clearance_h=clearance_h,
        span_clearance_h=span_clearance_h,
        span_edge_overlap=span_edge_overlap,
    )


def try_floating_platform_pit(
    grid: SketchGrid,
    head: PathHead,
    *,
    hops: list[int],
    float_widths: list[int],
    landing_width: int,
    clearance_h: int,
    span_clearance_h: int,
    span_edge_overlap: int = 2,
) -> PathHead | None:
    return StructurePlacer(grid).floating_platform_pit(
        head,
        hops=hops,
        float_widths=float_widths,
        landing_width=landing_width,
        clearance_h=clearance_h,
        span_clearance_h=span_clearance_h,
        span_edge_overlap=span_edge_overlap,
    )
