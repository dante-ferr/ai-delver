"""OOP structure placement against a shared SketchGrid."""

from __future__ import annotations

import math

from level.procedural._clearance import ClearancePainter
from level.procedural._sketch_grid import CellKind, SketchGrid
from level.sketch.platforming_limits import PlatformingLimits, compute_platforming_limits

from ._types import FloorSeg, PathHead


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


def _facing_takeoff_band(
    seg: FloorSeg, direction: int, overlap: int
) -> tuple[int, int]:
    ov = max(1, min(seg.width, overlap))
    if direction > 0:
        return max(seg.x0, seg.x1 - ov), seg.x1
    return seg.x0, min(seg.x1, seg.x0 + ov)


class StructurePlacer:
    """Places path structures (continue / pit / shift / …) on a ``SketchGrid``."""

    def __init__(
        self,
        grid: SketchGrid,
        limits: PlatformingLimits | None = None,
    ) -> None:
        self.grid = grid
        self.limits = limits if limits is not None else compute_platforming_limits()
        self.min_pit_depth = self.limits.min_pit_depth_tiles()
        self.clearance = ClearancePainter(grid, limits=self.limits)

    def can_place_floor_run(
        self,
        *,
        x0: int,
        x1: int,
        floor_y: int,
    ) -> bool:
        """True if every cell in ``[x0, x1)`` at ``floor_y`` may become a platform."""
        if x1 <= x0:
            return False
        min_sep = max(2, int(self.limits.delver_height_tiles) + 1)
        for x in range(x0, x1):
            if self.grid.is_blocked_for_platform(x, floor_y):
                return False
            for (px, py), kind in self.grid._cells.items():
                if px != x or kind is not CellKind.PLATFORM or py == floor_y:
                    continue
                if abs(py - floor_y) < min_sep:
                    return False
        return True

    def paint_floor_run(
        self,
        *,
        x0: int,
        x1: int,
        floor_y: int,
        clearance_h: int,
    ) -> FloorSeg | None:
        if not self.can_place_floor_run(x0=x0, x1=x1, floor_y=floor_y):
            return None
        for x in range(x0, x1):
            if not self.grid.paint_platform(x, floor_y):
                return None
        self.clearance.paint_floor(
            x0=x0, x1=x1, floor_y=floor_y, height=clearance_h
        )
        return FloorSeg(x0, x1, floor_y)

    def continue_run(
        self,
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
        seg = self.paint_floor_run(
            x0=x0, x1=x1, floor_y=head.floor_y, clearance_h=clearance_h
        )
        if seg is None:
            return None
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

    def pit(
        self,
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
        landing_y = takeoff_y - delta_h
        tip = head.tip_x
        overlap = max(
            1, min(head.segment.width, landing_width, int(span_edge_overlap))
        )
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
        min_pit_depth = self.min_pit_depth
        for x in range(gap_x0, gap_x1):
            if self.grid.column_has_platform(x):
                return None
            for y in range(higher_y, higher_y + min_pit_depth + 1):
                if self.grid.is_platform(x, y):
                    return None

        for x in range(land_x0, land_x1):
            if not self.grid.paint_platform(x, landing_y):
                return None

        self.clearance.paint_span(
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
        self.clearance.paint_floor(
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
            self.grid.pit_columns.add(x)
        seg = FloorSeg(land_x0, land_x1, landing_y)
        return PathHead(
            head.direction,
            seg,
            prev_floor_y=takeoff_y,
            clearance_h=clearance_h,
        )

    def floating_platform_pit(
        self,
        head: PathHead,
        *,
        hops: list[int],
        float_widths: list[int],
        landing_width: int,
        clearance_h: int,
        span_clearance_h: int,
        span_edge_overlap: int = 2,
    ) -> PathHead | None:
        """Same-height over-reach pit broken by floating platforms at takeoff height."""
        if (
            len(hops) < 2
            or landing_width < 1
            or len(float_widths) != len(hops) - 1
            or any(h < 1 for h in hops)
            or any(w < 1 for w in float_widths)
        ):
            return None

        takeoff_y = head.floor_y
        min_pit_depth = self.min_pit_depth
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
                if self.grid.column_has_platform(x):
                    return None
                for y in range(takeoff_y, takeoff_y + min_pit_depth + 1):
                    if self.grid.is_platform(x, y):
                        return None
        for seg in float_segs:
            for x in range(seg.x0, seg.x1):
                for y in range(takeoff_y + 1, takeoff_y + min_pit_depth + 1):
                    if self.grid.is_platform(x, y):
                        return None

        if not self.can_place_floor_run(
            x0=land_x0, x1=land_x1, floor_y=takeoff_y
        ):
            return None
        for seg in float_segs:
            if not self.can_place_floor_run(
                x0=seg.x0, x1=seg.x1, floor_y=seg.y
            ):
                return None

        for seg in float_segs:
            for x in range(seg.x0, seg.x1):
                if not self.grid.paint_platform(x, takeoff_y):
                    return None
            self.grid.floating_platforms.append((seg.x0, seg.x1, takeoff_y))
        for x in range(land_x0, land_x1):
            if not self.grid.paint_platform(x, takeoff_y):
                return None

        platforms: list[FloorSeg] = [
            head.segment,
            *float_segs,
            FloorSeg(land_x0, land_x1, takeoff_y),
        ]
        for takeoff, land in zip(platforms, platforms[1:]):
            takeoff_span_x0, takeoff_span_x1 = _facing_takeoff_band(
                takeoff, direction, overlap
            )
            land_ov = max(1, min(takeoff.width, land.width, overlap))
            self.clearance.paint_span(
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
            self.clearance.paint_floor(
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
            self.grid.pit_columns.add(x)

        landing = FloorSeg(land_x0, land_x1, takeoff_y)
        return PathHead(
            direction,
            landing,
            prev_floor_y=takeoff_y,
            clearance_h=clearance_h,
        )

    def short_jump_ceiling(
        self,
        head: PathHead,
        *,
        gap: int,
        landing_width: int,
        delver_height: int,
        strip_width: int,
        span_edge_overlap: int = 2,
    ) -> PathHead | None:
        """Same-height gap under a low ceiling, forcing a short hop."""
        if gap < 1 or landing_width < 1 or delver_height < 1:
            return None
        takeoff_y = head.floor_y
        tip = head.tip_x
        dh = max(1, int(delver_height))
        overlap = max(
            1, min(head.segment.width, landing_width, int(span_edge_overlap))
        )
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

        min_pit_depth = self.min_pit_depth
        for x in range(gap_x0, gap_x1):
            if self.grid.column_has_platform(x):
                return None
            for y in range(takeoff_y, takeoff_y + min_pit_depth + 1):
                if self.grid.is_platform(x, y):
                    return None

        for x in range(land_x0, land_x1):
            if not self.grid.paint_platform(x, takeoff_y):
                return None

        self.clearance.paint_span(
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
        self.clearance.paint_floor(
            x0=takeoff_span_x0,
            x1=takeoff_span_x1,
            floor_y=takeoff_y,
            height=dh,
        )

        for x in range(gap_x0, gap_x1):
            self.grid.pit_columns.add(x)

        strip_w = max(gap, int(strip_width))
        gap_mid = (gap_x0 + gap_x1) / 2.0
        strip_x0 = int(math.floor(gap_mid - strip_w / 2.0))
        strip_x1 = strip_x0 + strip_w
        window_x0 = min(takeoff_span_x0, land_x0, gap_x0)
        window_x1 = max(takeoff_span_x1, land_x1, gap_x1)
        strip_x0 = max(strip_x0, window_x0)
        strip_x1 = min(strip_x1, window_x1)
        if strip_x1 - strip_x0 < gap:
            strip_x0, strip_x1 = gap_x0, gap_x1
        self.grid.short_jump_ceilings.append((strip_x0, strip_x1, takeoff_y))

        seg = FloorSeg(land_x0, land_x1, takeoff_y)
        return PathHead(
            head.direction,
            seg,
            prev_floor_y=takeoff_y,
            clearance_h=dh,
        )

    def floor_height_shift(
        self,
        head: PathHead,
        *,
        delta_h: int,
        length: int,
        clearance_h: int,
        span_clearance_h: int,
        span_edge_overlap: int = 2,
        walk_off: bool = False,
    ) -> PathHead | None:
        """Contiguous floor height change (no pit gap).

        Compact climbs/drops keep a short face (delay ledges, ordinary shifts).
        Story-change switchback drops pass ``walk_off=True`` so the origin
        doorway is open air instead of a pillar.
        """
        _ = span_clearance_h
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

        if not self.can_place_floor_run(x0=x0, x1=x1, floor_y=landing_y):
            return None

        if not walk_off:
            lo_y, hi_y = sorted((takeoff_y, landing_y))
            for y in range(lo_y, hi_y + 1):
                if self.grid.is_blocked_for_platform(face_x, y):
                    return None
                if not self.grid.paint_platform(face_x, y):
                    return None

        for x in range(x0, x1):
            if not self.grid.paint_platform(x, landing_y):
                return None

        self.clearance.paint_span(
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
            walk_off=walk_off,
        )
        self.clearance.paint_floor(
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

    @staticmethod
    def turn_margin(head: PathHead) -> int:
        """Tiles of vertical separation needed to reverse past the previous floor."""
        return max(1, int(head.clearance_h) + 1)

    @staticmethod
    def turn(head: PathHead) -> PathHead | None:
        """Reverse travel when the current floor sits fully above or below the previous."""
        if head.prev_floor_y is None:
            return None
        sep = abs(head.floor_y - head.prev_floor_y)
        if sep < StructurePlacer.turn_margin(head):
            return None
        return PathHead(
            -head.direction,
            head.segment,
            head.prev_floor_y,
            clearance_h=head.clearance_h,
        )

    @staticmethod
    def can_turn(head: PathHead) -> bool:
        return StructurePlacer.turn(head) is not None

    def _paint_climb_stairs(
        self,
        head: PathHead,
        *,
        rise: int,
        cap: int,
        clearance_h: int,
        span_clearance_h: int,
        span_edge_overlap: int,
        tread_w: int = 2,
    ) -> PathHead | None:
        """Forward treads (1 tile of rise each) then a cap landing."""
        _ = span_clearance_h
        if rise < 1 or cap < 1:
            return None
        takeoff_y = head.floor_y
        landing_y = takeoff_y - rise
        tip = head.tip_x
        step = 1 if head.direction > 0 else -1
        tread_w = max(1, int(tread_w))
        cursor = tip
        overlap = max(1, min(head.segment.width, cap, int(span_edge_overlap)))
        if head.direction > 0:
            takeoff_span_x0 = max(head.segment.x0, head.segment.x1 - overlap)
            takeoff_span_x1 = head.segment.x1
        else:
            takeoff_span_x0 = head.segment.x0
            takeoff_span_x1 = min(head.segment.x1, head.segment.x0 + overlap)

        for i in range(1, rise):
            ty = takeoff_y - i
            if step > 0:
                x0, x1 = cursor, cursor + tread_w
            else:
                x0, x1 = cursor - tread_w + 1, cursor + 1
            if not self.can_place_floor_run(x0=x0, x1=x1, floor_y=ty):
                return None
            for x in range(x0, x1):
                if not self.grid.paint_platform(x, ty):
                    return None
            cursor = x1 if step > 0 else x0 - 1

        if step > 0:
            x0, x1 = cursor, cursor + cap
        else:
            x0, x1 = cursor - cap + 1, cursor + 1
        if not self.can_place_floor_run(x0=x0, x1=x1, floor_y=landing_y):
            return None
        for x in range(x0, x1):
            if not self.grid.paint_platform(x, landing_y):
                return None

        self.clearance.paint_span(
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
        self.clearance.paint_floor(
            x0=takeoff_span_x0,
            x1=takeoff_span_x1,
            floor_y=takeoff_y,
            height=max(head.clearance_h, clearance_h),
        )
        return PathHead(
            head.direction,
            FloorSeg(x0, x1, landing_y),
            prev_floor_y=takeoff_y,
            clearance_h=clearance_h,
        )

    def switchback(
        self,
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
        stair_tread_width: int = 2,
    ) -> PathHead | None:
        """Shift far enough to clear the previous floor, reverse, then extend.

        Climbs use 1-tile-high forward stairs; drops are a walk-off. If the
        return continue cannot be painted, the whole junction is rolled back.
        """
        if total_delta is None:
            if climb_delta is None or climb_delta == 0:
                return None
            total_delta = int(climb_delta)
        if total_delta == 0:
            return None
        sign = 1 if total_delta > 0 else -1
        origin_y = head.floor_y
        origin_clearance = head.clearance_h
        needed = origin_clearance + 1
        _ = max_step  # API compat; the rise/drop is one story change, not stacked landings.
        cap = max(3, int(length))
        snap = self.grid.snapshot()
        if sign > 0:
            shifted = self._paint_climb_stairs(
                head,
                rise=needed,
                cap=cap,
                clearance_h=clearance_h,
                span_clearance_h=span_clearance_h,
                span_edge_overlap=span_edge_overlap,
                tread_w=max(1, int(stair_tread_width)),
            )
        else:
            shifted = self.floor_height_shift(
                head,
                delta_h=-needed,
                length=cap,
                clearance_h=clearance_h,
                span_clearance_h=span_clearance_h,
                span_edge_overlap=span_edge_overlap,
                walk_off=True,
            )
        if shifted is None:
            self.grid.restore(snap)
            return None
        if head.direction > 0:
            junction = FloorSeg(head.tip_x, shifted.segment.x1, shifted.floor_y)
        else:
            junction = FloorSeg(shifted.segment.x0, head.tip_x + 1, shifted.floor_y)
        ready = PathHead(
            head.direction,
            junction,
            prev_floor_y=origin_y,
            clearance_h=origin_clearance,
        )
        turned = self.turn(ready)
        if turned is None:
            self.grid.restore(snap)
            return None
        turned = PathHead(
            turned.direction,
            turned.segment,
            turned.prev_floor_y,
            clearance_h=clearance_h,
        )
        extended = self.continue_run(
            turned,
            length=max(1, continue_length),
            clearance_h=clearance_h,
        )
        if extended is None:
            self.grid.restore(snap)
            return None
        return extended
