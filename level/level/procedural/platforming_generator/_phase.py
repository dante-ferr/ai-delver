"""Per-phase curriculum constraints for structure selection / budgets."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PhaseConstraints:
    """Optional per-phase overrides for structure selection / budgets."""

    name: str = "free"
    allow_pits: bool = True
    allow_floor_height_shifts: bool = True
    # Advanced: same-height gaps under low ceiling spikes (forces short hops).
    allow_short_jump_ceilings: bool = False
    # Same-height pits wider than physics max, broken by floating platforms.
    allow_floating_platform_pits: bool = False
    max_gap_tiles: int | None = None  # None / 0 → physics for chosen delta
    max_rise_tiles: int | None = None  # None / 0 → jump height
    max_fall_tiles: int | None = None  # None / 0 → config max_fall_height
    force_delta_h: int | None = None
    prefer_positive_delta: bool = False
    prefer_negative_delta: bool = False
    min_path_steps: int | None = None
    max_path_steps: int | None = None
    continue_weight: float | None = None
    pit_weight: float | None = None
    floor_height_shift_weight: float | None = None
    turn_weight: float | None = None
    switchback_weight: float | None = None
