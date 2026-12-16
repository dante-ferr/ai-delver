"""Turn and switchback structures (legacy wrappers)."""

from __future__ import annotations

from level.procedural._sketch_grid import SketchGrid

from ._placer import StructurePlacer
from ._types import PathHead

__all__ = ["can_turn", "try_switchback", "try_turn"]


def try_turn(head: PathHead) -> PathHead | None:
    return StructurePlacer.turn(head)


def can_turn(head: PathHead) -> bool:
    return StructurePlacer.can_turn(head)


def try_switchback(
    grid: SketchGrid,
    head: PathHead,
    *,
    climb_delta: int | None = None,
    total_delta: int | None = None,
    max_step: int | None = None,
    length: int,
    continue_length: int,
    clearance_h: int,
    span_clearance_h: int,
    span_edge_overlap: int = 1,
) -> PathHead | None:
    return StructurePlacer(grid).switchback(
        head,
        climb_delta=climb_delta,
        total_delta=total_delta,
        max_step=max_step,
        length=length,
        continue_length=continue_length,
        clearance_h=clearance_h,
        span_clearance_h=span_clearance_h,
        span_edge_overlap=span_edge_overlap,
    )
