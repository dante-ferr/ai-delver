"""Platform solid AABBs for cloak collision (sprite / pytiling space)."""

from __future__ import annotations

# Physics-space axis-aligned solid: (left, bottom, right, top).
SolidAabb = tuple[float, float, float, float]


def build_platform_aabbs(level) -> list[SolidAabb]:
    """Platform AABBs in the same world space as tile sprites / the cloak.

    Pytiling draws tiles one tile above the Rust physics cell bottoms
    (``grid_pos_to_actual_pos`` / death-explosion convention). The cloak is
    drawn with the skeleton in that same view, so colliding against physics
    cell AABBs misses the visible floor by one tile.
    """
    platforms = level.map.tilemap.get_layer("platforms")
    grid_h, _ = platforms.grid.shape
    tile_w, tile_h = level.map.tile_size
    rows: dict[int, list[int]] = {}
    for tile in platforms.tiles:
        tx, ty = tile.position
        rows.setdefault(int(ty), []).append(int(tx))

    solids: list[SolidAabb] = []
    for ty, xs in rows.items():
        xs.sort()
        run_start = previous = xs[0]
        for tx in xs[1:] + [None]:
            if tx is not None and tx == previous + 1:
                previous = tx
                continue
            left = run_start * tile_w
            right = (previous + 1) * tile_w
            # Match LayerRenderer / death_explosion screen-space tiles.
            bottom = (grid_h - ty) * tile_h
            top = bottom + tile_h
            solids.append((left, bottom, right, top))
            if tx is not None:
                run_start = previous = tx
    return solids


def nearby_solids(
    solids: list[SolidAabb],
    left_x: float,
    right_x: float,
    ref_y: float,
    width: float,
    height: float,
) -> list[SolidAabb]:
    """Solids near the cape only — avoids scanning the whole level each step."""
    if not solids:
        return []
    pad = width + height + 8.0
    x0 = min(left_x, right_x) - pad
    x1 = max(left_x, right_x) + pad
    y0 = ref_y - height - pad
    y1 = ref_y + pad
    return [
        s
        for s in solids
        if s[2] >= x0 and s[0] <= x1 and s[3] >= y0 and s[1] <= y1
    ]
