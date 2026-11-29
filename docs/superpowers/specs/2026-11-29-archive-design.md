# Tournament archive and old-style scoring: design

Date: 2026-11-29. Status: draft, waiting for approval. The folder is not a git repo, so this file is not committed.

## Why

FIFA HQ only knows the tournament being played tonight. Nine earlier Andel tournaments, from June 2023 to April 2026, live in Excel files in `~/Downloads/YYYYMM_ANDEL_TOURNAMENT.xlsx`. The owner wants:

1. Those nine loaded into the app, with an archive to browse past tournaments and see who won what.
2. The way scores were kept in the spreadsheets available in the live app, on top of the current live flow. That means three things:
   - the extra-time rule for drawn group matches,
   - a quick per-player tally of goals and red cards after each match,
   - a free-text note on each match.

Success: every past tournament shows the same tables, bracket, champion and top scorers the spreadsheet showed. An all-time view by player covers all of them. The next tournament can be run with the house rules and archived at the end with one tap.

## Goals

- Import the nine spreadsheets once, checked against what each spreadsheet itself calculated.
- An `/archive` page: list of tournaments, one page per tournament, and an all-time page by player.
- Archive the current tournament from `/hq` once it has a champion.
- Live app additions:
  - Group draws are settled in extra time or on penalties. The winner gets 2 points and the loser 1.
  - After a match, tally who scored and who was sent off, without logging each event live.
  - A note on each match.

## Non-goals

- Editing archived tournaments in the app. To fix an old result, change the spreadsheet or the import data and re-run the import.
- Uploading spreadsheets from the app. The import is a one-off command.
- ELO-based pair drafting. It appears in two old files and is ignored.
- Reopening an archived tournament in `/hq`.
- The capture agent. It is paused and unchanged by this work.

## Anti-goals (would make this a failure even if it works)

- An archived table, champion or score differs from the spreadsheet without the import saying so.
- Starting over, generating fixtures or resetting a match wipes the archive.
- The scorer tally changes a match score, or doubles goals that were already tapped live.
- The live app gets slower or riskier for tonight's tournament because of archive code.

## Constraints

- Same stack: FastAPI + SQLite (`data/fifa.db`) + plain HTML/JS, no build step, no CDN, works offline.
- One file to back up. The archive lives in `data/fifa.db`.
- `data/fifa.db` already exists on the main machine. Schema changes must migrate in place in `db.connect` (`PRAGMA table_info` + `ALTER TABLE ... ADD COLUMN`). `CREATE TABLE IF NOT EXISTS` does not add columns.
- Design tokens and copy style from CLAUDE.md: turf green, chalk white, card yellow and red, Big Shoulders Display and Barlow, sentence case.
- `python -m tests.test_engine` must keep passing, extended for the new rule.

## Approaches considered

- **A. Snapshot per tournament in new archive tables (chosen).** Each finished tournament is frozen as one JSON snapshot. A per-player stats table sits next to it for all-time queries. Live tournament code stays as is. Cost: archived tournaments are read-only.
- **B. A tournament id on every existing table.** The most flexible, since old tournaments could be reopened. Rejected: it touches every query in `main.py` and `engine.py`, and the old spreadsheets don't fit the engine's formats (byes for group winners, 2nd-v-3rd quarter-finals, 5th-place matches, the +/- corrections).
- **C. JSON files in `data/archive/`.** Easy to hand-edit. Rejected: two places to back up, and all-time stats recomputed from files on every request.

The owner picked A.

## What was in the spreadsheets

All nine come from the same Excel "sport tournament" template, adapted over time.

