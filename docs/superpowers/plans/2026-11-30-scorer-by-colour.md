# Scorer by colour, part 1: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Goals carry a controller colour and the in-game footballer. Each match links colours to people, so linked colours name the scorer. The capture agent reads the game's scorer banner and fills in the footballer.

**Architecture:**
- **Server:** a small `app/colours.py` holds the palette, the link validation, the "fill scorers from links" rule and the pre-filled suggestion. `app/main.py` exposes it, through new event fields, `PUT /api/matches/{id}/colours`, and `colours` in the state.
- **Capture agent:** `capture/banner.py` reads the scorer banner from text boxes, as a pure parser plus a reader over the buffered video. The agent runs it as a job after each goal.
- **Pages:** shared display helpers in `static/js/common.js`, used by `/hq`, `/remote`, `/screen`, `/highlights` and the reel.

**Tech Stack:** Python 3 / FastAPI / SQLite, plain JS/CSS (no build), macOS Vision via `capture/vision.py`, ffmpeg.

**Spec:** `docs/superpowers/specs/2026-11-30-scorer-by-colour-design.md`

## Global Constraints

- Palette, in this order everywhere: `yellow`, `blue`, `red`, `violet`.
- No new Python dependencies (no numpy/OpenCV in the project). Tests are plain scripts with `assert`, run as `.venv/bin/python -m tests.<name>`, ending in a `print("OK - ...")`.
- A hand-picked scorer is never overwritten by a colour link. `events.player_source` is `""` for typed or picked, `"color"` for filled from a link.
- Unknown footballer stays empty: never guess a name.
- Copy is plain sentence case; no all-caps labels, no "·"-joined meta strings. The footballer reads "as Mbappe".
- Bump the `?v=` of every changed CSS/JS file in the pages that load it.
- UI testing on the scratch server only (`FIFA_HQ_DATA=…/scratchpad/fifa-ui`, port 8010, launch config `fifa-ui`), never on `data/`.

## Review Focus

