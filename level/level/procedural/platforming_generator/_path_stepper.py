"""Weighted structure selection and single-step application."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from level.procedural._clearance import ClearanceHeightState
from level.procedural._sketch_grid import SketchGrid
from level.procedural._structures import FloorSeg, PathHead, StructurePlacer

if TYPE_CHECKING:
    from .platforming_generator import ProceduralPlatformingGenerator


class PathStepper:
    """Chooses and applies the next structure along the growing path."""

    def __init__(self, owner: "ProceduralPlatformingGenerator") -> None:
        self._g = owner

    def _bind(self, grid: SketchGrid) -> StructurePlacer:
        placer = self._g._structures
        if placer is None or placer.grid is not grid:
            placer = StructurePlacer(grid, limits=self._g.limits)
            self._g._structures = placer
            self._g._clearance = placer.clearance
        return placer

    def structure_weights(self, head: PathHead) -> dict[str, float]:
        phase = self._g.phase
        cont = (
            phase.continue_weight
            if phase.continue_weight is not None
            else float(self._g.cfg.CONTINUE_WEIGHT)
        )
        pit = (
            phase.pit_weight
            if phase.pit_weight is not None
            else float(self._g.cfg.PIT_WEIGHT)
        )
        shift = (
            phase.floor_height_shift_weight
            if phase.floor_height_shift_weight is not None
            else float(self._g.cfg.FLOOR_HEIGHT_SHIFT_WEIGHT)
        )
        if not phase.allow_pits:
            pit = 0.0
        if not phase.allow_floor_height_shifts:
            shift = 0.0

        turn = float(self._g.cfg.TURN_WEIGHT)
        if not StructurePlacer.can_turn(head):
            turn = 0.0
        elif head.prev_floor_y is not None and head.floor_y < head.prev_floor_y:
            turn *= float(self._g.cfg.POST_CLIMB_TURN_BOOST)

        switchback = float(self._g.cfg.SWITCHBACK_WEIGHT)
        if self._g.rise_budget() < 1:
            switchback = 0.0
        if not phase.allow_pits and not phase.allow_floor_height_shifts:
            switchback = 0.0

        return {
            "continue": cont,
            "pit": pit,
            "shift": shift,
            "turn": turn,
            "switchback": switchback,
        }

    def apply(
        self,
        grid: SketchGrid,
        head: PathHead,
        kind: str,
        clearance: ClearanceHeightState,
    ) -> PathHead | None:
        placer = self._bind(grid)
        next_h = clearance.sample_next(self._g.rng)
        span_h = self._g._sampler.span_height_for(next_h)
        overlap = self._g._sampler.span_edge_overlap()

        if kind == "continue":
            return placer.continue_run(
                head,
                length=self._g._sampler.sample_continue_length(),
                clearance_h=next_h,
            )
        if kind == "pit":
            if not self._g.phase.allow_pits:
                return None
            if (
                self._g.phase.allow_floating_platform_pits
                and self._g.rng.random()
                < float(self._g.cfg.get("floating_platform_pit_odds", 0.0))
            ):
                floated = self._g._composites.try_floating_platform_pit(
                    grid,
                    head,
                    clearance_h=next_h,
                    span_clearance_h=span_h,
                    span_edge_overlap=overlap,
                )
                if floated is not None:
                    return floated
            delta_h = self._g._sampler.sample_delta_h()
            min_depth = max(5, math.ceil(self._g.limits.max_jump_height_tiles) + 1)
            if delta_h < 0 and abs(delta_h) < min_depth:
                delta_h = -min_depth
            gap = self._g._sampler.sample_gap(delta_h)
            if gap is None:
                return None
            return placer.pit(
                head,
                gap=gap,
                delta_h=delta_h,
                landing_width=self._g._sampler.sample_width(),
                clearance_h=next_h,
                span_clearance_h=span_h,
                span_edge_overlap=overlap,
            )
        if kind == "shift":
            if not self._g.phase.allow_floor_height_shifts:
                return None
            delta_h = self._g._sampler.sample_delta_h()
            if delta_h == 0:
                for _ in range(6):
                    delta_h = self._g._sampler.sample_delta_h()
                    if delta_h != 0:
                        break
                if delta_h == 0:
                    return None
            return placer.floor_height_shift(
                head,
                delta_h=delta_h,
                length=self._g._sampler.sample_width(),
                clearance_h=next_h,
                span_clearance_h=span_h,
                span_edge_overlap=self._g._sampler.sample_shift_transition_gap(),
            )
        if kind == "turn":
            turned = StructurePlacer.turn(head)
            if turned is None:
                return None
            extended = placer.continue_run(
                turned,
                length=self._g._sampler.sample_continue_length(),
                clearance_h=next_h,
            )
            if extended is not None:
                return extended
            gap = self._g._sampler.sample_gap(0)
            if gap is None:
                return turned
            pitted = placer.pit(
                turned,
                gap=gap,
                delta_h=0,
                landing_width=self._g._sampler.sample_width(),
                clearance_h=next_h,
                span_clearance_h=span_h,
                span_edge_overlap=overlap,
            )
            return pitted if pitted is not None else turned
        if kind == "switchback":
            if self._g.rise_budget() < 1:
                return None
            if (
                not self._g.phase.allow_pits
                and not self._g.phase.allow_floor_height_shifts
            ):
                return None
            climb = max(1, self._g.rng.randint(1, max(1, self._g.rise_budget())))
            return placer.switchback(
                head,
                climb_delta=climb,
                length=self._g._sampler.sample_width(),
                continue_length=self._g._sampler.sample_continue_length(),
                clearance_h=next_h,
                span_clearance_h=span_h,
                span_edge_overlap=overlap,
            )
        return None

    def step(
        self,
        grid: SketchGrid,
        head: PathHead,
        path_segments: list[FloorSeg],
        clearance: ClearanceHeightState,
    ) -> PathHead | None:
        _ = path_segments
        weights = self.structure_weights(head)
        active = {k: w for k, w in weights.items() if w > 0}
        for _ in range(16):
            if not active:
                return None
            keys = list(active.keys())
            probs = [active[k] for k in keys]
            for i, k in enumerate(keys):
                if k == "continue":
                    probs[i] *= float(self._g.cfg.FORWARD_BIAS)
            pick = self._g.rng.choices(keys, weights=probs, k=1)[0]
            if (
                pick == "pit"
                and self._g.rng.random() < float(self._g.cfg.NEIGHBOR_PIT_BRIDGE_ODDS)
            ):
                paired = self._g._composites.try_neighbor_pits(grid, head, clearance)
                if paired is not None:
                    return paired
            result = self.apply(grid, head, pick, clearance)
            if result is not None:
                if (
                    self._g.phase.allow_short_jump_ceilings
                    and pick == "continue"
                    and self._g.rng.random()
                    < float(self._g.cfg.get("short_jump_ceiling_odds", 0.0))
                ):
                    hopped = self._g._composites.try_short_jump_ceiling(grid, result)
                    if hopped is not None:
                        return hopped
                if pick in ("continue", "shift", "pit") and self._g.rng.random() < float(
                    self._g.cfg.DELAY_LEDGE_ODDS
                ):
                    ledged = self._g._composites.try_delay_ledge(
                        grid, result, clearance
                    )
                    if ledged is not None:
                        return ledged
                if (
                    pick in ("pit", "shift", "switchback")
                    and StructurePlacer.can_turn(result)
                    and float(self._g.cfg.POST_CLIMB_TURN_ODDS) > 0.0
                ):
                    if self._g.rng.random() < float(self._g.cfg.POST_CLIMB_TURN_ODDS):
                        turned = StructurePlacer.turn(result)
                        if turned is not None:
                            next_h = clearance.sample_next(self._g.rng)
                            extended = self._bind(grid).continue_run(
                                turned,
                                length=self._g._sampler.sample_continue_length(),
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
