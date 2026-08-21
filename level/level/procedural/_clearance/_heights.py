"""Clearance height helpers and continuity state."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

def floor_clearance_bounds(
    *,
    delver_height: int,
    min_delver_heights: float = 1.0,
    max_delver_heights: float = 2.5,
) -> tuple[int, int]:
    """Inclusive ``(min_tiles, max_tiles)`` for floor clearance height."""
    lo = max(1, int(math.ceil(delver_height * min_delver_heights)))
    hi = max(lo, int(math.ceil(delver_height * max_delver_heights)))
    return lo, hi


def floor_clearance_height(
    *,
    delver_height: int,
    delver_height_multiplier: float = 1.0,
) -> int:
    """Tiles of empty air required above a floor surface (minimum / legacy helper)."""
    return max(1, int(math.ceil(delver_height * delver_height_multiplier)))


def span_clearance_height(
    *,
    delver_height: int,
    jump_height: int,
    jump_height_multiplier: float = 1.0,
    delver_height_multiplier: float = 1.0,
) -> int:
    """Minimum jump-arc clearance above the **takeoff** floor (JH + DH tiles)."""
    return max(
        1,
        int(
            math.ceil(
                jump_height * jump_height_multiplier
                + delver_height * delver_height_multiplier
            )
        ),
    )


def clearance_height_above_floor(*, floor_y: int, ceiling_y: int) -> int:
    """How many clearance tiles sit between ``floor_y`` (exclusive) and ``ceiling_y`` (inclusive)."""
    return max(0, floor_y - ceiling_y)


def span_ceiling_y(*, takeoff_y: int, span_height: int) -> int:
    """Topmost clearance row (smallest y) measured from the takeoff floor."""
    return takeoff_y - span_height

@dataclass
class ClearanceHeightState:
    """Tracks the active floor-clearance height with continuity constraints."""

    current: int
    min_h: int
    max_h: int
    max_step: int
    stay_weight: float
    change_weight: float

    @classmethod
    def from_config(
        cls,
        *,
        delver_height: int,
        cfg,
        rng: random.Random,
    ) -> "ClearanceHeightState":
        min_mult = float(
            cfg.get(
                "min_floor_clearance_delver_heights",
                cfg.get("floor_clearance_delver_heights", 1.0),
            )
        )
        max_mult = float(
            cfg.get("max_floor_clearance_delver_heights", max(min_mult, 2.5))
        )
        lo, hi = floor_clearance_bounds(
            delver_height=delver_height,
            min_delver_heights=min_mult,
            max_delver_heights=max_mult,
        )
        max_step = max(0, int(cfg.get("clearance_height_max_step", 2)))
        stay = float(cfg.get("clearance_height_stay_weight", 3.0))
        change = float(cfg.get("clearance_height_change_weight", 1.0))
        # Start near the minimum so DH-tall corridors remain common, not exclusive.
        start = lo
        if hi > lo and rng.random() < float(
            cfg.get("clearance_height_start_raise_odds", 0.35)
        ):
            start = rng.randint(lo, min(hi, lo + max_step))
        return cls(
            current=start,
            min_h=lo,
            max_h=hi,
            max_step=max_step,
            stay_weight=stay,
            change_weight=change,
        )

    def sample_next(self, rng: random.Random) -> int:
        """Pick the next floor clearance height, biased to stay near ``current``."""
        lo = max(self.min_h, self.current - self.max_step)
        hi = min(self.max_h, self.current + self.max_step)
        if lo >= hi:
            self.current = lo
            return self.current

        candidates = list(range(lo, hi + 1))
        weights: list[float] = []
        for h in candidates:
            if h == self.current:
                weights.append(max(0.0, self.stay_weight))
            else:
                # Prefer smaller steps when changing.
                step = abs(h - self.current)
                weights.append(max(0.0, self.change_weight) / float(step))
        if sum(weights) <= 0:
            self.current = rng.choice(candidates)
        else:
            self.current = rng.choices(candidates, weights=weights, k=1)[0]
        return self.current

    def raise_to_at_least(self, height: int) -> int:
        """Bump current height up (e.g. after a span) without exceeding max."""
        self.current = min(self.max_h, max(self.current, int(height)))
        return self.current
