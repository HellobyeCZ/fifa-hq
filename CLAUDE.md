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

## Next phase: capture agent (not built yet)

Goal: read the live score from the PS4 picture and cut highlight clips automatically.

- Hardware: PS4 (HDCP off) to AVerMedia StreamLine MINI+ GC311G2 capture card with HDMI loop-out to the TV, USB to the MacBook. The card shows up as a webcam (UVC).
- EA FC 24 settings to fix for the whole tournament: Time/Score Display on, Score Clock Dropdown on, one camera angle, one half length.
- Tier 1, every frame at 2 to 5 fps: crop the score bug (top left), read digits with OpenCV template matching, classify state (in play, replay, menu). Accept a score change only if it holds 3 to 4 seconds with the clock running.
- Tier 2, on triggers (score change, dropdown overlay, full time): send 2 or 3 frames to a vision LLM with both squads, get JSON `{event, team, player, minute, card}`.
- Clips: ffmpeg records 2-second segments continuously with the hardware encoder (VideoToolbox on the Mac); on a goal, join segments from about 20 s before to 10 s after into `data/clips/<name>.mp4` (H.264), then attach it.
- The agent talks to the existing API with the `X-PIN` header: `GET /api/live`, `POST /api/live/score`, `POST /api/live/events` (with `"source": "auto"`), `POST /api/events/{id}/clip`. Results stay provisional until confirmed on `/hq`.
- Calibrate crop regions from real 1080p screenshots of the score bug, a goal overlay, a card and the full-time screen before writing templates.