1. **A hand-picked scorer, then a link change** for that colour: the name must stay. Test in Task 1.
2. **A colour linked to someone of the other pair:** the goal is credited as "own goal" (the side that benefits keeps it). Test in Task 1.
3. **One person given two colours, or an unknown colour:** the API refuses with 400, and the UI moves a colour instead of duplicating it. Test in Task 1.
4. **OCR lookalikes in the banner** (Cyrillic "МВAPРЕ", stray sponsor text, a minute that doesn't match the goal): the result is normalised to "MBAPPE", or None. Never a sponsor word. Test in Task 2.
5. **Undo of a deleted goal** re-adds it with its colour and footballer: `EventIn` accepts both. Test in Task 1.

---

### Task 1: Colours on events, links per match (server)

**Files:**
- Create: `app/colours.py`
- Modify: `app/db.py` (MIGRATIONS), `app/main.py` (EventIn, add_event, EventPatch, api_edit_event, event_json, match_json/build_state, api_start, new endpoint), `app/scoring.py` (apply_tally sets `player_source=''` when it names a goal)
- Test: `tests/test_colours.py`

**Interfaces:**
- Produces:
  - `app.colours.PALETTE: tuple[str, ...] = ("yellow", "blue", "red", "violet")`.
  - `app.colours.check_links(links: dict[str, str]) -> dict[str, str]`: strips names and drops empty ones. Raises `ValueError` (message "Each person gets one colour." / "Unknown colour: X") for an unknown colour or a name used twice (case-insensitive).
  - `app.colours.fill_scorers(conn, match_id: int) -> int`: applies the match's links to its goal events (rule below) and returns how many changed.
  - `app.colours.suggest(conn, match) -> dict[str, str]`: each pair's links from that pair's last match with links (latest `started_at`). A colour already taken by the home pair is dropped for the away pair. Only the pair's own players are carried over.
  - DB:
    - `events.color TEXT NOT NULL DEFAULT ''`
    - `events.footballer TEXT NOT NULL DEFAULT ''`
    - `events.player_source TEXT NOT NULL DEFAULT ''`
    - `matches.colours TEXT NOT NULL DEFAULT ''` (JSON)
  - API:
    - `PUT /api/matches/{id}/colours` with body `{"colours": {"blue": "Kuba"}}`. It stores the links (any status), calls `fill_scorers`, broadcasts, and returns `{"ok": true}`. It answers 400 with the `ValueError` message.
    - `EventIn` and `EventPatch` gain `color: str | None` (pattern `^(|yellow|blue|red|violet)$`) and `footballer: str | None` (max 40).
    - Setting `color` calls `fill_scorers`. Setting `player` sets `player_source=''`.
  - State:
    - each event gets `color`, `footballer` and `player_source`;
    - each match gets `colours: dict` and `colours_set: bool`. A match with no stored links but both teams known gets `colours = suggest(...)` and `colours_set = False`.
    - `api_start` stores the suggestion when the match has no links yet.

**The fill rule** (`fill_scorers`): for each goal event of the match with a non-empty `color`, when `player_source == "color"` or `player == ""`:
- **No link for that colour:** if `player_source == "color"`, clear `player` and `player_source`.
- **Linked person in the event's own pair** (the side's `teams.player1/player2`, case-insensitive): `player = person`, `player_source = "color"`.
- **Linked person in the other pair:** `player = "own goal"`, `player_source = "color"`.
- **Linked person in neither pair:** `player = person`, `player_source = "color"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_colours.py` (same setup style as `tests/test_undo.py`: temp `FIFA_HQ_DATA`, `asyncio.run`). Pairs "Kuba & Petr" (players Kuba, Petr) v "Ota & Eva" (Ota, Eva), league, one match kicked off.
  - `test_check_links`:
    - `check_links({"blue": " Kuba ", "red": ""}) == {"blue": "Kuba"}`;
    - `{"blue": "Kuba", "red": "kuba"}` raises ValueError;
    - `{"green": "Kuba"}` raises ValueError.
  - `test_colour_names_the_scorer`:
    - add a home goal with `color="blue"`; PUT links `{"blue": "Kuba"}`. Then the event has `player == "Kuba"` and `player_source == "color"`.
    - PUT `{"blue": "Petr"}` → `"Petr"`.
    - PUT `{}` → `player == ""`.
  - `test_hand_pick_wins`:
    - goal with `color="red"`, PATCH `player="Petr"`, then PUT `{"red": "Kuba"}`. The player stays "Petr" and `player_source == ""`.
  - `test_other_pair_is_own_goal`:
    - home goal `color="violet"`, links `{"violet": "Ota"}` → `player == "own goal"`.
  - `test_put_rejects_duplicates`:
    - PUT `{"blue": "Kuba", "red": "Kuba"}` → HTTPException 400.
  - `test_suggest_from_last_match`:
    - after match 1 is confirmed with links `{"blue": "Kuba", "red": "Petr", "yellow": "Ota", "violet": "Eva"}`, `build_state()` shows the next match between the same pairs with `colours_set is False` and those four links.
    - kicking it off stores them (`colours_set is True`).
  - `test_undo_readd_keeps_colour`:
    - POST an event with `color="yellow", footballer="MBAPPE"` → both are stored.

- [ ] **Step 2: Run it to make sure it fails**

Run: `.venv/bin/python -m tests.test_colours`
Expected: ImportError / AttributeError on `app.colours`.

- [ ] **Step 3: Implement** `app/colours.py` and the `app/main.py`, `app/db.py` and `app/scoring.py` changes per the Interfaces above. In `apply_tally`, every `UPDATE events SET player=…` also sets `player_source=''`.

- [ ] **Step 4: Run the new test and the related suites**

Run:
- `.venv/bin/python -m tests.test_colours`
- `.venv/bin/python -m tests.test_scoring`
- `.venv/bin/python -m tests.test_db`
- `.venv/bin/python -m tests.test_undo`

Expected: all `OK`.

