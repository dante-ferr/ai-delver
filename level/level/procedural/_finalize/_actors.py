"""Actor footprint and anchor placement for finalized sketches."""

from __future__ import annotations

from level.procedural._structures import FloorSeg

def _seg_to_local(
    seg: FloorSeg, to_local
) -> FloorSeg:
    sx0, sy = to_local(seg.x0, seg.y)
    sx1, _ = to_local(seg.x1 - 1, seg.y)
    return FloorSeg(sx0, sx1 + 1, sy)


def _footprint(anchor: tuple[int, int], size: tuple[int, int]) -> set[tuple[int, int]]:
    from pytiling import footprint_positions

    return set(footprint_positions(anchor, size))


def _pick_anchor(
    seg: FloorSeg,
    size: tuple[int, int],
    platforms: set[tuple[int, int]],
    width: int,
    height: int,
    *,
    prefer_end: bool = False,
    forbidden: set[tuple[int, int]] | None = None,
) -> tuple[int, int]:
    """Pick a bottom-left actor anchor standing on ``seg`` (or any nearby floor)."""
    forbidden = forbidden or set()
    fw, fh = size

    def _try_xs(xs: list[int], floor_y: int) -> tuple[int, int] | None:
        for ax in xs:
            ay = floor_y - 1
            if ay < 1 or ay + fh - 1 >= height - 1:
                continue
            if ax < 1 or ax + fw - 1 >= width - 1:
                continue
            fps = _footprint((ax, ay), size)
            if fps & forbidden:
                continue
            if fps & platforms:
                continue
            if not all(0 < cx < width - 1 and 0 < cy < height - 1 for cx, cy in fps):
                continue
            # Require floor under the footprint columns.
            if not all((ax + dx, floor_y) in platforms for dx in range(fw)):
                continue
            return (ax, ay)
        return None

    if prefer_end:
        xs = list(range(seg.x1 - fw, seg.x0 - 1, -1))
    else:
        xs = list(range(seg.x0, seg.x1 - fw + 1))
    if not xs:
        xs = [seg.x0]

    found = _try_xs(xs, seg.y)
    if found is not None:
        return found

    # Fallback: only other columns on the same floor segment (never wander mid-map).
    if prefer_end:
        xs_all = list(range(seg.x1 - 1, seg.x0 - 1, -1))
    else:
        xs_all = list(range(seg.x0, seg.x1))
    found = _try_xs(xs_all, seg.y)
    if found is not None:
        return found

    raise ValueError(
        f"Could not place actor footprint {size} on segment "
        f"x=[{seg.x0},{seg.x1}) y={seg.y} within {width}x{height}."
    )
