# FIFA HQ

Local tournament app for 2v2 EA FC 24 couch tournaments on PS4. Fixed pairs, one pair per team. Runs on a laptop (MacBook Pro 2022 is the main machine) and serves pages to devices on the same Wi-Fi. No cloud, no Docker.

## Run and test

- Start: `bash start-mac.command` (creates `.venv`, installs `requirements.txt`, runs `python -m app.main`, keeps the Mac awake). Windows: `start-windows.bat`.
- Port and PIN live in `data/config.json` (created on first run, PIN printed in the terminal).
- Tests: `.venv/bin/python -m tests.test_engine` simulates every format for 2 to 20 teams through to a champion. Run it after any change to `app/engine.py`. Also `tests.test_db`, `tests.test_scoring`, `tests.test_archive`, `tests.test_teams`, `tests.test_schedule`, `tests.test_consoles`, `tests.test_undo`, `tests.test_bracket`, `tests.test_importer` (reads the nine spreadsheets from `~/Downloads`), `tests.test_capture`, `tests.test_scorebug`. Plain scripts with `assert`, no pytest. `tests.night --yes` plays a whole test night through the running app (replaces the tournament: 8 pairs, 2 groups with everyone to the quarter-finals plus 3rd and 5th-8th place, 2 PS4s from 17:00, the three recordings through the capture agent on PS4 1, the rest simulated, times moved so the night starts at 17:00 today, whenever it runs).
- `FIFA_HQ_DATA=/path` runs the app on another data folder (db, config, clips). Use it for UI testing so `data/fifa.db` stays untouched.

## Layout

- `app/main.py`: FastAPI app, REST endpoints, WebSocket hub (`/ws`), page routes, `build_state()` which returns the whole tournament as one JSON object.
- `app/engine.py`: formats, fixture generation (circle-method round robin, snake-draw groups, seeded knockout with byes), standings with tiebreakers, knockout progression.
- `app/db.py`: SQLite schema, settings and in-place migrations (`MIGRATIONS`). Whole tournament and the archive are `data/fifa.db`.
- `app/scoring.py`: scorer and red-card tally (`apply_tally`), never changes the score.
- `app/archive.py`: archive storage (`archive_tournaments` JSON snapshots + `archive_players` rows), all-time stats, archiving the live tournament.
- `app/players.py`: canonical player and club names across tournaments (`canonical()`, `ALIASES`, `canonical_club()`, `CLUB_ALIASES`). `archive.club_stats()` builds the Clubs view from the snapshots.
- `app/importer.py`: one-off import of the old Andel spreadsheets, with per-file layouts, the hand-checked extra-time list and hard checks against the sheets' own numbers.
- `static/`: plain HTML, CSS and JS, no build step, no CDN (fonts are bundled so it works offline).
  - `hq.html` + `js/hq.js`: control page for the laptop (`data-layout="desk"`), PIN protected. Tabs: Matchday (one PS4: match, schedule and standings in three columns; two PS4s: PS4 1, PS4 2 and standings), Schedule (with two PS4s, one row per start time and one column per console, `slotList`), Standings (tables plus the knockout pyramid), Teams and format, Share.
  - `remote.html`: the same `js/hq.js` laid out for a phone (`data-layout="phone"`, bottom tabs). Shared control styles are in `css/hq.css`; each page keeps its own layout CSS.
  - `screen.html` + `js/screen.js`: big-screen display, goal takeovers, replay player. `?console=1|2` is the TV of one PS4 (its match, takeovers and up next); plain `/screen` with two PS4s is the overview for one TV (`overview()`): one scoreboard per PS4 side by side, takeovers and replays from both labelled with the PS4. Takeovers queue one after another; stale ones are dropped (goal or banner after 45 s, replay after 3 min), a backlog of more than 4 drops the kick-off and full-time banners and more than 10 the oldest goals (replays are kept), and a Skip / Skip all bar (Space or → / Esc) shows while one plays. Tables or bracket: a Tables / Bracket / Auto switch in the top bar (keys T, B, A; `?view=`; remembered per console); Auto swaps them all night, the current stage's view 20 s and the other 12 s. The bracket shrinks its text to fit the screen and, when that gives larger text, lays the placement matches out two by two (`fitBracket`).
  - `highlights.html` + `js/highlights.js`: timelines, clips, goal of the tournament vote.
  - `archive.html` + `js/archive.js`: past tournaments and all-time stats, read-only.
  - `reel.html` + `js/reel.js` + `css/reel.css`: the highlights reel (`HQ.Reel(root)`, `update(state)`), every goal clip on a loop; also embedded at the top of `/highlights`.
