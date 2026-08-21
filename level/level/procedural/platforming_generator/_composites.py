"""Multi-structure placements: neighbor pits, delay ledges, short jumps, floats."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from level.procedural._clearance import ClearanceHeightState
from level.procedural._sketch_grid import CellKind, SketchGrid
from level.procedural._structures import PathHead, StructurePlacer

if TYPE_CHECKING:
    from .platforming_generator import ProceduralPlatformingGenerator


class PathComposites:
    """Optional multi-step patterns layered on top of basic structures."""

    def __init__(self, owner: "ProceduralPlatformingGenerator") -> None:
        self._g = owner

    def _bind(self, grid: SketchGrid) -> StructurePlacer:
        placer = self._g._structures
        if placer is None or placer.grid is not grid:
            placer = StructurePlacer(grid, limits=self._g.limits)
            self._g._structures = placer
            self._g._clearance = placer.clearance
        return placer

    def try_floating_platform_pit(
        self,
        grid: SketchGrid,
        head: PathHead,
        *,
        clearance_h: int,
        span_clearance_h: int,
        span_edge_overlap: int,
    ) -> PathHead | None:
        if not self._g.phase.allow_floating_platform_pits:
            return None
        layout = self._g._sampler.sample_floating_pit_layout()
        if layout is None:
            return None
        hops, float_widths = layout
        return self._bind(grid).floating_platform_pit(
            head,
            hops=hops,
            float_widths=float_widths,
            landing_width=self._g._sampler.sample_width(),
            clearance_h=clearance_h,
            span_clearance_h=span_clearance_h,
            span_edge_overlap=span_edge_overlap,
        )

    def try_neighbor_pits(
        self,
        grid: SketchGrid,
        head: PathHead,
        clearance: ClearanceHeightState,
    ) -> PathHead | None:
        if not self._g.phase.allow_pits:
            return None
        placer = self._bind(grid)
        bridge_w = max(1, int(self._g.cfg.NEIGHBOR_PIT_BRIDGE_WIDTH))
        overlap = self._g._sampler.span_edge_overlap()

        delta1 = self._g._sampler.sample_delta_h()
        min_depth = max(5, math.ceil(self._g.limits.max_jump_height_tiles) + 1)
        if delta1 < 0 and abs(delta1) < min_depth:
            delta1 = -min_depth
        gap1 = self._g._sampler.sample_gap(delta1)
        if gap1 is None:
            return None
        h1 = clearance.sample_next(self._g.rng)
        first = placer.pit(
            head,
            gap=gap1,
            delta_h=delta1,
            landing_width=bridge_w,
            clearance_h=h1,
            span_clearance_h=self._g._sampler.span_height_for(h1),
            span_edge_overlap=overlap,
        )
        if first is None:
            return None

        delta2 = self._g._sampler.sample_delta_h()
        if delta2 < 0 and abs(delta2) < min_depth:
            delta2 = -min_depth
        gap2 = self._g._sampler.sample_gap(delta2)
        if gap2 is None:
            return first
        h2 = clearance.sample_next(self._g.rng)
        second = placer.pit(
            first,
            gap=gap2,
            delta_h=delta2,
            landing_width=self._g._sampler.sample_width(),
            clearance_h=h2,
            span_clearance_h=self._g._sampler.span_height_for(h2),
            span_edge_overlap=overlap,
        )
        return second if second is not None else first

    def try_short_jump_ceiling(
        self, grid: SketchGrid, head: PathHead
    ) -> PathHead | None:
        if not self._g.phase.allow_short_jump_ceilings:
            return None
        if not self._g.phase.allow_pits:
            return None
        gap_lo = max(1, int(self._g.cfg.get("short_jump_ceiling_min_gap_tiles", 1)))
        gap_hi = max(gap_lo, int(self._g.cfg.get("short_jump_ceiling_max_gap_tiles", 3)))
        physics_cap = self._g.max_gap_for_delta(0)
        gap_hi = min(gap_hi, max(1, physics_cap))
        if gap_hi < gap_lo:
            return None
        gap = self._g.rng.randint(gap_lo, gap_hi)

        strip_lo = max(gap, int(self._g.cfg.get("short_jump_ceiling_min_width", 3)))
        strip_hi = max(strip_lo, int(self._g.cfg.get("short_jump_ceiling_max_width", 5)))
        strip_w = self._g.rng.randint(strip_lo, strip_hi)

        return self._bind(grid).short_jump_ceiling(
            head,
            gap=gap,
            landing_width=self._g._sampler.sample_width(),
            delver_height=self._g.delver_height,
            strip_width=strip_w,
            span_edge_overlap=self._g._sampler.span_edge_overlap(),
        )

    def delay_clear_radius(self, ledge_w: int) -> int:
        max_gap = max(1, int(self._g.limits.recommended_max_gap_tiles))
        return max(0, (max_gap - max(1, int(ledge_w))) // 2)

    def try_delay_ledge(
        self,
        grid: SketchGrid,
        head: PathHead,
        clearance: ClearanceHeightState,
    ) -> PathHead | None:
        if not self._g.phase.allow_floor_height_shifts:
            return None
        if self._g.rise_budget() < 1:
            return None

        placer = self._bind(grid)
        painter = placer.clearance

        frac = float(self._g.cfg.DELAY_LEDGE_JUMP_HEIGHT_FRACTION)
        max_rise = min(
            max(1, int(math.floor(self._g.jump_height * frac))),
            self._g.rise_budget(),
        )
        min_rise = max(1, int(self._g.cfg.get("delay_ledge_min_height_tiles", 1)))
        min_rise = min(min_rise, max_rise)
        rise = self._g.rng.randint(min_rise, max_rise)

        ledge_w = max(1, int(self._g.cfg.DELAY_LEDGE_WIDTH))
        radius = self.delay_clear_radius(ledge_w)
        overlap = self._g._sampler.span_edge_overlap()
        approach_y = head.floor_y

        if radius > 0 and head.segment.width < radius:
            ext_h = clearance.sample_next(self._g.rng)
            extended = placer.continue_run(
                head,
                length=radius - head.segment.width,
                clearance_h=ext_h,
            )
            if extended is None:
                return None
            head = extended

        tip_before = head.tip_x
        climb_h = clearance.sample_next(self._g.rng)
        climb_length = max(1, ledge_w - 1)
        ledged = placer.floor_height_shift(
            head,
            delta_h=rise,
            length=climb_length,
            clearance_h=climb_h,
            span_clearance_h=self._g._sampler.span_height_for(climb_h),
            span_edge_overlap=overlap,
        )
        if ledged is None:
            return None

        if head.direction > 0:
            bump_x0, bump_x1 = tip_before, tip_before + ledge_w
        else:
            bump_x0, bump_x1 = tip_before - ledge_w + 1, tip_before + 1

        drop_h = clearance.sample_next(self._g.rng)
        land_len = max(self._g._sampler.sample_width(), radius, rise + 1)
        dropped = placer.floor_height_shift(
            ledged,
            delta_h=-rise,
            length=land_len,
            clearance_h=drop_h,
            span_clearance_h=self._g._sampler.span_height_for(drop_h),
            span_edge_overlap=self._g._sampler.sample_shift_transition_gap(),
        )
        if dropped is None:
            return ledged

        clear_h = max(climb_h, drop_h, head.clearance_h, rise + 1)
        clear_x0 = bump_x0 - radius
        clear_x1 = bump_x1 + radius
        top_y = approach_y - rise - clear_h
        for x in range(clear_x0, clear_x1):
            for y in range(top_y, approach_y):
                if grid.get(x, y) == CellKind.PLATFORM:
                    continue
                grid.paint_clearance(x, y)
        if radius > 0:
            painter.paint_floor(
                x0=bump_x0 - radius,
                x1=bump_x0,
                floor_y=approach_y,
                height=clear_h,
            )
            painter.paint_floor(
                x0=bump_x1,
                x1=bump_x1 + radius,
                floor_y=approach_y,
                height=clear_h,
            )
        return dropped
