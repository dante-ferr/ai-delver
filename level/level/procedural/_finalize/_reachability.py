"""Flood-fill reachability and short-jump ceiling clamp helpers."""

from __future__ import annotations

from collections import deque

from ._masters import _master_directions


def seal_unreachable_air(
    *,
    platforms: set[tuple[int, int]],
    playable_air: set[tuple[int, int]],
    width: int,
    height: int,
    delver_anchor: tuple[int, int],
    delver_size: tuple[int, int],
) -> None:
    start_cell = (delver_anchor[0], delver_anchor[1])
    queue: deque[tuple[int, int]] = deque()
    if start_cell in playable_air:
        queue.append(start_cell)
    else:
        for dh in range(1, delver_size[1] + 1):
            cell = (delver_anchor[0], delver_anchor[1] - dh)
            if cell in playable_air:
                queue.append(cell)
                break

    visited = set(queue)
    reachable_air: set[tuple[int, int]] = set()
    while queue:
        cx, cy = queue.popleft()
        reachable_air.add((cx, cy))
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = cx + dx, cy + dy
            if 0 < nx < width - 1 and 0 < ny < height - 1:
                ncell = (nx, ny)
                if ncell in playable_air and ncell not in platforms and ncell not in visited:
                    visited.add(ncell)
                    queue.append(ncell)

    for pos in playable_air - reachable_air:
        platforms.add(pos)


def apply_short_jump_ceilings(
    *,
    grid,
    platforms: set[tuple[int, int]],
    playable_air: set[tuple[int, int]],
    spikes: set[tuple[int, int]],
    origin_x: int,
    origin_y: int,
    width: int,
    height: int,
    min_air: int,
    dh: int,
) -> set[int]:
    short_jump_columns: set[int] = set()
    for gx0, gx1, gfy in grid.short_jump_ceilings:
        x0 = gx0 - origin_x + 1
        x1 = gx1 - origin_x + 1
        floor_y = gfy - origin_y + 1
        if not (1 < floor_y < height - 1):
            continue
        spike_y = floor_y - min_air - 1
        master_y = spike_y - 1
        if master_y < 1 or spike_y >= floor_y - dh:
            continue
        for x in range(max(1, x0), min(width - 1, x1)):
            short_jump_columns.add(x)
            for y in range(spike_y + 1, floor_y):
                cell = (x, y)
                platforms.discard(cell)
                playable_air.add(cell)
                spikes.discard(cell)
            spike_cell = (x, spike_y)
            platforms.discard(spike_cell)
            playable_air.discard(spike_cell)
            spikes.add(spike_cell)
            for y in range(1, spike_y):
                cell = (x, y)
                playable_air.discard(cell)
                spikes.discard(cell)
                platforms.add(cell)
            platforms.add((x, master_y))
            playable_air.discard((x, master_y))
            spikes.discard((x, master_y))
    return short_jump_columns


def collapse_orphan_spikes(
    spikes: set[tuple[int, int]], platforms: set[tuple[int, int]]
) -> None:
    for spike in list(spikes):
        if not _master_directions(spike, platforms):
            spikes.discard(spike)
            platforms.add(spike)
