"""Legacy segment / path helpers kept for tests and public re-exports."""

from __future__ import annotations

from dataclasses import dataclass

from level.procedural._structures import FloorSeg


@dataclass(frozen=True)
class PlatformSeg:
    """Legacy segment type (inclusive-exclusive x, floor row y)."""

    x0: int
    x1: int
    y: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0


class PathShape:
    """Legacy enum stub — shapes are no longer used by the clearance generator."""

    LINEAR = "linear"
    STAIRS = "stairs"
    ZIGZAG = "zigzag"
    SWITCHBACK = "switchback"


def path_has_direction_change(segments: list[PlatformSeg] | list[FloorSeg]) -> bool:
    if len(segments) < 3:
        return False
    signs: list[int] = []
    for a, b in zip(segments, segments[1:]):
        if b.x0 >= a.x1:
            signs.append(1)
        elif a.x0 >= b.x1:
            signs.append(-1)
    for s0, s1 in zip(signs, signs[1:]):
        if s0 != s1:
            return True
    return False


def max_horizontal_gap(segments: list[PlatformSeg] | list[FloorSeg]) -> int:
    best = 0
    for a, b in zip(segments, segments[1:]):
        if b.x0 >= a.x1:
            best = max(best, b.x0 - a.x1)
        elif a.x0 >= b.x1:
            best = max(best, a.x0 - b.x1)
    return best
