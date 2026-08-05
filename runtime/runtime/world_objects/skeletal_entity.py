from enum import Enum
from typing import TYPE_CHECKING, Literal, Callable, Optional, Any

from ._locomotion_config import load_locomotion_config
from .world_object import WorldObject

if TYPE_CHECKING:
    from pyglet_dragonbones.skeleton import Skeleton

_LOCOMOTION_CONFIG = load_locomotion_config()


class LocomotionState(str, Enum):
    IDLE = "IDLE"
    RUN = "RUN"
    GO_UP = "GO_UP"
    FALL = "FALL"
    LAND = "LAND"


class SkeletalEntity(WorldObject):
    """
    A world object that carries an optional DragonBones skeleton for visual animation.

    Physics are provided externally (e.g. by the Rust engine). This class only
    manages locomotion-state transitions and delegates them to skeleton animations.
    """

    AIRBORNE_STATES: tuple = (LocomotionState.GO_UP, LocomotionState.FALL)

    HOVER_VY_DEAD_BAND = float(_LOCOMOTION_CONFIG["hover_vy_dead_band"])
    GROUND_STATE_DEBOUNCE = float(_LOCOMOTION_CONFIG["ground_state_debounce"])
    LAND_ANIMATION_REQUIRED_FALLING_SPEED = float(
        _LOCOMOTION_CONFIG["land_animation_min_falling_speed"]
    )

    def __init__(
        self,
        runtime,
        skeleton: Optional["Skeleton"] = None,
        base_object: Any = None,
    ):
        super().__init__(runtime, base_object=base_object)
        self.skeleton = skeleton
        self._locomotion_state = LocomotionState.IDLE
        self.previous_on_air_vy: float = 0.0
        self.is_moving_intentionally: bool = False
        self.move_angle: float | None = None

        # Debounced view of the engine's grounded flag (animation use only).
        self._raw_is_on_ground: bool = True
        self._raw_ground_hold: float = 0.0
        self._stable_is_on_ground: bool = True

    @property
    def locomotion_state(self) -> LocomotionState:
        return self._locomotion_state

    @locomotion_state.setter
    def locomotion_state(self, value: LocomotionState):
        if self._locomotion_state != value:
            self._locomotion_state = value
            if self.skeleton:
                self.play_locomotion_animation()

    def update_locomotion_state(
        self, is_on_ground: bool, vy: float, is_moving: bool, dt: float
    ):
        """
        Derive the next locomotion state from physics state.
        Call this from your concrete subclass's `update()` method.
        """
        self.is_moving = is_moving
        grounded = self._debounce_ground(is_on_ground, dt)

        if self._holds_locomotion_state(grounded, vy):
            return

        new_state = self._locomotion_state

        if grounded:
            if self._locomotion_state in (LocomotionState.GO_UP, LocomotionState.FALL):
                if (
                    self.previous_on_air_vy <= self.LAND_ANIMATION_REQUIRED_FALLING_SPEED
                    and self.skeleton
                ):
                    new_state = LocomotionState.LAND
                    self.previous_on_air_vy = 0.0
                else:
                    new_state = LocomotionState.RUN if is_moving else LocomotionState.IDLE
            elif self._locomotion_state == LocomotionState.LAND:
                pass  # wait for land animation to finish
            else:
                new_state = LocomotionState.RUN if is_moving else LocomotionState.IDLE
        else:
            if abs(vy) > 1.0:
                self.previous_on_air_vy = vy
            new_state = self._airborne_locomotion_state(vy, is_moving)

        self.locomotion_state = new_state

    def _holds_locomotion_state(self, is_on_ground: bool, vy: float) -> bool:
        """Hook for subclasses that own the state for a while (e.g. a jump)."""
        return False

    def _debounce_ground(self, is_on_ground: bool, dt: float) -> bool:
        """Follow the engine's grounded flag only once it holds a new value.

        Touchdown at high speed can report a single grounded frame before the
        solver pushes the body out again; animations must not react to it.
        """
        if is_on_ground != self._raw_is_on_ground:
            self._raw_is_on_ground = is_on_ground
            self._raw_ground_hold = dt
        else:
            self._raw_ground_hold += dt

        if (
            is_on_ground != self._stable_is_on_ground
            and self._raw_ground_hold >= self.GROUND_STATE_DEBOUNCE
        ):
            self._stable_is_on_ground = is_on_ground

        return self._stable_is_on_ground

    def _airborne_locomotion_state(self, vy: float, is_moving: bool) -> LocomotionState:
        """Pick a state for an airborne entity, ignoring near-zero vy noise.

        The ground raycasts are inset from the body edges, so an entity resting
        on a ledge lip reads as airborne while standing perfectly still. Inside
        the dead band the current pose is kept, so ground poses stay put instead
        of thrashing between fall and go_up on vy's sign.
        """
        if vy > self.HOVER_VY_DEAD_BAND:
            return LocomotionState.GO_UP
        if vy < -self.HOVER_VY_DEAD_BAND:
            return LocomotionState.FALL
        if (
            self._locomotion_state in self.AIRBORNE_STATES
            or self._locomotion_state == LocomotionState.LAND
        ):
            return self._locomotion_state
        return LocomotionState.RUN if is_moving else LocomotionState.IDLE

    def play_locomotion_animation(self):
        mapping = {
            LocomotionState.IDLE: "idle",
            LocomotionState.RUN: "run",
            LocomotionState.GO_UP: "go_up",
            LocomotionState.FALL: "fall",
        }
        if self._locomotion_state == LocomotionState.LAND:
            self.run_animation("land", on_end=self._on_land_finish)
        elif self._locomotion_state in mapping:
            self.run_animation(mapping[self._locomotion_state])

    def resolve_locomotion_state(self, value: str) -> LocomotionState:
        """Map a serialized locomotion label back to an enum member."""
        try:
            return LocomotionState(value)
        except ValueError:
            return LocomotionState.IDLE

    def _on_land_finish(self):
        if self._locomotion_state == LocomotionState.LAND:
            moving = getattr(self, "is_moving", False) or self.is_moving_intentionally
            self.locomotion_state = LocomotionState.RUN if moving else LocomotionState.IDLE

    def run_animation(
        self,
        animation_name: str | None,
        starting_frame: int = 0,
        speed: float = 1,
        on_end: "Literal['_loop'] | Callable" = "_loop",
    ):
        """Run a named animation on the attached skeleton (no-op if no skeleton)."""
        if self.skeleton:
            self.skeleton.run_animation(animation_name, starting_frame, speed, on_end)

    def apply_move_visuals(self):
        """Flip the skeleton based on horizontal move direction."""
        if self.move_angle is None or not self.skeleton:
            return
        if self.move_angle > 270 or self.move_angle < 90:
            self.scale = (1, 1)
        elif 90 < self.move_angle < 270:
            self.scale = (-1, 1)

    @property
    def angle(self) -> float:
        return self.skeleton.angle if self.skeleton else 0.0

    @angle.setter
    def angle(self, value: float):
        if self.skeleton:
            self.skeleton.angle = value

    @property
    def scale(self) -> tuple[float, float]:
        return self.skeleton.scale if self.skeleton else (1.0, 1.0)

    @scale.setter
    def scale(self, value: tuple[float, float]):
        if self.skeleton:
            self.skeleton.scale = value

    @property
    def target_angle(self) -> float | None:
        return self.skeleton.target_angle if self.skeleton else None

    @target_angle.setter
    def target_angle(self, value: float):
        if self.skeleton:
            self.skeleton.target_angle = value

    def cleanup(self):
        if hasattr(self, "skeleton") and self.skeleton:
            del self.skeleton.batch
            del self.skeleton
