# Manual nights Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run a night entered fully by hand: a manual-only switch, 7-8 pairs with everyone or the best 3 through, groups on their own PS4 or shared, a one-screen match sheet for entry and corrections, and a warning when a correction no longer matches the played bracket.

**Architecture:** Engine changes for the 7-pair everyone-through bracket (bye plus a "best losers" source) and group-to-PS4 planning; a `results_by` setting; one `PUT /api/matches/{id}/sheet` that replaces a match's goals and cards and sets its status; `engine.bracket_warnings` in the state; /hq and /remote get the sheet and hide card-only parts in hand mode.

**Tech Stack:** Python 3.12, FastAPI, SQLite, plain HTML/CSS/JS (no build), plain assert test scripts.

**Spec:** `docs/superpowers/specs/2026-12-09-manual-nights-design.md`

## Global Constraints

- Copy in sentence case, plain words, no all-caps labels, no "·"-joined meta strings; bump `?v=` on every changed CSS/JS link.
- `results_by`: `hand` | `card`; `card` for a database that already has a tournament, `hand` after Start over or in a fresh data folder.
- Corrections never change the teams of a played match (`engine.resolve` only re-fills `scheduled` ones); they add a warning instead.
- Save on a live match keeps it live; on a finished, scheduled or confirmed match it confirms, with today's checks (one live or finished match per PS4; a pair not in two at once).
- Card mode keeps today's screens; the sheet and the hidden parts apply in hand mode.
- Run `tests.test_engine` after any change to `app/engine.py`; the whole suite green at the end.

## Review Focus

1. A sheet whose goal lines don't add up to the score (e.g. 2-1 with three goal lines): refused with a clear message, nothing saved.
2. Correcting a quarter-final after its semi-final was played: allowed, the semi keeps its pair, a warning names both matches.
3. Undo after saving a sheet on a match that was not played: the match goes back to not played, its goals and cards gone.
4. 7 pairs, everyone through, with the 5th-place pick: the two quarter-final losers with the best group places play 5th, regardless of which group is the group of 3.
5. Switching `results_by` mid-night: nothing is lost, only shown or hidden.

---

### Task 1: 7 pairs, everyone through

**Files:** Modify `app/engine.py` (`validate`, `_played_quarter_finals`, `_describe`, `generate`, `_add_placing_matches`, `resolve_src`, `describe_src`), `app/archive.py` (`_live_placings`); Test `tests/test_bracket.py`

**Interfaces — Produces:**
- `{"type": "groups_knockout", "groups": 2, "advance": 4}` valid for 7 pairs (groups of 4 and 3); the 3-group's 4th slot is `BYE`, so the 4-group's winner goes straight to the semi-finals; 3 quarter-finals.
- Source `LB<qa>,<qb>,<qc>:<rank>` (rank 1-3): the rank-th best loser of those three matches by group position, then points per match, goal difference per match, goals per match, team name. `resolve_src` gives None until all three are decided.
- With `fifth_place`: `5P` = `LB…:1` v `LB…:2`; the `LB…:3` pair is 7th in `archive._live_placings`.

