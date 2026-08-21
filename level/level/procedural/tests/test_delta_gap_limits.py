"""TestDeltaGapLimits tests."""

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


class TestDeltaGapLimits(unittest.TestCase):
    def test_same_height_matches_recommended_max_gap(self):
        limits = compute_platforming_limits()
        self.assertEqual(
            max_gap_tiles_for_delta_height(0),
            limits.recommended_max_gap_tiles,
        )

    def test_climb_shrinks_or_equals_same_height_gap(self):
        same = max_gap_tiles_for_delta_height(0)
        climb = max_gap_tiles_for_delta_height(2)
        self.assertLessEqual(climb, same)

    def test_fall_can_widen_gap(self):
        same = max_gap_tiles_for_delta_height(0)
        fall = max_gap_tiles_for_delta_height(-3)
        self.assertGreaterEqual(fall, same)

    def test_unreachable_climb_returns_zero(self):
        jh = jump_height_tiles()
        self.assertEqual(max_gap_tiles_for_delta_height(jh + 5), 0)

    def test_delver_and_jump_height_helpers(self):
        limits = compute_platforming_limits()
        self.assertEqual(delver_height_tiles(), limits.delver_height_tiles)
        self.assertEqual(jump_height_tiles(), limits.recommended_max_rise_tiles)
        self.assertGreaterEqual(delver_height_tiles(), 1)



