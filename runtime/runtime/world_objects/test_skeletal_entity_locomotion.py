"""Tests for animation-facing locomotion state transitions."""

from __future__ import annotations

import unittest

from runtime.world_objects.skeletal_entity import LocomotionState, SkeletalEntity

FRAME = 1.0 / 60.0


def _entity() -> SkeletalEntity:
    return SkeletalEntity(runtime=None)


def _step(entity: SkeletalEntity, is_on_ground: bool, vy: float, is_moving=False):
    entity.update_locomotion_state(
        is_on_ground=is_on_ground, vy=vy, is_moving=is_moving, dt=FRAME
    )
    return entity.locomotion_state


class TestLedgeLipHover(unittest.TestCase):
    """A body resting on a ledge lip reads as airborne with vy noise near zero."""

    def test_standing_on_a_ledge_lip_stays_idle(self):
        entity = _entity()
        states = {_step(entity, False, vy) for vy in (0.0, -0.0, 0.0004, -0.0004) * 10}
        self.assertEqual(states, {LocomotionState.IDLE})

    def test_running_off_a_ledge_lip_stays_running(self):
        entity = _entity()
        self.assertEqual(
            _step(entity, False, -0.0004, is_moving=True), LocomotionState.RUN
        )

    def test_real_fall_still_reaches_fall(self):
        entity = _entity()
        for vy in (-16.7, -33.3):
            state = _step(entity, False, vy)
        self.assertEqual(state, LocomotionState.FALL)

    def test_apex_of_a_rise_keeps_the_air_pose(self):
        entity = _entity()
        _step(entity, False, 300.0)
        self.assertEqual(_step(entity, False, 300.0), LocomotionState.GO_UP)
        self.assertEqual(_step(entity, False, 0.5), LocomotionState.GO_UP)
        self.assertEqual(_step(entity, False, -80.0), LocomotionState.FALL)


class TestGroundDebounce(unittest.TestCase):
    def test_single_grounded_frame_during_a_fall_is_ignored(self):
        entity = _entity()
        for _ in range(4):
            _step(entity, False, -400.0)
        self.assertEqual(_step(entity, True, -400.0), LocomotionState.FALL)
        self.assertEqual(_step(entity, False, -400.0), LocomotionState.FALL)

    def test_sustained_ground_contact_lands(self):
        entity = _entity()
        for _ in range(4):
            _step(entity, False, -400.0)
        _step(entity, True, 0.0)
        self.assertEqual(_step(entity, True, 0.0), LocomotionState.IDLE)


if __name__ == "__main__":
    unittest.main()
