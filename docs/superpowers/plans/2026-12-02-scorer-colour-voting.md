# Scorer's colour by vote Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Name the scorer's controller colour by a vote of three voters (mini-map glow, mini-map order plus picture triangle, picture kick), deciding only when two agree and none disagrees.

**Architecture:** Per-frame shared readings (YOLO people and ball, triangles, kit colours, a small tracker, the mini-map) feed pure voter functions in `capture/attribution.py`; `vote()` combines them; `capture/scorer_colour.Finder.colour` builds the readings and returns `(colour, why)` with every voter's answer. The agent is unchanged.

**Tech Stack:** Python 3.12, numpy 1.26, opencv-headless 4.11, Ultralytics YOLO11s (existing); no new dependency.

**Spec:** `docs/superpowers/specs/2026-12-02-scorer-colour-voting-design.md` (builds on `docs/superpowers/specs/2026-12-01-minimap-scorer-design.md`; supersedes `docs/superpowers/plans/2026-12-01-minimap-scorer.md`, whose Task 1 gate is recorded: circle highlights readable, triangle highlights not).

## Global Constraints

- Nothing in `app/` changes: the guess goes through `color_if_empty` (empty colour only, scoring pair's colours only, `color_source = auto`).
- Window: 4 s before `Goal.freeze` to 0.5 s after, 15 fps (existing `scorer_colour.BEFORE`, `AFTER`, `FPS`).
- Mini-map positions in pitch metres (105 x 68); picture distances in footballer heights. Mini-map box `RADAR = (0.414, 0.785, 0.586, 0.981)`; pitch inside its 720p crop (221 x 141 px): x 12.5-207.5, y 12-117.5 (measured 2026-12-01).
- Thresholds only from measurements on frames, each commented with its source; nothing tuned on the 7 goals' outcomes.
- Vote: decide when ≥ 2 of A, B, C name the same colour and none names the other; D is logged only.
- Gates: any wrong colour from the vote on the 7 goals → stop and report. Left/right check fails → B switched off, reported.
- Plain assert test scripts; cv2 tests print SKIP without the vision extras.

## Review Focus

1. A pass then the shot (97' tap-in): the mini-map run must be cut at the turn, and the partner-as-close check must hold back.
2. The mini-map fading inside the window: A and B abstain, C alone can't decide.
3. A tracked person whose triangle was read in two colours (crossing players): no pooled colour.
4. The picture's shot far from the mini-map's K: C abstains.
5. Similar kits (shape-to-pair undecided): A and B abstain.

---

### Task 1: Mini-map reader

**Files:** Create `capture/minimap.py`; Test `tests/test_minimap.py`

**Interfaces — Produces:**
- `@dataclass Dot: x: float; y: float; shape: str; kit: tuple[int, int, int]; highlighted: bool; glow: str | None` (`shape` "circle" | "triangle"; `glow` one of the palette when its colour can be told, else None).
- `@dataclass MiniMap: shown: bool; ball: tuple[float, float] | None; dots: list[Dot]`
- `read(frame) -> MiniMap`

- [ ] **Step 1: Measure on the recording** (scratchpad): plain circle (white core, dark outline ring), highlighted circle (no dark ring; yellow-green glow = yellow, pink-red glow = red), triangle (dark centre, light outline), cross (hue 23-26, sat 170-180, val 195-200, ~30 px), "shown" = pitch box darker than its surround (V ~116 vs ~139). Write the values with their source into `minimap.py`.
- [ ] **Step 2: Failing tests** with drawn mini-maps at `RADAR` in a 1280x720 frame: `test_ball_in_metres` (cross at the centre spot → within 2 m of (52.5, 34)); `test_shapes` (circles and triangles found with their kit colours); `test_highlighted_circles` (pink-red glow → highlighted, glow "red"; yellow-green → "yellow"; plain with dark ring → not highlighted, glow None); `test_cross_glow_is_not_a_highlight` (plain circle touching the cross stays plain); `test_not_shown` (no darker pitch box → `shown` False, ball None).
- [ ] **Step 3: Run** `.venv/bin/python -m tests.test_minimap` → fails (no module).
- [ ] **Step 4: Implement** `read`: HSV masks and connected components inside the pitch box; shape by fill ratio of the bounding box; circle highlighted when its ring (1-2 px outside the white core) has no dark pixels; glow from the ring's median hue; pixels of the cross blob dilated 2 px left out.
- [ ] **Step 5: Run** → `OK - minimap (5 tests)`. **Commit** "Mini-map reader".

### Task 2: Tracker and pooled marker colour

**Files:** Create `capture/tracking.py`; Test `tests/test_tracking.py`

**Interfaces — Produces:**
- `track(frames: list[attribution.Frame], fps: float) -> None` — sets `Person.track: int` on every person (new field on `attribution.Person`, default -1).
- `pooled_colours(frames) -> dict[int, str | None]` — per track id: the most read colour; None if two colours were each read more than once.

- [ ] **Step 1: Failing tests:** `test_follows_a_walking_player` (one box moving 0.01 per frame keeps one id over 20 frames); `test_two_players_cross` (two boxes passing each other keep their ids); `test_survives_short_misses` (box missing for 3 frames at 15 fps keeps its id; missing 8 frames → new id); `test_pooled_colour` (readings yellow, None, yellow → yellow; yellow×2 and red×2 → None).
- [ ] **Step 2: Run** `.venv/bin/python -m tests.test_tracking` → fails.
- [ ] **Step 3: Implement**: greedy matching by box overlap (IoU ≥ 0.3), else nearest feet within 1.5 footballer heights; tracks kept through ≤ 0.3 s of misses.
- [ ] **Step 4: Run** → `OK - tracking (4 tests)`. **Commit** "Tracker: follow footballers across the window".

### Task 3: Voters and the vote

**Files:** Modify `capture/attribution.py` (add; `decide` stays); Test `tests/test_attribution.py`

**Interfaces:**
- Consumes: Task 1 `Dot`, `MiniMap` (tests build them directly), Task 2 `Person.track`, `pooled_colours`.
- Produces: `Person.kit: tuple | None = None`; `Vote = tuple[str | None, str]`;
  - `map_shot(maps, fps) -> int | None` (last fast run of the ball, cut at turns over 45°, ending at a goal mouth; None if the map isn't shown at its start);
  - `pair_shapes(maps, frames, pair, others) -> dict | None` ({"pair": shape, "others": shape});
  - `map_shooter(maps, k, shape, other_shape) -> tuple[Dot, Dot | None] | str` (S and the partner P, or the hold-back reason: opponent as close, nobody within reach, partner about as close, not exactly two highlighted);
  - `voter_a(maps, k, shapes, pair) -> Vote`, `voter_b(maps, frames, k, shapes, pair) -> Vote`, `voter_c(frames, fps, pair, others, k) -> Vote`, `voter_d(maps, frames, k, shapes, pair) -> Vote`;
  - `vote(a, b, c, d) -> Vote` (rule in Global Constraints; `why` lists "A: …; B: …; C: …; D: …").
- Constants with comments: `MAP_SHOT_SPEED`, `GOAL_MARGIN`, `REACH_M`, `PARTNER_RATIO = 1.5`, `LEVEL_M`, `LEVEL_H`, `KICK_AGREE = 0.3` s.

- [ ] **Step 1: Failing tests** (made-up readings): `test_map_shot_to_either_goal`; `test_map_pass_then_shot_is_cut` (run turns 90° then flies into the goal → kick at the turn); `test_map_pass_away_from_goal` → None; `test_map_hidden_at_kick` → None; `test_pair_shapes` (and similar kits → None); `test_shooter_hold_backs` (each of the four reasons); `test_voter_a` (glow red on S → "red"; glow None → can't tell); `test_voter_b_order` (and level → can't tell); `test_voter_c_needs_its_own_shot` (no picture shot → can't tell; picture kick 0.5 s from K → can't tell; within 0.2 s → its colour); `test_voter_c_pooled_colour` (shooter's triangle read in 1 of 5 frames still votes 5 times); `test_vote` (A+B agree → colour; A vs C disagree → None; C alone → None; D never counts).
- [ ] **Step 2: Run** `.venv/bin/python -m tests.test_attribution` → fails on the new names.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → OK, the existing 14 tests still passing. **Commit** "Scorer colour: four voters and the vote".

### Task 4: The finder builds the readings and votes

**Files:** Modify `capture/scorer_colour.py`; Test `tests/test_indicators.py` (`test_kit_colour`: a white box under a triangle → `Person.kit` ≈ white, grass left out)

**Interfaces — Consumes:** Tasks 1-3. **Produces:** `Finder.colour(...)` unchanged signature, `why` from `vote`.

- [ ] **Step 1: Failing test** `test_kit_colour`; run; FAIL.
- [ ] **Step 2: Implement**: `detect` fills `kit`; `colour` reads `minimap.read` per frame, runs `tracking.track`, `map_shot`, `pair_shapes` (cached per match on the Finder by the pair's colours), the four voters and `vote`.
- [ ] **Step 3: Run** `tests.test_indicators`, `tests.test_attribution`, `tests.test_tracking`, `tests.test_minimap`, `tests.test_capture` → all OK.
- [ ] **Step 4: Gates on the 7 goals** (scratchpad eval, once): each voter's answer and the vote per goal; the left/right check against labels by eye. Any wrong colour from the vote → stop and report. Left/right fails → B off, report.
- [ ] **Step 5: Commit** "Colour finder: vote of mini-map and picture voters".

### Task 5: Docs and full suite

- [ ] **Step 1:** `CLAUDE.md` (capture agent bullet: the voters, the rule, the measured results; tests list gets `tests.test_minimap`, `tests.test_tracking`), `README.md` (tests list; the mini-map must be on, bottom centre).
- [ ] **Step 2:** Run every `tests.test_*` module → all OK.
- [ ] **Step 3: Commit** "Docs: scorer's colour by vote".
