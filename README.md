# FIFA HQ

Tournament headquarters for 2v2 EA FC couch tournaments. It runs on your laptop; you control it from the laptop and the other pages open on any device on the same Wi-Fi:

| Page | Where | What it does |
|---|---|---|
| `/hq` | The laptop | Kick off matches, add goals and cards, confirm or correct results, manage teams and the format. Matchday shows the match, the fixtures and the standings side by side. Needs the PIN. |
| `/remote` | A phone (optional) | The same controls laid out for a phone. Needs the PIN. |
| `/screen` | Second screen | Live score, standings or bracket, goal and red-card takeovers, replays. |
| `/highlights` | Everyone's phones | Match timelines, goal clips to download, goal of the tournament vote. |
| `/archive` | Anyone | Past tournaments (tables, bracket, scorers, red cards), all-time stats by player (with the clubs each played) and a Clubs view: who picked which club, its record and how it did each night. |

This version is the base: everything works with manual entry. The capture agent (reading the score from the capture card, recording clips) plugs into the API described at the bottom.

## Start it

You need Python 3.10 or newer.

**Mac:** open Terminal, go to this folder and run:

```
bash start-mac.command
```

**Windows:** double-click `start-windows.bat`.

The first start takes a minute. Then the terminal shows the addresses to open and the **HQ PIN**. Leave the window open; closing it stops the app. On the Mac the script also keeps the laptop awake while it runs.

The first time, macOS or Windows asks whether Python may accept incoming connections. Allow it (on Windows: private networks), otherwise phones can't connect.

## Running a tournament

1. On the laptop, open `http://localhost:8000/hq` (printed in the terminal) and enter the PIN.
2. **Teams tab:** add each pair and the EA FC club they play as. The team name is optional; it defaults to "Kuba & Petr". The club stays the same all tournament (edit it on the Teams tab if a pair switches).
3. Pick a format. The recommended one is chosen by the number of teams, and each option shows how many matches it has and roughly how long it takes (change the minutes per match under Settings). Tap **Create fixtures**.
4. On the second screen, open `/screen`, click **Start display** once (lets replays play with sound) and go full screen (F11, or Ctrl+Cmd+F on a Mac).
5. **Share tab:** QR codes for the other pages, so people can scan instead of typing.

During each match:

- **Matchday** shows the next match with each pair's club. Tap **Kick off**.
- Tap **Goal** for the team that scored. Player and minute are optional. **Card** adds a yellow or red card.
- **End match**, check the score and **Confirm result**. Pick how it was decided: **Normal time**, **Extra time** (golden goal) or **Penalties** (enter the shoot-out score). A knockout draw always needs penalties.
- **House rule:** a group or league match level at full time goes to extra time, then penalties. The winner gets 2 points, the loser 1. Turn it off under Settings to allow plain draws (1 point each).
- **Scorers:** tap + and − for each player's goals (and own goals) and red cards. It never changes the score; it names goals tapped live and adds the ones entered afterwards. After a result the Match tab asks "Who scored?" until the goals are named (or you skip).
- **Note:** an optional line on any match ("golden goal", "adam own goal"). Shown in Fixtures, on `/highlights` and in the archive.
- Mistakes: edit or delete any event. Confirmed results can be corrected or reset under **Fixtures**; the bracket updates for matches not yet played.
- No time to track live? Use **Enter the result without live tracking**.

Standings use 3 points for a win (2 for an extra-time or penalties win, 1 for that loss), 1 for a draw, then goal difference, goals scored, and head-to-head.

When the champion is crowned, tap **Archive this tournament** on the Match tab. Archiving again updates the same entry, so correct results and archive again if needed.

## Files and settings

- `data/fifa.db` holds the whole tournament. Copy it to back up.
- `data/config.json` holds the PIN and port. Edit and restart to change them.
- `data/clips/` holds video clips.
- **Start over** (Teams tab) deletes fixtures and results but keeps the teams. The archive is never touched.

## Old spreadsheets

The nine Andel tournaments from June 2023 to April 2026 were imported from their Excel files. To import again (it replaces what was imported before, keyed by the `YYYYMM` in the file name):

```
.venv/bin/python -m app.importer --dry-run ~/Downloads/*_ANDEL_TOURNAMENT.xlsx
.venv/bin/python -m app.importer ~/Downloads/*_ANDEL_TOURNAMENT.xlsx
```

Each file is checked against what the spreadsheet itself calculated (tables, the +/- extra-time corrections, bracket winners, the final) and isn't saved if anything disagrees. Player names are merged in `app/players.py` (Jakub 2 = Jakub2, Marco1 = Marco, Martin2 = Martin). Restart the app after an import.

## API for the capture agent (next phase)

Every write needs the header `X-PIN: <pin>`.

| Call | Use |
|---|---|
| `GET /api/live` | The match being played, with teams, clubs and events |
| `POST /api/live/score` `{"home_goals":1,"away_goals":0,"clock":"23:10"}` | Sync the score and clock read from the screen |
| `POST /api/live/events` `{"type":"goal","side":"home","player":"Haaland","minute":23,"source":"auto"}` | Add a goal, yellow or red card. A goal also adds 1 to the score. |
| `POST /api/events/{id}/clip` `{"file":"goal_123.mp4"}` | Attach a clip already saved in `data/clips/`. The big screen plays it as a replay, and it appears on `/highlights`. |

Example:

```
curl -X POST localhost:8000/api/live/events -H "X-PIN: 1234" -H "Content-Type: application/json" \
  -d '{"type":"goal","side":"home","player":"Haaland","minute":23,"source":"auto"}'
```

Clips should be H.264 MP4 so every browser can play them. Add `?replays=off` to the `/screen` address to turn replays off on that screen.

## Tests

```
.venv/bin/python -m tests.test_engine
```

Plays hundreds of simulated tournaments (every format, 2 to 20 teams) through to a champion. The other suites:

```
.venv/bin/python -m tests.test_db
.venv/bin/python -m tests.test_scoring
.venv/bin/python -m tests.test_archive
.venv/bin/python -m tests.test_importer
```

`test_importer` reads the nine spreadsheets from `~/Downloads` and skips if they're not there. Set `FIFA_HQ_DATA=/some/folder` to run the app on a separate data folder for testing.

## Credits

Fonts: Big Shoulders Display and Barlow, both under the SIL Open Font License 1.1.