| Key | Pairs | Format | Final (champion first) |
|---|---|---|---|
| 202306 | 4 | League, semis, 3rd place | Marco&Richard 7–1 Tadeas&Sebastian |
| 202308 | 6 | 2 groups of 3; winners bye to semis, 2nd v 3rd QFs; 3rd and 5th place | Kristian&Tadeas 3–2 Jakub1&Julian |
| 202312 | 5 | League, semis, 3rd place | Jakub&Jakub 4–1 Richard&Julian |
| 202404 | 7 | Groups of 4 and 3; group 1 winner bye, three QFs; 3rd place | Jakub1&Marcos 5–2 Vojta&Emiliano |
| 202408 | 4 | League, semis, 3rd place | Kristian&Tadeas 5–4 Jakub1&Emiliano |
| 202412 | 7 | Groups of 4 and 3; group 1 winner bye, three QFs; 3rd place | Jakub1&Sebastian 2–1 Jakub2&Marco2 |
| 202505 | 6 | 2 groups of 3; winners bye to semis, 2nd v 3rd QFs; 3rd and 5th place | Tadeas&Emiliano 3–2 Martin&Marco |
| 202508 | 6 | 2 groups of 3; winners bye to semis, 2nd v 3rd QFs; 3rd and 5th place | Jakub2&Emiliano 5–2 Jan&Martin |
| 202604 | 5 | League, semis, 3rd place | Jakub2&Akshay 3–2 Ben&Kristian |

How the sheets are laid out:

- **Teams:** a list of `Player1&Player2` pairs, each with one club for the night and a `+/-` (bonus/penalty) column. Newer files have separate Player1/Player2 columns.
- **Fixtures (MAIN or GROUP sheet):** rows of Home, Away, home score, `:`, away score, Note. Newer files have a Time column and a group letter in the note column.
- **Tables:** calculated by formulas. Ranking key = `PTS*1e8 + GD*1e4 + GF`, so points, then goal difference, then goals scored. Exact ties fall back to row order. There is no head-to-head. Points per result are on the Options sheet (3/1/0 in all nine).
- **Bracket (PLAYOFF sheet):** name cells, each with a score cell 5 columns to the right, with "vs" between the two teams. Winners and losers are carried forward by `IF(score>score, ...)` formulas, but some cells are typed by hand instead (202404 P9, P23; 202412 P9, P23). Headings "3rd place" and "5th place" label those matches.
- **Top scorers:** per player, goals in their 1st, 2nd, 3rd... game (202412 uses Game1–3, QF, SF, F). Totals only in 202308 and 202312. No scorers in 202306 and 202408. An "own goal" row appears in 202412.
- **Red cards:** "Sinners" totals in 202312. Per-game counts in 202404, 202412 and 202604. Not recorded in the others.

## House rules confirmed by the owner

- **Extra-time rule.** A group or league match level at full time goes to golden goal or extra time, and then penalties if still level. The winner gets 2 points and the loser 1. In the spreadsheets the deciding goal (or a shoot-out win, as +1 goal) is already in the score. The `+/-` column only corrects the template's 3/0 to 2/1: winner −1, loser +1.
  - Checked on 202604: Ben&Kristian lost on penalties to Marcos&Roman (+1) and won two in overtime (−1, −1), matching their `=1-1-1`.
- **Tiebreakers in the old sheets** (points, goal difference, goals scored) are fine as they were. The live app keeps head-to-head as it does today.
- **5th-place matches were never played.** Drop them: 202404 and 202412 have no scores, and 202604 is a broken `#REF!` formula. 202308, 202505 and 202508 have 5th-place matches with scores. Keep those as recorded.
- **Player names:**
  - "Jakub 2" = "Jakub2".
  - "Marco" = "Marco1".
  - "Martin" = "Martin2".

## Design

### 1. Storage (`app/db.py`)

New tables, created with the existing schema script:

```sql
CREATE TABLE IF NOT EXISTS archive_tournaments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT NOT NULL UNIQUE,        -- "202306" for imports; "YYYYMM" (+"-2", "-3" if taken) for live
  name TEXT NOT NULL,              -- "Andel FIFA tournament"
  held TEXT NOT NULL,              -- "2023-06" (only the month is known for imports)
  source TEXT NOT NULL,            -- import | live
  champion TEXT NOT NULL DEFAULT '',
  runner_up TEXT NOT NULL DEFAULT '',
  final_score TEXT NOT NULL DEFAULT '',
  pairs INTEGER NOT NULL DEFAULT 0,
  data TEXT NOT NULL,              -- JSON snapshot, see below
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS archive_players (
  tournament_id INTEGER NOT NULL,
  player TEXT NOT NULL,            -- canonical name
  team TEXT NOT NULL,              -- the pair's name that night
  partner TEXT NOT NULL DEFAULT '',
  finish INTEGER,                  -- 1 champion, 2 runner-up, 3 third, 4 fourth; NULL if not placed
  played INTEGER NOT NULL DEFAULT 0,
  won INTEGER NOT NULL DEFAULT 0,
  drawn INTEGER NOT NULL DEFAULT 0,
  lost INTEGER NOT NULL DEFAULT 0,
  goals INTEGER,                   -- NULL = not recorded that night (not 0)
  reds INTEGER,                    -- NULL = not recorded that night
  PRIMARY KEY (tournament_id, player)
);
```

New columns on `matches`, added by migration in `db.connect`:

- `note TEXT NOT NULL DEFAULT ''`
- `decided TEXT`: NULL (normal time), `'et'` (extra time or golden goal) or `'pens'` (penalties).

New setting:

- `group_draws`: `'extra_time'` (default) or `'draw'`. Shown under Settings in `/hq` as "Drawn group matches go to extra time (2 points for the winner, 1 for the loser)".

Also:

- `engine.clear_tournament` keeps deleting only the live tables. It never touches the `archive_*` tables.
- `settings.archive_key` remembers which archive row the live tournament was saved to. Archiving again updates that row instead of adding a second one. `clear_tournament` and `generate` blank it.

#### Snapshot JSON (`archive_tournaments.data`)

One generic shape for imported and live tournaments, so the archive page doesn't care where it came from:

```json
{
  "teams": [{"name": "Kristian&Tadeas", "players": ["Kristian", "Tadeas"], "club": "Lille", "color": "#2f80ed", "adjust": 0}],
  "stages": [
    {"name": "Group stage", "kind": "table",
     "groups": [{"name": "Group 1", "table": [{"team": "...", "p": 2, "w": 2, "d": 0, "l": 0, "gf": 6, "ga": 3, "gd": 3, "adjust": 0, "pts": 6}]}]},
    {"name": "Playoffs", "kind": "bracket",
     "rounds": [{"name": "Quarter-finals", "matches": [0, 1]}, {"name": "Semi-finals", "matches": [2, 3]},
                {"name": "Final", "matches": [4]}, {"name": "3rd place", "matches": [5]}]}
  ],
  "matches": [{"stage": 0, "group": "Group 1", "time": "17:15", "home": "...", "away": "...",
               "hg": 3, "ag": 2, "decided": "et", "pen_home": null, "pen_away": null, "winner": "home",
               "note": "golden goal",
               "scorers": {"home": {"Kristian": 2, "Tadeas": 1}, "away": {"Akshay": 1, "own goal": 1}},
               "reds": {"home": {}, "away": {}}}],
  "scorers": {"Kristian": 6, "own goal": 1},
  "reds": {"Kristian": 1},
  "scorers_recorded": true, "reds_recorded": false,
  "placings": [{"pos": 1, "team": "..."}, {"pos": 2, "team": "..."}, {"pos": 3, "team": "..."}, {"pos": 4, "team": "..."}]
}
```

- Match `scorers` and `reds` are filled only where they can be tied to the match (see 3.4). Otherwise only the tournament totals exist.
- Tables are stored frozen, in the order the source showed them.

### 2. Player names (`app/players.py`)

- One alias map, used by the importer and when archiving a live tournament: `{"Jakub 2": "Jakub2", "Marco1": "Marco", "Martin2": "Martin", ...}`.
- `canonical(name)` strips spaces at the ends and maps aliases. Unknown names pass through unchanged.
- Case-insensitive match, keeping the canonical spelling.

Builder's calls, flagged for the owner to check:

- Marco2 is a different person from Marco.
- Jakub1 is a different person from Jakub2.
- Marcos is a different person from Marco.
- "Jakub" in 202505 (team Jakub2&Anastasia) is Jakub2.
- "Jakub&Jakub" in 202312 is Jakub1 and Jakub2. Its top scorers list both.
- Canonical spellings: Jakub1, Jakub2, Marco, Marco2, Martin. "Jakub 1" maps to Jakub1.