- [ ] **Step 5: Commit** `app/colours.py app/db.py app/main.py app/scoring.py tests/test_colours.py`: "Colours on goals, colour links per match".

---

### Task 2: Reading the game's scorer banner

**Files:**
- Create: `capture/banner.py`, `tests/data/banner_boxes.json`
- Test: `tests/test_banner.py`

**Interfaces:**
- Produces:
  - `capture.banner.scorer(frames: list[list[tuple[float, float, float, float, str]]], minute: int | None) -> str | None`. `frames` is the text boxes of each frame, normalised `(x, y, w, h, text)` with y from the top, exactly as `capture.vision.read` returns them.
  - `capture.banner.read(seg_dir, segments, start: float, end: float, minute: int | None, fps: float = 2.0) -> str | None`: decodes the buffered segments between `start` and `end` (stream seconds) at `fps`, full frame, BGRA, through ffmpeg (same concat approach as `recorder.cut_clip`, no re-encode to disk). It runs `vision.read` on each frame and returns `scorer(...)`.

**The parse rule** (`scorer`):
- **Minute mark:** a box whose stripped text matches `^(\d{1,3})(\+\d{1,2})?'$`. When `minute` is given, it must be within 2 of it.
- **Name:** the nearest box on the same line (|centre y difference| < 0.6 × the taller box height), within 0.2 of the frame width to the left or right. After normalising, its text is 3+ characters of letters, spaces, `.`, `-` or `'`.
- **Normalising:**
  - map Cyrillic lookalikes to Latin (`А В Е К М Н О Р С Т Х` → `A B E K M H O P C T X`, and their lowercase);
  - uppercase;
  - collapse spaces;
  - strip trailing punctuation.
- **Ignore** names containing any of `LIGUE`, `UBER`, `EATS`, `PARIS SG`, `SPORTS`, `AIRWAYS`, `QATAR`, `.COM`.
- **Result:** the name read in the most frames wins; ties go to the earliest. With fewer than 2 frames agreeing, return None.

- [ ] **Step 1: Create the fixture** `tests/data/banner_boxes.json` from the spike's recorded Vision output (`/private/tmp/claude-501/-Users-jakubhruska-Desktop--claude-fifa-hq/8f45e63d-0622-4d93-879c-ddd95746152b/scratchpad/spike/ocr.json`, boxes in pixels of 1280×720).
  - For goals `165.3, 209.4, 682.5, 753.8, 920.5, 1084.2`, keep the frames with `g+2 <= t <= g+12`, with boxes normalised by 1280/720.
  - Store as `{"goals": [{"at": 165.3, "minute": 20, "frames": [...]}, ...]}`.
  - Minutes: 165.3→20, 209.4→25, 682.5→79, 753.8→87, 920.5→98, 1084.2→112.
  - Add a synthetic goal `{"at": 0, "minute": 50, "frames": [...]}`: three frames with `"20'"` / `"MВAPРЕ"` (Cyrillic) on one line, to test that a mismatched minute is refused.

- [ ] **Step 2: Write the failing tests** in `tests/test_banner.py`.
  - `test_reads_mbappe`: `scorer(frames, minute) == "MBAPPE"` for the goals at 165.3, 682.5, 920.5 and 1084.2.
  - `test_never_a_sponsor`: for every fixture goal, the result is None or contains none of the ignore words.
  - `test_minute_must_match`: the synthetic goal with `minute=50` gives None; with `minute=20` it gives `"MBAPPE"` (lookalikes normalised).
  - `test_one_frame_is_not_enough`: a single frame with `"20'"` / `"MBAPPE"` gives None.

- [ ] **Step 3: Run it to make sure it fails**

Run: `.venv/bin/python -m tests.test_banner`
Expected: ModuleNotFoundError `capture.banner`.

- [ ] **Step 4: Implement** `capture/banner.py` per the Interfaces and the parse rule. `read()` imports `vision` lazily, so the tests run without macOS Vision.

- [ ] **Step 5: Run the tests**

