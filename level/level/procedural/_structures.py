"""Floor continue / pit / floor-height-shift structures for the path generator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from level.procedural._clearance import (
    paint_floor_clearance,
    paint_span_clearance,
)
from level.procedural._sketch_grid import SketchGrid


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


def can_place_floor_run(
    grid: SketchGrid,
    *,
    x0: int,
    x1: int,
    floor_y: int,
) -> bool:
    """True if every cell in ``[x0, x1)`` at ``floor_y`` may become a platform."""
    if x1 <= x0:
        return False
    for x in range(x0, x1):
        if grid.is_blocked_for_platform(x, floor_y):
            return False
    return True


def paint_floor_run(
    grid: SketchGrid,
    *,
    x0: int,
    x1: int,
    floor_y: int,
    clearance_h: int,
) -> FloorSeg | None:
    if not can_place_floor_run(grid, x0=x0, x1=x1, floor_y=floor_y):
        return None
    for x in range(x0, x1):
        if not grid.paint_platform(x, floor_y):
            return None
    paint_floor_clearance(
        grid, x0=x0, x1=x1, floor_y=floor_y, height=clearance_h
    )
    return FloorSeg(x0, x1, floor_y)


def clearance_height_for_edge(
    *,
    edge_y: int,
    takeoff_y: int,
    span_height: int,
    floor_clearance: int,
) -> int:
    from level.procedural._clearance import (
        clearance_height_above_floor,
        span_ceiling_y,
    )

    ceiling = span_ceiling_y(takeoff_y=takeoff_y, span_height=span_height)
    return max(
        floor_clearance,
        clearance_height_above_floor(floor_y=edge_y, ceiling_y=ceiling),
    )


def try_continue(
    grid: SketchGrid,
    head: PathHead,
    *,
    length: int,
    clearance_h: int,
) -> PathHead | None:
    """Extend the current floor in the travel direction."""
    if length < 1:
        return None
    tip = head.tip_x
    if head.direction > 0:
        x0, x1 = tip, tip + length
    else:
        x0, x1 = tip - length + 1, tip + 1
    seg = paint_floor_run(
        grid, x0=x0, x1=x1, floor_y=head.floor_y, clearance_h=clearance_h
    )
    if seg is None:
        return None
    # Merge with previous if contiguous same height.
    merged = FloorSeg(
        min(head.segment.x0, seg.x0),
        max(head.segment.x1, seg.x1),
        head.floor_y,
    )
    return PathHead(
        head.direction,
        merged,
        head.prev_floor_y,
        clearance_h=clearance_h,
    )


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
    """Place a gap then a landing platform with surface delta ``delta_h`` (climb +)."""
    if gap < 1 or landing_width < 1:
        return None
    takeoff_y = head.floor_y
    landing_y = takeoff_y - delta_h  # climb → smaller sketch y
    tip = head.tip_x
    overlap = max(1, min(head.segment.width, landing_width, int(span_edge_overlap)))
    if head.direction > 0:
        gap_x0 = tip
        gap_x1 = tip + gap
        land_x0 = gap_x1
        land_x1 = land_x0 + landing_width
        takeoff_span_x0 = max(head.segment.x0, head.segment.x1 - overlap)
        takeoff_span_x1 = head.segment.x1
    else:
        gap_x1 = tip + 1
        gap_x0 = gap_x1 - gap
        land_x1 = gap_x0
        land_x0 = land_x1 - landing_width
        takeoff_span_x0 = head.segment.x0
        takeoff_span_x1 = min(head.segment.x1, head.segment.x0 + overlap)

    higher_y = min(takeoff_y, landing_y)
    from level.sketch.platforming_limits import compute_platforming_limits
    import math

    limits = compute_platforming_limits()
    min_pit_depth = max(5, math.ceil(limits.max_jump_height_tiles) + 1)
    for x in range(gap_x0, gap_x1):
        for y in range(higher_y, higher_y + min_pit_depth + 1):
            if grid.is_platform(x, y):
                return None

    # Platforms first so span clearance never has to fight missing floors.
    for x in range(land_x0, land_x1):
        if not grid.paint_platform(x, landing_y):
            return None

    paint_span_clearance(
        grid,
        takeoff_x0=takeoff_span_x0,
        takeoff_x1=takeoff_span_x1,
        takeoff_y=takeoff_y,
        land_x0=land_x0,
        land_x1=land_x1,
        land_y=landing_y,
        height=span_clearance_h,
        floor_clearance_h=clearance_h,
        landing_edge_overlap=overlap,
        requires_jump=True,
    )
    # Preserve standing room on the takeoff edge when ambient was already taller.
    paint_floor_clearance(
        grid,
        x0=takeoff_span_x0,
        x1=takeoff_span_x1,
        floor_y=takeoff_y,
        height=max(
            head.clearance_h,
            clearance_height_for_edge(
                edge_y=takeoff_y,
                takeoff_y=takeoff_y,
                span_height=span_clearance_h,
                floor_clearance=clearance_h,
            ),
        ),
    )
    for x in range(gap_x0, gap_x1):
        grid.pit_columns.add(x)
    seg = FloorSeg(land_x0, land_x1, landing_y)
    return PathHead(
        head.direction,
        seg,
        prev_floor_y=takeoff_y,
        # Ambient corridor height for continuity — not the span-inflated volume.
        clearance_h=clearance_h,
    )


def _facing_takeoff_band(
    seg: FloorSeg, direction: int, overlap: int
) -> tuple[int, int]:
    ov = max(1, min(seg.width, overlap))
    if direction > 0:
        return max(seg.x0, seg.x1 - ov), seg.x1
    return seg.x0, min(seg.x1, seg.x0 + ov)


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
    """Same-height over-reach pit broken by floating platforms at takeoff height.

    ``hops`` are empty column counts (each hop ≤ physics max). ``float_widths``
    must have ``len(hops) - 1`` entries. The full pit interior — hops and the
    columns under the floats — is registered in ``pit_columns`` so finalize
    carves one spike-floored shaft; slabs are listed on
    ``grid.floating_platforms``.
    """
    if (
        len(hops) < 2
        or landing_width < 1
        or len(float_widths) != len(hops) - 1
        or any(h < 1 for h in hops)
        or any(w < 1 for w in float_widths)
    ):
        return None

    takeoff_y = head.floor_y
    from level.sketch.platforming_limits import compute_platforming_limits
    import math

    limits = compute_platforming_limits()
    min_pit_depth = max(5, math.ceil(limits.max_jump_height_tiles) + 1)
    overlap = max(1, int(span_edge_overlap))

    hop_spans: list[tuple[int, int]] = []
    float_segs: list[FloorSeg] = []
    cursor = head.tip_x
    direction = head.direction

    def _span(width: int) -> tuple[int, int, int]:
        if direction > 0:
            x0, x1 = cursor, cursor + width
            return x0, x1, x1
        x1 = cursor + 1
        x0 = x1 - width
        return x0, x1, x0 - 1

    for i, hop in enumerate(hops):
        x0, x1, cursor = _span(hop)
        hop_spans.append((x0, x1))
        if i < len(float_widths):
            fx0, fx1, cursor = _span(float_widths[i])
            float_segs.append(FloorSeg(fx0, fx1, takeoff_y))
    land_x0, land_x1, _cursor = _span(landing_width)

    for x0, x1 in hop_spans:
        for x in range(x0, x1):
            for y in range(takeoff_y, takeoff_y + min_pit_depth + 1):
                if grid.is_platform(x, y):
                    return None
    for seg in float_segs:
        for x in range(seg.x0, seg.x1):
            for y in range(takeoff_y + 1, takeoff_y + min_pit_depth + 1):
                if grid.is_platform(x, y):
                    return None

    if not can_place_floor_run(grid, x0=land_x0, x1=land_x1, floor_y=takeoff_y):
        return None
    for seg in float_segs:
        if not can_place_floor_run(grid, x0=seg.x0, x1=seg.x1, floor_y=seg.y):
            return None

    for seg in float_segs:
        for x in range(seg.x0, seg.x1):
            if not grid.paint_platform(x, takeoff_y):
                return None
        grid.floating_platforms.append((seg.x0, seg.x1, takeoff_y))
    for x in range(land_x0, land_x1):
        if not grid.paint_platform(x, takeoff_y):
            return None

    platforms: list[FloorSeg] = [head.segment, *float_segs, FloorSeg(land_x0, land_x1, takeoff_y)]
    for takeoff, land in zip(platforms, platforms[1:]):
        takeoff_span_x0, takeoff_span_x1 = _facing_takeoff_band(
            takeoff, direction, overlap
        )
        land_ov = max(1, min(takeoff.width, land.width, overlap))
        paint_span_clearance(
            grid,
            takeoff_x0=takeoff_span_x0,
            takeoff_x1=takeoff_span_x1,
            takeoff_y=takeoff_y,
            land_x0=land.x0,
            land_x1=land.x1,
            land_y=takeoff_y,
            height=span_clearance_h,
            floor_clearance_h=clearance_h,
            landing_edge_overlap=land_ov,
            requires_jump=True,
        )
        paint_floor_clearance(
            grid,
            x0=takeoff_span_x0,
            x1=takeoff_span_x1,
            floor_y=takeoff_y,
            height=max(
                head.clearance_h,
                clearance_height_for_edge(
                    edge_y=takeoff_y,
                    takeoff_y=takeoff_y,
                    span_height=span_clearance_h,
                    floor_clearance=clearance_h,
                ),
            ),
        )

    pit_x0 = min(x0 for x0, _x1 in hop_spans)
    pit_x1 = max(x1 for _x0, x1 in hop_spans)
    for x in range(pit_x0, pit_x1):
        grid.pit_columns.add(x)

    landing = FloorSeg(land_x0, land_x1, takeoff_y)
    return PathHead(
        direction,
        landing,
        prev_floor_y=takeoff_y,
        clearance_h=clearance_h,
    )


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
    """Same-height gap under a low ceiling, forcing a short hop.

    Unlike ``try_pit``, clearance is clamped to ``delver_height`` (no jump vault),
    so a full hold hits the ceiling spikes finalize hangs above the standing
    envelope. The gap columns become spike-floored pits; the ceiling strip is
    registered on ``grid.short_jump_ceilings`` as ``(x0, x1, floor_y)``.
    """
    if gap < 1 or landing_width < 1 or delver_height < 1:
        return None
    takeoff_y = head.floor_y
    tip = head.tip_x
    dh = max(1, int(delver_height))
    overlap = max(1, min(head.segment.width, landing_width, int(span_edge_overlap)))
    if head.direction > 0:
        gap_x0 = tip
        gap_x1 = tip + gap
        land_x0 = gap_x1
        land_x1 = land_x0 + landing_width
        takeoff_span_x0 = max(head.segment.x0, head.segment.x1 - overlap)
        takeoff_span_x1 = head.segment.x1
    else:
        gap_x1 = tip + 1
        gap_x0 = gap_x1 - gap
        land_x1 = gap_x0
        land_x0 = land_x1 - landing_width
        takeoff_span_x0 = head.segment.x0
        takeoff_span_x1 = min(head.segment.x1, head.segment.x0 + overlap)

    from level.sketch.platforming_limits import compute_platforming_limits
    import math

    limits = compute_platforming_limits()
    min_pit_depth = max(5, math.ceil(limits.max_jump_height_tiles) + 1)
    for x in range(gap_x0, gap_x1):
        for y in range(takeoff_y, takeoff_y + min_pit_depth + 1):
            if grid.is_platform(x, y):
                return None

    for x in range(land_x0, land_x1):
        if not grid.paint_platform(x, takeoff_y):
            return None

    # Standing corridor only — no JH+DH vault (that would open the ceiling).
    paint_span_clearance(
        grid,
        takeoff_x0=takeoff_span_x0,
        takeoff_x1=takeoff_span_x1,
        takeoff_y=takeoff_y,
        land_x0=land_x0,
        land_x1=land_x1,
        land_y=takeoff_y,
        height=dh,
        floor_clearance_h=dh,
        landing_edge_overlap=overlap,
        requires_jump=True,
    )
    paint_floor_clearance(
        grid,
        x0=takeoff_span_x0,
        x1=takeoff_span_x1,
        floor_y=takeoff_y,
        height=dh,
    )

    for x in range(gap_x0, gap_x1):
        grid.pit_columns.add(x)

    # Ceiling strip covers the gap and is padded toward ``strip_width``.
    strip_w = max(gap, int(strip_width))
    gap_mid = (gap_x0 + gap_x1) / 2.0
    strip_x0 = int(math.floor(gap_mid - strip_w / 2.0))
    strip_x1 = strip_x0 + strip_w
    # Keep the strip over the jump window (gap + both lips).
    window_x0 = min(takeoff_span_x0, land_x0, gap_x0)
    window_x1 = max(takeoff_span_x1, land_x1, gap_x1)
    strip_x0 = max(strip_x0, window_x0)
    strip_x1 = min(strip_x1, window_x1)
    if strip_x1 - strip_x0 < gap:
        strip_x0, strip_x1 = gap_x0, gap_x1
    grid.short_jump_ceilings.append((strip_x0, strip_x1, takeoff_y))

    seg = FloorSeg(land_x0, land_x1, takeoff_y)
    return PathHead(
        head.direction,
        seg,
        prev_floor_y=takeoff_y,
        clearance_h=dh,
    )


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
    """Contiguous floor height change (no gap).

    Climbs need a takeoff-anchored jump vault. Contiguous drops do not — the
    Delver walks/falls off the edge, so only ambient floor clearance is kept.
    """
    if length < 1 or delta_h == 0:
        return None
    takeoff_y = head.floor_y
    landing_y = takeoff_y - delta_h
    if delta_h < 0:
        drop_depth = landing_y - takeoff_y
        length = max(length, drop_depth + 1)
    tip = head.tip_x
    overlap = max(1, min(head.segment.width, length, int(span_edge_overlap)))
    if head.direction > 0:
        x0, x1 = tip, tip + length
        face_x = tip
        takeoff_span_x0 = max(head.segment.x0, head.segment.x1 - overlap)
        takeoff_span_x1 = head.segment.x1
    else:
        x0, x1 = tip - length + 1, tip + 1
        face_x = tip
        takeoff_span_x0 = head.segment.x0
        takeoff_span_x1 = min(head.segment.x1, head.segment.x0 + overlap)

    if not can_place_floor_run(grid, x0=x0, x1=x1, floor_y=landing_y):
        return None

    # Vertical step face between the two surfaces at the transition column.
    lo_y, hi_y = sorted((takeoff_y, landing_y))
    for y in range(lo_y, hi_y + 1):
        if grid.is_blocked_for_platform(face_x, y):
            return None
        if not grid.paint_platform(face_x, y):
            return None

    for x in range(x0, x1):
        if not grid.paint_platform(x, landing_y):
            return None

    paint_span_clearance(
        grid,
        takeoff_x0=takeoff_span_x0,
        takeoff_x1=takeoff_span_x1,
        takeoff_y=takeoff_y,
        land_x0=x0,
        land_x1=x1,
        land_y=landing_y,
        height=clearance_h,
        floor_clearance_h=clearance_h,
        landing_edge_overlap=overlap,
        requires_jump=False,
    )
    paint_floor_clearance(
        grid,
        x0=takeoff_span_x0,
        x1=takeoff_span_x1,
        floor_y=takeoff_y,
        height=max(head.clearance_h, clearance_h),
    )
    seg = FloorSeg(x0, x1, landing_y)
    return PathHead(
        head.direction,
        seg,
        prev_floor_y=takeoff_y,
        clearance_h=clearance_h,
    )


def try_turn(head: PathHead) -> PathHead | None:
    """Reverse travel direction when the current floor is higher than the previous."""
    if head.prev_floor_y is None:
        return None
    # Higher = smaller sketch y.
    if head.floor_y >= head.prev_floor_y:
        return None
    return PathHead(
        -head.direction,
        head.segment,
        head.prev_floor_y,
        clearance_h=head.clearance_h,
    )


def can_turn(head: PathHead) -> bool:
    return try_turn(head) is not None


def try_switchback(
    grid: SketchGrid,
    head: PathHead,
    *,
    climb_delta: int,
    length: int,
    continue_length: int,
    clearance_h: int,
    span_clearance_h: int,
    span_edge_overlap: int = 1,
) -> PathHead | None:
    """Climb, reverse direction, then extend the opposite way (forced turn-around)."""
    if climb_delta < 1:
        return None
    climbed = try_floor_height_shift(
        grid,
        head,
        delta_h=climb_delta,
        length=length,
        clearance_h=clearance_h,
        span_clearance_h=span_clearance_h,
        span_edge_overlap=span_edge_overlap,
    )
    if climbed is None:
        return None
    turned = try_turn(climbed)
    if turned is None:
        return climbed
    extended = try_continue(
        grid,
        turned,
        length=max(1, continue_length),
        clearance_h=clearance_h,
    )
    return extended if extended is not None else turned
