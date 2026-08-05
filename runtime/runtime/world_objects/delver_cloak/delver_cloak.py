"""Visual-only Verlet cloth cloak for the Delver.

Pinned along a shallow ∩ collar on the cloak bone (torso-top). Soft horizontal
links and stretch-only columns let the fabric gather and fold naturally.
Hang is world-down so torso lean does not swing the cape from the head.
On death the collar unpins and the cloth keeps simulating until it settles.
Rasterized with black outline, fill, corner AA, and physics-driven fold shades.
Never touches the gameplay AABB.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from runtime.config import GRAVITY

from ._collision import CloakCollision
from ._config import load_cloak_config
from ._raster import CloakRaster
from ._sim import CloakSim
from ._solids import SolidAabb, nearby_solids

if TYPE_CHECKING:
    from pyglet_dragonbones.skeleton import Skeleton


class DelverCloak:
    """Pinned cloth facade — delegates sim, collision, and raster work."""

    def __init__(self, skeleton: "Skeleton"):
        cfg = load_cloak_config()
        self._skeleton = skeleton
        self._cols = int(cfg["cols"])
        self._rows = int(cfg["rows"])
        self._col_spacing = float(cfg["col_spacing"])
        self._row_spacing = float(cfg["row_spacing"])
        self._width = self._col_spacing * max(1, self._cols - 1)
        self._height = self._row_spacing * max(1, self._rows - 1)
        self._collar_arch = float(cfg["collar_arch"])
        self._collar_bind_y = float(cfg["collar_bind_offset_y"])
        self._iterations = int(cfg["constraint_iterations"])
        self._horizontal_stiffness = float(cfg["horizontal_stiffness"])
        self._bend_scale = float(cfg["bend_iterations_scale"])
        self._solid_iterations = int(cfg["solid_collision_iterations"])
        self._collision_radius = float(cfg["collision_radius"])
        self._gravity = float(GRAVITY) * float(cfg["gravity_scale"])
        self._velocity_drag = float(cfg["velocity_drag"])
        self._detached_gravity = float(GRAVITY) * float(cfg["detached_gravity_scale"])
        self._detached_drag = float(cfg["detached_velocity_drag"])
        self._detached_stiffness = float(cfg["detached_stiffness"])
        self._detached_min_scale = float(cfg["detached_min_column_scale"])
        self._inertia = float(cfg["inertia"])
        self._stream_drag = float(cfg["stream_drag"])
        self._stream_center = float(cfg["stream_center_scale"])
        self._wind_fold_accel = float(cfg["wind_fold_accel"])
        self._wind_fold_hz = float(cfg["wind_fold_hz"])
        self._wind_fold_phase = float(cfg["wind_fold_phase"])
        self._wind_fold_row_phase = float(cfg["wind_fold_row_phase"])
        self._wind_edge_dampen = float(cfg["wind_edge_dampen"])
        self._flutter_accel = float(cfg["flutter_accel"])
        self._flutter_hz = float(cfg["flutter_hz"])
        self._max_step = float(cfg["max_step"])
        self._reset_jump = float(cfg["reset_jump"])
        self._bulk_inflate = int(cfg["bulk_inflate"])
        self._shade_compress_gain = float(cfg["shade_compress_gain"])
        self._shade_curvature_gain = float(cfg["shade_curvature_gain"])
        self._shade_threshold = float(cfg["shade_threshold"])
        self._fill = tuple(int(c) for c in cfg["fill_color"])
        self._aa = tuple(int(c) for c in cfg["aa_color"])
        self._outline = tuple(int(c) for c in cfg["outline_color"])

        self._n = self._cols * self._rows
        self._pos = [(0.0, 0.0)] * self._n
        self._prev = [(0.0, 0.0)] * self._n
        self._active = [True] * self._n
        self._pin_index = [self._idx(c, 0) for c in range(self._cols)]
        self._pinned = [False] * self._n
        for i in self._pin_index:
            self._pinned[i] = True
        self._attached = True

        self._sim = CloakSim(self)
        self._collision = CloakCollision(self)
        self._raster = CloakRaster(self)

        self._bend = self._sim.build_bend_constraints()
        self._prev_velocity: tuple[float, float] | None = None
        self._prev_anchor: tuple[float, float] | None = None
        self._time = 0.0
        self._initialized = False
        self._solids: list[SolidAabb] = []

        self._sprite = None
        self._batch = None
        self._pixels_ready = False

        slot = (skeleton.slots or {}).get("cloak")
        if slot is not None:
            slot.sprite.visible = False
            slot.sprite.batch = None

    @property
    def attached(self) -> bool:
        return self._attached

    def set_solids(self, solids: list[SolidAabb]) -> None:
        """Solid platform AABBs in the same view space as the cloak."""
        self._solids = solids

    def detach(self) -> None:
        """Unpin from the torso so the cloth falls under its own Verlet sim."""
        if not self._attached:
            return
        self._attached = False
        self._pinned = [False] * self._n
        for i in self._pin_index:
            x, y = self._pos[i]
            self._prev[i] = (x, y + 0.15)

    def _idx(self, c: int, r: int) -> int:
        return r * self._cols + c

    def update(self, dt: float, velocity: tuple[float, float]) -> None:
        if dt <= 0.0:
            return
        self._raster.ensure_sprite()
        self._time += dt

        if not self._attached:
            self._update_detached(dt)
            return

        bone = self._skeleton.bones.get("cloak")
        if bone is None:
            return

        sim = self._sim
        pins = sim.pin_positions(bone)
        anchor = pins[self._cols // 2]

        if not self._initialized or self._prev_anchor is None:
            sim.seed(pins)
            self._prev_anchor = anchor
            self._prev_velocity = velocity
            self._collision.resolve()
            self._raster.upload()
            return

        jump = math.hypot(
            anchor[0] - self._prev_anchor[0], anchor[1] - self._prev_anchor[1]
        )
        if jump > self._reset_jump:
            sim.seed(pins)
            self._prev_anchor = anchor
            self._prev_velocity = velocity
            self._collision.resolve()
            self._raster.upload()
            return

        prev_vel = self._prev_velocity or velocity
        acc = (
            (velocity[0] - prev_vel[0]) / dt,
            (velocity[1] - prev_vel[1]) / dt,
        )
        self._prev_velocity = velocity
        self._prev_anchor = anchor

        for c, pin_i in enumerate(self._pin_index):
            self._pos[pin_i] = pins[c]
            self._prev[pin_i] = pins[c]

        nearby = nearby_solids(
            self._solids,
            pins[0][0],
            pins[-1][0],
            pins[self._cols // 2][1],
            self._width,
            self._height,
        )
        sim.integrate_attached(dt, velocity, acc)

        for _ in range(self._iterations):
            sim.satisfy_columns()
            sim.satisfy_rows()
            self._collision.resolve(nearby)
            sim.repin(pins)
        if self._bend_scale > 0.0:
            sim.satisfy_bend(self._bend, self._bend_scale)
            sim.repin(pins)
        for _ in range(self._solid_iterations):
            self._collision.resolve(nearby)
            sim.satisfy_columns()
            sim.repin(pins)

        self._raster.upload()

    def _update_detached(self, dt: float) -> None:
        if not self._initialized:
            return

        sim = self._sim
        sim.integrate_detached(dt)
        xs = [p[0] for p in self._pos]
        ys = [p[1] for p in self._pos]
        nearby = nearby_solids(
            self._solids,
            min(xs),
            max(xs),
            max(ys),
            self._width,
            self._height,
        )
        stiffness = self._detached_stiffness
        for _ in range(self._iterations + 2):
            sim.satisfy_columns_detached(stiffness)
            sim.satisfy_rows_soft(stiffness)
            self._collision.resolve(nearby)
        if self._bend_scale > 0.0:
            sim.satisfy_bend(self._bend, self._bend_scale * 0.5)
        for _ in range(self._solid_iterations):
            self._collision.resolve(nearby)
            sim.satisfy_columns_detached(stiffness)

        self._raster.upload()

    def draw(self) -> None:
        self._raster.ensure_sprite()
        if self._batch is not None:
            self._batch.draw()

    def reset(self) -> None:
        self._initialized = False
        self._prev_anchor = None
        self._prev_velocity = None
        self._time = 0.0
        self._attached = True
        self._pinned = [False] * self._n
        for i in self._pin_index:
            self._pinned[i] = True
