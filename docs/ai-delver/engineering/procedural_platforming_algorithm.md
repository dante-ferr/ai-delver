# How Procedural Platforming Generation Works

This page explains the **current** single-path generator end to end: the intuition, the data model, how each step places geometry, and how a sparse sketch becomes a playable level. For implementation history and open roadmap items, see [Procedural Platforming Progress](procedural_platforming_progress.md).

---

## 1. One-sentence idea

The generator grows a **single playable corridor** through solid rock: at every step it extends the path with a structure (flat floor, pit, height change, …), simultaneously painting an **enforced empty volume** large enough for the Delver’s body (and jumps) so later rock fill cannot seal the route shut.

Spawn sits at the trailing edge of the first platform; the goal sits at the far tip of the path. Everything off the corridor becomes solid wall.

```mermaid
flowchart LR
  physics["Physics budgets<br/>DH, JH, max gaps"] --> gen
  toml["procedural_platforming.toml<br/>+ PhaseConstraints"] --> gen
  gen["ProceduralPlatformingGenerator"] --> grid["SketchGrid<br/>platforms + clearance"]
  grid --> fin["SketchFinalizer"]
  fin --> sketch["LevelSketch / JSON"]
```

---

## 2. Mental model: carving a tunnel, not sprinkling platforms

A common procedural trap is to place platforms in empty space and hope jumps work. This algorithm does the opposite:

1. Start with an empty sparse grid (nothing is “air” yet — unpainted cells are *undecided*).
2. Paint **platform** cells for floors.
3. Paint **clearance** cells for the air the Delver must occupy while walking or jumping.
4. After the path is done, **finalize** turns undecided interior into solid rock, seals the perimeter, carves pit shafts, hangs optional spike galleries, and places Delver + Goal.

Clearance is a contract: “this cell must stay empty.” If a later structure would put a platform on clearance, that placement is rejected. That is how overlapping routes or self-intersections are refused without a global pathfinder.

Sketch coordinates use **y increasing downward** (same as the level grid). “Higher” platforms have a **smaller** `y`. Climbing means decreasing `y`; falling means increasing `y`.

---

## 3. Physics budgets (before any tiles)

Generation never invents jump distances by taste. It reads Delver physics from `runtime` TOMLs via `compute_platforming_limits()`:

| Symbol | Meaning | Typical use |
| :--- | :--- | :--- |
| **DH** | Delver height in tiles | Standing corridor height above floors |
| **JH** | Recommended max rise (full held jump) | Climb budgets, jump-vault height |
| **Max gap(Δh)** | `max_gap_tiles_for_delta_height(delta_h)` | How wide a pit may be for a given height change |

`delta_h` is surface delta in **climb-positive** authoring units: landing above takeoff → positive climb. The simulator answers “how many empty columns can I clear with a coyote jump?” Climbs that are too tall return `0`. A half-tile safety margin keeps pits from needing frame-perfect edges.

Phase constraints (curriculum) may **cap** rise, fall, and gap further so early training levels stay easy.

---

## 4. Core objects

### SketchGrid

Sparse map of cells:

- `PLATFORM` — solid floor / wall face
- `CLEARANCE` — enforced empty (must not be filled later as corridor air)
- undecided — becomes rock at finalize (unless kept open as pit shaft / margin)

Side books kept on the grid:

- `pit_columns` — x columns that become spike-floored shafts
- `floating_platforms` — stepping-stone slabs inside over-reach pits
- `short_jump_ceilings` — low ceiling strips that punish full jump holds

### PathHead

The “cursor” at the tip of the growing path:

- current floor segment (`FloorSeg`: half-open `[x0, x1)` at height `y`)
- travel `direction` (`+1` right, `-1` left)
- previous floor height (needed for turns)
- ambient corridor clearance height for the current floor

### StructurePlacer / ClearancePainter

Owner-held mutators bound to the sketch’s grid. Structures ask the placer to extend geometry; the placer asks the painter to carve standing room and jump vaults. Pure math (heights, max gaps) stays as functions.

### PathSampler / PathStepper / PathComposites

Facets of the generator:

- **Sampler** — RNG for widths, gaps, Δh, floating-pit layouts, travel direction
- **Stepper** — weighted choice of next structure + apply one step
- **Composites** — multi-part patterns (neighbor pits, delay ledge, short-jump ceiling, floating pit)

---

## 5. Generation loop (what `generate_sketch_dict` does)

```mermaid
flowchart TD
  A["New SketchGrid + StructurePlacer"] --> B["Sample travel direction LTR/RTL"]
  B --> C["Paint spawn platform + standing clearance"]
  C --> D["PathHead at spawn tip"]
  D --> E{"steps < target?"}
  E -->|yes| F["PathStepper.step:<br/>weighted structure pick"]
  F -->|success| G["Advance head, remember farthest tip as goal"]
  G --> E
  F -->|fail| H["Backoff weights / retry"]
  H --> E
  E -->|no| I{"path too short?"}
  I -->|yes| J["Force a minimal same-height pit"]
  I -->|no| K["finalize_sketch_dict"]
  J --> K
  K --> L["Dense LevelSketch dict"]
```

