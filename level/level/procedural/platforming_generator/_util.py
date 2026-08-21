"""Small helpers for the platforming generator."""

from __future__ import annotations

import random

from level.procedural._structures import FloorSeg


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _partition_sum(
    rng: random.Random,
    total: int,
    n: int,
    lo: int,
    hi: int,
) -> list[int] | None:
    """Split ``total`` into ``n`` integers each in ``[lo, hi]``."""
    if n < 1 or lo > hi or total < n * lo or total > n * hi:
        return None
    remaining = total
    parts: list[int] = []
    for i in range(n):
        left = n - i
        max_this = min(hi, remaining - lo * (left - 1))
        min_this = max(lo, remaining - hi * (left - 1))
        if min_this > max_this:
            return None
        if left == 1:
            val = remaining
        else:
            val = rng.randint(min_this, max_this)
        parts.append(val)
        remaining -= val
    if remaining != 0:
        return None
    return parts


def _segment_dist(origin: FloorSeg, seg: FloorSeg) -> int:
    """Chebyshev-ish distance of segment center from origin (path frontier metric)."""
    ox = (origin.x0 + origin.x1) // 2
    sx = (seg.x0 + seg.x1) // 2
    return abs(sx - ox) + abs(seg.y - origin.y)
