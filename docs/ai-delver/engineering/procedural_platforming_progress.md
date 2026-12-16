# Procedural Platforming Generator - Architecture & Implementation Progress

This document tracks the technical implementation, architecture, completed features, and future roadmap for the procedural platforming level generation algorithm in AI-Delver. It is designed to provide full context for engineers and AI agents working on level generation or training curriculum pipelines.

> **New to the algorithm?** Start with the didactic walkthrough: [How Procedural Platforming Works](procedural_platforming_algorithm.md).

---

## 1. Architecture Overview

The procedural platforming generator produces physics-anchored, clearance-aware platforming levels saved as `LevelSketch` schema instances. The generator builds levels on a growing sparse `SketchGrid`, enforces Enforced Empty Areas (EEA) for locomotion, and finalizes levels by sealing outer perimeter walls and filling uncarved dead space.

```
Physics TOMLs (delver.toml + world.toml)
           │
           ▼
    PlatformingLimits (compute_platforming_limits, max_gap_tiles_for_delta_height)
           │
           ▼
   ProceduralPlatformingGenerator ◄── procedural_platforming.toml / PhaseConstraints
           │
           ├── SketchGrid (PLATFORM, CLEARANCE, EMPTY)
           ├── StructurePlacer (grid-owned continue / pit / shift / turn / …)
           ├── ClearancePainter (grid-owned paint_floor / paint_span)
           └── SketchFinalizer (finalize_sketch_dict, actor anchors, pit voids)
           │
           ▼
     LevelSketch / JSON level saves (ready for GUI preview & Rust physics runtime)
```

**Ownership model:** Anything that mutates a `SketchGrid` lives on an owner-held class (`StructurePlacer`, `ClearancePainter`, `SketchFinalizer`). Pure height/math helpers stay as functions. Per sketch, the generator binds placer/painter to the new grid and passes that ownership into `PathStepper` / `PathComposites`. Legacy `try_*` / `paint_*_clearance` names remain as thin wrappers for tests.

---

## 2. What We Have Accomplished

### A. Programmatic Locomotion Envelope (`platforming_limits.py`)
- **Physics Derivation**: Delver Height ($DH$) and Jump Height ($JH$) are dynamically calculated from physics constants (`delver.toml` and `world.toml`). Full held jump is the authoring envelope; early Jump release cuts upward velocity (`jump_cut_multiplier`) for short hops and is not required for solvability budgets.
- **Delta-Height Gap Lookups**: `max_gap_tiles_for_delta_height(delta_h)` simulates semi-implicit Euler coyote jumps for any height delta $\Delta h = y_{\text{landing}} - y_{\text{takeoff}}$ (positive = climb, negative = fall). Out-of-reach climbs return $0$.
- **0.5 Tile Human Safety Margin**: Deducts `0.5` tiles from effective gap reach before flooring (`math.floor((sim_gap_tiles - 0.5) + 1e-6)`), preventing procedural pits from requiring frame-perfect coyote jumps.
- **CLI Tooling**: `python src/cli/main.py platforming-limits --delta-height N` exposes physics budgets via JSON stdout.

### B. Clearance-Aware Vaulting (`_clearance.py`)
- **Higher Edge Anchoring**: Jump vault ceilings across pits and height shifts are measured relative to $\text{higher\_y} = \min(y_{\text{takeoff}}, y_{\text{landing}})$.
- **Vault Height**: Vault clearance equals at least $(JH + DH)$ tiles above $\text{higher\_y}$, spanning across gap columns and edge overlap bands on both takeoff and landing platforms.
- **Drop Chasm Clearance Scoping**: `paint_span_clearance` scopes drop chasm volume to columns past the takeoff edge (`chasm_x0 = takeoff_x1`), preventing solid rock under takeoff platforms from being cleared into empty un-filled rectangles.
- **Chasm Bottom Clamped to Landing Surface**: The chasm volume never clears at or below the landing surface ($y < y_{\text{landing}}$). For climbs the landing slab sits above the takeoff, so clearing down to the takeoff level used to leave hidden air pockets under climb slabs after exterior fill.

