"""Crop, seal, fill unreachable exterior, and place delver / goal / hazards."""

from __future__ import annotations

import random
from typing import Any

from level.config import config as level_config
from level.procedural._sketch_grid import CellKind, SketchGrid
from level.procedural._structures import FloorSeg
from level.sketch.platforming_limits import PlatformingLimits, compute_platforming_limits
from level.world_object_sizes import world_object_size

from ._actors import _footprint, _pick_anchor, _seg_to_local
from ._pit_shafts import carve_pit_shafts, group_pit_spans
from ._reachability import (
    apply_short_jump_ceilings,
    collapse_orphan_spikes,
    seal_unreachable_air,
)
from ._spike_galleries import _place_spike_galleries


class SketchFinalizer:
    """Build a dense sketch dict from a painted ``SketchGrid`` path."""

    def __init__(
        self,
        grid: SketchGrid,
        *,
        name: str,
        start_seg: FloorSeg,
        end_seg: FloorSeg,
        pad_tiles: int = 2,
        top_margin_tiles: int = 1,
        travel_direction: int = 1,
        pit_depth_range: tuple[int, int] = (1, 5),
        spike_group_range: tuple[int, int] = (2, 6),
        ceiling_gallery_raise: int = 2,
        ceiling_spike_odds: float = 0.6,
        wall_spike_odds: float = 1.0,
        short_jump_ceiling_min_air_tiles: int = 5,
        rng: random.Random | None = None,
        limits: PlatformingLimits | None = None,
    ) -> None:
        self.grid = grid
        self.name = name
        self.start_seg = start_seg
        self.end_seg = end_seg
        self.pad_tiles = pad_tiles
        self.top_margin_tiles = top_margin_tiles
        self.travel_direction = travel_direction
        self.pit_depth_range = pit_depth_range
        self.spike_group_range = spike_group_range
        self.ceiling_gallery_raise = ceiling_gallery_raise
        self.ceiling_spike_odds = ceiling_spike_odds
        self.wall_spike_odds = wall_spike_odds
        self.short_jump_ceiling_min_air_tiles = short_jump_ceiling_min_air_tiles
        self.rng = rng if rng is not None else random.Random(0)
        self.limits = limits if limits is not None else compute_platforming_limits()

    def run(self) -> dict[str, Any]:
        """Build a dense sketch dict with walls, exterior fill, actors, and hazards.

        Only the carved path corridor stays empty: painted clearance plus the air
        cell immediately above each floor. Every other interior cell becomes a
        platform so dead space around the path is filled solid.

        Pit gaps become spike-floored shafts: open air down to a sampled depth
        (``pit_depth_range``, measured below the lower floor edge), then a flat
        full-width row of spike traps on solid ground.
        """
        grid = self.grid
        if not grid:
            raise ValueError("Cannot finalize an empty sketch grid.")

        limits = self.limits
        bottom_margin_tiles = limits.min_pit_depth_tiles()
        dh = max(1, int(limits.delver_height_tiles))
        min_air = max(dh, int(self.short_jump_ceiling_min_air_tiles))

        min_x, min_y, max_x, max_y = grid.bounds()
        top_margin = max(0, int(self.top_margin_tiles))
        if grid.short_jump_ceilings:
            pad_for_top = max(0, int(self.pad_tiles))
            top_margin = max(top_margin, min_air - dh - pad_for_top + 2)
        min_y -= top_margin
        max_y += bottom_margin_tiles
        pad = max(0, int(self.pad_tiles))

        origin_x = min_x - pad
        origin_y = min_y - pad
        inner_w = (max_x - min_x + 1) + 2 * pad
        inner_h = (max_y - min_y + 1) + 2 * pad
        width = inner_w + 2
        height = inner_h + 2

        min_w, min_h = tuple(level_config.MIN_GRID_SIZE)
        max_w, max_h = tuple(level_config.MAX_GRID_SIZE)
        width = max(min_w, width)
        height = max(min_h, height)
        if width > max_w or height > max_h:
            raise ValueError(
                f"Generated sketch {width}x{height} exceeds max grid "
                f"{max_w}x{max_h} (pad={pad}, top_margin={self.top_margin_tiles}). "
                "Reduce path steps, platform widths, or clearance height."
            )

        def to_local(x: int, y: int) -> tuple[int, int]:
            return x - origin_x + 1, y - origin_y + 1

        platforms: set[tuple[int, int]] = set()
        playable_air: set[tuple[int, int]] = set()

        for (gx, gy), kind in grid._cells.items():  # noqa: SLF001
            lx, ly = to_local(gx, gy)
            if not (0 < lx < width - 1 and 0 < ly < height - 1):
                continue
            if kind == CellKind.PLATFORM:
                platforms.add((lx, ly))
            elif kind == CellKind.CLEARANCE:
                playable_air.add((lx, ly))

        delver_size = world_object_size("delver")
        goal_size = world_object_size("goal")
        reserve_h = max(delver_size[1], goal_size[1], 3)

        for px, py in list(platforms):
            if (px, py - 1) not in platforms:
                for step in range(1, reserve_h + 1):
                    air_y = py - step
                    if 0 < air_y < height - 1:
                        if (px, air_y) not in platforms:
                            playable_air.add((px, air_y))

        sorted_pit_cols = sorted(
            [
                x - origin_x + 1
                for x in grid.pit_columns
                if 0 < (x - origin_x + 1) < width - 1
            ]
        )
        spans = group_pit_spans(sorted_pit_cols)
        spikes: set[tuple[int, int]] = set()
        carve_pit_shafts(
            platforms=platforms,
            playable_air=playable_air,
            spikes=spikes,
            spans=spans,
            height=height,
            pit_depth_range=self.pit_depth_range,
            rng=self.rng,
        )

        start_local = _seg_to_local(self.start_seg, to_local)
        end_local = _seg_to_local(self.end_seg, to_local)
        travel = self.travel_direction

        # Path-only reachability (before exterior fill). Seed from spawn standing
        # air so second-story / basement corridors stay open.
        spawn_anchor = (start_local.x0, start_local.y - 1)
        if travel < 0:
            spawn_anchor = (max(start_local.x0, start_local.x1 - 1), start_local.y - 1)
        seal_unreachable_air(
            platforms=platforms,
            playable_air=playable_air,
            width=width,
            height=height,
            delver_anchor=spawn_anchor,
            delver_size=delver_size,
        )

        for y in range(1, height - 1):
            for x in range(1, width - 1):
                pos = (x, y)
                if pos in platforms or pos in playable_air or pos in spikes:
                    continue
                platforms.add(pos)

        for x in range(width):
            platforms.add((x, 0))
            platforms.add((x, height - 1))
        for y in range(height):
            platforms.add((0, y))
            platforms.add((width - 1, y))

        delver_anchor = _pick_anchor(
            start_local,
            delver_size,
            platforms,
            width,
            height,
            prefer_end=travel < 0,
        )
        goal_anchor = _pick_anchor(
            end_local,
            goal_size,
            platforms,
            width,
            height,
            prefer_end=travel > 0,
            forbidden=_footprint(delver_anchor, delver_size),
        )

        for anchor, size in ((delver_anchor, delver_size), (goal_anchor, goal_size)):
            for cell in _footprint(anchor, size):
                platforms.discard(cell)

        collapse_orphan_spikes(spikes, platforms)

        short_jump_columns = apply_short_jump_ceilings(
            grid=grid,
            platforms=platforms,
            playable_air=playable_air,
            spikes=spikes,
            origin_x=origin_x,
            origin_y=origin_y,
            width=width,
            height=height,
            min_air=min_air,
            dh=dh,
        )
        collapse_orphan_spikes(spikes, platforms)

        _place_spike_galleries(
            platforms=platforms,
            playable_air=playable_air,
            spikes=spikes,
            width=width,
            height=height,
            delver_anchor=delver_anchor,
            delver_size=delver_size,
            goal_anchor=goal_anchor,
            goal_size=goal_size,
            spike_group_range=self.spike_group_range,
            ceiling_gallery_raise=self.ceiling_gallery_raise,
            ceiling_spike_odds=self.ceiling_spike_odds,
            wall_spike_odds=self.wall_spike_odds,
            blocked_columns=short_jump_columns,
            rng=self.rng,
        )

        cells: list[list[Any]] = [[None for _ in range(width)] for _ in range(height)]
        for px, py in platforms:
            if 0 <= px < width and 0 <= py < height:
                cells[py][px] = "platform"
        for sx, sy in spikes:
            if 0 <= sx < width and 0 <= sy < height:
                cells[sy][sx] = "spike_trap"
        for anchor, label in ((delver_anchor, "delver"), (goal_anchor, "goal")):
            ax, ay = anchor
            if not (0 <= ax < width and 0 <= ay < height):
                raise ValueError(
                    f"Actor '{label}' anchor {anchor} is outside grid {width}x{height}."
                )
            cells[ay][ax] = label

        return {
            "name": self.name,
            "grid_size": [width, height],
            "cells": cells,
        }


