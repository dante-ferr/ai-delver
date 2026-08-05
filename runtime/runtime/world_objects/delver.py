from enum import Enum
from typing import Optional, TYPE_CHECKING

import pyglet
from pyglet_dragonbones.skeleton import Skeleton

from .skeletal_entity import SkeletalEntity, LocomotionState
from .delver_cloak import DelverCloak, build_platform_aabbs
from runtime.config import ASSETS_PATH
from runtime.utils import vector_to_angle

if TYPE_CHECKING:
    from runtime.runtime import Runtime
    from .delver_cloak import SolidAabb


class DelverLocomotionState(str, Enum):
    """Extended locomotion states specific to the Delver character."""
    JUMP = "JUMP"


class Delver(SkeletalEntity):
    """
    The player character for the visual (Pyglet) client.

    Physics are driven entirely by the Rust engine exposed through `runtime.physics_engine`.
    This class is responsible for:
      - Buffering pending input (`pending_run`, `pending_jump` hold across the frame)
      - Driving DragonBones skeleton animation from physics state
      - Air-tilt visual effect
      - Visual-only cloak sway (does not affect the physics AABB)
    """

    AIR_TILT_ANGLE = 20.0
    MAX_SPEED = (500.0, 1000.0)
    AIRBORNE_STATES: tuple = (
        LocomotionState.GO_UP,
        LocomotionState.FALL,
        DelverLocomotionState.JUMP,
    )

    def __init__(self, runtime: "Runtime", render: bool = True):
        self._physics_engine = runtime.physics_engine
        base_object = self._physics_engine.get_delver()
        skeleton = self._build_skeleton(render) if render else None
        super().__init__(runtime, skeleton=skeleton, base_object=base_object)

        self._spawn_based_id = "delver"
        self.pending_run: float = 0.0
        self.pending_jump: bool = False
        # Carried across update → physics.step → sync_locomotion_from_physics.
        self._locomotion_is_moving: bool = False
        # State-sync replay writes poses here; live play keeps reading physics.
        self._replay_position: tuple[float, float] | None = None
        self._cloak: DelverCloak | None = (
            DelverCloak(skeleton) if skeleton is not None and render else None
        )
        self._platform_aabbs: list["SolidAabb"] | None = None
        if self._cloak is not None:
            self._cloak.set_solids(self._get_platform_aabbs())

    def _build_skeleton(self, render: bool) -> Optional[Skeleton]:
        # Cloth cloak mesh uses groups -2/-1; body parts start at 0.
        groups = (
            {
                "cloak": pyglet.graphics.Group(0),
                "back_foot": pyglet.graphics.Group(1),
                "front_foot": pyglet.graphics.Group(2),
                "back_hand": pyglet.graphics.Group(3),
                "torso": pyglet.graphics.Group(4),
                "front_hand": pyglet.graphics.Group(5),
                "head": pyglet.graphics.Group(6),
                "feather": pyglet.graphics.Group(7),
            }
            if render
            else None
        )
        skeleton = Skeleton(
            str(ASSETS_PATH / "img/sprites/delver"), groups=groups, render=render
        )
        for bone in skeleton.bones.values():
            bone.transform.smoothing_enabled["scale"] = False

        return skeleton

    def _state(self):
        self.base_object = self._physics_engine.get_delver()
        return self.base_object

    @property
    def position(self) -> tuple[float, float]:
        if self.in_replay and self._replay_position is not None:
            return self._replay_position
        s = self._state()
        return (s.x, s.y)

    @position.setter
    def position(self, value: tuple[float, float]):
        """Used by state-sync replay snapshots; ignored during live physics play."""
        self._replay_position = (float(value[0]), float(value[1]))
        if self.skeleton:
            self.skeleton.position = (
                self._replay_position[0],
                self._replay_position[1] - 3.0,
            )

    @property
    def velocity(self) -> tuple[float, float]:
        s = self._state()
        return (s.vx, s.vy)

    @property
    def is_on_ground(self) -> bool:
        return self._state().is_on_ground

    def resolve_locomotion_state(self, value: str):
        if value == DelverLocomotionState.JUMP.value:
            return DelverLocomotionState.JUMP
        return super().resolve_locomotion_state(value)

    def check_collision(self, other) -> bool:
        return self._state().is_victory

    def run(self, dt: float, direction: int):
        self.pending_run = float(direction)
        self.is_moving_intentionally = True
        if self.skeleton:
            self.move_angle = vector_to_angle((direction, 0))
            self.apply_move_visuals()

    def jump(self, dt: float, just_pressed: bool = True):
        """Hold Jump while Space is down; animation starts only on the press edge."""
        self.pending_jump = True
        if just_pressed:
            self.locomotion_state = DelverLocomotionState.JUMP
            self.play_locomotion_animation()

    def update(self, dt: float):
        if self.in_replay:
            if self.skeleton:
                if self._replay_position is not None:
                    self.skeleton.position = (
                        self._replay_position[0],
                        self._replay_position[1] - 3.0,
                    )
                self.skeleton.update(dt)
                self._update_cloak(dt)
            return

        self._physics_engine.set_entity_actions("delver", self.pending_run, self.pending_jump)
        self.pending_run = 0.0
        self.pending_jump = False

        s = self._state()

        if s.is_dead:
            # Skeleton freezes / client may replace the corpse; the cloak
            # unpins and keeps simulating so it can fall onto the floor.
            if self._cloak is not None:
                self._cloak.detach()
                self._update_cloak(dt)
            return

        # Skeleton advance happens here; pose + locomotion sync after physics.step
        # so takeoff velocity is visible before JUMP can be cleared.
        if self.skeleton:
            self.skeleton.position = (s.x, s.y - 3.0)
            self.skeleton.update(dt)
            self._update_cloak(dt)

        self._locomotion_is_moving = self.is_moving_intentionally
        self.is_moving_intentionally = False

    def _get_platform_aabbs(self) -> list["SolidAabb"]:
        if self._platform_aabbs is None:
            self._platform_aabbs = build_platform_aabbs(self.runtime.level)
        return self._platform_aabbs

    def _update_cloak(self, dt: float) -> None:
        if self._cloak is None:
            return
        self._cloak.update(dt, self.velocity)

    def sync_locomotion_from_physics(self, dt: float):
        """Apply locomotion from post-step physics. Call after physics_engine.step."""
        if self.in_replay:
            return
        s = self._state()
        if s.is_dead:
            return
        if self.skeleton:
            self.skeleton.position = (s.x, s.y - 3.0)
        self._update_locomotion(s, self._locomotion_is_moving, dt)

    def draw(self, dt: float):
        # Cloth first so every body-part sprite paints over it.
        if self._cloak is not None:
            self._cloak.draw()
        if self.skeleton:
            self.skeleton.draw(dt)

    def _update_locomotion(self, state, is_moving: bool, dt: float):
        self.update_locomotion_state(
            is_on_ground=state.is_on_ground,
            vy=state.vy,
            is_moving=is_moving,
            dt=dt,
        )

        if self.skeleton:
            self._update_tilt(state, is_moving)

    def _holds_locomotion_state(self, is_on_ground: bool, vy: float) -> bool:
        # Hold JUMP through the whole ascent (set by jump() on the prior frame).
        return self.locomotion_state == DelverLocomotionState.JUMP and vy > 0

    def _update_tilt(self, state, is_moving: bool):
        is_airborne = self.locomotion_state in self.AIRBORNE_STATES
        if is_airborne and is_moving:
            self.target_angle = (
                self.AIR_TILT_ANGLE if self.scale[0] > 0 else -self.AIR_TILT_ANGLE
            )
        else:
            self.target_angle = 0.0

    def play_locomotion_animation(self):
        if self.locomotion_state == DelverLocomotionState.JUMP:
            self.run_animation("jump", on_end=self._on_jump_finish)
        else:
            super().play_locomotion_animation()

    def _on_jump_finish(self):
        # Replay locomotion is owned by trajectory snapshots; live physics pose
        # is stale/wrong while replaying and must not override them.
        if self.in_replay:
            return
        if self.locomotion_state == DelverLocomotionState.JUMP:
            s = self._state()
            if s.vy <= 0:
                self.locomotion_state = LocomotionState.FALL