Run: `.venv/bin/python -m tests.test_banner`
Expected: `OK - banner`. Print what the 209.4 and 753.8 goals give, for the report; they are not asserted.

- [ ] **Step 6: Commit** `capture/banner.py tests/test_banner.py tests/data/banner_boxes.json`: "Read the game's scorer banner".

---

### Task 3: The agent fills in the footballer

**Files:**
- Modify: `capture/agent.py` (a banner job per logged goal; segment pruning keeps its window), `capture/client.py` (new call)
- Test: `tests/test_capture.py` (new tests)

**Interfaces:**
- Consumes: `capture.banner.read(seg_dir, segments, start, end, minute)` from Task 2; `PATCH /api/events/{id}` with `footballer` from Task 1.
- Produces:
  - `HQClient.set_footballer(event_id: int, name: str) -> None`: PATCH `/api/events/{event_id}` with `{"footballer": name}`.
  - `Agent.banner_jobs: list[BannerJob]`, with `BannerJob(event_id: int, goal_time: float, minute: int | None)`.
  - A job runs in `run_jobs` once the buffered video reaches `goal_time + 12`, or at `final=True`. It reads `banner.read(seg_dir, segs, goal_time + 2, goal_time + 12, minute)` and on a name calls `set_footballer`. On None it logs "no scorer banner read".
  - `_prune` keeps segments back to the oldest pending banner job's `goal_time + 2`.
  - Both the "add" and the "attach" goal paths queue a banner job.

- [ ] **Step 1: Write the failing tests** in `tests/test_capture.py`.
  - `test_client_set_footballer`: against the existing `_Fake` server, add `do_PATCH` recording the call. `set_footballer(7, "MBAPPE")` sends PATCH `/api/events/7` with `{"footballer": "MBAPPE"}`.
  - `test_banner_job_runs_after_the_window`:
    - Build an `Agent` with a fake client (records `set_footballer`).
    - Monkeypatch `capture.banner.read` to return `"MBAPPE"`, and `recorder.read_segment_list` to return segments up to stream time 100.
    - Queue `BannerJob(5, 80.0, 20)`: after `run_jobs(100)` the client got `(5, "MBAPPE")`.
    - Queue `BannerJob(6, 95.0, 30)`: after `run_jobs(100)` nothing happens yet; after `run_jobs(100, final=True)` it is sent.

- [ ] **Step 2: Run it to make sure it fails**

Run: `.venv/bin/python -m tests.test_capture`
Expected: AttributeError (`set_footballer` / `BannerJob`).

- [ ] **Step 3: Implement** per the Interfaces.

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m tests.test_capture`
Expected: `OK - capture (… tests)`.

- [ ] **Step 5: End to end on a recording** (scratch server on :8010, as in CLAUDE.md "End to end"):
  - Use the friendly recording (Man City v Milan, pairs with clubs Manchester City / Milan).
  - Run `.venv/bin/python -m capture.agent --file "_testFootage/FC 24 PS4 - Man City vs Milan | Friendly Match 2024.mp4" --server http://localhost:8010`.
  - Expected: the 3 goals as before, plus a "footballer" line per goal or "no scorer banner read". Report which; the friendly display's banner may differ from Ligue 1.

- [ ] **Step 6: Commit** `capture/agent.py capture/client.py tests/test_capture.py`: "Agent fills in the footballer from the game's banner".

---

### Task 4: Pages: colour links, colour dots on goals, names everywhere

**Files:**
- Modify:
  - `static/js/common.js`: `PALETTE`, `colourName`, `scorerName`, `scorerLine`.
  - `static/css/base.css`: colour tokens and `.cdot`.
  - `static/js/hq.js`: the colour row, goal-row dots, new actions, undo re-add with colour and footballer.
  - `static/css/hq.css`: colour row and dot layout.
  - `static/js/screen.js`, `static/js/highlights.js`, `static/js/reel.js`: use `scorerName` and `scorerLine`.
  - `static/hq.html`, `static/remote.html`, `static/screen.html`, `static/highlights.html`, `static/reel.html`, `static/index.html`, `static/archive.html`: `?v=` bumps.