- [ ] **Step 1: Failing tests** in `tests/test_bracket.py`: `test_seven_everyone_through` (generate with 7 teams, fixed group draw; assert 3 played quarter-finals, the 4-group winner's semi-final slot resolves to him once his group is complete, `describe()` mentions the bye); `test_seven_fifth_place_best_losers` (play groups and QFs with chosen results; assert 5P holds the two losers with the best group places and the third is 7th in the placings); `test_seven_fifth_place_either_group_small` (same with the group of 3 being A, then B).
- [ ] **Step 2: Run** `.venv/bin/python -m tests.test_bracket` → fails.
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run** `tests.test_bracket` and `tests.test_engine` (simulates every format, now including this one) → OK.
- [ ] **Step 5: Commit** "7 pairs, everyone through: a bye for the group of 4's winner, 5th place for the best losers".

### Task 2: Each group on its own PS4

**Files:** Modify `app/engine.py` (`_plan`, `estimate_minutes`); Test `tests/test_schedule.py`

**Interfaces — Produces:** format key `"consoles_by_group": true` (groups_knockout, 2 groups). With 2 PS4s, group A's matches are planned only on PS4 1 and group B's only on PS4 2; playoff matches as today (first free). Ignored with 1 PS4.

- [ ] **Step 1: Failing test** `test_groups_on_their_own_ps4` (8 teams, flag on, 2 consoles: every A match console 1, every B match console 2, both groups end at about the same time, the first playoff starts after both groups plus the break) and `test_flag_ignored_with_one_ps4`.
- [ ] **Step 2: Run** `.venv/bin/python -m tests.test_schedule` → fails.
- [ ] **Step 3: Implement** in `_plan` (a group match waits for its group's console); `estimate_minutes` takes the flag into account.
- [ ] **Step 4: Run** `tests.test_schedule`, `tests.test_consoles`, `tests.test_engine` → OK.
- [ ] **Step 5: Commit** "Groups on their own PS4".

### Task 3: Results entered by hand (setting)

**Files:** Modify `app/db.py` (default and migration), `app/main.py` (`SettingsIn.results_by` pattern `^(hand|card)$`, reset sets `hand`, `build_state()["tournament"]["results_by"]`); Test `tests/test_db.py`

- [ ] **Step 1: Failing tests** `test_results_by_defaults` (fresh data folder → `hand`; a database that had teams before the setting existed → `card`), `test_start_over_sets_hand`, `test_settings_results_by` (PUT `card`/`hand` round-trips; any other value → 422).
- [ ] **Step 2: Run** `.venv/bin/python -m tests.test_db` → fails.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → OK. **Commit** "Setting: results entered by hand or with the capture card".

### Task 4: Match sheet API

**Files:** Modify `app/main.py`; Create `tests/test_sheet.py`

**Interfaces — Produces:**
- `GET /api/matches/{id}/sheet` → `{status, home_goals, away_goals, decided, pen_home, pen_away, note, goals: [{side, player, minute, footballer}], cards: [{side, type, player, minute}]}`.
- `PUT /api/matches/{id}/sheet` with that body (status ignored) plus optional `restore_status` (`scheduled|live|finished|confirmed`, used only by undo). Replaces all goal and card events of the match (source manual); the count of goal lines per side must equal the score (400 "The goals listed don't add up to the score." otherwise); `player` is a player of that side's pair, `"own goal"`, or empty. Live → stays live; finished, scheduled or confirmed → confirmed through the same checks and `engine.resolve` as `/result` (scheduled: `busy()`). `restore_status: "scheduled"` resets the match to not played. Broadcasts what `/result` and `/events` broadcast today. Returns `{ok: true, before: <the sheet before, with status>}` for undo.

- [ ] **Step 1: Failing tests** in `tests/test_sheet.py`: `test_sheet_confirms_a_typed_in_match`, `test_goals_must_add_up` (Review Focus 1), `test_live_stays_live`, `test_correction_replaces_goals_and_cards`, `test_undo_restores_not_played` (Review Focus 3), `test_busy_pair_refused`.
- [ ] **Step 2: Run** `.venv/bin/python -m tests.test_sheet` → fails.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests.test_sheet`, `tests.test_undo`, `tests.test_scoring`, `tests.test_colours` → OK.
- [ ] **Step 5: Commit** "Match sheet: enter or correct a whole match at once".

### Task 5: Warnings when the bracket no longer matches

**Files:** Modify `app/engine.py` (`bracket_warnings`), `app/main.py` (`build_state()["warnings"]`); Test `tests/test_bracket.py`

**Interfaces — Produces:** `engine.bracket_warnings(conn) -> list[str]`: for every non-scheduled match with a `S…`, `W…`, `L…` or `LB…` source whose source now resolves to another pair than the one that played it, one sentence naming the source and both pairs, e.g. "Group A has changed since the playoffs were drawn: Kuba & Petr are now 2nd but played Quarter-final 1 as A3." and "Quarter-final 1 has changed since Semi-final 1 was played: Ota & Eva won it, but Kuba & Petr played the semi-final."

- [ ] **Step 1: Failing tests** `test_warning_after_group_correction` (swap 2nd and 3rd of a group after its QF was played: one warning; correct it back: none), `test_warning_after_quarter_final_correction` (Review Focus 2).
- [ ] **Step 2: Run** `tests.test_bracket` → fails. **Step 3: Implement.** **Step 4: Run** `tests.test_bracket`, `tests.test_engine` → OK.
- [ ] **Step 5: Commit** "Warn when a correction no longer matches the played bracket".

### Task 6: /hq and /remote in hand mode

**Files:** Modify `static/js/hq.js`, `static/css/hq.css`, `static/hq.html`, `static/remote.html` (version bumps)

**Interfaces — Consumes:** Tasks 1-5 (`results_by`, `consoles_by_group`, the sheet endpoints, `warnings`).

- [ ] **Step 1: Teams and format tab:** "Results" choice (entered by hand / with the capture card) via `PUT /api/settings`; for 7-8 pairs the format asked as "Who goes to the playoffs" (everyone, best 3 of each group, best 2, group winners) and, with 2 PS4s, "Groups on the PS4s" (each group on its own PS4, both groups share both PS4s), built into the format sent to generate.
- [ ] **Step 2: Hand mode hides** video upload, clips and clip links, "auto" and "colour from the video" labels, the colours section and colour chips in the goal dialog, capture help text.
- [ ] **Step 3: The match sheet** (`sheetForm(m)`), laid out for desk and phone: score steppers; a goal line per goal (scorer select with the pair's two players and own goal, optional minute, optional footballer); cards (add yellow/red, player, minute); extra time or penalties with the shoot-out score; note; Save with a toast and Undo (re-PUT `before` with `restore_status`). In hand mode it appears on a live match (button "Match sheet"), replaces the confirm view of a finished match, replaces "Enter the result without live tracking" on a scheduled one, and replaces the correction forms on a played one.
- [ ] **Step 4: Warnings** shown at the top of Matchday, Schedule and Standings when `st.warnings` is not empty.
- [ ] **Step 5: Verify in the browser** on a scratch app (`FIFA_HQ_DATA`, port 8010): 8 pairs, hand mode, each group on its own PS4, everyone through; type in two group matches by sheet on /hq and one on /remote (phone width), correct one after a playoff match, see the warning, undo a save. Card mode still shows today's screens. No console errors.
- [ ] **Step 6: Commit** "/hq and /remote: manual nights (match sheet, hand mode, new format questions, warnings)".

### Task 7: Docs and the whole suite

- [ ] **Step 1:** `CLAUDE.md` (results_by, consoles_by_group, the 7-pair everyone-through format, the sheet endpoints, bracket warnings, `tests.test_sheet`), `README.md` (running a manual night; the format questions).
- [ ] **Step 2:** Run every `tests.test_*` module → all OK.
- [ ] **Step 3: Commit** "Docs: manual nights".