### C. Structure Placement & Enforced Empty Areas (`_structures.py`)
- **Static EEA Enforcement**: `can_place_floor_run` checks that no candidate platform tile overlaps existing `CLEARANCE` (EEA) or `PLATFORM` cells. Overlapping candidates are rejected immediately (structure choice weight drops to 0).
- **Solid Step Face Walls**: In `try_floor_height_shift`, vertical step face walls are painted solid for all rows $y \in [\text{lo\_y}, \text{hi\_y}]$, eliminating hollow notch artifacts (`xx0` edge tips).
- **Climb Shift Clearance Simplification**: In `try_floor_height_shift`, contiguous climbs ($\Delta h > 0$) set `requires_jump = False` and use ambient `clearance_h`, removing unneeded $JH + DH$ vault ceilings above upper landing edges while maintaining the transition gap required for reaching the upper floor.
- **Drop Landing Runway Guarantee**: `try_floor_height_shift` enforces `length = max(length, drop_depth + 1)` for drops, ensuring the landing platform provides enough horizontal runway before subsequent structures can generate.
- **Configurable Transition Gap Wideness**: Height shifts sample transition gap wideness in range `[min_shift_transition_gap_tiles, max_shift_transition_gap_tiles]`, dynamically providing 1 to 3 tiles of open transition corridor.
- **Bidirectional Travel**: All structures (`try_continue`, `try_pit`, `try_floating_platform_pit`, `try_floor_height_shift`, `try_switchback`) are direction-agnostic and grow the path along `PathHead.direction` ($+1$ right, $-1$ left). The generator samples the initial travel direction per level and mirrors the spawn platform, so levels can run left-to-right or right-to-left.
- **Floating over-reach pits**: Same-height pits may exceed physics max jump reach only when a chain of floating platforms at takeoff height splits the opening into hops each ≤ `max_gap_tiles_for_delta_height(0)`. The pit itself is one contiguous spike-floored shaft (floats sit in the air above that floor). Total empty tiles across hops are sampled from `floating_pit_min/max_empty_tiles` (must exceed physics max); float widths from `floating_platform_min/max_width`; per-hop empty floor from `floating_hop_min_gap_tiles` up to physics max. Attempted from the existing `"pit"` structure with `floating_platform_pit_odds` when phase `allow_floating_platform_pits` is on (curriculum `floating_platforms` + `mixed`, free-mix `hard`). Neighbor-pit pairs stay on normal pits. The full interior (hops and columns under floats) is registered in `pit_columns`; slabs are listed on `SketchGrid.floating_platforms`.

### D. Finalization & Actor Anchoring (`_finalize.py`)
- **Solid Perimeter Sealing**: Outer boundary walls seal the entire level grid.
- **Spike-Floored Pits**: In `finalize_sketch_dict`, each pit span becomes a shaft of sampled depth (`pit_min_depth_tiles`–`pit_max_depth_tiles`, default 1–5) measured below the lower floor edge (keeping spikes clear of the jump-arc envelope), ending in a flat **full-width** row of `spike_trap` hazards on solid ground — extremity corner cells included, since `AttachedTile` orientation priority resolves them "top" (pointing up with the row) as long as the shaft walls stay clean. Pits are deadly via spikes rather than bottomless voids, and pit internal walls are kept clean (no shaft wall spikes).
- **Applied Hazard Decoration (Galleries & Grouping)**: Spikes are applied to surfaces in open air, never embedded in carved rock holes. The painted clearance is the movement envelope: it provably contains the Delver's body during required traversal (walking corridors are ≥ Delver height; jump vaults are ≥ jump apex + body). Ceiling strips therefore hang from *gallery* ceilings raised `ceiling_gallery_raise_tiles` rows (default 2) strictly above the **highest envelope top of their run** — untouchable during required movement at any corridor height (tall corridors from `max_floor_clearance_delver_heights` included), reachable only by optional jumps. Galleries are snug (strip + one end column per side), require solid rock to carve through plus a solid cap, never carve a cell adjacent to an existing spike (master theft), and skip actor columns. Strip lengths are sampled per gallery from `spike_group_min/max_tiles` so spikes appear grouped; wall spikes may mount the raised gallery end walls on the rows between the envelope top and the strip (`wall_spike_trap_odds`, per cell, and only alongside a strip). `ceiling_spike_trap_odds` gates gallery creation per eligible corridor run. Internal corners never show spikes on **both** adjoining surfaces: 4-adjacent spikes always share one orientation — gallery strips and end-wall spikes only occupy single-master cells, while pit corner cells point up with their row. Any spike left master-less collapses into solid rock (spike traps are `AttachedTile`s that need a neighboring platform).
- **Pit Span Translation Alignment**: Registered pit columns are translated with the same `+1` wall offset as `to_local`. The previous off-by-one shifted every pit span one column left, carving open air under the takeoff lip (1-tile cut keeping the upper floor tile) and leaving the last gap column plugged at the pit's right edge.
- **Bottom Margin Protection**: `finalize_sketch_dict` reserves `bottom_margin_tiles = min_pit_depth` below the lowest platform, ensuring pits near the bottom of the sketch maintain full 5-tile depth above the bottom boundary wall.
- **Headroom Protection**: `finalize_sketch_dict` reserves `reserve_h = max(delver_h, goal_h, 3)` tiles of standing air above every exposed platform floor before running the interior fill loop.
- **Extremity Anchoring**: Delver (spawn) and Goal are anchored at the trailing edges of travel on the start / goal segments — left/right extremities for left-to-right levels, flipped for right-to-left levels (`travel_direction` selects the anchor polarity).

