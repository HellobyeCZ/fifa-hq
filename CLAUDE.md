# FIFA HQ

Local tournament app for 2v2 EA FC 24 couch tournaments on PS4. Fixed pairs, one pair per team. Runs on a laptop (MacBook Pro 2022 is the main machine) and serves pages to devices on the same Wi-Fi. No cloud, no Docker.

## Run and test

- Start: `bash start-mac.command` (creates `.venv`, installs `requirements.txt`, runs `python -m app.main`, keeps the Mac awake). Windows: `start-windows.bat`.
- Port and PIN live in `data/config.json` (created on first run, PIN printed in the terminal).
- Tests: `.venv/bin/python -m tests.test_engine` simulates every format for 2 to 20 teams through to a champion. Run it after any change to `app/engine.py`. Also `tests.test_db`, `tests.test_scoring`, `tests.test_archive`, `tests.test_importer` (reads the nine spreadsheets from `~/Downloads`). Plain scripts with `assert`, no pytest.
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
  - `hq.html` + `js/hq.js`: control page for the laptop (`data-layout="desk"`: Matchday = match, fixtures and standings in three columns; Teams and format; Share), PIN protected.
  - `remote.html`: the same `js/hq.js` laid out for a phone (`data-layout="phone"`, bottom tabs). Shared control styles are in `css/hq.css`; each page keeps its own layout CSS.
  - `screen.html` + `js/screen.js`: big-screen display, goal takeovers, replay player.
  - `highlights.html` + `js/highlights.js`: timelines, clips, goal of the tournament vote.
  - `archive.html` + `js/archive.js`: past tournaments and all-time stats, read-only.
  - `reel.html` + `js/reel.js` + `css/reel.css`: the highlights reel (`HQ.Reel(root)`, `update(state)`), every goal clip on a loop; also embedded at the top of `/highlights`.
- Scorers are named per goal event (`PATCH /api/events/{id}` with `player`; "own goal" is credited to the side that benefits). Confirming a result calls `scoring.ensure_goal_events` so a typed-in result has one goal event per goal. Red cards are counted per player with `PUT /api/matches/{id}/tally` and `"goals": null`.
  - `js/common.js`: API helper (sends `X-PIN`), live WebSocket with reconnect, shared helpers.

## Key concepts

- Match status: `scheduled`, `live`, `finished` (ended, waiting for confirmation), `confirmed`, `bye`. Only one match can be live or finished at a time.
- Each pair plays as one EA FC club all tournament: `teams.club`, set on the Teams tab. Kick-off copies it into `matches.home_club`/`away_club` (a club sent to `/start` overrides it for that match).
- Events: `goal`, `yellow`, `red`, with `status` provisional or confirmed and `source` manual or auto. Adding or deleting a goal changes the score.
- Knockout slots are filled from source strings: `S<stage>:<group>:<pos>` (group position), `W<match>` (winner), `BYE`. `engine.resolve()` re-derives them after every result change.
- Formats are JSON in `settings.format`: `league`, `league_playoff`, `groups_knockout`, `knockout`. `engine.recommend(n)` picks the default by team count.
- Standings: 3 points for a win, 1 for a draw; a league/group match with `decided` = `et` or `pens` gives 2 to the winner and 1 to the loser (house rule, setting `group_draws`, `engine.check_result` validates). Then goal difference, goals scored, head-to-head, name.
- Matches also have `note` (free text) and `decided` (NULL, `et`, `pens`). Penalty shoot-outs live in `pen_home`/`pen_away`, never in the score (the old spreadsheets added +1 instead; archived imports keep that).
- The archive is read-only and never touched by Start over, generate or match reset. Archived tournaments are frozen snapshots; `settings.archive_key` links the live tournament to its archive row.
- Every change broadcasts `{"type": "state"}` over `/ws`; pages refetch `/api/state`. Extra messages (`kickoff`, `event`, `fulltime`, `result`, `clip`) drive the big-screen takeovers.

## Design

Turf green background with mowing stripes, chalk white text, referee-card yellow and red as the only accents. Fonts: Big Shoulders Display (headings, scores) and Barlow (body). Tokens are in `static/css/base.css`. Keep copy plain and in sentence case.

## Capture agent (`capture/`, macOS)

`python -m capture.agent` (or `start-capture.command`). Design: `docs/superpowers/specs/2026-11-29-capture-agent-design.md`.

- One ffmpeg process: the capture card (avfoundation, default name "GC311") or `--file`, written as 2 s H.264 segments (VideoToolbox) with a CSV segment list into `data/segments/<run>/`, plus the score corner (crop, default top-left 22% x 18%) piped out as BGRA at 2 fps.
- `capture/vision.py`: macOS Vision text recognition (pyobjc). `capture/scorebug.py`: boxes → clock and scores (right half: top = home, bottom = away). `capture/tracker.py`: a goal = exactly +1 on one side held 3 s; goal time = start of the last hidden stretch of the display (celebration); implausible clocks are ignored.
- All timing is stream time (frame number / fps), so `--file` runs faster than real time and behaves the same.
- `capture/agent.py`: `decide()` posts an auto goal, or attaches the clip to a goal already tapped by hand; clips are cut once the stream passes goal + 8 s (`data/clips/m<match>_<h>-<a>_<n>.mp4`), then attached.
- Tests: `tests/test_capture.py` (recorded Vision output from `_testFootage/`, no Vision/ffmpeg/server needed). End to end: scratch FIFA HQ on :8010 with a live match, then `--file "_testFootage/EA Sports FC 24 - PS4 Slim gameplay.mp4" --server http://localhost:8010` → 5 goals (away, home, home, away, away) ending 2–3, each with a clip.
- Not built yet: naming scorers / cards with a vision AI model (tier 2), Windows.