def finalize_sketch_dict(
    grid: SketchGrid,
    *,
    name: str,
    start_seg: FloorSeg,
    end_seg: FloorSeg,
    pad_tiles: int = 2,
    top_margin_tiles: int = 1,
    travel_direction: int = 1,
    pit_depth_range: tuple[int, int] = (1, 5),
    spike_group_range: tuple[int, int] = (2, 6),
    ceiling_gallery_raise: int = 2,
    ceiling_spike_odds: float = 0.6,
    wall_spike_odds: float = 1.0,
    short_jump_ceiling_min_air_tiles: int = 5,
    rng: random.Random | None = None,
    limits: PlatformingLimits | None = None,
) -> dict[str, Any]:
    """Public entry: finalize a painted sketch grid into a dense sketch dict."""
    return SketchFinalizer(
        grid,
        name=name,
        start_seg=start_seg,
        end_seg=end_seg,
        pad_tiles=pad_tiles,
        top_margin_tiles=top_margin_tiles,
        travel_direction=travel_direction,
        pit_depth_range=pit_depth_range,
        spike_group_range=spike_group_range,
        ceiling_gallery_raise=ceiling_gallery_raise,
        ceiling_spike_odds=ceiling_spike_odds,
        wall_spike_odds=wall_spike_odds,
        short_jump_ceiling_min_air_tiles=short_jump_ceiling_min_air_tiles,
        rng=rng,
        limits=limits,
    ).run()
