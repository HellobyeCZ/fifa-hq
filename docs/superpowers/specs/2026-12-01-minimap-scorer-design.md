# Scorer's colour from the mini-map and the picture

## Why

After a goal FIFA HQ wants the controller colour of the person who scored, so the scorer is named without a tap. Stage 2 (in `capture/scorer_colour.py`, `capture/attribution.py`) follows the ball in the picture to the kick and reads the triangle above the player on the ball. On the 7 labelled goals of the 720p 2v2 final it decides none (0 wrong): its triangle reader works (20 of 22 on held-out crops, no wrong colour), but YOLO's ball in the picture is mostly false (grass patches, boots, triangles), so the kick is rarely found.

The game's mini-map (radar, bottom centre) shows the ball as an orange cross, never hidden behind a player, and every footballer as a dot: one team as circles, the other as triangles, in their kit colours. A spike (2026-12-01) showed:

- The cross is found in 57-65 of 68 frames before 5 of the 7 goals; the shot shows as a fast run of the cross.
- Before the 98' and 112' goals the mini-map fades out (from about 3 s before the goal): no answer there.
- The controlled players' highlight on the mini-map (red ring, yellow glow, blue or violet tint) is too small to read at 720p (a radius test gave 1 right, 1 wrong; it took the cross's glow for yellow).
- A pass followed by the shot merges into one fast run unless the shot is told apart.

So this design takes **the ball, the kick and who is on the ball from the mini-map**, and **the colour from the picture's triangles**, linked by left/right order instead of by mapping the camera onto the pitch.

The user chose "mini-map ball, picture check" over "mini-map only", and to keep going at 720p rather than wait for a 1080p recording.

## Goals

- For a goal whose clock was read stopped and whose match links both pairs' colours (as today), name the scorer's colour when the mini-map and the picture agree; otherwise hold back.
- Zero wrong colours on the 7 labelled goals; any decision there counts as development numbers, not a held-out result.
- Keep everything stage 2 guarantees: the guess only fills an empty colour, only one of the scoring pair's colours (`color_if_empty`, `colours.side_colours`), marked `color_source = auto`.

## Non-goals

- Reading the controller colour from the mini-map's highlights as the main source (too small at 720p). It may be added as an extra vote later (see "Left to the builder").
- Mapping the camera view onto the pitch (homography), matching every YOLO player to its dot.
- Goals where the mini-map is hidden at the shot (98', 112' in the test): they stay undecided.
- New game settings or hardware; 1080p comes later and should only make this better.

## Anti-goals

- A confident wrong colour. Whenever the order is close or a source is missing, hold back.
- Slowing the frame loop: this runs in the reader thread like today's colour job.

## Approaches considered

1. **Mini-map ball, picture check (chosen).** Mini-map for the kick and the shooter's place relative to his partner; picture triangles (reliable) for the colour, matched by order. Uses the parts that measured well; no camera mapping.
2. **Mini-map only.** Ball and colour both from the mini-map. Simplest, no YOLO, but the highlight colours were unreadable at 720p and blue barely shows.
3. **Map the picture onto the pitch.** Fit the camera view to the mini-map and match each YOLO player to his dot, then read his triangle. Most general, but the camera pans and zooms all the time, so the fit would be fragile; not needed when order is enough.

## The design

### Mini-map reading (`capture/minimap.py`, needs the vision extras)

The mini-map's place on screen is the existing `RADAR` box (fractions 0.414, 0.785, 0.586, 0.981). Inside it the pitch outline sits at fixed fractions of that box, measured once from the recording (the goal lines at the left and right ends, the goal mouth around the middle of each end). Positions are converted to **pitch metres** (105 x 68), so thresholds don't depend on resolution.

Per frame (15 fps, the same window as stage 2: 4 s before the clock stopped to 0.5 s after):

- **Ball:** the orange cross (hue about 15-30, high saturation and value, compact blob). Spike values: hue 23-26, saturation 170-180, value about 195-200, 30 pixels at 720p.
- **Footballers:** one team is drawn as circles, the other as triangles, each in its kit colour (white circles and navy triangles in the PSG v PSG final; red circles and light-blue triangles in the Man City recordings). The **shape** tells the two teams apart, never the colour.
- **Shown or not:** the mini-map counts as shown when the pitch outline is visible; when it fades, the frame has no mini-map.

### The kick (mini-map)

From the cross's positions, smoothed over a few frames:

