# Scorer's colour from the mini-map Implementation Plan

> **Superseded** by `docs/superpowers/plans/2026-12-02-scorer-colour-voting.md` (2026-12-02). Task 1 gate result: circle highlights readable at 720p, triangle highlights not.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Name the scorer's controller colour from the mini-map (ball, kick, shooter and partner) plus the picture's triangles (colour), linked by left/right order, holding back when unsure.

**Architecture:** `capture/minimap.py` reads one frame's mini-map (cross, dots with shape and highlight, shown or not) in pitch metres. Pure decision logic goes into `capture/attribution.py` (shot on the mini-map, shooter/partner, shape-to-pair, order rule). `capture/scorer_colour.Finder.colour` runs the mini-map path and falls back to stage 2's picture path when the mini-map isn't shown at the shot.

**Tech Stack:** Python 3.12, numpy 1.26, opencv-headless 4.11, Ultralytics YOLO11s (existing), plain assert test scripts.

**Spec:** `docs/superpowers/specs/2026-12-01-minimap-scorer-design.md`

## Global Constraints

- The guess only fills an empty colour, only one of the scoring pair's colours (`color_if_empty`, `colours.side_colours`), marked `color_source = auto`. Nothing in `app/` changes.
- Positions in pitch metres (105 x 68) on the mini-map, in footballer heights in the picture.
- Thresholds are set only from values measured on the 720p final, each written down with its source; no tuning on the 7 goals' outcomes.
- Mini-map box on screen: existing `scorer_colour.RADAR = (0.414, 0.785, 0.586, 0.981)`.
- Runs in the agent's reader thread; tests are plain scripts with `assert`; tests needing cv2 print SKIP without the vision extras.
- Gates (spec, Measurement): highlight presence readable, else stop and report; left/right agreement on the goals where it can be checked, else stop and report; ship if zero wrong on the 7 goals, any wrong colour: stop and report.

## Review Focus