- Scorers are named per goal event (`PATCH /api/events/{id}` with `player`; "own goal" is credited to the side that benefits). Confirming a result calls `scoring.ensure_goal_events` so a typed-in result has one goal event per goal. Red cards are counted per player with `PUT /api/matches/{id}/tally` and `"goals": null`.
  - `js/common.js`: API helper (sends `X-PIN`), live WebSocket with reconnect, `toast(msg, isError, undo)` (with an Undo button), `ask({title, body, ok, danger})` (styled confirm, returns a Promise), `siteNav(current)` (the shared page links in `.site-top`), `bracket(st, byId, stage)` (the knockout pyramid used by `/hq` and `/screen`: columns from the first round to the final, built back from the final through `W<id>` sources, placement matches in their own column), shared helpers.
  - `index.html`: start page, what's live and links to every page.
- Undo: `hq.js` keeps the last action (`done(msg, undo)`); the toast's Undo, U or Cmd+Z reverses it (delete the event, re-add it, reset or resume the match, `POST /api/matches/{id}/unconfirm`). Unconfirm refuses once a match fed by `W<id>`/`L<id>` has started. Dangerous actions with no undo (reset, delete a pair, start over) use `HQ.ask`.
- Keyboard (laptop only, `onKey` in `hq.js`): G/H goal sheet, 1…n pick the scorer inside it, K kick off, E end match, U undo, ? help, 1/2 choose the console the keys act on.

## Key concepts

- Match status: `scheduled`, `live`, `finished` (ended, waiting for confirmation), `confirmed`, `bye`. One live or finished match per console (`matches.console`, setting `consoles` = 1 or 2); a pair can't be in two at once (`main.busy`).
- Timetable: `engine.timetable()` plans every match (start, end, console) from settings `start_time`, `minutes_per_match` (group), `minutes_per_playoff`, `break_minutes`; played matches keep real times, the final waits for everything else. `engine.assign_consoles()` fixes consoles in advance at generate and when `consoles` changes. `build_state()` adds `planned_start`/`planned_end`, `console_state` (live, finished and next per console) and `timetable_ids`.
- Formats can add `third_place` / `fifth_place` (source `L<match>` = loser); `groups_knockout` with `advance: 3` (2 groups) is the Andel shape: group winners straight to the semis. `advance: 4` (2 groups of 4+) sends the top 4 to the quarter-finals (A1 v B4, B2 v A3, B1 v A4, A2 v B3). `fifth_place` after two quarter-finals is one 5th-place match (`5P`); after four it is 5th-8th place (`P1`, `P2`), then `5P` and `7P`, so every pair plays the same number of matches. Placement matches are listed apart from the bracket (`main.PLACING_NAMES`); `archive._live_placings` reads places from `F`, `3P`, `5P`, `7P`. The final has `short_label` `F` and is always last.
- Each pair plays as one EA FC club all tournament: `teams.club`, set on the Teams tab, plus `teams.code`, the club's code in the game's score display (guessed by `players.guess_code`, editable). Kick-off copies the club into `matches.home_club`/`away_club` (a club sent to `/start` overrides it for that match).
- Events: `goal`, `yellow`, `red`, with `status` provisional or confirmed and `source` manual or auto. Adding or deleting a goal changes the score.
- Knockout slots not filled yet carry `projected` in the state: the pair holding that group position now (`engine.project_src`), once that group has a confirmed result. Winner/loser slots aren't guessed. `/screen` on Auto swaps between the tables and the (projected) bracket.
- Knockout slots are filled from source strings: `S<stage>:<group>:<pos>` (group position), `W<match>` (winner), `BYE`. `engine.resolve()` re-derives them after every result change.
- Formats are JSON in `settings.format`: `league`, `league_playoff`, `groups_knockout`, `knockout`. `engine.recommend(n)` picks the default by team count.
- Standings: 3 points for a win, 1 for a draw; a league/group match with `decided` = `et` or `pens` gives 2 to the winner and 1 to the loser (house rule, setting `group_draws`, `engine.check_result` validates). Then goal difference, goals scored, head-to-head, name.
- Matches also have `note` (free text) and `decided` (NULL, `et`, `pens`). Penalty shoot-outs live in `pen_home`/`pen_away`, never in the score (the old spreadsheets added +1 instead; archived imports keep that).
- The archive is read-only and never touched by Start over, generate or match reset. Archived tournaments are frozen snapshots; `settings.archive_key` links the live tournament to its archive row.
- Every change broadcasts `{"type": "state"}` over `/ws`; pages refetch `/api/state`. Extra messages (`kickoff`, `event`, `fulltime`, `result`, `clip`) drive the big-screen takeovers.

