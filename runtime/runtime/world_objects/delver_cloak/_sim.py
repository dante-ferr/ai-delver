"""Verlet integration, pins, and distance constraints for the cloak mesh."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .delver_cloak import DelverCloak


class CloakSim:
    """Owns cloth dynamics; reads/writes particle state on the owner cloak."""

    def __init__(self, cloak: "DelverCloak"):
        self._c = cloak

    def build_bend_constraints(self) -> list[tuple[int, int, float]]:
        c = self._c
        rest_x = c._col_spacing
        rest_y = c._row_spacing
        bend: list[tuple[int, int, float]] = []
        for r in range(c._rows):
            for col in range(c._cols):
                i = c._idx(col, r)
                if not c._active[i]:
                    continue
                if col + 2 < c._cols:
                    j = c._idx(col + 2, r)
                    if c._active[j]:
                        bend.append((i, j, rest_x * 2.0))
                if r + 2 < c._rows:
                    j = c._idx(col, r + 2)
                    if c._active[j]:
                        bend.append((i, j, rest_y * 2.0))
        return bend

    def hang_axes(self) -> tuple[tuple[float, float], tuple[float, float]]:
        facing = 1.0 if self._c._skeleton.scale[0] >= 0.0 else -1.0
        return (facing, 0.0), (0.0, -1.0)

    def collar_center(self, bone) -> tuple[float, float]:
        c = self._c
        torso = c._skeleton.bones.get("torso")
        if torso is None:
            return bone.position
        tx, ty = torso.position
        return (tx, ty + c._collar_bind_y)

    def column_hang_length(self, col: int) -> float:
        c = self._c
        t = col / max(1, c._cols - 1) - 0.5
        edge = abs(2.0 * t)
        arch = c._collar_arch * (1.0 - edge * edge)
        below_mid = c._collar_arch - arch
        return max(1.0, c._height - below_mid)

    def column_rest_y(self, col: int) -> float:
        return self.column_hang_length(col) / max(1, self._c._rows - 1)

    def pin_positions(self, bone) -> list[tuple[float, float]]:
        c = self._c
        cx, cy = self.collar_center(bone)
        (rx, ry), (dx, dy) = self.hang_axes()
        pins: list[tuple[float, float]] = []
        for col in range(c._cols):
            t = col / max(1, c._cols - 1) - 0.5
            edge = abs(2.0 * t)
            along = t * c._width
            arch = c._collar_arch * (1.0 - edge * edge)
            pins.append(
                (
                    cx + rx * along - dx * arch,
                    cy + ry * along - dy * arch,
                )
            )
        return pins

    def seed(self, pins: list[tuple[float, float]]) -> None:
        c = self._c
        _, (dx, dy) = self.hang_axes()
        for r in range(c._rows):
            for col in range(c._cols):
                i = c._idx(col, r)
                pin = pins[col]
                step = self.column_rest_y(col)
                p = (pin[0] + dx * step * r, pin[1] + dy * step * r)
                c._pos[i] = p
                c._prev[i] = p
        c._initialized = True

    def repin(self, pins: list[tuple[float, float]]) -> None:
        c = self._c
        for col, pin_i in enumerate(c._pin_index):
            c._pos[pin_i] = pins[col]
            c._prev[pin_i] = pins[col]

    def integrate_attached(
        self,
        dt: float,
        velocity: tuple[float, float],
        acc: tuple[float, float],
    ) -> None:
        """Integrate free particles with gravity, stream, and wind-driven folds.

        Uniform stream alone stretches the cape into a straight flag. Column-
        phased lateral wind + weaker center stream let air resistance buckle
        the cloth into traveling folds while still leaning back when running.
        """
        c = self._c
        damp = math.exp(-c._velocity_drag * dt)
        facing = 1.0 if c._skeleton.scale[0] >= 0.0 else -1.0
        # Perpendicular to facing in screen space (lateral across the cape).
        lat = -facing
        speed = abs(velocity[0])
        acc_x, acc_y = acc
        cols_den = max(1, c._cols - 1)
        rows_den = max(1, c._rows - 1)
        twopi = math.tau
        t = c._time

        for r in range(c._rows):
            row_w = r / rows_den
            # Mid-cape catches wind folds strongly; hem still participates.
            wind_row = math.sqrt(row_w) if row_w > 0.0 else 0.0
            for col in range(c._cols):
                i = c._idx(col, r)
                if not c._active[i] or c._pinned[i]:
                    continue
                x, y = c._pos[i]
                px, py = c._prev[i]
                vx = (x - px) * damp
                vy = (y - py) * damp

                edge = abs(2.0 * (col / cols_den - 0.5))
                # Center billows (less stream); edges stream a bit harder.
                stream_scale = c._stream_center + (1.0 - c._stream_center) * edge
                # Center takes stronger lateral fold force.
                fold_scale = 1.0 - c._wind_edge_dampen * edge

                phase = (
                    col * c._wind_fold_phase
                    + r * c._wind_fold_row_phase
                    + t * c._wind_fold_hz * twopi
                )
                # Second harmonic keeps folds from looking like one sine sheet.
                ripple = math.sin(phase) + 0.55 * math.sin(phase * 1.7 + 0.9)
                wind = speed * c._wind_fold_accel * wind_row * fold_scale

                ax = (
                    -acc_x * c._inertia
                    - velocity[0] * c._stream_drag * row_w * stream_scale
                    + lat * wind * ripple
                    + facing
                    * c._flutter_accel
                    * math.sin(t * c._flutter_hz * twopi + col * 0.9)
                    * row_w
                    * 0.2
                )
                # Slight vertical bunching under wind so the hem doesn't stay taut.
                ay = (
                    c._gravity
                    - acc_y * c._inertia
                    + wind * 0.28 * math.cos(phase * 0.85) * wind_row
                )

                nx = x + vx + ax * dt * dt
                ny = y + vy + ay * dt * dt
                self._clamp_step(i, x, y, nx, ny)

    def integrate_detached(self, dt: float) -> None:
        c = self._c
        c._pinned = [False] * c._n
        damp = math.exp(-c._detached_drag * dt)
        gravity = c._detached_gravity
        for i in range(c._n):
            if not c._active[i]:
                continue
            x, y = c._pos[i]
            px, py = c._prev[i]
            vx = (x - px) * damp
            vy = (y - py) * damp
            nx = x + vx
            ny = y + vy + gravity * dt * dt
            self._clamp_step(i, x, y, nx, ny)

    def _clamp_step(
        self, i: int, x: float, y: float, nx: float, ny: float
    ) -> None:
        c = self._c
        dx, dy = nx - x, ny - y
        step = math.hypot(dx, dy)
        if step > c._max_step:
            s = c._max_step / step
            nx = x + dx * s
            ny = y + dy * s
        c._prev[i] = (x, y)
        c._pos[i] = (nx, ny)

    def satisfy_columns(self) -> None:
        c = self._c
        for col in range(c._cols):
            rest_y = self.column_rest_y(col)
            for r in range(c._rows - 1):
                self._project_stretch_link(
                    c._idx(col, r), c._idx(col, r + 1), rest_y
                )

    def satisfy_rows(self) -> None:
        c = self._c
        if c._horizontal_stiffness <= 0.0:
            return
        rest_x = c._col_spacing
        mid = c._cols // 2
        k = c._horizontal_stiffness
        for r in range(c._rows):
            for col in range(mid, 0, -1):
                self._project_soft_link(
                    c._idx(col, r), c._idx(col - 1, r), rest_x, k
                )
            for col in range(mid, c._cols - 1):
                self._project_soft_link(
                    c._idx(col, r), c._idx(col + 1, r), rest_x, k
                )

    def satisfy_columns_detached(self, stiffness: float) -> None:
        c = self._c
        min_scale = c._detached_min_scale
        for col in range(c._cols):
            rest_y = c._row_spacing
            min_y = rest_y * min_scale
            for r in range(c._rows - 1):
                i = c._idx(col, r)
                j = c._idx(col, r + 1)
                self._project_soft_link(i, j, rest_y, stiffness)
                x1, y1 = c._pos[i]
                x2, y2 = c._pos[j]
                if y1 < y2:
                    c._pos[i] = (x1, y2 + 0.05)
                    x1, y1 = c._pos[i]
                dx = x1 - x2
                dy = y1 - y2
                dist = math.hypot(dx, dy) or 1e-6
                if dist >= min_y:
                    continue
                s = min_y / dist
                c._pos[i] = (x2 + dx * s, y2 + dy * s)

    def satisfy_rows_soft(self, stiffness: float) -> None:
        c = self._c
        rest_x = c._col_spacing
        mid = c._cols // 2
        for r in range(c._rows):
            for col in range(mid, 0, -1):
                self._project_soft_link(
                    c._idx(col, r), c._idx(col - 1, r), rest_x, stiffness
                )
            for col in range(mid, c._cols - 1):
                self._project_soft_link(
                    c._idx(col, r), c._idx(col + 1, r), rest_x, stiffness
                )

    def satisfy_bend(
        self, constraints: list[tuple[int, int, float]], strength: float
    ) -> None:
        c = self._c
        pos = c._pos
        pinned = c._pinned
        for i, j, rest in constraints:
            x1, y1 = pos[i]
            x2, y2 = pos[j]
            dx = x2 - x1
            dy = y2 - y1
            dist = math.hypot(dx, dy) or 1e-6
            corr = strength * (dist - rest) / dist
            if pinned[i] and pinned[j]:
                continue
            if pinned[i]:
                pos[j] = (x2 - dx * corr, y2 - dy * corr)
            elif pinned[j]:
                pos[i] = (x1 + dx * corr, y1 + dy * corr)
            else:
                half = 0.5 * corr
                pos[i] = (x1 + dx * half, y1 + dy * half)
                pos[j] = (x2 - dx * half, y2 - dy * half)

    def _project_stretch_link(self, i: int, j: int, rest: float) -> None:
        c = self._c
        if not (c._active[i] and c._active[j]):
            return
        if c._pinned[i] and c._pinned[j]:
            return
        x1, y1 = c._pos[i]
        x2, y2 = c._pos[j]
        dx = x2 - x1
        dy = y2 - y1
        dist = math.hypot(dx, dy) or 1e-6
        if dist <= rest:
            return
        scale = rest / dist
        if c._pinned[i]:
            c._pos[j] = (x1 + dx * scale, y1 + dy * scale)
        elif c._pinned[j]:
            c._pos[i] = (x2 - dx * scale, y2 - dy * scale)
        else:
            mx = (x1 + x2) * 0.5
            my = (y1 + y2) * 0.5
            hx = dx * scale * 0.5
            hy = dy * scale * 0.5
            c._pos[i] = (mx - hx, my - hy)
            c._pos[j] = (mx + hx, my + hy)

    def _project_soft_link(
        self, i: int, j: int, rest: float, stiffness: float
    ) -> None:
        c = self._c
        if stiffness <= 0.0 or not (c._active[i] and c._active[j]):
            return
        if c._pinned[i] and c._pinned[j]:
            return
        x1, y1 = c._pos[i]
        x2, y2 = c._pos[j]
        dx = x2 - x1
        dy = y2 - y1
        dist = math.hypot(dx, dy) or 1e-6
        corr = stiffness * (dist - rest) / dist
        if c._pinned[i]:
            c._pos[j] = (x2 - dx * corr, y2 - dy * corr)
        elif c._pinned[j]:
            c._pos[i] = (x1 + dx * corr, y1 + dy * corr)
        else:
            half = 0.5 * corr
            c._pos[i] = (x1 + dx * half, y1 + dy * half)
            c._pos[j] = (x2 - dx * half, y2 - dy * half)