1. The mini-map fades out inside the look-back window (98', 112'): the shot must not be read from a half-faded map; fall back to the picture path.
2. The cross sitting on top of a dot: the cross's orange glow must not count as a highlight, and the ball blob must not merge with the dot.
3. Shots towards either goal (left end and right end), and passes that end near the box but not at the goal mouth.
4. Kits of similar colour (shape-to-pair can't be decided): hold back, never guess the pairing.
5. Only one of the pair's triangles in the picture, or both nearly level: hold back.

---

### Task 1: Mini-map reader

**Files:**
- Create: `capture/minimap.py`
- Test: `tests/test_minimap.py`

**Interfaces:**
- Produces:
  - `@dataclass Dot: x: float; y: float; shape: str  # "circle" | "triangle"; colour: tuple[int, int, int]  # BGR median; highlighted: bool` (x, y in pitch metres, x along the length 0-105 from the mini-map's left end, y 0-68 from its top).
  - `@dataclass MiniMap: shown: bool; ball: tuple[float, float] | None; dots: list[Dot]`
  - `read(frame) -> MiniMap` (frame: full BGR picture; crops `RADAR` itself).
  - `PITCH_BOX: tuple[float, float, float, float]` (the pitch outline inside the RADAR crop, as fractions).

- [ ] **Step 1: Measure the constants on the recording** (scratchpad script, not committed): the pitch outline fractions inside the RADAR crop, the cross colour (spike: hue 23-26, sat 170-180, val 195-200, about 30 px at 720p), plain circle/triangle colours and sizes, and what a highlight looks like (red ring, yellow glow, blue/violet tint). Write each value into `minimap.py` with a comment naming the recording and time.

- [ ] **Step 2: Write the failing tests** in `tests/test_minimap.py`, drawing synthetic mini-maps into a 1280x720 frame at `RADAR` (grass, pitch outline at `PITCH_BOX`):
  - `test_reads_the_ball_in_metres`: a cross drawn at the centre spot → `ball` within 2 m of (52.5, 34).
  - `test_shapes_and_teams`: two white circles and two navy triangles → 4 dots, shapes right, colours ≈ drawn.
  - `test_highlighted_dots`: a circle with a red ring and a triangle with a violet tint → `highlighted` True; plain ones False.
  - `test_cross_glow_is_not_a_highlight`: a plain circle touching the cross → `highlighted` False, and `ball` still found.
  - `test_not_shown`: grass only (no outline) → `shown` False, `ball` None.

- [ ] **Step 3: Run** `.venv/bin/python -m tests.test_minimap` — Expected: ImportError / failures.

- [ ] **Step 4: Implement `read`** with HSV masks and connected components; shape from fill ratio of the blob's bounding box (circle ≈ 0.75, triangle ≈ 0.5); highlight = controller-coloured pixels in a ring 1-3 px outside the dot's body, ignoring pixels within the cross's blob dilated by 2 px; `shown` = enough pitch-outline (light line) pixels along `PITCH_BOX`.

- [ ] **Step 5: Run** the test — Expected: `OK - minimap (5 tests)`.

- [ ] **Step 6: Gate 1, highlight presence on real frames** (scratchpad): label by eye the highlighted dots in about 30 mini-maps from the final (both teams), run `read`, report highlighted-found / missed / false. If it can't tell them apart (any team's highlights mostly missed or false), stop and report to the user.

- [ ] **Step 7: Commit** `capture/minimap.py tests/test_minimap.py` — "Mini-map reader: ball, dots by shape, highlighted, shown".

### Task 2: Decision logic

**Files:**
- Modify: `capture/attribution.py` (add; keep `decide` as is)
- Test: `tests/test_attribution.py`

**Interfaces:**
- Consumes: `minimap.Dot`, `minimap.MiniMap` (Task 1) — tests build them directly, no cv2.
- Produces:
  - `Person.kit: tuple[int, int, int] | None = None` (new field, BGR median of the upper half of the box; filled by Task 3).
  - `minimap_shot(maps: list[MiniMap], fps: float) -> int | None` — kick frame index: start of the last run of the ball faster than `MAP_SHOT_SPEED` m/s lasting ≥ 0.2 s whose last point is within `GOAL_MARGIN` m of either goal mouth (x ≤ margin or x ≥ 105 − margin, |y − 34| ≤ 3.66 + margin); None if no such run or the map isn't shown at the kick.
  - `pair_shapes(maps, frames, pair, others) -> dict[str, str] | None` — {"pair": shape, "others": shape} from dot colours per shape vs the kits of persons carrying each side's colours; None when the colour distance doesn't separate them by a clear margin.
  - `decide_minimap(maps, frames, fps, pair, others) -> tuple[str | None, str]` — the spec's rule: S = scoring shape's dot nearest the ball at the kick; P = the scoring shape's only other highlighted dot; picture triangles of `pair` at frames within 0.2 s of the kick; shooter's colour = the triangle on the same side (x) of the other triangle as S is of P; vote over those frames (unanimous, ≥ 2 frames).
- Constants with spec-sourced comments: `MAP_SHOT_SPEED`, `GOAL_MARGIN`, `LEVEL_M` (S and P closer than this along x: hold back), `LEVEL_H` (triangles closer than this many footballer heights along x: hold back), `OPPONENT_RATIO` (an opponent dot within this ratio of S's distance to the ball: hold back).

- [ ] **Step 1: Write the failing tests** (made-up maps and frames, both goal directions where it matters):
  - `test_map_shot_ends_at_the_goal`: ball walks slowly, then flies into the right goal mouth → kick index at the start of the flight; same mirrored to the left goal.
  - `test_map_pass_is_not_a_shot`: a fast run ending at (80, 10) → None.
  - `test_map_hidden_at_the_kick`: maps with `shown` False from the flight on → None.
  - `test_pair_shapes`: circles white, triangles navy; pair persons in white kits → {"pair": "circle", "others": "triangle"}; similar kits → None.
  - `test_order_names_the_shooter`: S left of P on the map, yellow triangle left of red in the picture → "yellow"; mirrored → "red".
  - `test_holds_back`: one triangle only; triangles level; S and P level; opponent as close as S; three highlighted scoring dots; frames disagree — each returns None with a reason naming it.

- [ ] **Step 2: Run** `.venv/bin/python -m tests.test_attribution` — Expected: ImportError on the new names.

- [ ] **Step 3: Implement** the functions above in `capture/attribution.py`.

- [ ] **Step 4: Run** — Expected: `OK - attribution (N tests)`, the 14 existing ones still passing.

- [ ] **Step 5: Commit** — "Scorer colour: shot and shooter from the mini-map, colour by left/right order".

### Task 3: Finder uses the mini-map, falls back to the picture

**Files:**
- Modify: `capture/scorer_colour.py` (`Finder.detect` fills `Person.kit`; `Finder.colour` reads `minimap.read` per frame, calls `decide_minimap`, falls back to `attribution.decide` when `minimap_shot` finds no shot because the map isn't shown)
- Test: `tests/test_indicators.py` (cv2 tests): `test_kit_colour` — a footballer box drawn white under a triangle → `Person.kit` ≈ white.

**Interfaces:**
- Consumes: Task 1 `read`, Task 2 `decide_minimap`, `minimap_shot`; existing `attribution.decide`.
- Produces: `Finder.colour(seg_dir, segments, freeze, pair, others, levels="as_tagged") -> tuple[str | None, str]` unchanged; `why` starts with "mini-map: " or "picture: " so the agent's log says which path decided.

- [ ] **Step 1: Write the failing test** `test_kit_colour`; run it; Expected FAIL.
- [ ] **Step 2: Implement**; run `tests.test_indicators`, `tests.test_attribution`, `tests.test_capture` — Expected all OK.
- [ ] **Step 3: Gate 2 and 3 on the 7 goals** (scratchpad `stage2/eval.py`, once): per goal right / wrong / held back with the reason, and for each goal where both triangles and the map are visible at the kick, the left/right check against labels by eye. Any wrong colour or a failed left/right check: stop and report.
- [ ] **Step 4: Commit** — "Colour finder: mini-map first, picture as fallback".

### Task 4: Docs and full suite

**Files:**
- Modify: `CLAUDE.md` (capture agent bullet on the scorer's colour; tests list gets `tests.test_minimap`), `README.md` (tests list; one sentence that the mini-map must be on, bottom centre).

- [ ] **Step 1: Update docs** with the measured gate results.
- [ ] **Step 2: Run the whole suite** (every `tests.test_*` module in CLAUDE.md) — Expected: all OK.
- [ ] **Step 3: Commit** — "Docs: scorer's colour from the mini-map".