## Design

"Under the lights": a dark navy stand (`--night`, `--night-raised`, `--night-deep`) where only the live or featured match is floodlit as a pitch (`.pitch`: green mowing stripes, chalk halfway line and centre circle). Amber (`--amber`) marks live and the primary action; referee-card yellow and red stay for cards. The TV uses broadcast-style lower thirds for banners and replays. Fonts: Big Shoulders Display (headings, scores) and Barlow (body), bundled. Tokens and shared components (`.btn`, `.chip`, `.site-top`, `#toast`, `dialog.ask`) are in `static/css/base.css`. Keep copy plain and in sentence case; no all-caps labels, no "·"-joined meta strings. Bump the `?v=` on a CSS/JS link when the file changes.

## Capture agent (`capture/`, macOS)

`python -m capture.agent` (or `start-capture.command`). Design: `docs/superpowers/specs/2026-11-29-capture-agent-design.md`.

- One ffmpeg process: the capture card (avfoundation, default name "GC311") or `--file`, written as 2 s H.264 segments (VideoToolbox) with a CSV segment list into `data/segments/<run>/`, plus the score corner (crop, default top-left 30% x 18%, read at 760 x 256) piped out as BGRA at 2 fps.
- `capture/vision.py`: macOS Vision text recognition (pyobjc); `read_frame()` reads once, and if a score is missing reads the inverted picture again (white-on-dark digits come out better) with the league logo blanked for one-row displays. `capture/scorebug.py` `ScoreReader`: works out the display's shape from the two team codes (or two digits): stacked rows (top = home) or one row "CODE score [logo] score CODE" (left = home), remembers where the scores sit for lone digits, gives `logo_area()`. `capture/tracker.py`: a goal = exactly +1 on one side held 3 s; goal time = start of the last hidden stretch of the display (celebration); implausible clocks are ignored.
- All timing is stream time (frame number / fps), so `--file` runs faster than real time and behaves the same.
- `capture/agent.py`: `decide()` posts an auto goal, or attaches the clip to a goal already tapped by hand; clips are cut once the stream passes goal + 8 s (`data/clips/m<match>_<h>-<a>_<n>.mp4`), then attached.
- Team codes: `scorebug.parse` reads the two codes (top = the game's home side). With no live match the agent kicks off the waiting fixture with those codes (`find_fixture`, clock under 2:00); `orientation()` flips goals when the game's home side is the fixture's away pair. `--console N` (default 1).
- Goal timing (`tracker.py`): a reading with one side unread is completed from the known score (a lone 0 is often missed); the friendly display shows the new score before the celebration (goal = first sighting − 4 s), the LaLiga one after it (goal = start of the hidden stretch).
- Uploaded recordings: `POST /api/matches/{id}/video` (raw body, `X-Filename`) saves to `data/uploads/` and runs `capture.agent --file ... --match ID` (`app/videos.py`); a scheduled match becomes finished with the goals found, a confirmed one only gets clips (oldest goal first).
- Tests: `tests/test_capture.py` (recorded Vision output from `_testFootage/`, no Vision/ffmpeg/server needed). `tests/test_scorebug.py` covers the three display shapes. End to end: scratch FIFA HQ on :8010 with two pairs (clubs set) and their fixture waiting, then `--file <footage> --server http://localhost:8010`: the agent kicks off by itself. LaLiga footage (Barcelona v Real Madrid, stacked) → 5 goals ending BAR 2–3 RMA; friendly (Man City v Milan, stacked) → 3 goals ending MCI 1–2 MIL; Premier League (Man City v Arsenal, one row) → 7 goals ending MCI 4–3 ARS.
- Not built yet: naming scorers / cards with a vision AI model (tier 2), Windows.
