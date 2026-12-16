"""RNG sampling of gaps, widths, deltas, and floating-pit layouts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from level.sketch.platforming_limits import max_gap_tiles_for_delta_height

from ._util import _clamp, _partition_sum

if TYPE_CHECKING:
    from .platforming_generator import ProceduralPlatformingGenerator


class PathSampler:
    """Samples structure parameters for ``ProceduralPlatformingGenerator``."""

    def __init__(self, owner: "ProceduralPlatformingGenerator") -> None:
        self._g = owner

    def span_height_for(self, *floor_heights: int) -> int:
        ambient = (
            max(floor_heights) if floor_heights else self._g.floor_clearance_h
        )
        return max(self._g.span_clearance_h, ambient)

    def span_edge_overlap(self) -> int:
        return max(2, int(self._g.cfg.get("span_edge_overlap_tiles", 2)))

    def sample_shift_transition_gap(self) -> int:
        lo = int(self._g.cfg.get("min_shift_transition_gap_tiles", 2))
        hi = int(self._g.cfg.get("max_shift_transition_gap_tiles", max(lo, 4)))
        return self._g.rng.randint(lo, max(lo, hi))

    def sample_delta_h(self) -> int:
        phase = self._g.phase
        if phase.force_delta_h is not None:
            return int(phase.force_delta_h)
        rise = self._g.rise_budget()
        fall = self._g.fall_budget()
        lo = -fall
        hi = rise
        if phase.prefer_positive_delta:
            lo = max(lo, 0)
        if phase.prefer_negative_delta:
            hi = min(hi, 0)
        if lo > hi:
            return 0
        min_mag = int(self._g.cfg.MIN_DELTA_MAGNITUDE)
        candidates = [d for d in range(lo, hi + 1) if abs(d) >= min_mag or d == 0]
        if phase.prefer_positive_delta:
            candidates = [d for d in candidates if d > 0] or candidates
        if phase.prefer_negative_delta:
            candidates = [d for d in candidates if d < 0] or candidates
        if not candidates:
            return 0
        return self._g.rng.choice(candidates)

    def sample_shift_delta_h(self) -> int:
        """Non-zero floor-height-shift delta with a larger minimum magnitude."""
        phase = self._g.phase
        if phase.force_delta_h is not None:
            forced = int(phase.force_delta_h)
            return forced if forced != 0 else 0
        rise = self._g.rise_budget()
        fall = self._g.fall_budget()
        lo = -fall
        hi = rise
        if phase.prefer_positive_delta:
            lo = max(lo, 1)
        if phase.prefer_negative_delta:
            hi = min(hi, -1)
        if lo > hi:
            return 0
        min_mag = max(1, int(self._g.cfg.get("min_shift_delta_tiles", 2)))
        candidates = [d for d in range(lo, hi + 1) if abs(d) >= min_mag]
        if phase.prefer_positive_delta:
            candidates = [d for d in candidates if d > 0] or candidates
        if phase.prefer_negative_delta:
            candidates = [d for d in candidates if d < 0] or candidates
        if not candidates:
            return 0
        return self._g.rng.choice(candidates)

    def sample_gap(self, delta_h: int) -> int | None:
        max_gap = self._g.max_gap_for_delta(delta_h)
        min_gap = int(self._g.cfg.MIN_GAP_TILES)
        if max_gap < min_gap:
            return None
        return self._g.rng.randint(min_gap, max_gap)

    def physics_same_height_max_gap(self) -> int:
        return max(0, max_gap_tiles_for_delta_height(0))

    def sample_floating_pit_layout(self) -> tuple[list[int], list[int]] | None:
        phys_max = self.physics_same_height_max_gap()
        hop_min = max(1, int(self._g.cfg.get("floating_hop_min_gap_tiles", 3)))
        empty_lo = int(self._g.cfg.get("floating_pit_min_empty_tiles", 9))
        empty_hi = int(self._g.cfg.get("floating_pit_max_empty_tiles", 20))
        w_lo = max(1, int(self._g.cfg.get("floating_platform_min_width", 3)))
        w_hi = max(w_lo, int(self._g.cfg.get("floating_platform_max_width", 5)))
        if hop_min > phys_max or empty_lo <= phys_max or empty_hi < empty_lo:
            return None
        for _ in range(8):
            total_empty = self._g.rng.randint(empty_lo, empty_hi)
            n_min = max(2, (total_empty + phys_max - 1) // phys_max)
            n_max = total_empty // hop_min
            if n_max < n_min:
                continue
            n_hops = self._g.rng.randint(n_min, n_max)
            hops = _partition_sum(
                self._g.rng, total_empty, n_hops, hop_min, phys_max
            )
            if hops is None:
                continue
            k = n_hops - 1
            float_widths = [self._g.rng.randint(w_lo, w_hi) for _ in range(k)]
            return hops, float_widths
        return None

    def sample_width(self) -> int:
        lo = int(self._g.cfg.MIN_PLATFORM_WIDTH)
        hi = int(self._g.cfg.MAX_PLATFORM_WIDTH)
        return self._g.rng.randint(lo, max(lo, hi))

    def sample_continue_length(self) -> int:
        lo = int(self._g.cfg.MIN_CONTINUE_LENGTH)
        hi = int(self._g.cfg.MAX_CONTINUE_LENGTH)
        return self._g.rng.randint(lo, max(lo, hi))

    def sample_travel_direction(self) -> int:
        bias = _clamp(float(self._g.cfg.get("ltr_direction_bias", 1.0)), -1.0, 1.0)
        if bias >= 1.0:
            return 1
        if bias <= -1.0:
            return -1
        return 1 if self._g.rng.random() < (1.0 + bias) / 2.0 else -1
