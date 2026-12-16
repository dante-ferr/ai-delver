"""TestClearanceGenerator tests."""

from __future__ import annotations

import math
import unittest

from level.config import Config, procedural_config
from level.procedural import (
    PhaseConstraints,
    ProceduralPlatformingGenerator,
    load_phases,
)
from level.procedural._clearance import floor_clearance_height
from level.sketch.platforming_limits import (
    compute_platforming_limits,
    delver_height_tiles,
    jump_height_tiles,
    max_gap_tiles_for_delta_height,
)
from level.sketch.schema import parse_level_sketch

from ._helpers import (
    _contiguous_runs,
    _registered_float_local_cells,
    _to_local_fn,
)


class TestClearanceGenerator(unittest.TestCase):
    def test_generate_sketch_is_valid(self):
        gen = ProceduralPlatformingGenerator(
            seed=7,
            phase=PhaseConstraints(name="flat_run", allow_pits=False, allow_floor_height_shifts=False),
        )
        sketch = gen.generate_sketch("Gen_test_01", difficulty=0.5)
        self.assertEqual(sketch.name, "Gen_test_01")
        self.assertGreaterEqual(sketch.width, 6)
        self.assertGreaterEqual(sketch.height, 6)

        delvers = goals = platforms = 0
        for row in sketch.cells:
            for cell in row:
                if "delver" in cell:
                    delvers += 1
                if "goal" in cell:
                    goals += 1
                if "platform" in cell:
                    platforms += 1
        self.assertEqual(delvers, 1)
        self.assertEqual(goals, 1)
        self.assertGreaterEqual(platforms, 4)

    def test_easy_phase_has_floor_clearance_budget(self):
        limits = compute_platforming_limits()
        dh = limits.delver_height_tiles
        expected = floor_clearance_height(delver_height=dh)
        gen = ProceduralPlatformingGenerator(
            seed=1,
            limits=limits,
            phase=PhaseConstraints(
                name="flat_run",
                allow_pits=False,
                allow_floor_height_shifts=False,
                min_path_steps=3,
                max_path_steps=5,
            ),
        )
        self.assertGreaterEqual(gen.floor_clearance_h, expected)
        sketch = gen.generate_sketch("clearance_check")
        self.assertGreaterEqual(sketch.width, 6)

    def test_same_height_pits_respect_gap_cache(self):
        limits = compute_platforming_limits()
        phys_gap = max_gap_tiles_for_delta_height(0)
        gen = ProceduralPlatformingGenerator(
            seed=11,
            limits=limits,
            phase=PhaseConstraints(
                name="same_height_pits",
                allow_pits=True,
                allow_floor_height_shifts=False,
                force_delta_h=0,
                max_gap_tiles=phys_gap,
                min_path_steps=4,
                max_path_steps=8,
            ),
        )
        self.assertEqual(gen.max_gap_for_delta(0), phys_gap)
        sketch = gen.generate_sketch("pits_check")
        parse_level_sketch(
            {
                "name": sketch.name,
                "grid_size": [sketch.width, sketch.height],
                "cells": [
                    [list(cell) if cell else None for cell in row]
                    for row in sketch.cells
                ],
            }
        )

    def test_sketch_dict_round_trips_parser(self):
        gen = ProceduralPlatformingGenerator(seed=1)
        raw = gen.generate_sketch_dict("roundtrip", difficulty=0.3)
        parsed = parse_level_sketch(raw)
        self.assertEqual(parsed.name, "roundtrip")

    def test_curriculum_phases_load(self):
        phases = load_phases()
        names = [p.name for p in phases]
        self.assertIn("flat_run", names)
        self.assertIn("short_jumps", names)
        self.assertIn("floating_platforms", names)
        self.assertIn("mixed", names)
        short = next(p for p in phases if p.name == "short_jumps")
        self.assertTrue(short.allow_short_jump_ceilings)
        self.assertFalse(short.allow_floor_height_shifts)
        self.assertFalse(short.allow_floating_platform_pits)
        floated = next(p for p in phases if p.name == "floating_platforms")
        self.assertTrue(floated.allow_floating_platform_pits)
        self.assertTrue(floated.allow_pits)
        self.assertFalse(floated.allow_floor_height_shifts)
        mixed = next(p for p in phases if p.name == "mixed")
        self.assertTrue(mixed.allow_floating_platform_pits)
        self.assertGreater(float(mixed.switchback_weight or 0.0), 0.0)
        rises = next(p for p in phases if p.name == "rises")
        self.assertGreater(float(rises.switchback_weight or 0.0), 0.0)
        falls = next(p for p in phases if p.name == "falls")
        self.assertGreater(float(falls.switchback_weight or 0.0), 0.0)
        early = next(p for p in phases if p.name == "flat_run")
        self.assertFalse(early.allow_short_jump_ceilings)
        self.assertFalse(early.allow_floating_platform_pits)

    def test_finalize_fills_exterior_not_corridor(self):
        gen = ProceduralPlatformingGenerator(
            seed=3,
            phase=PhaseConstraints(
                name="mixed",
                allow_pits=True,
                allow_floor_height_shifts=True,
                min_path_steps=6,
                max_path_steps=10,
            ),
        )
        sketch = gen.generate_sketch("fill_check")
        # Perimeter must be solid; interior should not be mostly empty.
        for x in range(sketch.width):
            self.assertIn("platform", sketch.cells[0][x])
            self.assertIn("platform", sketch.cells[sketch.height - 1][x])
        platforms = sum(
            1 for row in sketch.cells for cell in row if "platform" in cell
        )
        total = sketch.width * sketch.height
        self.assertGreater(platforms / total, 0.35)

    def test_switchbacks_can_reverse_direction(self):
        from level.procedural._structures import PathHead, StructurePlacer, try_switchback
        from level.procedural._sketch_grid import SketchGrid

        gen = ProceduralPlatformingGenerator(seed=0)
        self.assertGreater(float(gen.cfg.SWITCHBACK_WEIGHT), 0.0)
        self.assertGreater(float(gen.cfg.TURN_WEIGHT), 0.0)

        grid = SketchGrid()
        placer = StructurePlacer(grid)
        start = placer.paint_floor_run(x0=0, x1=4, floor_y=10, clearance_h=3)
        head = PathHead(1, start, None, clearance_h=3)
        result = try_switchback(
            grid,
            head,
            climb_delta=2,
            max_step=2,
            length=3,
            continue_length=4,
            clearance_h=3,
            span_clearance_h=5,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result.direction, -1)
        self.assertLess(result.floor_y, 10)
        self.assertGreaterEqual(10 - result.floor_y, 4)
        self.assertTrue(
            any(grid.is_platform(x, result.floor_y) for x in range(0, 4)),
            "climb switchback must roof the origin run with a return floor",
        )
        tip = 4
        self.assertFalse(
            grid.is_platform(tip, 10),
            "climb switchback must not brick the origin doorway with a solid face",
        )
        self.assertTrue(
            grid.is_platform(tip, 9),
            "climb switchback needs a 1-tile stair tread in the doorway",
        )

    def test_shallow_drop_cannot_turn(self):
        from level.procedural._structures import FloorSeg, PathHead, StructurePlacer

        head = PathHead(1, FloorSeg(0, 4, 12), prev_floor_y=10, clearance_h=3)
        self.assertFalse(StructurePlacer.can_turn(head))

    def test_deep_drop_switchback_reverses_under_floor(self):
        from level.procedural._structures import PathHead, StructurePlacer
        from level.procedural._sketch_grid import SketchGrid

        grid = SketchGrid()
        placer = StructurePlacer(grid)
        start = placer.paint_floor_run(x0=0, x1=5, floor_y=8, clearance_h=3)
        head = PathHead(1, start, None, clearance_h=3)
        result = placer.switchback(
            head,
            total_delta=-4,
            max_step=4,
            length=4,
            continue_length=4,
            clearance_h=3,
            span_clearance_h=5,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result.direction, -1)
        self.assertGreaterEqual(result.floor_y - 8, 4)
        self.assertTrue(
            any(grid.is_platform(x, result.floor_y) for x in range(0, 5)),
            "drop switchback must run a basement floor under the origin",
        )
        self.assertFalse(
            grid.is_platform(5, 8),
            "drop switchback must leave a walk-off at the origin tip",
        )

    def test_failed_switchback_continue_rolls_back(self):
        from level.procedural._structures import PathHead, StructurePlacer
        from level.procedural._sketch_grid import SketchGrid

        grid = SketchGrid()
        placer = StructurePlacer(grid)
        start = placer.paint_floor_run(x0=0, x1=5, floor_y=10, clearance_h=3)
        for x in range(0, 5):
            grid.paint_clearance(x, 6)
        before = set(grid.platform_cells())
        head = PathHead(1, start, None, clearance_h=3)
        result = placer.switchback(
            head,
            climb_delta=4,
            max_step=4,
            length=3,
            continue_length=4,
            clearance_h=3,
            span_clearance_h=5,
        )
        self.assertIsNone(result)
        self.assertEqual(grid.platform_cells(), before)

    def test_stepper_switchback_flips_heading(self):
        from level.procedural._clearance import ClearanceHeightState
        from level.procedural._structures import PathHead, StructurePlacer
        from level.procedural._sketch_grid import SketchGrid

        gen = ProceduralPlatformingGenerator(seed=1)
        grid = SketchGrid()
        placer = StructurePlacer(grid, limits=gen.limits)
        gen._structures = placer
        gen._clearance = placer.clearance
        start = placer.paint_floor_run(x0=0, x1=5, floor_y=12, clearance_h=3)
        head = PathHead(1, start, None, clearance_h=3)
        clearance = ClearanceHeightState(
            current=3, min_h=3, max_h=3, max_step=0, stay_weight=1.0, change_weight=0.0
        )
        result = gen._apply_structure(grid, head, "switchback", clearance)
        self.assertIsNotNone(result)
        self.assertEqual(result.direction, -1)

    def test_switchback_levels_keep_spawn_and_goal(self):
        for seed in range(8):
            gen = ProceduralPlatformingGenerator(seed=seed)
            sketch = gen.generate_sketch(f"sb_actors_{seed}")
            labels = [
                lab
                for row in sketch.cells
                for cell in row
                if cell
                for lab in cell
            ]
            self.assertIn("delver", labels, f"seed {seed}")
            self.assertIn("goal", labels, f"seed {seed}")

    def test_neighbor_pits_leave_exact_bridge_width(self):
        from level.procedural._clearance import ClearanceHeightState
        from level.procedural._sketch_grid import CellKind, SketchGrid
        from level.procedural._structures import PathHead, paint_floor_run

        gen = ProceduralPlatformingGenerator(seed=0)
        bridge_w = int(gen.cfg.NEIGHBOR_PIT_BRIDGE_WIDTH)
        grid = SketchGrid()
        start = paint_floor_run(grid, x0=0, x1=6, floor_y=12, clearance_h=3)
        head = PathHead(1, start, None)
        clearance = ClearanceHeightState(
            current=3, min_h=3, max_h=3, max_step=0, stay_weight=1.0, change_weight=0.0
        )
        result = gen._try_neighbor_pits(grid, head, clearance)
        self.assertIsNotNone(result)
        pit_xs = sorted(grid.pit_columns)
        self.assertGreaterEqual(len(pit_xs), 2 * int(gen.cfg.MIN_GAP_TILES))
        runs: list[list[int]] = []
        for x in pit_xs:
            if not runs or x > runs[-1][-1] + 1:
                runs.append([x])
            else:
                runs[-1].append(x)
        self.assertGreaterEqual(len(runs), 2)
        left, right = runs[0], runs[1]
        self.assertEqual(right[0] - left[-1] - 1, bridge_w)
        bridge_floors = [
            y
            for y in range(grid.min_y, grid.max_y + 1)
            if all(
                grid.get(x, y) == CellKind.PLATFORM
                for x in range(left[-1] + 1, right[0])
            )
        ]
        self.assertTrue(
            bridge_floors,
            "Expected a solid bridge platform between the two pit gaps",
        )

    def test_delay_ledge_is_short_bump_then_drop(self):
        from level.procedural._clearance import ClearanceHeightState
        from level.procedural._sketch_grid import CellKind, SketchGrid
        from level.procedural._structures import PathHead, paint_floor_run

        gen = ProceduralPlatformingGenerator(seed=1)
        ledge_w = int(gen.cfg.DELAY_LEDGE_WIDTH)
        frac = float(gen.cfg.DELAY_LEDGE_JUMP_HEIGHT_FRACTION)
        max_rise = max(1, int(math.floor(gen.jump_height * frac)))
        min_rise = max(1, int(gen.cfg.get("delay_ledge_min_height_tiles", 1)))
        radius = gen._delay_clear_radius(ledge_w)
        approach_y = 20
        # Wide approach so the clear-radius runway fits.
        grid = SketchGrid()
        start = paint_floor_run(
            grid, x0=0, x1=max(8, radius + 2), floor_y=approach_y, clearance_h=3
        )
        head = PathHead(1, start, None)
        clearance = ClearanceHeightState(
            current=3, min_h=3, max_h=3, max_step=0, stay_weight=1.0, change_weight=0.0
        )
        result = gen._try_delay_ledge(grid, head, clearance)
        self.assertIsNotNone(result)
        self.assertEqual(result.floor_y, approach_y)

        # Find the raised bump: a ledge_w run somewhere between min and max rise.
        short = None
        bump_y = None
        for rise in range(min_rise, max_rise + 1):
            ledge_y = approach_y - rise
            ledge_cols = [
                x
                for x in range(grid.min_x, grid.max_x + 1)
                if grid.get(x, ledge_y) == CellKind.PLATFORM
                and grid.get(x, ledge_y - 1) != CellKind.PLATFORM
            ]
            runs: list[list[int]] = []
            for x in sorted(ledge_cols):
                if not runs or x > runs[-1][-1] + 1:
                    runs.append([x])
                else:
                    runs[-1].append(x)
            short = next((r for r in runs if len(r) == ledge_w), None)
            if short is not None:
                bump_y = ledge_y
                break
        self.assertIsNotNone(
            short, f"Expected a {ledge_w}-wide bump between rises {min_rise}..{max_rise}"
        )
        self.assertFalse(grid.pit_columns)

        bump_x0, bump_x1 = short[0], short[-1] + 1
        # Clear runway columns on each side stay free of foreign platforms in the
        # air band above the approach floor (clearance may occupy them).
        for x in list(range(bump_x0 - radius, bump_x0)) + list(
            range(bump_x1, bump_x1 + radius)
        ):
            for y in range(bump_y - 1, approach_y):
                kind = grid.get(x, y)
                self.assertNotEqual(
                    kind,
                    CellKind.PLATFORM,
                    f"Clear radius cell ({x},{y}) must not be a platform",
                )
        # Approach / landing floors cover the radius.
        for x in range(bump_x0 - radius, bump_x0):
            self.assertEqual(grid.get(x, approach_y), CellKind.PLATFORM)
        for x in range(bump_x1, bump_x1 + radius):
            self.assertEqual(grid.get(x, approach_y), CellKind.PLATFORM)

    def test_delay_ledge_height_samples_within_configured_range(self):
        from level.procedural._clearance import ClearanceHeightState
        from level.procedural._sketch_grid import CellKind, SketchGrid
        from level.procedural._structures import PathHead, paint_floor_run

        gen = ProceduralPlatformingGenerator(seed=0)
        frac = float(gen.cfg.DELAY_LEDGE_JUMP_HEIGHT_FRACTION)
        max_rise = max(1, int(math.floor(gen.jump_height * frac)))
        min_rise = max(1, int(gen.cfg.get("delay_ledge_min_height_tiles", 1)))
        radius = gen._delay_clear_radius(int(gen.cfg.DELAY_LEDGE_WIDTH))
        heights: set[int] = set()
        for seed in range(40):
            gen = ProceduralPlatformingGenerator(seed=seed)
            # Force the helper by calling it directly with a fresh grid.
            approach_y = 24
            grid = SketchGrid()
            start = paint_floor_run(
                grid, x0=0, x1=max(10, radius + 4), floor_y=approach_y, clearance_h=3
            )
            head = PathHead(1, start, None)
            clearance = ClearanceHeightState(
                current=3, min_h=3, max_h=3, max_step=0, stay_weight=1.0, change_weight=0.0
            )
            # Re-seed the generator rng from seed already done; call helper.
            result = gen._try_delay_ledge(grid, head, clearance)
            if result is None:
                continue
            for rise in range(min_rise, max_rise + 1):
                y = approach_y - rise
                cols = [
                    x
                    for x in range(grid.min_x, grid.max_x + 1)
                    if grid.get(x, y) == CellKind.PLATFORM
                    and grid.get(x, y - 1) != CellKind.PLATFORM
                ]
                runs: list[list[int]] = []
                for x in sorted(cols):
                    if not runs or x > runs[-1][-1] + 1:
                        runs.append([x])
                    else:
                        runs[-1].append(x)
                if any(len(r) == int(gen.cfg.DELAY_LEDGE_WIDTH) for r in runs):
                    heights.add(rise)
                    break
        self.assertTrue(heights)
        self.assertTrue(all(min_rise <= h <= max_rise for h in heights))
        # With enough seeds we should see more than one height when the range allows.
        if max_rise > min_rise:
            self.assertGreaterEqual(len(heights), 2)

    def test_short_jump_ceiling_forces_low_spike_above_standing(self):
        from level.procedural._finalize import finalize_sketch_dict
        from level.procedural._sketch_grid import SketchGrid
        from level.procedural._structures import (
            PathHead,
            paint_floor_run,
            try_short_jump_ceiling,
        )

        dh = 3
        min_air = 5
        approach_y = 16
        grid = SketchGrid()
        start = paint_floor_run(grid, x0=0, x1=10, floor_y=approach_y, clearance_h=dh)
        head = PathHead(1, start, None)
        result = try_short_jump_ceiling(
            grid,
            head,
            gap=2,
            landing_width=5,
            delver_height=dh,
            strip_width=4,
        )
        self.assertIsNotNone(result)
        self.assertTrue(grid.short_jump_ceilings)
        self.assertTrue(grid.pit_columns)

        sketch = finalize_sketch_dict(
            grid,
            name="short_jump",
            start_seg=start,
            end_seg=result.segment,
            short_jump_ceiling_min_air_tiles=min_air,
            ceiling_spike_odds=0.0,
            wall_spike_odds=0.0,
        )
        cells = sketch["cells"]
        height = len(cells)
        width = len(cells[0])

        def has(x, y, label):
            if not (0 <= x < width and 0 <= y < height):
                return False
            c = cells[y][x]
            return bool(c) and label in (c if isinstance(c, list) else [c])

        ceiling_spikes = []
        for y in range(height):
            for x in range(width):
                if has(x, y, "spike_trap") and has(x, y - 1, "platform"):
                    ceiling_spikes.append((x, y))
        self.assertTrue(ceiling_spikes, "Expected hanging ceiling spikes")

        lip_clearances: list[int] = []
        for sx, sy in ceiling_spikes:
            self.assertTrue(has(sx, sy - 1, "platform"))
            self.assertFalse(has(sx, sy + 1, "platform"))
            air_run = 0
            y = sy + 1
            while y < height - 1 and not has(sx, y, "platform") and not has(
                sx, y, "spike_trap"
            ):
                air_run += 1
                y += 1
            # Lip columns stop at the walking floor after exactly min_air cells;
            # gap columns continue into the pit (longer air run).
            self.assertGreaterEqual(air_run, min_air)
            if air_run == min_air:
                lip_clearances.append(air_run)
            # Full jump from the lip floor still reaches the spike row.
            floor_if_lip = sy + min_air + 1
            apex_y = floor_if_lip - dh - 4  # JH ≈ 4
            self.assertLessEqual(apex_y, sy)
        self.assertTrue(
            lip_clearances,
            "Expected at least one lip column with exact min_air clearance",
        )

    def test_short_jump_ceiling_disabled_without_phase_flag(self):
        gen = ProceduralPlatformingGenerator(
            seed=0,
            phase=PhaseConstraints(
                name="no_sj",
                allow_pits=True,
                allow_floor_height_shifts=True,
                allow_short_jump_ceilings=False,
            ),
        )
        self.assertFalse(gen.phase.allow_short_jump_ceilings)
        from level.procedural._sketch_grid import SketchGrid
        from level.procedural._structures import PathHead, paint_floor_run

        grid = SketchGrid()
        start = paint_floor_run(grid, x0=0, x1=8, floor_y=12, clearance_h=3)
        head = PathHead(1, start, None)
        self.assertIsNone(gen._try_short_jump_ceiling(grid, head))

    def test_span_clearance_is_takeoff_anchored(self):
        from level.procedural._clearance import ClearancePainter, span_ceiling_y
        from level.procedural._sketch_grid import CellKind, SketchGrid

        grid = SketchGrid()
        # Higher takeoff at y=10 [0,4), lower landing at y=14 [8,12).
        for x in range(0, 4):
            grid.paint_platform(x, 10)
        for x in range(8, 12):
            grid.paint_platform(x, 14)
        span_h = 7  # JH+DH style
        floor_h = 3
        ClearancePainter(grid).paint_span(
            takeoff_x0=0,
            takeoff_x1=4,
            takeoff_y=10,
            land_x0=8,
            land_x1=12,
            land_y=14,
            height=span_h,
            floor_clearance_h=floor_h,
            landing_edge_overlap=1,
            requires_jump=True,
        )
        ceiling = span_ceiling_y(takeoff_y=10, span_height=span_h)
        # Gap keeps the takeoff vault open.
        self.assertEqual(grid.get(6, ceiling), CellKind.CLEARANCE)
        # Landing stays ambient (no post-edge vault).
        self.assertNotEqual(grid.get(9, ceiling), CellKind.CLEARANCE)
        self.assertEqual(grid.get(9, 14 - floor_h), CellKind.CLEARANCE)
        # Farther above ambient on landing must not be forced empty by the vault.
        self.assertNotEqual(grid.get(11, ceiling), CellKind.CLEARANCE)

    def test_climb_raises_landing_lip_only(self):
        from level.procedural._clearance import paint_span_clearance, span_ceiling_y
        from level.procedural._sketch_grid import CellKind, SketchGrid

        grid = SketchGrid()
        # Lower takeoff y=14 [0,4), higher landing y=10 [4,10).
        for x in range(0, 4):
            grid.paint_platform(x, 14)
        for x in range(4, 10):
            grid.paint_platform(x, 10)
        span_h = 10
        floor_h = 3
        paint_span_clearance(
            grid,
            takeoff_x0=3,
            takeoff_x1=4,
            takeoff_y=14,
            land_x0=4,
            land_x1=10,
            land_y=10,
            height=span_h,
            floor_clearance_h=floor_h,
            landing_edge_overlap=1,
            requires_jump=True,
        )
        ceiling = span_ceiling_y(takeoff_y=14, span_height=span_h)
        # Lip (x=4) meets takeoff ceiling; far landing (x=9) stays ambient.
        self.assertEqual(grid.get(4, ceiling), CellKind.CLEARANCE)
        self.assertNotEqual(grid.get(9, ceiling), CellKind.CLEARANCE)
        self.assertEqual(grid.get(9, 10 - floor_h), CellKind.CLEARANCE)

    def test_contiguous_drop_skips_jump_vault(self):
        from level.procedural._clearance import paint_span_clearance, span_ceiling_y
        from level.procedural._sketch_grid import CellKind, SketchGrid

        grid = SketchGrid()
        for x in range(0, 4):
            grid.paint_platform(x, 10)
        for x in range(4, 8):
            grid.paint_platform(x, 14)
        floor_h = 3
        paint_span_clearance(
            grid,
            takeoff_x0=3,
            takeoff_x1=4,
            takeoff_y=10,
            land_x0=4,
            land_x1=8,
            land_y=14,
            height=7,
            floor_clearance_h=floor_h,
            requires_jump=False,
        )
        ceiling = span_ceiling_y(takeoff_y=10, span_height=7)
        self.assertNotEqual(grid.get(3, ceiling), CellKind.CLEARANCE)
        self.assertEqual(grid.get(3, 10 - floor_h), CellKind.CLEARANCE)
        self.assertEqual(grid.get(5, 14 - floor_h), CellKind.CLEARANCE)

    def test_clearance_height_continuity_respects_max_step(self):
        from level.procedural._clearance import ClearanceHeightState
        from level.config import procedural_config
        import random

        rng = random.Random(0)
        state = ClearanceHeightState.from_config(
            delver_height=3, cfg=procedural_config, rng=rng
        )
        prev = state.current
        for _ in range(40):
            nxt = state.sample_next(rng)
            self.assertLessEqual(abs(nxt - prev), state.max_step)
            self.assertGreaterEqual(nxt, state.min_h)
            self.assertLessEqual(nxt, state.max_h)
            prev = nxt

    def test_multiple_random_seeds_produce_valid_sketches(self):
        limits = compute_platforming_limits()
        for seed in range(10):
            gen = ProceduralPlatformingGenerator(seed=seed, limits=limits)
            sketch_dict = gen.generate_sketch_dict(f"seed_test_{seed}")
            parsed = parse_level_sketch(sketch_dict)
            self.assertEqual(parsed.name, f"seed_test_{seed}")
            self.assertGreaterEqual(parsed.width, 6)
            self.assertGreaterEqual(parsed.height, 6)

            delvers = goals = platforms = 0
            for y, row in enumerate(parsed.cells):
                for x, cell in enumerate(row):
                    if "delver" in cell:
                        delvers += 1
                    if "goal" in cell:
                        goals += 1
                    if "platform" in cell:
                        platforms += 1

            self.assertEqual(delvers, 1, f"Seed {seed} must have exactly 1 Delver")
            self.assertEqual(goals, 1, f"Seed {seed} must have exactly 1 Goal")
            self.assertGreaterEqual(platforms, 10, f"Seed {seed} must have platforms")

            # Verify perimeter is solid
            for x in range(parsed.width):
                self.assertIn("platform", parsed.cells[0][x])
                self.assertIn("platform", parsed.cells[parsed.height - 1][x])
            for y in range(parsed.height):
                self.assertIn("platform", parsed.cells[y][0])
                self.assertIn("platform", parsed.cells[y][parsed.width - 1])

    def test_pit_gaps_have_spike_trap_floors(self):
        gen = ProceduralPlatformingGenerator(
            seed=5,
            phase=PhaseConstraints(
                name="same_height_pits",
                allow_pits=True,
                allow_floor_height_shifts=False,
                force_delta_h=0,
                min_path_steps=5,
                max_path_steps=8,
            ),
        )
        sketch = gen.generate_sketch("pit_spike_check")
        # Pits are no longer bottomless: each pit shaft ends in a spike row.
        spike_cells = [
            (x, y)
            for y, row in enumerate(sketch.cells)
            for x, cell in enumerate(row)
            if cell and "spike_trap" in cell
        ]
        self.assertTrue(
            spike_cells, "Finalized sketch must line pit floors with spike traps"
        )

    def test_climb_shift_keeps_area_under_landing_solid(self):
        from level.procedural._clearance import paint_span_clearance
        from level.procedural._sketch_grid import CellKind, SketchGrid

        grid = SketchGrid()
        # Lower takeoff y=10 [0,4), higher contiguous landing y=6 [4,10).
        for x in range(0, 4):
            grid.paint_platform(x, 10)
        for x in range(4, 10):
            grid.paint_platform(x, 6)
        paint_span_clearance(
            grid,
            takeoff_x0=2,
            takeoff_x1=4,
            takeoff_y=10,
            land_x0=4,
            land_x1=10,
            land_y=6,
            height=3,
            floor_clearance_h=3,
            landing_edge_overlap=1,
            requires_jump=False,
        )
        # Cells at or below the landing surface must not be cleared, otherwise
        # exterior fill leaves a hidden air pocket under the climb slab.
        for x in range(4, 10):
            for y in range(6, 11):
                self.assertNotEqual(
                    grid.get(x, y),
                    CellKind.CLEARANCE,
                    f"Cell (x={x}, y={y}) under the climb landing must stay solid",
                )

    def test_pit_span_has_spike_floor_at_sampled_depth(self):
        from level.procedural._finalize import finalize_sketch_dict
        from level.procedural._sketch_grid import SketchGrid
        from level.procedural._structures import PathHead, StructurePlacer

        grid = SketchGrid()
        placer = StructurePlacer(grid)
        start = placer.paint_floor_run(x0=0, x1=5, floor_y=10, clearance_h=3)
        self.assertIsNotNone(start)
        head = PathHead(1, start, None, clearance_h=3)
        landed = placer.pit(
            head,
            gap=4,
            delta_h=0,
            landing_width=4,
            clearance_h=3,
            span_clearance_h=7,
            span_edge_overlap=2,
        )
        self.assertIsNotNone(landed)
        result = finalize_sketch_dict(
            grid,
            name="pit_align",
            start_seg=start,
            end_seg=landed.segment,
            pad_tiles=2,
            top_margin_tiles=1,
            pit_depth_range=(3, 3),
            wall_spike_odds=0.0,
            ceiling_spike_odds=0.0,
        )
        cells = result["cells"]
        width, height = result["grid_size"]

        def cell_is(x: int, y: int, label: str) -> bool:
            cell = cells[y][x]
            return bool(cell) and label in cell

        # Sketch origin: min_x=0, pad=2 → local_x = sketch_x + 3.
        # Floor sketch y=10 → local row 11; gap columns sketch 5..8 → local 8..11.
        floor_row = 11
        self.assertTrue(all(cell_is(x, floor_row, "platform") for x in range(3, 8)))
        self.assertTrue(all(cell_is(x, floor_row, "platform") for x in range(12, 16)))
        self.assertFalse(any(cell_is(x, floor_row, "platform") for x in range(8, 12)))
        # Takeoff lip (local x=7) and landing edge (local x=12) stay solid below.
        for x in (7, 12):
            for y in range(floor_row + 1, height - 1):
                self.assertTrue(
                    cell_is(x, y, "platform"),
                    f"Edge column x={x} must be solid below the floor (y={y})",
                )
        # The four gap columns (local 8..11) are open air for 2 tiles below the
        # edge, then a full-width flat spike row at the sampled depth (3 tiles)
        # — extremity corner cells included (they point up with the row).
        for x in range(8, 12):
            for y in range(floor_row + 1, floor_row + 3):
                self.assertFalse(
                    cell_is(x, y, "platform"),
                    f"Gap column x={x} must stay open below the floor (y={y})",
                )
                self.assertFalse(cell_is(x, y, "spike_trap"))
            self.assertTrue(
                cell_is(x, floor_row + 3, "spike_trap"),
                f"Gap column x={x} must have a spike trap at the pit floor",
            )
            for y in range(floor_row + 4, height - 1):
                self.assertTrue(
                    cell_is(x, y, "platform"),
                    f"Gap column x={x} must be solid below the spike row (y={y})",
                )
        _ = width

    def test_no_floating_platform_tiles_across_seeds(self):
        # A platform tile with air directly above and below is a floating slab.
        # Unexpected slabs fail; registered over-reach floats are allowed.
        for seed in range(15):
            gen = ProceduralPlatformingGenerator(seed=seed)
            sketch = gen.generate_sketch(f"float_check_{seed}")
            allowed = _registered_float_local_cells(gen)
            cells = sketch.cells
            for y in range(1, sketch.height - 1):
                for x in range(1, sketch.width - 1):
                    cell = cells[y][x]
                    if not (cell and "platform" in cell):
                        continue
                    above = cells[y - 1][x]
                    below = cells[y + 1][x]
                    above_air = not above or "platform" not in above
                    below_air = not below or "platform" not in below
                    if above_air and below_air:
                        left = cells[y][x - 1]
                        right = cells[y][x + 1]
                        floor_run = (left and "platform" in left) or (
                            right and "platform" in right
                        )
                        if floor_run:
                            continue
                        self.assertIn(
                            (x, y),
                            allowed,
                            f"Floating platform tile at (x={x}, y={y}) in seed {seed}",
                        )

    def test_floor_height_shift_has_no_missing_edge_tip_tiles(self):
        # Test height shifts across 10 random seeds for hollow holes in platform surfaces
        for seed in range(10):
            gen = ProceduralPlatformingGenerator(
                seed=seed,
                phase=PhaseConstraints(
                    name="falls",
                    allow_pits=False,
                    allow_floor_height_shifts=True,
                    min_path_steps=6,
                    max_path_steps=10,
                ),
            )
            sketch = gen.generate_sketch(f"shift_check_{seed}")
            cells = sketch.cells
            for y in range(1, sketch.height - 2):
                for x in range(1, sketch.width - 2):
                    is_left_platform = "platform" in cells[y][x - 1]
                    is_current_empty = "platform" not in cells[y][x]
                    is_right_platform = "platform" in cells[y][x + 1]
                    is_below_platform = "platform" in cells[y + 1][x]

                    is_above_platform = "platform" in cells[y - 1][x]
                    if (
                        is_left_platform
                        and is_current_empty
                        and is_right_platform
                        and is_below_platform
                        and is_above_platform
                    ):
                        self.fail(
                            f"Found missing surface tile at (x={x}, y={y}) in seed {seed}"
                        )

    def test_fall_edges_have_unblocked_passage_clearance(self):
        # Verify that for a fall edge, full Delver height (3 tiles) above the takeoff surface
        # extends at least 2 columns past the edge into the drop zone.
        for seed in range(5):
            gen = ProceduralPlatformingGenerator(
                seed=seed,
                phase=PhaseConstraints(
                    name="falls",
                    allow_pits=False,
                    allow_floor_height_shifts=True,
                    min_path_steps=5,
                    max_path_steps=8,
                ),
            )
            sketch = gen.generate_sketch(f"passage_check_{seed}")
            cells = sketch.cells
            for y in range(1, sketch.height - 4):
                for x in range(1, sketch.width - 3):
                    # For a true fall edge, the landing platform sits at a lower row (y_land > y)
                    is_exposed_surface = (
                        "platform" in cells[y][x] and "platform" not in cells[y - 1][x]
                    )
                    if is_exposed_surface and "platform" not in cells[y][x + 1]:
                        has_lower_landing = any(
                            "platform" in cells[ly][x + 1] or "platform" in cells[ly][x + 2]
                            for ly in range(y + 1, sketch.height - 1)
                        )
                        has_higher_landing = any(
                            "platform" in cells[hy][x + 1] or "platform" in cells[hy][x + 2]
                            for hy in range(1, y)
                        )
                        if has_lower_landing and not has_higher_landing:
                            # The 2 columns after the edge must be open for at least 3 tiles ABOVE y (y-1, y-2, y-3)
                            for dx in (1, 2):
                                for dy in (1, 2, 3):
                                    air_cell = cells[y - dy][x + dx]
                                    self.assertNotIn(
                                        "platform",
                                        air_cell,
                                        f"Ceiling block at (x={x+dx}, y={y-dy}) blocks fall edge from (x={x}, y={y}) in seed {seed}",
                                    )

    def test_deep_drop_clearance_scales_with_drop_depth(self):
        from level.procedural._clearance import paint_span_clearance
        from level.procedural._sketch_grid import CellKind, SketchGrid

        grid = SketchGrid()
        for x in range(0, 4):
            grid.paint_platform(x, 10)
        for x in range(4, 10):
            grid.paint_platform(x, 14)  # 4-tile drop

        paint_span_clearance(
            grid,
            takeoff_x0=0,
            takeoff_x1=4,
            takeoff_y=10,
            land_x0=4,
            land_x1=10,
            land_y=14,
            height=3,
            floor_clearance_h=3,
            landing_edge_overlap=2,
            requires_jump=False,
        )
        # For a 4-tile drop, clearance up to takeoff ceiling (row 7 = 10-3) must span at least 4 columns into landing (x=4, 5, 6, 7)
        for x in range(4, 8):
            self.assertEqual(
                grid.get(x, 7),
                CellKind.CLEARANCE,
                f"Column {x} at ceiling row 7 should be CLEARANCE for deep drop",
            )



