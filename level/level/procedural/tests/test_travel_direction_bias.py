"""TestTravelDirectionBias tests."""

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


class TestTravelDirectionBias(unittest.TestCase):
    """ltr_direction_bias in [-1, 1]: +1 forces LTR, -1 forces RTL, 0 is 50/50."""

    @staticmethod
    def _cfg_with_bias(bias: float) -> Config:
        return Config(
            {
                **procedural_config.as_dict(),
                "ltr_direction_bias": bias,
                "turn_weight": 0.0,
                "switchback_weight": 0.0,
                "post_climb_turn_odds": 0.0,
                "post_drop_turn_odds": 0.0,
            }
        )

    @staticmethod
    def _actor_column(sketch, label: str) -> int:
        for row in sketch.cells:
            for x, cell in enumerate(row):
                if cell and label in cell:
                    return x
        raise AssertionError(f"No '{label}' cell found in sketch")

    def test_bias_extremes_force_orientation(self):
        for bias, expect_ltr in ((1.0, True), (-1.0, False)):
            cfg = self._cfg_with_bias(bias)
            for seed in range(8):
                gen = ProceduralPlatformingGenerator(seed=seed, cfg=cfg)
                sketch = gen.generate_sketch(f"bias_{bias}_{seed}")
                delver_x = self._actor_column(sketch, "delver")
                goal_x = self._actor_column(sketch, "goal")
                if expect_ltr:
                    self.assertLess(
                        delver_x, goal_x, f"seed {seed} must run left-to-right"
                    )
                else:
                    self.assertGreater(
                        delver_x, goal_x, f"seed {seed} must run right-to-left"
                    )

    def test_bias_zero_yields_both_orientations(self):
        cfg = self._cfg_with_bias(0.0)
        orientations: set[bool] = set()
        for seed in range(20):
            gen = ProceduralPlatformingGenerator(seed=seed, cfg=cfg)
            sketch = gen.generate_sketch(f"bias0_{seed}")
            delver_x = self._actor_column(sketch, "delver")
            goal_x = self._actor_column(sketch, "goal")
            orientations.add(delver_x < goal_x)
        self.assertEqual(orientations, {True, False})

    def test_rtl_levels_satisfy_layout_invariants(self):
        cfg = self._cfg_with_bias(-1.0)
        for seed in range(15):
            gen = ProceduralPlatformingGenerator(seed=seed, cfg=cfg)
            sketch = gen.generate_sketch(f"rtl_check_{seed}")
            cells = sketch.cells

            delvers = goals = 0
            for row in cells:
                for cell in row:
                    if cell and "delver" in cell:
                        delvers += 1
                    if cell and "goal" in cell:
                        goals += 1
            self.assertEqual(delvers, 1, f"seed {seed}")
            self.assertEqual(goals, 1, f"seed {seed}")

            for x in range(sketch.width):
                self.assertIn("platform", cells[0][x])
                self.assertIn("platform", cells[sketch.height - 1][x])
            for y in range(sketch.height):
                self.assertIn("platform", cells[y][0])
                self.assertIn("platform", cells[y][sketch.width - 1])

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
                        self.assertFalse(
                            True,
                            f"Floating platform tile at (x={x}, y={y}) in RTL seed {seed}",
                        )