### 3. Importer (`app/importer.py`, run once)

Command: `.venv/bin/python -m app.importer ~/Downloads/*_ANDEL_TOURNAMENT.xlsx`.

- Adds `openpyxl` to `requirements.txt`. It's small and pure Python.
- Keyed by the `YYYYMM` in the file name. Re-running replaces that tournament's archive row and its `archive_players` rows, so the import can be fixed and re-run.
- Reads cached values only (`data_only=True`). Formulas are used just to work out which cell feeds which.
- Never stops on a data mismatch. It prints a report per file, and a tournament imports only if its hard checks pass (3.5).
- `--dry-run` prints the report without writing.

#### 3.1 Teams and fixtures

- Find the teams list and the fixture rows on MAIN or GROUP. Layouts differ by column between files, so the importer locates the header row ("Home"/"Away", "Team name", "+/-"). Use fixed per-file column maps if that's simpler.
- Keep: club, team name, players, +/-, time, note.
- Ignore empty fixture rows, which are only `:`.
- Group membership comes from the standings blocks ("Group 1", "Group 2").

#### 3.2 Extra-time matches

The `+/-` column is a net figure per team, not per match. The importer uses a hand-written list per tournament, checked into `app/importer.py`. Example:

```python
ET_MATCHES = {"202604": [("Ben&Kristian", "Marcos&Roman", "pens"), ...], ...}
```

- The builder writes this list by finding, for each tournament, the one-goal group matches that explain every team's `+/-`. Notes help: "draw", "pp", "golden goal", "penalties", "Overtime".
- **Hard check:** for each team, the sum of (−1 per ET win, +1 per ET loss) equals its `+/-` cell.
- `decided` is `'et'` for overtime or golden goal and `'pens'` for penalties. A match whose note doesn't say which gets `'et'`.
- Scores stay as recorded. In the archive, a penalties win is the recorded one-goal margin, matching the spreadsheet, and `pen_home`/`pen_away` stay null.

#### 3.3 Bracket

- Read PLAYOFF name/score pairs: name cell, score 5 columns right, "vs" between.
- Rounds come from column position.
- The "3rd place" and "5th place" headings label those matches.
- Drop matches with no scores (unplayed 5th place) and `#REF!` cells.
- Round names: "Quarter-finals", "Semi-finals", "Final", "3rd place", "5th place". Some teams enter the bracket in a later round, straight from the group (a bye). The bracket shows them in that round, coming from their group position, with no earlier match.
- Placings:
  - 1 is the final winner and 2 the final loser.
  - 3 and 4 come from the 3rd-place match. Every file has one.
  - 5 and 6 come from a played 5th-place match, if there is one.
  - Teams not placed get no finish.

#### 3.4 Scorers and red cards

- Totals per player always come from the sheet, after canonical names. "own goal" is kept as its own entry and never counted as a player's goal.
- Per-match link where possible: "GameN" for a player means their pair's Nth match in play order (fixtures, then bracket in round order). 202412's QF/SF/F columns map to those rounds.
- Keep the per-match split only if, for every match of that pair, the two players' goals (plus any own-goal entry credited to the pair) equal the pair's score. Otherwise keep totals only, and report it.
- Files with no scorers or no reds: `scorers_recorded` / `reds_recorded` = false, and `archive_players.goals` / `reds` = NULL.

#### 3.5 Checks (printed per file)

Hard checks (a failure blocks that file):

- The recomputed table equals the sheet's cached GP, W, D, L, GF, GA, PTS for every team. It uses points 3/1/0 from Options, plus each team's `+/-`, plus the order shown by the sheet's ranking.
- The `+/-` check in 3.2.
- Every bracket winner equals the winner the sheet shows in the next round, or by the `IF` formula.
- The champion and final score equal the table at the top of this document.

