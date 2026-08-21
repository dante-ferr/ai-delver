"""Floor-run placement and continue structure (legacy wrappers)."""

from __future__ import annotations

from level.procedural._sketch_grid import SketchGrid

from ._placer import StructurePlacer, clearance_height_for_edge
from ._types import FloorSeg, PathHead

__all__ = [
    "can_place_floor_run",
    "clearance_height_for_edge",
    "paint_floor_run",
    "try_continue",
]


def can_place_floor_run(
    grid: SketchGrid,
    *,
    x0: int,
    x1: int,
    floor_y: int,
) -> bool:
    return StructurePlacer(grid).can_place_floor_run(
        x0=x0, x1=x1, floor_y=floor_y
    )


def paint_floor_run(
    grid: SketchGrid,
    *,
    x0: int,
    x1: int,
    floor_y: int,
    clearance_h: int,
) -> FloorSeg | None:
    return StructurePlacer(grid).paint_floor_run(
        x0=x0, x1=x1, floor_y=floor_y, clearance_h=clearance_h
    )


def try_continue(
    grid: SketchGrid,
    head: PathHead,
    *,
    length: int,
    clearance_h: int,
) -> PathHead | None:
    return StructurePlacer(grid).continue_run(
        head, length=length, clearance_h=clearance_h
    )