- The **shot** is the last run of the cross faster than a pass-and-dribble speed (to be set in m/s from the spike's tracks) that **ends at a goal mouth**: its last positions are within a few metres of a goal line, inside the goal width plus a margin. A fast run that ends elsewhere is a pass and is skipped.
- The **kick** is the start of that run.
- No shot found, or the mini-map not shown at the kick: hold back ("no shot on the mini-map").

### Who is on the ball, and where his partner is (mini-map)

At the kick (and the few frames just before it):

- **Controlled dots:** a dot whose ring or tint is coloured (any controller colour) instead of plain white or plain navy. The spike showed the highlights are too small at 720p to tell *which* colour, but "highlighted or plain" is the easier question; the colour comes from the picture.
- The **shooter** S is the scoring team's dot nearest the cross. The scoring team is known from the goal's side and the colour links (which shape belongs to which pair: see below).
- The **partner** P is the scoring team's other highlighted dot.
- Hold back if an opponent's dot is about as close to the cross as S ("an opponent is on the ball"), if no scoring-team dot is within reach of the cross, or if the scoring team doesn't show exactly two highlighted dots (S highlighted or not, P must be the only other one).

### His colour (picture, linked by order)

At the kick (frames within about 0.2 s), YOLO finds the footballers and `indicators.marker` reads each triangle (unchanged). Keep the triangles of the scoring pair's two colours, at the feet positions of their footballers.

- The broadcast camera looks at the pitch from the side the mini-map is drawn from: along the pitch length, left in the picture is left on the mini-map (checked on the recording: the attacked goal is on the same side in both).
- With both triangles seen, the shooter's triangle is the one on the **same side of the other triangle as S is of P on the mini-map**, along the pitch length (x).
- Hold back when S and P are nearly level along the pitch length on the mini-map, or the two triangles are nearly level in the picture (thresholds in metres on the mini-map and in footballer heights in the picture, set from the recording), so left/right can't decide.
- Only one or no triangle of the pair seen: hold back.
- Vote across the frames around the kick; any frame that disagrees with the majority, or a majority of fewer than two frames, holds back.

### Which shape is which pair (per match)

Circles and triangles belong to the two kits. Decide once per match which pair is which shape by comparing colours: the dots' colour of each shape against the kit colour under the scoring pairs' triangles in the picture (the footballer's box just below a triangle). Keep the decision for the match; if it can't be decided (similar kits), hold back. Builder's call (from the review): kit matching rather than home/away, because same-club matches (PSG v PSG) can't use the score display's orientation.

### Decision and output

`(colour, why)` as today; the agent's `ColourJob`, timing, pruning and `color_if_empty` stay as they are. `Finder.colour` runs the mini-map path; when the mini-map is not shown at the shot it falls back to the picture-ball path (stage 2's `attribution.decide`), which is less sure and still holds back unless its own rules are met. The user: the mini-map is on, bottom centre, at the nights, and should be there nearly all the time; without it the guess is a bit less accurate.

## Measurement

Gates, in this order (builder's calls from the review, accepted):

1. **Highlight presence first.** Before building the decision: on frames from the recording, label by eye which mini-map dots are highlighted (controlled) and measure the reader. If it can't tell highlighted from plain dots reliably (the partner can't be found), stop and report back before going further; no other way of picking the partner without the user's say.
2. **Left/right agreement.** On every goal where both triangles and the mini-map are visible at the kick, the picture's order of the two triangles must match the mini-map's order of the same two players (labelled by eye). If it fails, stop and report.
3. **Ship rule.** If the 7 goals give zero wrong colours, it ships into the agent even if it decides few or none (it then only holds back). Any wrong colour: stop and report.

- Development numbers on the 7 goals (`stage2/eval.py`-style script in the scratchpad): right, wrong, held back, with the reason for each.
- Before trusting the order rule, check it on every goal where both triangles and the mini-map are visible at the kick: does the picture's left/right order of the two triangles match the mini-map's order of the same two players (labelled by eye)?
- No tuning beyond what is set from the spike's measured values (cross colour, pitch box, speeds). Thresholds are written down in the code with their source.

## Constraints

- macOS, M1 Pro, runs in the capture agent's reader thread, a few seconds per goal.
- AGPL (Ultralytics) as today; numpy/opencv from `requirements-vision.txt`.
- Positions in pitch metres on the mini-map and in footballer heights in the picture.
- Tests: plain scripts with asserts (`tests/test_minimap.py` with drawn mini-maps; the order rule with made-up positions in `tests/test_attribution.py` style). Real-frame checks stay in the scratchpad.

## Left to the builder

- The exact pitch box fractions inside `RADAR`, the cross and dot colour ranges, the speed for "faster than a pass", and the goal-mouth margin, measured from the 720p recording and written down with their source.
- How many frames around the kick to read and how to vote across them.
- Whether to add the mini-map's own highlight colour as an extra vote when it is readable (only as a reason to hold back on disagreement, never as the only source).