### 5.1 Spawn

1. Sample orientation from `ltr_direction_bias` (`+1` always LTR, `-1` always RTL, `0` fair coin).
2. Paint a spawn platform of configured width at `y = 0`, mirrored for RTL so the path grows away from the actor edge.
3. Paint standing clearance above it (sampled from floor-clearance continuity state).
4. Build a `PathHead` pointing into the travel direction.

### 5.2 Grow the path

Until a random target step count (clamped by phase / TOML min–max):

1. Build structure weights from config + phase flags (e.g. early phases zero out pits).
2. Bias toward **continue** (`forward_bias`) so the route prefers extending over thrashing.
3. Sample a structure kind; try to place it.
4. On failure, decay that kind’s weight and retry (up to a small attempt budget).
5. On success, optionally layer a **composite** (delay ledge after continue/shift/pit, short-jump ceiling after continue, post-climb turn, neighbor-pit pair instead of a lone pit, …).
6. Track the segment farthest from spawn; that becomes the goal segment.

If growth somehow left only the spawn platform, force one reachable same-height pit so the level is never a single slab.

### 5.3 Finalize

Hand the sparse grid to `SketchFinalizer`: crop with padding, seal walls, fill exterior, carve pits, place galleries / short-jump spikes, drop Delver and Goal on travel extremities. See [§8](#8-finalization-from-sketch-to-level).

---

## 6. Structures (the vocabulary of the path)

Each structure is atomic: either it fully commits platforms + clearance (and metadata), or it returns `None` and the stepper tries something else.

### Continue

Extend the current floor in the travel direction by `length` tiles. Merge with the previous segment if contiguous at the same height. Standing clearance only — no jump vault.

### Pit

Leave a gap of empty columns, then place a landing platform whose surface may be higher or lower than takeoff (`delta_h`).

- Gap width is sampled in `[min_gap, max_gap_for_delta(delta_h)]`.
- Jump vault clearance spans takeoff lip → gap → landing lip, height ≈ **JH + DH** above the **higher** edge (takeoff-anchored painting).
- Gap columns are registered in `pit_columns` for spike shafts later.

### Floating-platform (over-reach) pit

Same-height “impossible” single jump: total empty width exceeds physics max, but is split into hops each ≤ same-height max gap, with floating slabs between hops. One contiguous pit shaft under the whole span; floats sit in the air above the spike floor. Gated by phase + `floating_platform_pit_odds`.

### Floor height shift

Contiguous height change **without** a pit gap: a vertical face of platform tiles plus a new floor run. Contiguous climbs/drops use ambient corridor clearance (walk / fall off the edge), not a full jump vault. Drops lengthen the landing so there is runway after the fall.

### Turn / switchback

A turn reverses travel direction when the current floor sits fully **above or below** the previous floor by at least standing-corridor height plus one tile. That lets the return path walk **over** the old envelope (after a climb) or **under** the old slab (after a deep drop). Shallow lips cannot turn — those stay on heading (jump back up the face, or a one-way fall).

Switchback is one height shift at the current tip (tall enough to clear the old corridor), then a return floor over or under the origin run. Climbs use 1-tile forward stair treads; drops are a walk-off (the origin doorway is not filled with a pillar). If the return continue cannot be painted, the whole switchback is rolled back. Pit gaps stay one-way. Finalize keeps air above every path floor so a second story is not filled with rock just because it is not 4-connected through air to spawn. Weights live in `procedural_platforming.toml` (`turn_weight`, `switchback_weight`, `post_climb_turn_odds`, `post_drop_turn_odds`).

### Composites (patterns on top of basics)

| Pattern | Idea |
| :--- | :--- |
| **Neighbor pits** | Two pits with an exact-width solid bridge between shafts |
| **Delay ledge** | Short climb bump then drop back, with cleared runway on both sides |
| **Short-jump ceiling** | Same-height pit under a low ceiling strip — standing OK, full hold hits spikes |

---

## 7. Clearance in detail

Two heights matter:

1. **Floor (ambient) clearance** — air above a walking surface, at least ~DH (often sampled in a band of Delver-height multiples for variety). Continuity state limits how abruptly corridor height may change step to step.
2. **Span (jump) clearance** — vault across a pit (or jump-required span), roughly **JH + DH** above the higher of takeoff / landing, painted from the **takeoff** edge across the gap and into a lip of the landing.

Important painting rules (hard-won correctness):

- Jump vaults are **takeoff-anchored**: the arc starts on the takeoff lip.
- Contiguous drops do **not** open a jump vault; they keep standing room and a chasm volume that does not excavate under the takeoff slab.
- Climb landings raise only the **lip** nearest the gap to meet the vault ceiling; the rest of the landing stays at ambient height.
- Clearance never paints *through* a platform cell as “air under a slab” in ways that leave hidden cavities after exterior fill.

Together, clearance + rejection on conflict is the **enforced empty area**: the movement envelope the finalizer must preserve.

---

## 8. Finalization: from sketch to level

Finalize is a separate phase so path growth stays local and cheap.

1. **Translate / pad** sparse sketch coordinates into a dense rectangle with wall padding and top/bottom margins (bottom margin leaves room for pit depth).
2. **Seal perimeter** with solid walls.
3. **Preserve corridor air** — painted clearance and a standing cell above floors stay empty.
4. **Fill** every other interior undecided cell with platform (rock around the tunnel).
5. **Carve pit shafts** for registered pit columns: open air down to a sampled depth below the lower lip, then a full-width `spike_trap` floor (deadly pits, not bottomless voids). Floating slabs stay as platforms above that shaft.
6. **Spike galleries** (optional) hang ceiling strips from a raised gallery a few tiles above the movement envelope so required traversal never clips them; wall spikes may decorate gallery ends.
7. **Short-jump ceilings** clamp corridor height and hang punishing spikes where registered.
8. **Actors** — Delver on the spawn extremity (trailing edge of travel), Goal on the goal segment tip. RTL flips which edge is “start.”
9. Orphan / illegal spikes collapse back to rock (`AttachedTile` needs a platform master).

Output is a sketch dict that `parse_level_sketch` validates and the importer turns into tiles / actors for the runtime.

---

## 9. Curriculum and configuration

Two knobs layers:

1. **`procedural_platforming.toml`** — weights, odds, widths, pit depths, gallery odds, travel bias, floating-pit ranges, etc.
2. **`PhaseConstraints` / `curriculum.py`** — which structures are legal and how hard (max rise/fall/gap, force Δh sign, enable short jumps / floating pits, min–max path steps).

Training prefers **obstacle-specific phases** (`flat_run` → pits → rises → falls → short jumps → floating platforms → mixed) over a single anonymous “difficulty float.” The `difficulty` argument on `generate_sketch_dict` remains for call-site compatibility; phase constraints dominate structure choice when set.

Pack generation (`pack.py`) stitches many seeds under those phases into eval / training packs.

---

## 10. Worked micro-example

Left-to-right level, one pit of same height:

1. Spawn platform `[0, 5)` at `y=0`, clearance 3 tiles up (`y=-1,-2,-3`).
2. Stepper picks **pit**, samples `gap=4`, `delta_h=0`, landing width 4.
3. Placer refuses if any platform already sits in the gap shaft volume; else paints landing `[9, 13)` at `y=0`.
4. Painter opens a JH+DH vault from takeoff lip across columns `5..9` and into the landing lip; registers `pit_columns = {5,6,7,8}`.
5. More continues… goal remembered at the farthest tip.
6. Finalize fills rock around the corridor, digs a spike floor a few tiles under the gap, places Delver near `x=0` and Goal near the tip.

If the next structure tried to place a floor through the vault air, `can_place_floor_run` would fail and the stepper would pick another kind.

---

## 11. Design invariants (useful when debugging)

- **Reachability by construction** for the primary path: gaps and rises are sampled inside physics (+ phase) budgets.
- **Clearance is sacred** during growth; rock fill happens only afterward on undecided cells.
- **One path today** — forks/merges are roadmap, not current behavior.
- **Hazards decorate the envelope**; they must not steal the master cell of another spike or sit inside required standing/jump air.
- **Bidirectional** — every structure respects `PathHead.direction`; RTL is the same algorithm mirrored at spawn.

---

## 12. Performance

Sketch generation (path growth + finalize) is cheap: a few milliseconds per level at current sizes (path steps 6–10, grids capped at 160×100). Perceived slowness when regenerating packs comes from **importing** the sketch into a full editor `Level` (especially `format_all_tiles` autotiling) and writing JSON, not from the path algorithm.

Physics budgets (`compute_platforming_limits`) are cached and injected into `StructurePlacer` / `ClearancePainter` / `SketchFinalizer` so pit-depth math does not re-parse TOMLs on every paint. Autotile formatting **must** run before save: platforms are rendered from baked `display` atlas coords, and play/load paths do not re-format. `generate_platforming_pack` reports `generate_ms` / `import_ms` / `save_ms` so the split stays visible.

A Rust rewrite of the generator would not move pack wall-clock at this scale.

---

## 13. Where to read code

| Concern | Package / type |
| :--- | :--- |
| Orchestration | `platforming_generator.ProceduralPlatformingGenerator` |
| Sampling | `PathSampler` |
| One step | `PathStepper` |
| Patterns | `PathComposites` |
| Place geometry | `StructurePlacer` |
| Paint air | `ClearancePainter` |
| Physics numbers | `level.sketch.platforming_limits` |
| Dense level | `SketchFinalizer` / `finalize_sketch_dict` |
| Knobs | `level/level/procedural_platforming.toml` |
| Tests | `level.procedural.tests` (shim: `test_platforming_generator`) |