### E. Configuration & Testing
- **Centralized TOML**: Configured via `level/level/procedural_platforming.toml`.
- **Travel Direction Bias**: `ltr_direction_bias` in $[-1, 1]$ controls level orientation: $+1$ always left-to-right, $-1$ always right-to-left, $0$ equal odds ($P(\text{LTR}) = (1 + \text{bias}) / 2$). Extremes short-circuit without drawing RNG, so $\text{bias} = \pm 1$ keeps seeds exactly mirrored between orientations.
- **Test Suite**: Automated unit tests in `level/level/procedural/test_platforming_generator.py` covering delta gap caching, seed reproducibility, solid perimeters, unblocked headroom, spike-floored pit depth/alignment, full-width pit strips, clean pit internal walls, single-orientation constraint for adjacent spikes (no corner clashes), grouped ceiling strips raised above the movement envelope, neighbor-pit bridge width, delay-ledge short bump (variable height + clear radius), short-jump ceiling spikes (phase-gated), floating over-reach pits (phase/odds gated; hops ≤ physics max; spike floors per hop), importer hazard placement, solid fill under climb landings, floating platform tile detection (registered floats exempt), and travel direction bias orientation/invariants.

---

## 3. What Remains To Be Implemented (Future Roadmap)

1. **Multi-Path Branching (Forks & Merges)**:
   - Allow single paths to fork into alternative routes at lower/higher difficulty levels (constrained to max 1 or 2 active forks).
   - Implement path merging logic (joining a sub-path back into its parent corridor).

2. **Pattern Overlays**:
   - Neighbor pits and delay ledges are active overlays (not stubs). Neighbor pits are planned as a pair before the first gap so the solid between shafts is exactly `neighbor_pit_bridge_width` (default 2). Delay ledges are a short floor-height bump whose rise is sampled between `delay_ledge_min_height_tiles` and ~¾ JH; a clear runway of radius `(recommended_max_gap − delay_ledge_width) / 2` is enforced on each side so the bump sits in a same-height-max-gap-wide window. Tuned via `neighbor_pit_bridge_odds` / `delay_ledge_odds` with plain `pit_weight` kept near continue so the patterns get room to fire.

3. **Short-Jump Ceiling Spikes (Advanced Training)**:
   - Same-height gaps under a low ceiling spike strip force jump-cut short hops: standing is safe, a full hold hits the spikes. At least `short_jump_ceiling_min_air_tiles` (default 5) empty cells sit between floor and spike so short hops are not frame-perfect. Gated by phase `allow_short_jump_ceilings` (curriculum `short_jumps` + `mixed`, and free-mix `hard`); early phases keep it off. Odds/gap/width knobs live in `procedural_platforming.toml`.

4. **Curriculum Training Integration**:
   - Integrate `curriculum.py` phases into the RL training server so Delvers train progressively across obstacle-specific phases (`flat_run` → `same_height_pits` → `rises` → `falls` → `short_jumps` → `floating_platforms` → `mixed`).

5. **Directional turn-arounds**:
   - Re-enabled. Switchbacks climb **over** or drop **under** the previous corridor until standing room no longer overlaps the old floor/EEA, then reverse. Climbs use 1-tile stair treads; drops are a walk-off (no solid doorway pillar). A failed return continue rolls the whole switchback back. Shallow height changes and pit falls stay one-way. Tuned via `turn_weight` / `switchback_weight` / `post_climb_turn_odds` / `post_drop_turn_odds` and `min_shift_delta_tiles`.

---

## 4. Key Module Sitemap

| File Path | Description |
| :--- | :--- |
| [`level/level/procedural_platforming.toml`](file:///home/dante/Code/projects/ai-delver/level/level/procedural_platforming.toml) | Centralized TOML configuration file for generation parameters. |
| [`level/level/sketch/platforming_limits.py`](file:///home/dante/Code/projects/ai-delver/level/level/sketch/platforming_limits.py) | Physics envelope & delta-height max gap computation module. |
| [`level/level/procedural/platforming_generator/`](file:///home/dante/Code/projects/ai-delver/level/level/procedural/platforming_generator) | Generator package: `ProceduralPlatformingGenerator` facade + `PathSampler` / `PathStepper` / `PathComposites`. |
| [`level/level/procedural/_clearance/`](file:///home/dante/Code/projects/ai-delver/level/level/procedural/_clearance) | `ClearancePainter` (grid-owned paint) + height helpers / `ClearanceHeightState`. |
| [`level/level/procedural/_structures/`](file:///home/dante/Code/projects/ai-delver/level/level/procedural/_structures) | `StructurePlacer` (grid-owned continue / pit / shift / …); thin `try_*` aliases for tests. |
| [`level/level/procedural/_finalize/`](file:///home/dante/Code/projects/ai-delver/level/level/procedural/_finalize) | `SketchFinalizer` / `finalize_sketch_dict` (pits, galleries, actors). |
| [`level/level/procedural/tests/`](file:///home/dante/Code/projects/ai-delver/level/level/procedural/tests) | Unit test suite (shim: `test_platforming_generator.py`). |
