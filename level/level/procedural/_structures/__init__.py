"""Floor continue / pit / floor-height-shift structures for the path generator."""

from ._floor_run import (
    can_place_floor_run,
    clearance_height_for_edge,
    paint_floor_run,
    try_continue,
)
from ._pit import try_floating_platform_pit, try_pit
from ._placer import StructurePlacer
from ._short_jump import try_short_jump_ceiling
from ._shift import try_floor_height_shift
from ._turn import can_turn, try_switchback, try_turn
from ._types import FloorSeg, GapLookup, PathHead

__all__ = [
    "FloorSeg",
    "GapLookup",
    "PathHead",
    "StructurePlacer",
    "can_place_floor_run",
    "can_turn",
    "clearance_height_for_edge",
    "paint_floor_run",
    "try_continue",
    "try_floating_platform_pit",
    "try_floor_height_shift",
    "try_pit",
    "try_short_jump_ceiling",
    "try_switchback",
    "try_turn",
]
