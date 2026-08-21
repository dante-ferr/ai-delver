"""Path geometry types for structure placement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class FloorSeg:
    """Inclusive-exclusive horizontal floor span on one row (y increases downward)."""

    x0: int
    x1: int
    y: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    def tip_x(self, direction: int) -> int:
        """Next column in ``direction`` beyond this segment."""
        return self.x1 if direction > 0 else self.x0 - 1

    def trailing_x(self, direction: int) -> int:
        """Far edge when reversing travel direction."""
        return self.x0 if direction > 0 else self.x1 - 1


@dataclass
class PathHead:
    """Current tip of the growing path."""

    direction: int  # +1 right, -1 left
    segment: FloorSeg
    prev_floor_y: int | None = None
    clearance_h: int = 3

    @property
    def floor_y(self) -> int:
        return self.segment.y

    @property
    def tip_x(self) -> int:
        return self.segment.tip_x(self.direction)


GapLookup = Callable[[int], int]
