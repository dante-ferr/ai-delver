"""Solid collision for cloak particles: land on floors, slide on walls."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .delver_cloak import DelverCloak
    from ._solids import SolidAabb


class CloakCollision:
    """Resolves cloth particles against platform AABBs.

    Floors catch downward landings. Walls only push horizontally so the cape
    slides along the face instead of gluing to the top edge of the tile.
    """

    def __init__(self, cloak: "DelverCloak"):
        self._c = cloak

    def resolve(self, solids: list["SolidAabb"] | None = None) -> None:
        c = self._c
        if c._solid_iterations <= 0:
            return
        if solids is None:
            solids = c._solids
        if not solids:
            return
        radius = c._collision_radius
        for i in range(c._n):
            if not c._active[i] or c._pinned[i]:
                continue
            x, y = c._pos[i]
            px, py = c._prev[i]
            for left, bottom, right, top in solids:
                l = left - radius
                r = right + radius
                b = bottom - radius
                t = top + radius

                crossed_top = (
                    px >= l
                    and px <= r
                    and py >= t
                    and l < x < r
                    and y < t
                )
                inside = l < x < r and b < y < t
                if not crossed_top and not inside:
                    continue

                entered_side = (px <= l and x > l) or (px >= r and x < r)

                if crossed_top and not entered_side:
                    # True floor landing — kill vertical Verlet velocity.
                    c._pos[i] = (x, t)
                    c._prev[i] = (px, t)
                    continue

                if not inside:
                    continue

                dl, dr = x - l, r - x
                db, dt_ = y - b, t - y
                # Side entry or nearer to a vertical face → wall slide.
                if entered_side or min(dl, dr) <= min(db, dt_):
                    if dl <= dr:
                        x = l
                    else:
                        x = r
                    # Preserve vertical motion; only cancel horizontal penetration.
                    c._pos[i] = (x, y)
                    c._prev[i] = (x, py)
                    continue

                if dt_ <= db:
                    # Resting on / pressed into the top face.
                    c._pos[i] = (x, t)
                    c._prev[i] = (px, t)
                # Underside contacts are ignored so cloth isn't sucked under tiles.
