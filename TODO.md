# To do

## Tournament setup and schedule
- [x] Setup options on `/hq`: number of groups, how many go through (incl. the Andel shape: 2 groups, top 3, winners straight to the semis), 3rd-place match, 5th-place match, home and away.
- [x] Timing: start time of the night, group-match length, playoff-match length (longer), break before the playoffs.
- [x] Timetable of all upcoming matches with times (and console), on `/hq` and `/screen`, updating as matches finish.
- [x] Two PS4s on two screens: two matches live at once, a panel per console on `/hq`, `/screen?console=2`, console switch on `/remote`. PS4 2 is entered by hand at first; the capture agent stays on PS4 1.

## Capture agent
- [x] Read a lone "0" reliably: at 0–0 / 0–1 one side is often unread, so a reading with only one side should be completed from the known score (friendly footage found no goals because of this).
- [x] Understand the team codes in the score display (MCI, MIL, ARS…) and match them to the pairs' clubs, so home/away is right even when the game's home side differs from the fixture.
- [x] Start live tracking automatically when it sees a match start (score display at 00:00 with two known clubs → kick off that fixture on `/hq`).
- [x] Upload a recorded match video on `/hq` as an alternative to the live capture card; the agent processes it the same way.
- [x] Any league's display: two stacked rows or one row "CODE score [logo] score CODE" (Premier League), worked out from where the codes sit.
- [x] Scorer by colour, part 1: colours on goals, colour links per match on `/hq`, the footballer read from the game's scorer banner (Ligue 1 and Premier League displays; the friendly display has no banner).
- [ ] Scorer by colour, part 2: detect the scorer's colour from the picture. Needs a 1080p 2v2 recording from the capture card, with the player indicator showing names and the mini-map at full strength (on the 720p test the ball was too blurred to tell who shot).
- [ ] Shots and big chances, cards, possession and formation from the picture.

## Test footage (`_testFootage/`, 640x360)
- EA Sports FC 24 - PS4 Slim gameplay.mp4: Barcelona v Real Madrid, LaLiga display, 2–3, works (5/5 goals, automatic kick-off).
- FC 24 - Man City vs Arsenal (Premier League): one-row display, MCI 4–3 ARS, works (7/7 goals, automatic kick-off).
- FC 24 PS4 - Man City vs Milan (Friendly): generic friendly display (the one our nights use), MCI 1–2 MIL, works (3/3 goals, automatic kick-off).

## Later
- [ ] Try the capture agent on the real capture card at 1080p and check the crop with `capture.calibrate`.
- [ ] A second capture card for PS4 2 (`--console 2`): works with recordings (the test night runs one on PS4 2); not tried with real hardware.

## Done recently
- [x] Goal and card dialog offers the pair's real players.
- [x] Engine: Andel bracket shape, 3rd- and 5th-place matches, the final always last.
