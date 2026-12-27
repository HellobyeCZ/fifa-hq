# FIFA HQ

Tournament headquarters for 2v2 EA FC couch tournaments. It runs on your laptop; you control it from the laptop and the other pages open on any device on the same Wi-Fi:

| Page | Where | What it does |
|---|---|---|
| `/hq` | The laptop | Kick off matches, add goals and cards, confirm or correct results, manage teams and the format. Matchday shows the match, the schedule and the standings side by side (with two PS4s: both consoles and the standings). Schedule and Standings also have their own tabs; Standings includes the playoff bracket, filled from the tables as they stand. Needs the PIN. |
| `/remote` | A phone (optional) | The same controls laid out for a phone. Needs the PIN. |
| `/screen` | Second screen | Live score, standings and the playoff bracket as it would be now, goal and red-card takeovers, replays. With two PS4s it shows both matches side by side; `/screen?console=1` and `?console=2` give each PS4 its own TV. |
| `/highlights` | Everyone's phones | Highlights reel, match timelines, goal clips to download, goal of the tournament vote. |
| `/reel` | A TV or spare screen | Every goal clip back to back on a loop, with the scorer and the score at that moment. New goals play next as they come in. Starts muted; tap Sound off/on and Full screen. |
| `/` | Anyone | Start page: what's live now and links to every page. |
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
2. **Teams and format tab:** first set the night under **Settings**: start time, group-match and playoff-match length, the break before the playoffs, and 1 or 2 PS4s. Then add each pair and the EA FC club they play as (the club's code on the score display, like MCI, is filled in for you; correct it if the game shows something else). The team name is optional; it defaults to "Kuba & Petr". The club stays the same all tournament (edit it on the Teams tab if a pair switches).
3. Pick a format (with 6 pairs the Andel classic is recommended: 2 groups of 3, group winners straight to the semis, plus 3rd- and 5th-place matches). The recommended one is chosen by the number of teams, and each option shows how many matches it has and roughly how long it takes (change the minutes per match under Settings). Tap **Create fixtures**.
4. On the second screen, open `/screen`, click **Start display** once (lets replays play with sound) and go full screen (F11, or Ctrl+Cmd+F on a Mac).
5. **Share tab:** QR codes for the other pages, so people can scan instead of typing.

During each match:

- **Matchday** shows the next match with each pair's club. Tap **Kick off**.
- Tap **Goal** for the team that scored. Player and minute are optional. **Red card** adds a red card (yellow cards aren't tracked).
- **End match**, check the score and **Confirm result**. Pick how it was decided: **Normal time**, **Extra time** (golden goal) or **Penalties** (enter the shoot-out score). A knockout draw always needs penalties.
- **House rule:** a group or league match level at full time goes to extra time, then penalties. The winner gets 2 points, the loser 1. Turn it off under Settings to allow plain draws (1 point each).
- **Colours:** each of you holds a controller with a colour (red, blue, violet, yellow). Under Colours, tap each person's colour for the match (pre-filled from their last match). When you add a goal, pick the scorer or just their colour in the goal dialog ("Or the scorer's colour"); a goal tagged with a colour (also the dots on its row) is then named after that person, or shows the colour ("Blue") until it's linked. When the game shows its scorer banner (Ligue 1, Premier League, FC 26's goal card; let the celebration run for a few seconds), the capture agent adds the footballer: "Kuba, as Mbappe". A scorer you tap by hand always wins.
- **Scorers:** every goal has its own row (minute, team, clip): tap who scored it, or "Own goal". That name shows on `/highlights`, the replays and the reel. A result typed in without live tracking gets one row per goal when you confirm it. Red cards are counted per player under "Red cards". After a result the Matchday tab asks "Who scored?" until every goal is named (or you skip).
- **Note:** an optional line on any match ("golden goal", "adam own goal"). Shown in Fixtures, on `/highlights` and in the archive.
- **Undo:** kick-off, a goal or card, End match, Confirm result, naming a scorer and deleting an event each show a message with **Undo** for a few seconds (or press U, or Cmd+Z, on the laptop). Taking back a confirmed result works until the next match that depends on it has started.
- **Keys on the laptop:** G and H add a goal for the home or away pair (then 1, 2… picks who scored), K kicks off, E ends the match, U undoes, ? lists them all. With two PS4s, 1 and 2 choose which console the keys act on.
- Mistakes: edit or delete any event. Confirmed results can be corrected or reset under **Fixtures**; the bracket updates for matches not yet played.
- No time to track live? Use **Enter the result without live tracking**.

### Stats and awards

`/stats` shows the golden boot race, the other awards and tables of every player and pair, updated after each confirmed result. The TV shows the awards too (key W, and as part of Auto), and archiving the tournament saves them with the night.

- **Golden boot:** most goals. Level on goals, more knockout goals decide, then fewer matches; still level, it's shared. Own goals count for nobody.
- **Player of the tournament:** goals 2 points, winning goals 2 more, knockout goals 1 more, a win 1, the title 3, a red card minus 2.
- **Others:** match winner, big-game player, best single match, hot streak, ice breaker, fastest goal, late show, golden glove, best attack, comeback kings, perfect partners, hothead, goal of the tournament (by vote). An award shared by more than three isn't given.
- **For the full picture, name every scorer and enter the minute.** Without minutes there is no fastest or late goal, and in a result typed in afterwards nobody knows who scored first or last.

### A night without the capture card

Under **Settings → Results** pick **Entered by hand** (a new install starts there; an older one with teams stays on the capture card until you switch). Everything to do with recordings, clips and controller colours is then hidden, and every match has a **match sheet**:

- The score with − and + for each pair; each goal gets a line where you pick the scorer (one of the pair's two players, Own goal, or Not named), and optionally the minute and the footballer in the game ("Mbappe").
- Red cards with the player and minute, **Normal time / Extra time / Penalties** (with the shoot-out score) and a note.
- One **Save** for the whole match. On a match not played yet it saves and confirms the result; on a live one it keeps the match running; on a played one it replaces the result, the goals and the cards (**Save corrected result**). Every save has **Undo**.
- Where: **Enter the result** under the next match on Matchday and in the Schedule, **Match sheet** on a live match, and the played match in the Schedule for corrections.
- Correcting a result after the playoffs were drawn is allowed: matches not played yet are redrawn, matches already played stay as they were, and a warning at the top of Matchday, Schedule and Standings says what no longer matches ("Group A has changed since the playoffs were drawn…").

**Formats for 7 or 8 pairs** are asked as two questions:

- **Who goes to the playoffs?** Everyone (2 groups of 4: quarter-finals 1st v 4th and 2nd v 3rd across the groups; with 7 pairs the winner of the group of 4 has a bye to the semi-finals and the 5th-place match is between the two best quarter-final losers), the best 3 of each group (group winners straight to the semis), or the best 2.
- **Groups on the PS4s** (with 2 PS4s): each group on its own PS4 (group A on PS4 1, group B on PS4 2; the playoffs use both), or both groups share both PS4s.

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

## Two PS4s

Under Settings pick **2 PS4s** before creating the fixtures. Every match then gets a console and a planned time (Matchday → Schedule), so pairs know "PS4 2 at 18:30"; a pair never plays on both at once and the final is played last, alone. Matchday shows a panel per PS4. With one TV, open `/screen`: both live matches side by side, and every goal and replay from both PS4s (marked PS4 1 or PS4 2). With a TV per PS4, open `/screen?console=1` on the first and `/screen?console=2` on the second. All three are on the Share tab. The capture agent watches PS4 1; PS4 2 is entered by hand.

## Capture agent (Mac)

Reads the score straight from the PS4 picture, logs each goal on the live match (as an "auto" goal, provisional until you confirm the result on `/hq`) and attaches a 23-second clip of it: 15 seconds before the goal to 8 after. The clip plays as a replay on `/screen` and appears on `/highlights`.

Setup: PS4 (HDCP off) → AVerMedia GC311G2 → HDMI out to the TV, USB to the MacBook. In EA FC keep **Time/Score Display** on. You also need ffmpeg: `brew install ffmpeg`.

1. Start FIFA HQ as usual (`bash start-mac.command`).
2. In a second Terminal window: `bash start-capture.command`. The first time, macOS asks to allow camera and microphone access for Terminal: allow it.
3. Just play: when the match starts on screen, the agent recognises the two clubs by their codes (MCI, MIL…) and kicks off that fixture on `/hq` by itself (you can also kick off by hand). **Matches in another order than planned are fine:** the clubs on the score display decide, so just play. If the last match is still open on `/hq`, the agent ends it when the next one starts; confirm its result, and the new match is kicked off with the goals scored meanwhile. Give every pair its own club: two pairs with the same club can't be told apart. It also works out which pair is at home in the game, so goals go to the right pair. If someone already tapped the goal, it doesn't add a second one, it just attaches the clip.

**No capture card?** Record the match any way you like and upload it on `/hq` (Upload the match video, on the match). The same agent reads it: a match not yet played gets its goals and clips, ready to confirm; a confirmed match keeps its score and gets a clip on each goal.

How it reads the score: the Mac's built-in text recognition (the Live Text engine) reads the clock, the two team codes and the two scores from the top-left corner twice a second. It works out the display's shape by itself: two rows under each other (LaLiga, friendlies) or one row "MCI 1 0 ARS" with the league logo in between (Premier League), and it reads white-on-dark scores again with the colours inverted. A new score counts only when it goes up by exactly one and holds for 3 seconds. The goal moment is when the display disappeared for the celebration.

Useful commands:

```
.venv/bin/python -m capture.agent --list-devices
.venv/bin/python -m capture.calibrate                    # one frame from the card: saves calibration.png and prints what it reads
.venv/bin/python -m capture.check                        # the card's modes, the frame rate it really sends, washed-out colours, a full-size still
.venv/bin/python -m capture.agent --file recording.mp4   # run on a recording instead of the card
```

Settings go in a `"capture"` section of `data/config.json`, for example `{"capture": {"device": "GC311", "crop": [0, 0, 0.22, 0.18]}}`. `crop` is the part of the picture with the score display (x, y, width, height as fractions; default `[0, 0, 0.30, 0.18]`, the top-left corner); check it with `capture.calibrate` on the real 1080p picture. The agent captures at the card's highest frame rate up to 60 fps (`"framerate": "auto"`, or a number) and keeps a high-quality copy of the last 2 minutes for reading the player indicators (`"analysis": false` turns it off on a slow machine). If `capture.check` says the colours look washed out, set the PS4's RGB Range to Limited (Settings > Sound and Screen > Video Output Settings) or add `"levels": "expand"`. Also on the PS4: HDCP off (Settings > System), or the card shows nothing.

**The scorer's colour from the video (optional, experimental).** Install the extras with `.venv/bin/pip install -r requirements-vision.txt` and put the YOLO model at `models/yolo/yolo11s.pt`. After each goal the agent then looks at the seconds before the ball went in and lets several readers vote: the game's mini-map (keep it on, bottom centre: it shows the ball and the controlled players) and the picture (who kicked the ball and the coloured marker above him). It fills the goal's colour only when sure, only with one of the scoring pair's colours (link both pairs' colours on /hq first), and never over a colour you tapped; /hq shows "colour from the video" on those goals. On the 720p test recording it doesn't decide any goal yet (the ball is too small for the model there); it is meant for the 1080p capture card. When only one of the pair is in the picture it names him directly; when both partners are, the vote has to agree, which is not yet tested on a 1080p 2v2 match. To see what the model sees, stop the agent and run `.venv/bin/python -m capture.preview` (q closes it). Turn it off with `"scorer_colour": false`. In FC 26 it also logs red cards from the game's banner (team, footballer, minute), and who it was when only one of the pair is in the picture.

### API it uses

Every write needs the header `X-PIN: <pin>`.

| Call | Use |
|---|---|
| `GET /api/live` | The match being played, with teams, clubs and events |
| `POST /api/live/events` `{"type":"goal","side":"home","minute":23,"source":"auto"}` | Add a goal, yellow or red card. A goal also adds 1 to the score. |
| `POST /api/events/{id}/clip` `{"file":"goal_123.mp4"}` | Attach a clip already saved in `data/clips/`. |
| `POST /api/live/score` `{"home_goals":1,"away_goals":0,"clock":"23:10"}` | Set the score and clock directly (not used by the agent). |

On `/screen`, the top bar switches between **Tables**, **Bracket** and **Auto** (keys T, B, A). Auto swaps them all night: during the groups mostly the tables, then mostly the bracket. Each TV remembers its choice; `/screen?view=bracket` fixes it from the address. On `/screen`, goal celebrations, replays and kick-off/full-time messages play one after another; while one is on, **Skip** (Space) moves on and **Skip all** (Esc) clears the queue. Old ones are dropped automatically, so a burst of goals never piles up.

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
.venv/bin/python -m tests.test_teams
.venv/bin/python -m tests.test_capture
.venv/bin/python -m tests.test_scorebug
.venv/bin/python -m tests.test_frames
.venv/bin/python -m tests.test_attribution
.venv/bin/python -m tests.test_tracking
.venv/bin/python -m tests.test_indicators     # needs requirements-vision.txt
.venv/bin/python -m tests.test_minimap        # needs requirements-vision.txt
.venv/bin/python -m tests.test_schedule
.venv/bin/python -m tests.test_consoles
.venv/bin/python -m tests.test_undo
.venv/bin/python -m tests.test_bracket
.venv/bin/python -m tests.test_colours
.venv/bin/python -m tests.test_banner
.venv/bin/python -m tests.test_sheet
.venv/bin/python -m tests.test_stats
```

A whole test night through the running app (replaces the current tournament; the archive is untouched): 8 pairs, 2 groups, everyone to the quarter-finals, 2 PS4s from 17:00, the recordings in `_testFootage/` played through the capture agent on PS4 1 and every other match simulated:

```
.venv/bin/python -m tests.night --yes
```

`test_importer` reads the nine spreadsheets from `~/Downloads` and skips if they're not there. Set `FIFA_HQ_DATA=/some/folder` to run the app on a separate data folder for testing.

## Licence

FIFA HQ is free software under the GNU Affero General Public License v3 (`LICENSE`). The optional scorer-colour feature uses Ultralytics YOLO, which is AGPL-3.0 too.

## Credits

Fonts: Big Shoulders Display and Barlow, both under the SIL Open Font License 1.1.
