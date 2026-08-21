"""TestFloatingPlatformPits tests."""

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


class TestFloatingPlatformPits(unittest.TestCase):
    def test_try_floating_platform_pit_over_reach_hops_and_spikes(self):
        from level.procedural._finalize import finalize_sketch_dict
        from level.procedural._sketch_grid import SketchGrid
        from level.procedural._structures import PathHead, StructurePlacer

        phys_max = max_gap_tiles_for_delta_height(0)
        hops = [5, 6]
        self.assertGreater(sum(hops), phys_max)
        self.assertTrue(all(h <= phys_max for h in hops))

        grid = SketchGrid()
        placer = StructurePlacer(grid)
        start = placer.paint_floor_run(x0=0, x1=5, floor_y=10, clearance_h=3)
        self.assertIsNotNone(start)
        head = PathHead(1, start, None, clearance_h=3)
        landed = placer.floating_platform_pit(
            head,
            hops=hops,
            float_widths=[3],
            landing_width=4,
            clearance_h=3,
            span_clearance_h=7,
            span_edge_overlap=2,
        )
        self.assertIsNotNone(landed)
        self.assertEqual(grid.floating_platforms, [(10, 13, 10)])
        self.assertEqual(sorted(grid.pit_columns), list(range(5, 19)))

        result = finalize_sketch_dict(
            grid,
            name="float_pit",
            start_seg=start,
            end_seg=landed.segment,
            pad_tiles=2,
            top_margin_tiles=1,
            pit_depth_range=(3, 3),
            wall_spike_odds=0.0,
            ceiling_spike_odds=0.0,
        )
        cells = result["cells"]
        to_local = _to_local_fn(grid, pad=2, top_margin_tiles=1)
        fx, fy = to_local(10, 10)
        self.assertIn("platform", cells[fy][fx])
        self.assertNotIn("platform", cells[fy - 1][fx] or "")
        # Open shaft under the slab (not a 1-tile notch over rock).
        for dy in (1, 2):
            below = cells[fy + dy][fx]
            self.assertTrue(
                not below or "platform" not in below,
                f"float should sit over pit air at dy={dy}, got {below!r}",
            )
        self.assertTrue(cells[fy + 3][fx] and "spike_trap" in cells[fy + 3][fx])

        pit_xs = list(range(5, 19))
        for x in pit_xs:
            lx, ly = to_local(x, 10)
            self.assertTrue(
                cells[ly + 3][lx] and "spike_trap" in cells[ly + 3][lx],
                f"unified pit column sketch x={x} should share the spike floor",
            )

    def test_phase_off_or_odds_zero_skips_over_reach_floats(self):
        cfg_odds = Config(
            {
                **procedural_config.as_dict(),
                "floating_platform_pit_odds": 1.0,
                "neighbor_pit_bridge_odds": 0.0,
            }
        )
        for seed in range(8):
            gen = ProceduralPlatformingGenerator(
                seed=seed,
                cfg=cfg_odds,
                phase=PhaseConstraints(
                    name="same_height_pits",
                    allow_pits=True,
                    allow_floor_height_shifts=False,
                    allow_floating_platform_pits=False,
                    force_delta_h=0,
                    min_path_steps=4,
                    max_path_steps=8,
                    pit_weight=6.0,
                ),
            )
            gen.generate_sketch(f"no_float_phase_{seed}")
            self.assertFalse(gen.last_grid.floating_platforms)

        cfg_zero = Config(
            {
                **procedural_config.as_dict(),
                "floating_platform_pit_odds": 0.0,
                "neighbor_pit_bridge_odds": 0.0,
            }
        )
        for seed in range(8):
            gen = ProceduralPlatformingGenerator(
                seed=seed,
                cfg=cfg_zero,
                phase=PhaseConstraints(
                    name="floating_platforms",
                    allow_pits=True,
                    allow_floor_height_shifts=False,
                    allow_floating_platform_pits=True,
                    force_delta_h=0,
                    min_path_steps=4,
                    max_path_steps=8,
                    pit_weight=6.0,
                ),
            )
            gen.generate_sketch(f"no_float_odds_{seed}")
            self.assertFalse(gen.last_grid.floating_platforms)

    def test_generator_places_over_reach_floating_pits(self):
        phys_max = max_gap_tiles_for_delta_height(0)
        cfg = Config(
            {
                **procedural_config.as_dict(),
                "floating_platform_pit_odds": 1.0,
                "neighbor_pit_bridge_odds": 0.0,
                "delay_ledge_odds": 0.0,
                "short_jump_ceiling_odds": 0.0,
                "ceiling_spike_trap_odds": 0.0,
                "floating_pit_max_empty_tiles": 12,
                "min_path_steps": 2,
                "max_path_steps": 4,
            }
        )
        found = False
        for seed in range(24):
            gen = ProceduralPlatformingGenerator(
                seed=seed,
                cfg=cfg,
                phase=PhaseConstraints(
                    name="floating_platforms",
                    allow_pits=True,
                    allow_floor_height_shifts=False,
                    allow_floating_platform_pits=True,
                    force_delta_h=0,
                    min_path_steps=2,
                    max_path_steps=4,
                    continue_weight=1.0,
                    pit_weight=8.0,
                    floor_height_shift_weight=0.0,
                ),
            )
            try:
                sketch = gen.generate_sketch(f"float_gen_{seed}")
            except ValueError:
                continue
            grid = gen.last_grid
            if not grid.floating_platforms:
                continue
            found = True
            self.assertGreater(len(grid.pit_columns), phys_max)
            floor_ys = {fy for _x0, _x1, fy in grid.floating_platforms}
            floor_platforms = {
                fy: sorted(x for x, y in grid.platform_cells() if y == fy)
                for fy in floor_ys
            }
            for fy, xs in floor_platforms.items():
                for a, b in zip(xs, xs[1:]):
                    gap = b - a - 1
                    if gap < 1:
                        continue
                    if not any(x in grid.pit_columns for x in range(a + 1, b)):
                        continue
                    self.assertLessEqual(
                        gap,
                        phys_max,
                        f"floor-row hop ({a},{b}) at y={fy} exceeds physics max",
                    )
            allowed = _registered_float_local_cells(gen)
            self.assertTrue(allowed)
            for lx, ly in allowed:
                cell = sketch.cells[ly][lx]
                self.assertTrue(cell and "platform" in cell)
                above = sketch.cells[ly - 1][lx]
                below = sketch.cells[ly + 1][lx]
                self.assertTrue(not above or "platform" not in above)
                self.assertTrue(not below or "platform" not in below)
            break
        self.assertTrue(found, "expected a floated over-reach pit within 24 seeds")