Soft checks (reported, don't block):

- Scorer totals per pair against the pair's goals.
- Name aliases applied.
- Dropped matches.

### 4. Archive pages

API, all read-only, no PIN:

- `GET /api/archive`: list of tournaments with key, name, held, pairs, champion, runner-up and final score, newest first.
- `GET /api/archive/{key}`: one tournament's snapshot.
- `GET /api/archive/players`: all-time per player, in canonical names. Columns:
  - tournaments
  - titles
  - finals
  - podiums (top 3)
  - matches, W, D, L
  - goals and goals per match, over nights where goals were recorded
  - reds, over nights where reds were recorded
  - the pairs they played in

Page: `/archive` → `static/archive.html` + `static/js/archive.js`, styled from `base.css`. Three views in one page, switched by `?t=<key>` or `?view=players`:

```
ARCHIVE                          Tournaments | All-time
Apr 2026   5 pairs   Jakub2 & Akshay      beat Ben & Kristian 3–2
Aug 2025   6 pairs   Jakub2 & Emiliano    beat Jan & Martin 5–2
…

APRIL 2026                                    ◂ Archive
Champions  Jakub2 & Akshay (PSV)
League     table with an ET note under points
Playoffs   SF, Final, 3rd place
Fixtures   time · home · score · away · note (ET / pens marked)
Top scorers · Red cards (or "Not recorded that night")

ALL-TIME
Player     Nights  Titles  Finals  Played  W-D-L   Goals  Reds
Jakub2       8       2       3      ...
```

- Links to `/archive` from `index.html`, the `/hq` Share tab (QR code, like the other pages) and the `/highlights` header.
- Phone-first layout, like `/highlights`.

### 5. Archiving the live tournament

- `POST /api/archive/current` (PIN) builds a snapshot from `build_state()` in the same shape and writes `archive_players` from teams, events and results.
  - Scorer and red totals come from goal and red events, with `player` mapped through `canonical()`. Goals without a player count for the match but not for any player.
  - `scorers_recorded` is true if any goal has a player.
- Allowed only when the tournament has a champion. A 409 otherwise.
- Key: the current `YYYYMM`, with "-2", "-3" if it's taken by another tournament.
- Re-archiving the same live tournament updates its row, via `settings.archive_key`. Correcting a result and archiving again is the way to fix it.
- The live tournament stays as it is after archiving. "Start over" behaves as today. If the tournament has a champion and isn't archived, its confirm text warns that it isn't archived yet.
- `/hq` Match tab: under the Champions panel, an "Archive this tournament" button. After archiving it reads "Archived. Update the archive" and links to the archive page.

### 6. Extra-time rule in the live app

Engine (`app/engine.py`):

- `standings()` points: if a confirmed match in a league or group stage has `decided` in (`et`, `pens`), the winner gets 2 points and the loser 1.
  - The winner is the higher score for `et`, and the higher `pen_*` for `pens`.
  - W/L are counted as a win and a loss. D stays for plain draws.
  - The same applies in the head-to-head mini-table.
- Constants: `POINTS_ET_WIN = 2`, `POINTS_ET_LOSS = 1`.
- `winner_side()` gains the `pens` case for non-knockout matches. It already handles `pen_*`.
- `resolve()` is unchanged. It uses `standings()`.

API (`POST /api/matches/{id}/result`) gains `decided` (null | `et` | `pens`) and `note`:

- Knockout: as today. A draw needs penalties, and `decided` is set to `pens` automatically. `et` may be sent to mark an extra-time win. It's informational only.
- League or group, with `group_draws = extra_time`:
  - A level score needs `decided = pens` plus a shoot-out score, with no draw. Otherwise a 400: "Drawn group matches go to extra time: pick extra time or penalties."
  - `et` needs a non-level score.
  - Normal time with a non-level score is a normal win.
- League or group, with `group_draws = draw`: as today. `decided` is ignored for points.

Live convention (my call): an extra-time goal is a real goal and counts in the score, as in the spreadsheets. A penalty shoot-out is not added to the score. It's stored in `pen_home`/`pen_away`, the same as knockouts already do. The archive keeps the old spreadsheets' convention (shoot-out = +1 goal). All-time goals can therefore differ by one per shoot-out between old and new nights. That's acceptable and noted on the all-time page.

`/hq` (`resultForm`):

- A three-way control: "Normal time · Extra time · Penalties".
- Penalties shows the existing shoot-out inputs.
- For a level group score it defaults to Penalties.
- For a knockout draw it behaves as today, with Penalties forced.
- During the match there's no new button: the golden goal is tapped as a normal goal, and the confirm form is where "Extra time" is picked.

`/screen` and `/highlights`: show "aet" or "pens" next to scores for decided matches. Table column headers stay the same. A footnote under league/group tables reads "Extra-time win 2 pts, loss 1 pt" when the rule is on.

`build_state()` match JSON gains `note` and `decided`.

### 7. Scorer and red-card tally

`PUT /api/matches/{id}/tally` (PIN):

- Body: `{"goals": {"home": {"Kristian": 2, "own goal": 0}, "away": {...}}, "reds": {"home": {"Tadeas": 1}, "away": {}}}`.
- Allowed for `finished` and `confirmed` matches, and for `live` ones.
- **Never changes the score.** Per side, the goal tally must add up exactly to that side's goals, or a 400.
- Goals: assign players to that side's existing goal events, oldest first, by setting `player`. Then create goal events with no minute for any goals the events don't cover (e.g. the result was entered without live tracking). Insert directly, not via `add_event`, so the score isn't bumped.
  - If there are more goal events than goals (the score was lowered by hand), the request is refused with a 409: "This match has more goal events than goals. Delete the extra goals first." The tally never deletes events, so clips and votes are never lost by accident.
  - Goals that already have a player and agree with the tally keep their minute and clip. Matching by player first, then filling unnamed ones, keeps clips attached to the right scorer.
- "Own goal" is a choice. It's stored as `player = "own goal"` on the side that benefited.
- Red cards: the tally sets the number of `red` events per player for that side. It adds with no minute, or removes the newest. Yellow cards are left alone.
- Event `status` follows the match: `confirmed` if the match is confirmed.

`/hq` UI:

- On the confirm view and in the quick "Enter the result without live tracking" flow (after saving), plus in the Fixtures tab for confirmed matches: a "Scorers" block per side. It lists the pair's two players and "Own goal", each with − and + steppers, then the same for red cards.
- Shows "2 of 3 goals assigned" until it adds up.
- One Save button sends the tally.

```
Scorers
Kristian & Tadeas   3
  Kristian   [−] 2 [+]
  Tadeas     [−] 1 [+]
  Own goal   [−] 0 [+]
Red cards
  Kristian   [−] 0 [+]   Tadeas [−] 0 [+]
[ Save scorers ]
```

### 8. Match notes

- `matches.note`, max 80 characters, saved with the result (`note` in `ResultIn`) or edited later in Fixtures via `PATCH /api/matches/{id}` (`{"note": "..."}`, PIN).
- Shown in Fixtures on `/hq`, on `/highlights` match cards and on the archive.

### 9. Tests

- `tests/test_engine.py`:
  - `play_out` also confirms some level group matches with `decided='et'` (one-goal margin) and `'pens'` (level, with a shoot-out), with `group_draws` on.
  - Assert a decided winner gets 2 points and the loser 1.
  - Assert every tournament still reaches a champion.
- New `tests/test_archive.py`:
  - Snapshot round-trip for a simulated live tournament.
  - `archive_players` totals.
  - Re-archive updates rather than duplicates.
  - `clear_tournament` leaves the archive alone.
  - `canonical()` cases.
  - Tally: no score change, own goals, fewer and more events than goals.
- Migration test: open a copy of a DB with the old schema, check the new columns appear and data is kept.
- Importer: run in `--dry-run` against the nine files. Every hard check passes, and the champions match the table above.

## Left to the builder

- Exact parsing strategy per sheet: generic header search vs per-file column maps. The hard checks are what matter.
- File and function names beyond those named here, CSS details, and the all-time page's sort order (titles, then finals, then podiums).
- Whether the Fixtures tab edits notes inline or in the existing event sheet dialog.
- Wording of buttons and errors, in sentence case.
