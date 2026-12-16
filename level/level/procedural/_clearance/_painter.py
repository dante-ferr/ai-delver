"""Paint floor and span clearance onto a SketchGrid."""

from __future__ import annotations

from level.procedural._sketch_grid import SketchGrid
from level.sketch.platforming_limits import PlatformingLimits, compute_platforming_limits

from ._heights import clearance_height_above_floor


def _landing_edge_band(
    *,
    takeoff_x0: int,
    takeoff_x1: int,
    land_x0: int,
    land_x1: int,
    overlap: int,
) -> tuple[int, int]:
    """Landing columns nearest the gap / takeoff face (inclusive-exclusive)."""
    overlap = max(1, int(overlap))
    if takeoff_x1 <= land_x0:
        return land_x0, min(land_x1, land_x0 + overlap)
    if land_x1 <= takeoff_x0:
        return max(land_x0, land_x1 - overlap), land_x1
    takeoff_mid = (takeoff_x0 + takeoff_x1) / 2.0
    land_mid = (land_x0 + land_x1) / 2.0
    if takeoff_mid <= land_mid:
        return land_x0, min(land_x1, land_x0 + overlap)
    return max(land_x0, land_x1 - overlap), land_x1


class ClearancePainter:
    """Mutates a ``SketchGrid`` with enforced empty clearance volumes."""

    def __init__(
        self,
        grid: SketchGrid,
        limits: PlatformingLimits | None = None,
    ) -> None:
        self.grid = grid
        self.limits = limits if limits is not None else compute_platforming_limits()
        self.min_pit_depth = self.limits.min_pit_depth_tiles()

    def paint_floor(
        self,
        *,
        x0: int,
        x1: int,
        floor_y: int,
        height: int,
    ) -> None:
        """Paint clearance in columns ``[x0, x1)`` for ``height`` tiles above ``floor_y``.

        Sketch y increases downward, so air sits at ``floor_y - 1, floor_y - 2, ...``.
        """
        for x in range(x0, x1):
            for dy in range(1, height + 1):
                self.grid.paint_clearance(x, floor_y - dy)

    def paint_span(
        self,
        *,
        takeoff_x0: int,
        takeoff_x1: int,
        takeoff_y: int,
        land_x0: int,
        land_x1: int,
        land_y: int,
        height: int,
        floor_clearance_h: int | None = None,
        landing_edge_overlap: int = 1,
        requires_jump: bool = True,
        walk_off: bool = False,
    ) -> int:
        """Paint jump / corridor clearance anchored to the **takeoff** floor.

        Returns the clearance height painted on the takeoff edge.
        """
        ambient = (
            int(floor_clearance_h)
            if floor_clearance_h is not None
            else max(1, min(height, 3))
        )

        self.paint_floor(
            x0=land_x0, x1=land_x1, floor_y=land_y, height=ambient
        )

        effective_landing_overlap = max(
            landing_edge_overlap,
            max(0, land_y - takeoff_y),
        )

        if not requires_jump or height < 1:
            higher_y = min(takeoff_y, land_y)
            is_climb = land_y < takeoff_y
            # Climbs keep takeoff at ambient height. Extra-tall takeoff air would
            # occupy the row a second-story return floor needs over the old run.
            ceiling = (
                takeoff_y - ambient if is_climb else higher_y - ambient
            )
            takeoff_h = ambient if is_climb else max(
                ambient,
                clearance_height_above_floor(
                    floor_y=takeoff_y, ceiling_y=ceiling
                ),
            )
            self.paint_floor(
                x0=takeoff_x0,
                x1=takeoff_x1,
                floor_y=takeoff_y,
                height=takeoff_h,
            )
            drop_depth = max(0, land_y - takeoff_y)
            if walk_off:
                effective_landing_overlap = max(1, landing_edge_overlap)
            else:
                effective_landing_overlap = max(landing_edge_overlap, drop_depth)
            lip0, lip1 = _landing_edge_band(
                takeoff_x0=takeoff_x0,
                takeoff_x1=takeoff_x1,
                land_x0=land_x0,
                land_x1=land_x1,
                overlap=effective_landing_overlap,
            )
            if takeoff_x1 <= land_x0:
                chasm_x0 = takeoff_x1
                chasm_x1 = min(land_x1, land_x0 + effective_landing_overlap)
            else:
                chasm_x0 = max(land_x0, land_x1 - effective_landing_overlap)
                chasm_x1 = takeoff_x0

            for x in range(chasm_x0, chasm_x1):
                for y in range(ceiling, land_y):
                    self.grid.paint_clearance(x, y)

            lip_h = max(
                ambient,
                clearance_height_above_floor(floor_y=land_y, ceiling_y=ceiling),
            )
            self.paint_floor(x0=lip0, x1=lip1, floor_y=land_y, height=lip_h)
            return takeoff_h

        higher_y = min(takeoff_y, land_y)
        ceiling = higher_y - height
        takeoff_h = max(
            ambient,
            clearance_height_above_floor(floor_y=takeoff_y, ceiling_y=ceiling),
        )
        self.paint_floor(
            x0=takeoff_x0,
            x1=takeoff_x1,
            floor_y=takeoff_y,
            height=takeoff_h,
        )

        if takeoff_x1 <= land_x0:
            gap_lo, gap_hi = takeoff_x1, land_x0
        elif land_x1 <= takeoff_x0:
            gap_lo, gap_hi = land_x1, takeoff_x0
        else:
            gap_lo, gap_hi = 0, 0

        pit_floor = max(takeoff_y, land_y) + self.min_pit_depth
        for x in range(gap_lo, gap_hi):
            for y in range(ceiling, pit_floor + 1):
                self.grid.paint_clearance(x, y)

        lip0, lip1 = _landing_edge_band(
            takeoff_x0=takeoff_x0,
            takeoff_x1=takeoff_x1,
            land_x0=land_x0,
            land_x1=land_x1,
            overlap=landing_edge_overlap,
        )
        lip_h = max(
            ambient,
            clearance_height_above_floor(floor_y=land_y, ceiling_y=ceiling),
        )
        self.paint_floor(x0=lip0, x1=lip1, floor_y=land_y, height=lip_h)
        return takeoff_h


def paint_floor_clearance(
    grid: SketchGrid,
    *,
    x0: int,
    x1: int,
    floor_y: int,
    height: int,
) -> None:
    """Legacy wrapper around ``ClearancePainter.paint_floor``."""
    ClearancePainter(grid).paint_floor(
        x0=x0, x1=x1, floor_y=floor_y, height=height
    )


def paint_span_clearance(
    grid: SketchGrid,
    *,
    takeoff_x0: int,
    takeoff_x1: int,
    takeoff_y: int,
    land_x0: int,
    land_x1: int,
    land_y: int,
    height: int,
    floor_clearance_h: int | None = None,
    landing_edge_overlap: int = 1,
    requires_jump: bool = True,
) -> int:
    """Legacy wrapper around ``ClearancePainter.paint_span``."""
    return ClearancePainter(grid).paint_span(
        takeoff_x0=takeoff_x0,
        takeoff_x1=takeoff_x1,
        takeoff_y=takeoff_y,
        land_x0=land_x0,
        land_x1=land_x1,
        land_y=land_y,
        height=height,
        floor_clearance_h=floor_clearance_h,
        landing_edge_overlap=landing_edge_overlap,
        requires_jump=requires_jump,
    )