**Interfaces:**
- Consumes: the state fields and endpoints from Task 1.
- Produces (in `HQ`):
  - `PALETTE` (same order as the server);
  - `colourName(c) -> "Blue"`;
  - `scorerName(e) -> string`: `e.player` ("Own goal" for own goals), else `colourName(e.color)`, else "";
  - `scorerLine(e) -> string`: `scorerName`, plus `", as Mbappe"` when `e.footballer`, with the footballer in title case.
- Colour tokens on `:root`:
  - `--ctl-yellow: #ffd23f`
  - `--ctl-blue: #3d8bff`
  - `--ctl-red: #e5484d`
  - `--ctl-violet: #a463f2`
- `.cdot` is a round button 28 px (40 px tap target), filled with its colour when on and outlined when off.

**Behaviour:**
- **"Colours" row**, in `nextView`, `liveView` and `confirmView`, for both pairs' players:
  - one line per person: the name, then the four dots;
  - the dot of that person's colour is on;
  - tapping a dot gives that colour to that person, taking it from whoever had it, and the person's previous colour is freed. It PUTs the whole map. Toast: "Blue is Kuba", with Undo restoring the previous map;
  - while `colours_set` is false, a muted line says "From their last match" above the row.
- **Goal rows** (`scorersForm` and the events list):
  - four small dots after the minute; the event's colour is on; tapping PATCHes `color` (tapping the on dot clears it);
  - the footballer shows as "as Mbappe" in muted text;
  - the player chips stay;
  - the "named" count counts `scorerName(e)` non-empty only when `e.player` is set (a colour alone isn't a name).
- **Undo of a deleted goal:** the re-POST includes `color` and `footballer`.
- **Everywhere a scorer is shown** (`/screen` board events, goal takeover line, replay caption; `/highlights` timeline and clips; reel caption; `/hq` events list): use `scorerName` / `scorerLine` instead of `e.player`.

- [ ] **Step 1: Implement** the helpers, CSS and views per the above.

- [ ] **Step 2: Check syntax**

Run: `for f in common hq screen highlights reel archive; do node --check static/js/$f.js; done`
Expected: no output.

- [ ] **Step 3: Check in the browser** on the scratch server (seed with `$S/seed.sh 2`, PIN 4242), at 1512×900 and at 375 px:
  - links set on the next-up panel survive kick-off;
  - a goal with the blue dot shows "Kuba" once Blue = Kuba, and "Blue" when unlinked;
  - a hand-picked scorer stays when the link changes;
  - PATCH a footballer through the API and see "Kuba, as Mbappe" on `/hq`, on the `/screen` replay caption (attach any clip) and on `/highlights`.

- [ ] **Step 4: Commit** the static files: "Colour links and colour dots on goals".

---

### Task 5: Docs and the full check

**Files:**
- Modify: `CLAUDE.md`, `README.md`, `TODO.md`

- [ ] **Step 1: Update the docs.**
  - `CLAUDE.md`: under Key concepts, events now have `color`, `footballer` and `player_source`, and matches have `colours` (`app/colours.py`, fill rule in one line). Under the capture agent, the banner job (`capture/banner.py`). Add `tests.test_colours` and `tests.test_banner` to the test list.
  - `README.md`: a short "Colours" paragraph under "During each match".
  - `TODO.md`: mark "Name scorers… (tier 2)" as split. Part 1 is done. Part 2 is "detect the scorer's colour from the picture", which needs a 1080p 2v2 recording from the capture card with the player indicator showing names and the mini-map at full strength.

- [ ] **Step 2: Run every suite**

Run: `for t in test_db test_engine test_scoring test_archive test_teams test_schedule test_consoles test_importer test_capture test_scorebug test_undo test_bracket test_colours test_banner; do .venv/bin/python -m tests.$t | tail -1; done`
Expected: every line `OK - …`.

- [ ] **Step 3: Commit** the docs: "Docs: scorer by colour, part 1".
