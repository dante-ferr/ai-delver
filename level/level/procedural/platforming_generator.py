"""Clearance-aware procedural platforming sketch generator."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from level.config import procedural_config
from level.procedural._clearance import (
    ClearanceHeightState,
    floor_clearance_height,
    paint_floor_clearance,
    span_clearance_height,
)
from level.procedural._finalize import finalize_sketch_dict
from level.procedural._sketch_grid import CellKind, SketchGrid
from level.procedural._structures import (
    FloorSeg,
    PathHead,
    can_turn,
    paint_floor_run,
    try_continue,
    try_floating_platform_pit,
    try_floor_height_shift,
    try_pit,
    try_short_jump_ceiling,
    try_switchback,
    try_turn,
)
from level.sketch.platforming_limits import (
    PlatformingLimits,
    compute_platforming_limits,
    max_gap_tiles_for_delta_height,
)
from level.sketch.schema import LevelSketch, parse_level_sketch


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


@dataclass(frozen=True)
class PhaseConstraints:
    """Optional per-phase overrides for structure selection / budgets."""

    name: str = "free"
    allow_pits: bool = True
    allow_floor_height_shifts: bool = True
    # Advanced: same-height gaps under low ceiling spikes (forces short hops).
    allow_short_jump_ceilings: bool = False
    # Same-height pits wider than physics max, broken by floating platforms.
    allow_floating_platform_pits: bool = False
    max_gap_tiles: int | None = None  # None / 0 → physics for chosen delta
    max_rise_tiles: int | None = None  # None / 0 → jump height
    max_fall_tiles: int | None = None  # None / 0 → config max_fall_height
    force_delta_h: int | None = None
    prefer_positive_delta: bool = False
    prefer_negative_delta: bool = False
    min_path_steps: int | None = None
    max_path_steps: int | None = None
    continue_weight: float | None = None
    pit_weight: float | None = None
    floor_height_shift_weight: float | None = None


class ProceduralPlatformingGenerator:
    """Builds validated level sketches via a growing clearance-aware path."""

    def __init__(
        self,
        seed: int | None = None,
        *,
        limits: PlatformingLimits | None = None,
        phase: PhaseConstraints | None = None,
        cfg: Any | None = None,
    ):
        self.rng = random.Random(seed)
        self.limits = limits or compute_platforming_limits()
        self.phase = phase or PhaseConstraints()
        self.cfg = cfg if cfg is not None else procedural_config
        self.last_grid: SketchGrid | None = None

        self.delver_height = int(self.limits.delver_height_tiles)
        self.jump_height = int(self.limits.recommended_max_rise_tiles)
        self.max_fall_height = int(self.cfg.MAX_FALL_HEIGHT)

        # Legacy minimum (Delver height); variable heights use ClearanceHeightState.
        self.floor_clearance_h = floor_clearance_height(
            delver_height=self.delver_height,
            delver_height_multiplier=float(
                self.cfg.get(
                    "min_floor_clearance_delver_heights",
                    self.cfg.get("floor_clearance_delver_heights", 1.0),
                )
            ),
        )
        self.span_clearance_h = span_clearance_height(
            delver_height=self.delver_height,
            jump_height=self.jump_height,
            jump_height_multiplier=float(self.cfg.SPAN_CLEARANCE_JUMP_HEIGHTS),
            delver_height_multiplier=float(self.cfg.SPAN_CLEARANCE_DELVER_HEIGHTS),
        )

    @property
    def physics_max_rise(self) -> int:
        return max(1, self.jump_height)

    @property
    def physics_max_gap(self) -> int:
        return max(1, int(self.limits.recommended_max_gap_tiles))

    def max_gap_for_delta(self, delta_h: int) -> int:
        phys = max_gap_tiles_for_delta_height(delta_h)
        phase_cap = self.phase.max_gap_tiles
        if phase_cap is not None and phase_cap > 0:
            return max(0, min(phys, int(phase_cap)))
        return max(0, phys)

    def rise_budget(self) -> int:
        phase_cap = self.phase.max_rise_tiles
        if phase_cap is not None and phase_cap > 0:
            return min(self.jump_height, int(phase_cap))
        return self.jump_height

    def fall_budget(self) -> int:
        phase_cap = self.phase.max_fall_tiles
        if phase_cap is not None and phase_cap > 0:
            return min(self.max_fall_height, int(phase_cap))
        return self.max_fall_height

    def generate_sketch_dict(
        self, name: str, difficulty: float = 0.5
    ) -> dict[str, Any]:
        """Return a dense sketch dict ready for ``parse_level_sketch`` / import.

        ``difficulty`` is retained for call-site compatibility; phase constraints
        dominate structure choice when provided.
        """
        _ = _clamp(float(difficulty), 0.0, 1.0)
        grid = SketchGrid()
        clearance = ClearanceHeightState.from_config(
            delver_height=self.delver_height,
            cfg=self.cfg,
            rng=self.rng,
        )
        spawn_w = int(self.cfg.SPAWN_PLATFORM_WIDTH)
        spawn_clearance = clearance.current
        direction = self._sample_travel_direction()
        if direction > 0:
            spawn_x0, spawn_x1 = 0, spawn_w
        else:
            spawn_x0, spawn_x1 = -spawn_w, 0
        start = paint_floor_run(
            grid,
            x0=spawn_x0,
            x1=spawn_x1,
            floor_y=0,
            clearance_h=spawn_clearance,
        )
        if start is None:
            raise ValueError("Failed to paint spawn platform.")

        head = PathHead(
            direction=direction,
            segment=start,
            prev_floor_y=None,
            clearance_h=spawn_clearance,
        )
        start_seg = start
        path_segments: list[FloorSeg] = [start]

        min_steps = int(
            self.phase.min_path_steps
            if self.phase.min_path_steps is not None
            else self.cfg.MIN_PATH_STEPS
        )
        max_steps = int(
            self.phase.max_path_steps
            if self.phase.max_path_steps is not None
            else self.cfg.MAX_PATH_STEPS
        )
        max_steps = max(min_steps, max_steps)
        target_steps = self.rng.randint(min_steps, max_steps)

        stuck = 0
        steps = 0
        # Goal sits on the farthest frontier from spawn (not a backtracked tip).
        goal_seg = start
        best_dist = _segment_dist(start, start)

        while steps < target_steps and stuck < 48:
            placed = self._step(grid, head, path_segments, clearance)
            if placed is None:
                stuck += 1
                continue
            head = placed
            path_segments.append(head.segment)
            dist = _segment_dist(start_seg, head.segment)
            if dist >= best_dist:
                best_dist = dist
                goal_seg = head.segment
            steps += 1
            stuck = 0

        if len(path_segments) < 2:
            # Guaranteed hop so sketches stay valid (respect min gap when possible).
            min_gap = int(self.cfg.MIN_GAP_TILES)
            max_gap = self.max_gap_for_delta(0)
            gap = min_gap if max_gap >= min_gap else max(1, max_gap)
            next_h = clearance.sample_next(self.rng)
            forced = try_pit(
                grid,
                head,
                gap=gap,
                delta_h=0,
                landing_width=int(self.cfg.MIN_PLATFORM_WIDTH),
                clearance_h=next_h,
                span_clearance_h=self._span_height_for(next_h),
                span_edge_overlap=int(self.cfg.get("span_edge_overlap_tiles", 1)),
            )
            if forced is not None:
                head = forced
                path_segments.append(head.segment)
                goal_seg = head.segment

        self.last_grid = grid
        return finalize_sketch_dict(
            grid,
            name=name,
            start_seg=start_seg,
            end_seg=goal_seg,
            pad_tiles=int(self.cfg.FINALIZE_PAD_TILES),
            top_margin_tiles=int(self.cfg.TOP_MARGIN_TILES),
            travel_direction=direction,
            pit_depth_range=(
                int(self.cfg.get("pit_min_depth_tiles", 1)),
                int(self.cfg.get("pit_max_depth_tiles", 5)),
            ),
            spike_group_range=(
                int(self.cfg.get("spike_group_min_tiles", 2)),
                int(self.cfg.get("spike_group_max_tiles", 6)),
            ),
            ceiling_gallery_raise=int(
                self.cfg.get("ceiling_gallery_raise_tiles", 2)
            ),
            ceiling_spike_odds=float(self.cfg.get("ceiling_spike_trap_odds", 0.6)),
            wall_spike_odds=float(self.cfg.get("wall_spike_trap_odds", 1.0)),
            short_jump_ceiling_min_air_tiles=int(
                self.cfg.get("short_jump_ceiling_min_air_tiles", 5)
            ),
            rng=self.rng,
        )

    def generate_sketch(self, name: str, difficulty: float = 0.5) -> LevelSketch:
        return parse_level_sketch(self.generate_sketch_dict(name, difficulty))

    def _span_height_for(self, *floor_heights: int) -> int:
        """Jump vault above takeoff: at least JH+DH, and at least ambient floor height."""
        ambient = max(floor_heights) if floor_heights else self.floor_clearance_h
        return max(self.span_clearance_h, ambient)

    def _span_edge_overlap(self) -> int:
        return max(2, int(self.cfg.get("span_edge_overlap_tiles", 2)))

    def _sample_shift_transition_gap(self) -> int:
        lo = int(self.cfg.get("min_shift_transition_gap_tiles", 2))
        hi = int(self.cfg.get("max_shift_transition_gap_tiles", max(lo, 4)))
        return self.rng.randint(lo, max(lo, hi))

    def _step(
        self,
        grid: SketchGrid,
        head: PathHead,
        path_segments: list[FloorSeg],
        clearance: ClearanceHeightState,
    ) -> PathHead | None:
        _ = path_segments
        weights = self._structure_weights(head)
        active = {k: w for k, w in weights.items() if w > 0}
        for _ in range(16):
            if not active:
                return None
            keys = list(active.keys())
            probs = [active[k] for k in keys]
            for i, k in enumerate(keys):
                if k == "continue":
                    probs[i] *= float(self.cfg.FORWARD_BIAS)
            pick = self.rng.choices(keys, weights=probs, k=1)[0]
            # Neighbor-pit pairs must be planned before the first pit lands: the
            # bridge between gaps is exactly ``neighbor_pit_bridge_width`` tiles,
            # not a normal landing plus a short continue.
            if (
                pick == "pit"
                and self.rng.random() < float(self.cfg.NEIGHBOR_PIT_BRIDGE_ODDS)
            ):
                paired = self._try_neighbor_pits(grid, head, clearance)
                if paired is not None:
                    return paired
            result = self._apply_structure(grid, head, pick, clearance)
            if result is not None:
                # Continuity tracks ambient floor clearance only (already sampled).
                if (
                    self.phase.allow_short_jump_ceilings
                    and pick == "continue"
                    and self.rng.random()
                    < float(self.cfg.get("short_jump_ceiling_odds", 0.0))
                ):
                    hopped = self._try_short_jump_ceiling(grid, result)
                    if hopped is not None:
                        return hopped
                if pick in ("continue", "shift", "pit") and self.rng.random() < float(
                    self.cfg.DELAY_LEDGE_ODDS
                ):
                    ledged = self._try_delay_ledge(grid, result, clearance)
                    if ledged is not None:
                        return ledged
                if (
                    pick in ("pit", "shift", "switchback")
                    and can_turn(result)
                    and float(self.cfg.POST_CLIMB_TURN_ODDS) > 0.0
                ):
                    if self.rng.random() < float(self.cfg.POST_CLIMB_TURN_ODDS):
                        turned = try_turn(result)
                        if turned is not None:
                            next_h = clearance.sample_next(self.rng)
                            extended = try_continue(
                                grid,
                                turned,
                                length=self._sample_continue_length(),
                                clearance_h=next_h,
                            )
                            if extended is not None:
                                return extended
                            return turned
                return result
            active[pick] *= 0.25
            if active[pick] < 0.05:
                del active[pick]
        return None

    def _apply_structure(
        self,
        grid: SketchGrid,
        head: PathHead,
        kind: str,
        clearance: ClearanceHeightState,
    ) -> PathHead | None:
        next_h = clearance.sample_next(self.rng)
        span_h = self._span_height_for(next_h)
        overlap = self._span_edge_overlap()

        if kind == "continue":
            return try_continue(
                grid,
                head,
                length=self._sample_continue_length(),
                clearance_h=next_h,
            )
        if kind == "pit":
            if not self.phase.allow_pits:
                return None
            if (
                self.phase.allow_floating_platform_pits
                and self.rng.random()
                < float(self.cfg.get("floating_platform_pit_odds", 0.0))
            ):
                floated = self._try_floating_platform_pit(
                    grid,
                    head,
                    clearance_h=next_h,
                    span_clearance_h=span_h,
                    span_edge_overlap=overlap,
                )
                if floated is not None:
                    return floated
            delta_h = self._sample_delta_h()
            min_depth = max(5, math.ceil(self.limits.max_jump_height_tiles) + 1)
            if delta_h < 0 and abs(delta_h) < min_depth:
                delta_h = -min_depth
            gap = self._sample_gap(delta_h)
            if gap is None:
                return None
            return try_pit(
                grid,
                head,
                gap=gap,
                delta_h=delta_h,
                landing_width=self._sample_width(),
                clearance_h=next_h,
                span_clearance_h=span_h,
                span_edge_overlap=overlap,
            )
        if kind == "shift":
            if not self.phase.allow_floor_height_shifts:
                return None
            delta_h = self._sample_delta_h()
            if delta_h == 0:
                for _ in range(6):
                    delta_h = self._sample_delta_h()
                    if delta_h != 0:
                        break
                if delta_h == 0:
                    return None
            return try_floor_height_shift(
                grid,
                head,
                delta_h=delta_h,
                length=self._sample_width(),
                clearance_h=next_h,
                span_clearance_h=span_h,
                span_edge_overlap=self._sample_shift_transition_gap(),
            )
        if kind == "turn":
            turned = try_turn(head)
            if turned is None:
                return None
            extended = try_continue(
                grid,
                turned,
                length=self._sample_continue_length(),
                clearance_h=next_h,
            )
            if extended is not None:
                return extended
            gap = self._sample_gap(0)
            if gap is None:
                return turned
            pitted = try_pit(
                grid,
                turned,
                gap=gap,
                delta_h=0,
                landing_width=self._sample_width(),
                clearance_h=next_h,
                span_clearance_h=span_h,
                span_edge_overlap=overlap,
            )
            return pitted if pitted is not None else turned
        if kind == "switchback":
            if self.rise_budget() < 1:
                return None
            if not self.phase.allow_pits and not self.phase.allow_floor_height_shifts:
                return None
            climb = max(1, self.rng.randint(1, max(1, self.rise_budget())))
            return try_switchback(
                grid,
                head,
                climb_delta=climb,
                length=self._sample_width(),
                continue_length=self._sample_continue_length(),
                clearance_h=next_h,
                span_clearance_h=span_h,
                span_edge_overlap=overlap,
            )
        return None

    def _structure_weights(self, head: PathHead) -> dict[str, float]:
        cont = (
            self.phase.continue_weight
            if self.phase.continue_weight is not None
            else float(self.cfg.CONTINUE_WEIGHT)
        )
        pit = (
            self.phase.pit_weight
            if self.phase.pit_weight is not None
            else float(self.cfg.PIT_WEIGHT)
        )
        shift = (
            self.phase.floor_height_shift_weight
            if self.phase.floor_height_shift_weight is not None
            else float(self.cfg.FLOOR_HEIGHT_SHIFT_WEIGHT)
        )
        if not self.phase.allow_pits:
            pit = 0.0
        if not self.phase.allow_floor_height_shifts:
            shift = 0.0

        turn = float(self.cfg.TURN_WEIGHT)
        if not can_turn(head):
            turn = 0.0
        elif head.prev_floor_y is not None and head.floor_y < head.prev_floor_y:
            turn *= float(self.cfg.POST_CLIMB_TURN_BOOST)

        switchback = float(self.cfg.SWITCHBACK_WEIGHT)
        if self.rise_budget() < 1:
            switchback = 0.0
        if not self.phase.allow_pits and not self.phase.allow_floor_height_shifts:
            switchback = 0.0

        return {
            "continue": cont,
            "pit": pit,
            "shift": shift,
            "turn": turn,
            "switchback": switchback,
        }

    def _sample_delta_h(self) -> int:
        if self.phase.force_delta_h is not None:
            return int(self.phase.force_delta_h)

        rise = self.rise_budget()
        fall = self.fall_budget()
        lo = -fall
        hi = rise
        if self.phase.prefer_positive_delta:
            lo = max(lo, 0)
        if self.phase.prefer_negative_delta:
            hi = min(hi, 0)
        if lo > hi:
            return 0

        min_mag = int(self.cfg.MIN_DELTA_MAGNITUDE)
        candidates = [d for d in range(lo, hi + 1) if abs(d) >= min_mag or d == 0]
        if self.phase.prefer_positive_delta:
            candidates = [d for d in candidates if d > 0] or candidates
        if self.phase.prefer_negative_delta:
            candidates = [d for d in candidates if d < 0] or candidates
        if not candidates:
            return 0
        return self.rng.choice(candidates)

    def _sample_gap(self, delta_h: int) -> int | None:
        max_gap = self.max_gap_for_delta(delta_h)
        min_gap = int(self.cfg.MIN_GAP_TILES)
        if max_gap < min_gap:
            return None
        return self.rng.randint(min_gap, max_gap)

    def _physics_same_height_max_gap(self) -> int:
        """Physics cap for same-height hops (not clamped by phase max_gap_tiles)."""
        return max(0, max_gap_tiles_for_delta_height(0))

    def _try_floating_platform_pit(
        self,
        grid: SketchGrid,
        head: PathHead,
        *,
        clearance_h: int,
        span_clearance_h: int,
        span_edge_overlap: int,
    ) -> PathHead | None:
        """Place a same-height over-reach pit with a floating-platform chain."""
        if not self.phase.allow_floating_platform_pits:
            return None
        layout = self._sample_floating_pit_layout()
        if layout is None:
            return None
        hops, float_widths = layout
        return try_floating_platform_pit(
            grid,
            head,
            hops=hops,
            float_widths=float_widths,
            landing_width=self._sample_width(),
            clearance_h=clearance_h,
            span_clearance_h=span_clearance_h,
            span_edge_overlap=span_edge_overlap,
        )

    def _sample_floating_pit_layout(self) -> tuple[list[int], list[int]] | None:
        """Partition over-reach empty tiles into physics-legal hops + float widths."""
        phys_max = self._physics_same_height_max_gap()
        hop_min = max(1, int(self.cfg.get("floating_hop_min_gap_tiles", 3)))
        empty_lo = int(self.cfg.get("floating_pit_min_empty_tiles", 9))
        empty_hi = int(self.cfg.get("floating_pit_max_empty_tiles", 20))
        w_lo = max(1, int(self.cfg.get("floating_platform_min_width", 3)))
        w_hi = max(w_lo, int(self.cfg.get("floating_platform_max_width", 5)))
        if hop_min > phys_max or empty_lo <= phys_max or empty_hi < empty_lo:
            return None
        for _ in range(8):
            total_empty = self.rng.randint(empty_lo, empty_hi)
            n_min = max(2, (total_empty + phys_max - 1) // phys_max)
            n_max = total_empty // hop_min
            if n_max < n_min:
                continue
            n_hops = self.rng.randint(n_min, n_max)
            hops = _partition_sum(
                self.rng, total_empty, n_hops, hop_min, phys_max
            )
            if hops is None:
                continue
            k = n_hops - 1
            float_widths = [self.rng.randint(w_lo, w_hi) for _ in range(k)]
            return hops, float_widths
        return None

    def _sample_width(self) -> int:
        lo = int(self.cfg.MIN_PLATFORM_WIDTH)
        hi = int(self.cfg.MAX_PLATFORM_WIDTH)
        return self.rng.randint(lo, max(lo, hi))

    def _sample_continue_length(self) -> int:
        lo = int(self.cfg.MIN_CONTINUE_LENGTH)
        hi = int(self.cfg.MAX_CONTINUE_LENGTH)
        return self.rng.randint(lo, max(lo, hi))

    def _sample_travel_direction(self) -> int:
        """+1 left-to-right, -1 right-to-left; P(LTR) = (1 + bias) / 2.

        Extremes short-circuit without drawing from the RNG so bias=1 keeps
        legacy seeds reproducible.
        """
        bias = _clamp(float(self.cfg.get("ltr_direction_bias", 1.0)), -1.0, 1.0)
        if bias >= 1.0:
            return 1
        if bias <= -1.0:
            return -1
        return 1 if self.rng.random() < (1.0 + bias) / 2.0 else -1

    def _try_neighbor_pits(
        self,
        grid: SketchGrid,
        head: PathHead,
        clearance: ClearanceHeightState,
    ) -> PathHead | None:
        """Two pits separated by exactly ``neighbor_pit_bridge_width`` tiles.

        The first pit lands on a bridge-width platform; the second pit follows
        immediately so the solid between the two gaps stays that short.
        """
        if not self.phase.allow_pits:
            return None
        bridge_w = max(1, int(self.cfg.NEIGHBOR_PIT_BRIDGE_WIDTH))
        overlap = self._span_edge_overlap()

        delta1 = self._sample_delta_h()
        min_depth = max(5, math.ceil(self.limits.max_jump_height_tiles) + 1)
        if delta1 < 0 and abs(delta1) < min_depth:
            delta1 = -min_depth
        gap1 = self._sample_gap(delta1)
        if gap1 is None:
            return None
        h1 = clearance.sample_next(self.rng)
        first = try_pit(
            grid,
            head,
            gap=gap1,
            delta_h=delta1,
            landing_width=bridge_w,
            clearance_h=h1,
            span_clearance_h=self._span_height_for(h1),
            span_edge_overlap=overlap,
        )
        if first is None:
            return None

        delta2 = self._sample_delta_h()
        if delta2 < 0 and abs(delta2) < min_depth:
            delta2 = -min_depth
        gap2 = self._sample_gap(delta2)
        if gap2 is None:
            return first
        h2 = clearance.sample_next(self.rng)
        second = try_pit(
            grid,
            first,
            gap=gap2,
            delta_h=delta2,
            landing_width=self._sample_width(),
            clearance_h=h2,
            span_clearance_h=self._span_height_for(h2),
            span_edge_overlap=overlap,
        )
        return second if second is not None else first

    def _try_short_jump_ceiling(
        self,
        grid: SketchGrid,
        head: PathHead,
    ) -> PathHead | None:
        """Same-height gap under a low ceiling spike strip (short-hop training)."""
        if not self.phase.allow_short_jump_ceilings:
            return None
        if not self.phase.allow_pits:
            return None
        gap_lo = max(1, int(self.cfg.get("short_jump_ceiling_min_gap_tiles", 1)))
        gap_hi = max(gap_lo, int(self.cfg.get("short_jump_ceiling_max_gap_tiles", 3)))
        # Never exceed the phase / physics same-height budget.
        physics_cap = self.max_gap_for_delta(0)
        gap_hi = min(gap_hi, max(1, physics_cap))
        if gap_hi < gap_lo:
            return None
        gap = self.rng.randint(gap_lo, gap_hi)

        strip_lo = max(gap, int(self.cfg.get("short_jump_ceiling_min_width", 3)))
        strip_hi = max(strip_lo, int(self.cfg.get("short_jump_ceiling_max_width", 5)))
        strip_w = self.rng.randint(strip_lo, strip_hi)

        return try_short_jump_ceiling(
            grid,
            head,
            gap=gap,
            landing_width=self._sample_width(),
            delver_height=self.delver_height,
            strip_width=strip_w,
            span_edge_overlap=self._span_edge_overlap(),
        )

    def _delay_clear_radius(self, ledge_w: int) -> int:
        """Horizontal clear runway on each side of a delay bump.

        ``(same-height max gap − ledge width) / 2`` so the bump sits in the
        middle of a window as wide as the recommended same-height pit gap.
        """
        max_gap = max(1, int(self.limits.recommended_max_gap_tiles))
        return max(0, (max_gap - max(1, int(ledge_w))) // 2)

    def _try_delay_ledge(
        self,
        grid: SketchGrid,
        head: PathHead,
        clearance: ClearanceHeightState,
    ) -> PathHead | None:
        """Short bump of sampled height, with clear runways on both sides.

        Climbs ``delay_ledge_width`` tiles by a height in
        ``[delay_ledge_min_height_tiles, ⌊JH · fraction⌋]``, then drops back.
        Enforces a clear air/floor window of radius
        ``(recommended_max_gap − width) / 2`` on each side of the bump.
        """
        if not self.phase.allow_floor_height_shifts:
            return None
        if self.rise_budget() < 1:
            return None

        frac = float(self.cfg.DELAY_LEDGE_JUMP_HEIGHT_FRACTION)
        max_rise = min(
            max(1, int(math.floor(self.jump_height * frac))),
            self.rise_budget(),
        )
        min_rise = max(1, int(self.cfg.get("delay_ledge_min_height_tiles", 1)))
        min_rise = min(min_rise, max_rise)
        rise = self.rng.randint(min_rise, max_rise)

        ledge_w = max(1, int(self.cfg.DELAY_LEDGE_WIDTH))
        radius = self._delay_clear_radius(ledge_w)
        overlap = self._span_edge_overlap()
        approach_y = head.floor_y

        # Approach runway: need ``radius`` floor tiles behind the tip.
        if radius > 0 and head.segment.width < radius:
            ext_h = clearance.sample_next(self.rng)
            extended = try_continue(
                grid,
                head,
                length=radius - head.segment.width,
                clearance_h=ext_h,
            )
            if extended is None:
                return None
            head = extended

        tip_before = head.tip_x
        climb_h = clearance.sample_next(self.rng)
        # Drop face paints one more top tile; climb places width-1, face completes width.
        climb_length = max(1, ledge_w - 1)
        ledged = try_floor_height_shift(
            grid,
            head,
            delta_h=rise,
            length=climb_length,
            clearance_h=climb_h,
            span_clearance_h=self._span_height_for(climb_h),
            span_edge_overlap=overlap,
        )
        if ledged is None:
            return None

        if head.direction > 0:
            bump_x0, bump_x1 = tip_before, tip_before + ledge_w
        else:
            bump_x0, bump_x1 = tip_before - ledge_w + 1, tip_before + 1

        drop_h = clearance.sample_next(self.rng)
        # Landing must cover the far clear runway (drop also expands to rise+1).
        land_len = max(self._sample_width(), radius, rise + 1)
        dropped = try_floor_height_shift(
            grid,
            ledged,
            delta_h=-rise,
            length=land_len,
            clearance_h=drop_h,
            span_clearance_h=self._span_height_for(drop_h),
            span_edge_overlap=self._sample_shift_transition_gap(),
        )
        if dropped is None:
            return ledged

        # Clear air window: radius past each bump edge, from above the bump top
        # down to the approach floor (exclusive), skipping the bump platforms.
        clear_h = max(climb_h, drop_h, head.clearance_h, rise + 1)
        clear_x0 = bump_x0 - radius
        clear_x1 = bump_x1 + radius
        top_y = approach_y - rise - clear_h
        for x in range(clear_x0, clear_x1):
            for y in range(top_y, approach_y):
                if grid.get(x, y) == CellKind.PLATFORM:
                    continue
                grid.paint_clearance(x, y)
        # Standing clearance on the flat runways themselves.
        if radius > 0:
            paint_floor_clearance(
                grid,
                x0=bump_x0 - radius,
                x1=bump_x0,
                floor_y=approach_y,
                height=clear_h,
            )
            paint_floor_clearance(
                grid,
                x0=bump_x1,
                x1=bump_x1 + radius,
                floor_y=approach_y,
                height=clear_h,
            )
        return dropped


def _segment_dist(origin: FloorSeg, seg: FloorSeg) -> int:
    """Chebyshev-ish distance of segment center from origin (path frontier metric)."""
    ox = (origin.x0 + origin.x1) // 2
    sx = (seg.x0 + seg.x1) // 2
    return abs(sx - ox) + abs(seg.y - origin.y)


# --- Back-compat helpers used by older tests / imports ------------------------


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
