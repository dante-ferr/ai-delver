"""Clearance-aware procedural platforming sketch generator."""

from __future__ import annotations

from typing import Any

import random

from level.config import procedural_config
from level.procedural._clearance import (
    ClearanceHeightState,
    ClearancePainter,
    floor_clearance_height,
    span_clearance_height,
)
from level.procedural._finalize import finalize_sketch_dict
from level.procedural._sketch_grid import SketchGrid
from level.procedural._structures import (
    FloorSeg,
    PathHead,
    StructurePlacer,
)
from level.sketch.platforming_limits import (
    PlatformingLimits,
    compute_platforming_limits,
    max_gap_tiles_for_delta_height,
)
from level.sketch.schema import LevelSketch, parse_level_sketch

from ._composites import PathComposites
from ._path_sampler import PathSampler
from ._path_stepper import PathStepper
from ._phase import PhaseConstraints
from ._util import _clamp, _segment_dist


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
        self._structures: StructurePlacer | None = None
        self._clearance: ClearancePainter | None = None

        self.delver_height = int(self.limits.delver_height_tiles)
        self.jump_height = int(self.limits.recommended_max_rise_tiles)
        self.max_fall_height = int(self.cfg.MAX_FALL_HEIGHT)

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

        self._sampler = PathSampler(self)
        self._stepper = PathStepper(self)
        self._composites = PathComposites(self)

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
        structures = StructurePlacer(grid, limits=self.limits)
        self._structures = structures
        self._clearance = structures.clearance
        clearance = ClearanceHeightState.from_config(
            delver_height=self.delver_height,
            cfg=self.cfg,
            rng=self.rng,
        )
        spawn_w = int(self.cfg.SPAWN_PLATFORM_WIDTH)
        spawn_clearance = clearance.current
        direction = self._sampler.sample_travel_direction()
        if direction > 0:
            spawn_x0, spawn_x1 = 0, spawn_w
        else:
            spawn_x0, spawn_x1 = -spawn_w, 0
        start = structures.paint_floor_run(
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
        goal_seg = start
        best_dist = _segment_dist(start, start)

        while steps < target_steps and stuck < 48:
            placed = self._stepper.step(grid, head, path_segments, clearance)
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
            min_gap = int(self.cfg.MIN_GAP_TILES)
            max_gap = self.max_gap_for_delta(0)
            gap = min_gap if max_gap >= min_gap else max(1, max_gap)
            next_h = clearance.sample_next(self.rng)
            forced = structures.pit(
                head,
                gap=gap,
                delta_h=0,
                landing_width=int(self.cfg.MIN_PLATFORM_WIDTH),
                clearance_h=next_h,
                span_clearance_h=self._sampler.span_height_for(next_h),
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
            limits=self.limits,
        )

    def generate_sketch(self, name: str, difficulty: float = 0.5) -> LevelSketch:
        return parse_level_sketch(self.generate_sketch_dict(name, difficulty))

    # --- Thin delegates kept for tests / older call sites ---------------------

    def _span_height_for(self, *floor_heights: int) -> int:
        return self._sampler.span_height_for(*floor_heights)

    def _span_edge_overlap(self) -> int:
        return self._sampler.span_edge_overlap()

    def _sample_shift_transition_gap(self) -> int:
        return self._sampler.sample_shift_transition_gap()

    def _step(self, grid, head, path_segments, clearance):
        return self._stepper.step(grid, head, path_segments, clearance)

    def _apply_structure(self, grid, head, kind, clearance):
        return self._stepper.apply(grid, head, kind, clearance)

    def _structure_weights(self, head):
        return self._stepper.structure_weights(head)

    def _sample_delta_h(self) -> int:
        return self._sampler.sample_delta_h()

    def _sample_shift_delta_h(self) -> int:
        return self._sampler.sample_shift_delta_h()

    def _sample_gap(self, delta_h: int) -> int | None:
        return self._sampler.sample_gap(delta_h)

    def _physics_same_height_max_gap(self) -> int:
        return self._sampler.physics_same_height_max_gap()

    def _try_floating_platform_pit(self, grid, head, **kwargs):
        return self._composites.try_floating_platform_pit(grid, head, **kwargs)

    def _sample_floating_pit_layout(self):
        return self._sampler.sample_floating_pit_layout()

    def _sample_width(self) -> int:
        return self._sampler.sample_width()

    def _sample_continue_length(self) -> int:
        return self._sampler.sample_continue_length()

    def _sample_travel_direction(self) -> int:
        return self._sampler.sample_travel_direction()

    def _try_neighbor_pits(self, grid, head, clearance):
        return self._composites.try_neighbor_pits(grid, head, clearance)

    def _try_short_jump_ceiling(self, grid, head):
        return self._composites.try_short_jump_ceiling(grid, head)

    def _delay_clear_radius(self, ledge_w: int) -> int:
        return self._composites.delay_clear_radius(ledge_w)

    def _try_delay_ledge(self, grid, head, clearance):
        return self._composites.try_delay_ledge(grid, head, clearance)
