"""Decorative ceiling/wall spike galleries above the movement envelope."""

from __future__ import annotations

import random

from ._masters import _master_directions

def _place_spike_galleries(
    *,
    platforms: set[tuple[int, int]],
    playable_air: set[tuple[int, int]],
    spikes: set[tuple[int, int]],
    width: int,
    height: int,
    delver_anchor: tuple[int, int],
    delver_size: tuple[int, int],
    goal_anchor: tuple[int, int],
    goal_size: tuple[int, int],
    spike_group_range: tuple[int, int],
    ceiling_gallery_raise: int,
    ceiling_spike_odds: float,
    wall_spike_odds: float,
    blocked_columns: set[int] | None = None,
    rng: random.Random,
) -> None:
    """Raise ceilings into galleries above the movement envelope; apply strips.

    The contiguous open air above an exposed floor is the painted movement
    envelope: by construction it contains the Delver's body during required
    traversal (walking corridors are ≥ Delver height; jump vaults are ≥ jump
    apex + body). A gallery therefore carves ``ceiling_gallery_raise`` rows
    strictly above the *highest* envelope top of its run and hangs a grouped
    spike strip from the raised ceiling — untouchable during required
    movement at any corridor height, reachable only by optional jumps. Wall
    spikes may mount the gallery end walls on the rows between the envelope
    top and the strip. Internal corners never show spikes on both adjoining
    surfaces: every placed spike has exactly one platform master orientation.
    """
    if ceiling_spike_odds <= 0.0 and wall_spike_odds <= 0.0:
        return

    raise_rows = max(1, int(ceiling_gallery_raise))
    g_min, g_max = spike_group_range
    g_min = max(1, int(g_min))
    g_max = max(g_min, int(g_max))

    open_air = playable_air - platforms - spikes

    actor_columns: set[int] = set()
    for anchor, size in ((delver_anchor, delver_size), (goal_anchor, goal_size)):
        ax, _ = anchor
        fw, _ = size
        actor_columns.update(range(ax - 1, ax + fw + 1))
    if blocked_columns:
        actor_columns |= blocked_columns

    # Candidate columns: an exposed floor with its open-air envelope above.
    # eligible[x] = (floor_y, envelope_top).
    eligible: dict[int, tuple[int, int]] = {}
    for x in range(1, width - 1):
        if x in actor_columns:
            continue
        for y in range(1, height - 1):
            if (x, y) not in platforms or (x, y - 1) not in open_air:
                continue
            air_h = 0
            while (x, y - 1 - air_h) in open_air:
                air_h += 1
            eligible[x] = (y, y - air_h)
            break  # one gallery floor per column

    # Contiguous runs of eligible columns sharing the same floor row.
    runs: list[list[int]] = []
    for x in sorted(eligible):
        if (
            not runs
            or x > runs[-1][-1] + 1
            or eligible[runs[-1][-1]][0] != eligible[x][0]
        ):
            runs.append([x])
        else:
            runs[-1].append(x)

    # Phase 1: pick galleries and carve their raised ceilings. A gallery spans
    # its strip plus one end column per side, so halls stay snug and strips
    # fill the whole raised ceiling.
    galleries: list[tuple[int, int, int]] = []  # (x0, x1, spike_row)
    for run in runs:
        if len(run) < g_min + 2 or rng.random() >= ceiling_spike_odds:
            continue
        # The strip row clears the tallest envelope in the run by `raise_rows`.
        spike_row = min(eligible[x][1] for x in run) - raise_rows
        if spike_row < 2:
            continue
        carve_rows_by_x = {
            x: range(spike_row, eligible[x][1]) for x in run
        }
        # Every carved cell must be solid rock (never other air), the cap
        # above the strip must be solid, and carving must never steal an
        # existing spike's master.
        if any(
            (x, spike_row - 1) not in platforms
            or any((x, cy) not in platforms for cy in carve_rows_by_x[x])
            or any(
                (nx, ny) in spikes
                for cy in carve_rows_by_x[x]
                for nx, ny in ((x, cy - 1), (x, cy + 1), (x - 1, cy), (x + 1, cy))
            )
            for x in run
        ):
            continue
        length = min(rng.randint(g_min, g_max), len(run) - 2)
        start = rng.randint(0, len(run) - (length + 2))
        gallery = run[start : start + length + 2]
        for x in gallery:
            for cy in carve_rows_by_x[x]:
                platforms.discard((x, cy))
                playable_air.add((x, cy))
        galleries.append((gallery[0], gallery[-1], spike_row))

    # Phase 2: apply strips and end-wall spikes against the final platforms.
    for x0, x1, spike_row in galleries:
        # Strip cells must hang from a lone ceiling master (end columns touch
        # an end wall too — internal corners stay empty).
        strip_cols = [
            x
            for x in range(x0, x1 + 1)
            if _master_directions((x, spike_row), platforms) == {(0, -1)}
        ]
        if not strip_cols:
            continue
        for x in strip_cols:
            cell = (x, spike_row)
            playable_air.discard(cell)
            spikes.add(cell)
        if wall_spike_odds > 0.0:
            for end_x, outward in ((x0, (-1, 0)), (x1, (1, 0))):
                envelope_top = eligible[end_x][1]
                for cy in range(spike_row + 1, envelope_top):
                    cell = (end_x, cy)
                    if cell not in playable_air:
                        continue
                    if _master_directions(cell, platforms) != {outward}:
                        continue
                    if rng.random() < wall_spike_odds:
                        playable_air.discard(cell)
                        spikes.add(cell)

    # Safety net: any spike whose master vanished collapses into solid rock.
    for spike in list(spikes):
        if not _master_directions(spike, platforms):
            spikes.discard(spike)
            platforms.add(spike)
