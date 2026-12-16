"""Carve spike-floored pit shafts from registered pit columns."""

from __future__ import annotations

import random


def carve_pit_shafts(
    *,
    platforms: set[tuple[int, int]],
    playable_air: set[tuple[int, int]],
    spikes: set[tuple[int, int]],
    spans: list[list[int]],
    height: int,
    pit_depth_range: tuple[int, int],
    rng: random.Random,
) -> None:
    """Open each contiguous pit span down to a sampled spike row."""
    min_depth, max_depth = pit_depth_range
    min_depth = max(1, int(min_depth))
    max_depth = max(min_depth, int(max_depth))

    for span in spans:
        edge_ys = [
            py
            for x in span
            for (px, py) in platforms
            if abs(px - x) <= 2 and (px, py - 1) not in platforms
        ]
        if not edge_ys:
            continue
        higher_y = min(edge_ys)
        lower_y = max(edge_ys)
        depth = rng.randint(min_depth, max_depth)

        first_platform_below = min(
            (
                y
                for x in span
                for y in range(lower_y + 1, height - 1)
                if (x, y) in platforms
            ),
            default=None,
        )
        spike_row = min(lower_y + depth, height - 2)
        if first_platform_below is not None:
            spike_row = min(spike_row, first_platform_below - 1)
        if spike_row < lower_y + 1:
            continue

        for x in span:
            stop_y = spike_row
            for y in range(higher_y + 1, spike_row + 1):
                pos = (x, y)
                if pos in platforms and (x, y - 1) not in platforms:
                    stop_y = y
                    break
            for y in range(higher_y + 1, stop_y):
                pos = (x, y)
                platforms.discard(pos)
                playable_air.add(pos)
            if stop_y < spike_row:
                continue
            spike = (x, spike_row)
            platforms.discard(spike)
            playable_air.discard(spike)
            spikes.add(spike)


def group_pit_spans(sorted_pit_cols: list[int]) -> list[list[int]]:
    spans: list[list[int]] = []
    for x in sorted_pit_cols:
        if not spans or x > spans[-1][-1] + 1:
            spans.append([x])
        else:
            spans[-1].append(x)
    return spans
