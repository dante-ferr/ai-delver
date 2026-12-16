# Few-Shot Skill Transfer (Future: Puzzles & Interactables)

Notes on how a Delver might generalize a simple mechanic (e.g. lever → door) from **a few coach-authored rooms**, instead of dozens of maps. Complements [Generalist & Emergent Creativity](generalist_and_creativity_proposal.md).

**Status:** Design notes only. **Platforming is the current gate.** Binary occupancy vision, run/jump heads, and Goal Rehearsal Lock stay as they are until locomotion is solid. Puzzle-specific senses, causal flags, and interact actions are **intentionally not in the engine yet**.

---

## 1. Two different “learns fast” stories

Platforming proficiency transfers **motor priors** (gap judgment, jump timing). It does **not** invent abstract puzzle insight. After a platforming plugin, teaching a new mechanic is faster because walking is already solved — not because the policy got “smarter.”

Separately, a coach should not need a campaign’s worth of maps to teach **one verb**. That is this document.

| Layer | What success looks like | What the current engine is good at |
| :--- | :--- | :--- |
| **Solve this room** | Scouts hit the goal once; lock + BC stick the trajectory | Goal Rehearsal Lock on a specific layout |
| **Reuse the mechanic** | A new room with the same *symbols* (lever, door, `door_open`) is cleared without re-authoring 20 variants | Not yet: vision is solid vs empty; lock clones a path, not a concept |

Few-shot transfer is **visible affordances + reward on the causal flip + stretching a few seeds into many views**. It is not hoping the network accumulates fluid intelligence.

---

## 2. Why occupancy-only vision cannot few-shot a lever

Current contract ([Senses & actions](../intelligence/senses_and_actions.md), [engine protocol](../agentic_fine_tuning/engine_protocol.md)): `local_view` is a **25×25 occupancy** grid; goals are **not** painted in; `global_state` is proprioception + relative goal.

A lever, a closed door, and a wall are the same kind of solid. The policy can memorize “stand here, then go there” on map A. It cannot learn “walk to the lever-*looking* cell.” That is acceptable for **platforming**. It is the main blocker for **few-shot interactables**.

---

## 3. Timing honesty (not a measured 2-minute lever skill)

The creativity proposal’s **1–3 minute** coaching loop is a **product target**, not a demonstrated result on interactables.

| Clock | Meaning | What is plausible |
| :--- | :--- | :--- |
| **Time to first success** | Scouts hit lever then goal | Luck-heavy. Can be fast on a tiny gym **if** the lever is visible and the flip is rewarded. Minutes to never if occupancy-only and the lever is off-path. |
| **Time to stick this map** | Lock + BC so greedy repeats it | Can be **short after the first win**. That is what lock is for. |
| **Time to generalize** | Fourth layout they did not train on | Usually **longer than one 2-minute burst**. Needs a few mutated gyms, mixing, reviews. |

**Locking “this lever room” after discovery can feel fast. Teaching “levers open doors” in 1–2 minutes is optimistic.** A more honest bar: a small gym pack, several short sessions, then a held-out room. If first success on a 5-tile lever gym already takes ages, fix senses/rewards/gym size — do not grind a dungeon.

---

## 4. Ideas (when puzzles exist)

Ordered by leverage. None of these are near-term platforming work.

### 4.1 Named tiles / channels in `local_view`

For interactive skills, cells need **class ids or extra channels**: floor, solid, spike, lever, door (closed/open), item, enemy, etc. Relative goal can stay in `global_state` so the grid is not a “go here” beacon.

Then “approach the lever-looking cell” is a visual habit, not a memorized coordinate.

The creativity proposal already *assumes* distinguished surfaces (doors, items, mirrors). Ship that only when puzzles are in scope.

### 4.2 Causal flags + event rewards

For lever → door, the learnable sentence is:

- a compact flag in `global_state` (e.g. `door_open`)
- a **small** bonus when that flag flips
- distance-to-goal guidance **after** the door is open

Without that, PPO must luck into “stand on mystery tile, then a far wall becomes air.” Keep event bonuses small vs finish so the Delver does not farm levers.

### 4.3 Auto-expand the coach’s few levels

Coach authors **2–4 canonical rooms**. Training mutates them: mirror L↔R, slide spawn/goal, move the lever a few tiles (keep the causal graph), stretch the hallway, swap cosmetics that must not change policy.

The user supplies **seeds**, not the full dataset.

### 4.4 One-mechanic gyms, then a combo

Same shape as the ricochet walkthrough in the creativity proposal:

1. Tiny gym: lever in sight, door blocking a short walk to goal
2. Same mechanic, lever off the greedy path (backtrack)
3. The coach’s real room

Flashcards first, dungeon second.

### 4.5 Interaction as a verb (optional later)

If “use” is only “stand on the tile,” the policy learns a **place**. A discrete `Use` (or auto-use on overlap) plus a vision cue for “interactable here” makes few examples transfer when the lever is on the other side of the room. **Do not add action heads until platforming is done.**

### 4.6 Lock vs concept

Goal Rehearsal Lock is the right tool to **stabilize a clear**. For transfer: mix the 2–4 gyms, keep a little exploration on **new** layouts, and use reviews so the first gym does not vanish. Otherwise the Delver is a replay of the last locked path.

---

## 5. What will not get you there

- Platforming mastery inventing “levers”
- Training only on one dungeon until it 100%s
- Painting the goal into the grid (the policy will ignore the lever)
- Event rewards so large that opening doors is the whole game

---

## 6. Target coach experience (puzzles, not now)

User builds **3 rooms**. Several short training bursts. A **fourth** room they did not train on, same tile types, different layout: greedy run uses the lever.

Feasible if levers/doors are visible, `door_open` is in state, the flip is rewarded, and those 3 rooms are mutated. Not feasible if the Delver only sees binary rock and a cloned pixel path.

---

## 7. Product boundary (plugins vs user)

Foundation plugins (especially platforming) exist so users do not train trivial locomotion. They should not be “a plugin for every verb.”

| Ship as foundation | Leave to coaching / optional skill cards |
| :--- | :--- |
| Shared by almost every level; boring from scratch; procedurally sampleable | Level-specific puzzles, niche enemies, funny physics |

Advanced skills can start as **handcrafted gym packs** plus light mutation. Full procedural puzzle worlds are optional later, not a prerequisite for few-shot lever→door.

---

## Related

- Current senses: [Senses & actions](../intelligence/senses_and_actions.md)
- Lock / BC: [Network & PPO](../intelligence/network_and_ppo.md), [Neatness](../intelligence/neatness.md)
- Player loop: [Player Curriculum](../player/curriculum.md)
- Creativity / 2-minute gyms: [Generalist proposal](generalist_and_creativity_proposal.md)
