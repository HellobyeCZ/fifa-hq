# Scorer's colour by vote: every method as a voter

## Why

The user wants one model for EA FC that uses everything tried so far. Each method on its own either decides too little or is too unsure (see the comparison artifact and `docs/superpowers/specs/2026-12-01-minimap-scorer-design.md`). Measured on the 7 labelled goals of the 720p 2v2 final:

- Picture only (stage 2, on main): 0 decided, 0 wrong. Its triangle reader is good (20 of 22 held-out crops, no wrong colour); its ball in the picture is the weak part.
- Mini-map: the ball cross is found in 57-65 of 68 frames before 5 goals; the map fades out before 2 goals (98', 112'). The **circle** team's controlled players are readable (plain circles have a dark outline ring; controlled ones have no ring and a yellow-green or pink-red glow). The **triangle** team's controlled players are not readable at 720p.
- Older rules (nearer the goal, contact seen twice) were tuned on these same goals.

So: each method becomes an independent **voter** that says a colour or "can't tell", and a colour is written only when voters that read the colour from different evidence agree.

The user also asked to check [Mohamed20384/Football-Analysis-TactAI](https://github.com/Mohamed20384/Football-Analysis-TactAI). It is a lightly extended copy of [abdullahtarek/football_analysis](https://github.com/abdullahtarek/football_analysis) (2024 tutorial). Neither has a licence, so no code is copied. Ideas taken: follow each footballer across frames (as ByteTrack does there), and tell kits apart by shirt colour.

## Goals

- One `(colour, why)` per goal from a vote of the voters below, with every voter's answer in `why` (and the agent's log) so the 1080p night can be scored voter by voter.
- Zero wrong colours on the 7 labelled goals (development numbers; they are the goals everything was looked at on).
- Everything stage 2 guarantees stays: fill an empty colour only, only one of the scoring pair's colours, `color_source = auto`, runs in the reader thread.

## Non-goals

- Weights learned per voter (needs a 1080p night with 30+ labelled goals; see "Later").
- The local AI model (no signal), shirt numbers, fixed pitch corners from the tutorial.
- Making the triangle team readable on the mini-map at 720p.

## Anti-goals

- A wrong colour because two voters shared the same mistake. Voters only count as two when they read the **colour** from different evidence (below).

## Approaches considered

1. **Vote with a two-agree rule (chosen).** Simple, precision first, every voter's answer visible. Can't weigh a strong voter above a weak one until there is data to set weights.
2. **Score-weighted vote.** Each voter gets a weight from its measured accuracy. Better in the long run, but 7 goals can't set weights; this is the "Later" step.
3. **One stacked model trained on all signals.** Needs hundreds of labelled goals.

## The voters

All voters look at the same window: 4 s before the clock stopped to 0.5 s after (`Goal.freeze`, as today), at 15 fps. They share the per-frame readings (below) so each frame is read once.

**Shared readings per frame**

- Picture: YOLO people and ball guesses (as `scorer_colour.Finder.detect` today, with the white-ball check), each person's triangle (`indicators.marker`) and kit colour (median of the upper half of his box, grass pixels left out).
- People are followed across frames by a small tracker of our own (`capture/tracking.py`: each box matched to the previous frame's boxes by overlap, else by nearest feet within a few footballer heights, a track kept through up to 0.3 s of misses), so every person has an id within the window. Builder's call: the `supervision` package (ByteTrack) would pull numpy 2.5 against the pinned 1.26, plus scipy and a video library; a 4.5 s window doesn't need ByteTrack's strengths.
- Mini-map: `minimap.read` from the mini-map design (shown or not, the ball cross in pitch metres, dots with shape, kit colour, highlighted or not, and for circles the glow colour).

**Shared steps**

- **Shot on the mini-map:** the last fast run of the cross that ends at a goal mouth (mini-map design). Its start is the kick K.
- **Which shape is which pair:** decided once per match by matching each shape's dot colour to the kit under each pair's triangles in the picture; undecided means the mini-map voters can't vote.
- **Shooter on the mini-map:** the scoring shape's dot nearest the cross at K, with the hold-back checks: an opponent as close, nobody within reach, or **the partner about as close to the cross as the shooter** (both within reach, the further one less than 1.5 times the nearer one's distance). Builder's call from the review: a pass to the shooter just before the shot (the 97' tap-in after red's cross) is the case where the mini-map's shooter step would mislead A and B together.
- The mini-map's fast run is cut where it turns by more than 45 degrees, so a pass and the shot that follows are two runs and the shot is the last one (as the picture's shot already does).

**Voter A, mini-map colour.** At K and the frames up to 0.3 s before: the highlighted dot of the scoring shape nearest the cross; its glow colour, if it is one of the scoring pair's two colours (yellow-green for yellow, pink-red for red; blue and violet only if their highlight can be read). Abstains when the scoring shape's highlights can't be read (triangles at 720p), the glow isn't clearly one colour, or frames disagree.

**Voter B, mini-map order plus picture triangle.** The shooter S and his partner P (the scoring shape's other highlighted dot) on the mini-map; in the picture, the scoring pair's two triangles; the shooter's colour is the triangle on the same side of the other as S is of P along the pitch length. Abstains when either is missing or they are nearly level (mini-map design).

**Voter C, picture kick.** Stage 2's `attribution.decide` (ball path in the picture, white-ball check, the triangle on the ball before the kick, its hold-back rules, the shot-line check), unchanged in what it needs: C votes only when the **picture's own** ball track shows a shot. When the mini-map also shows a shot, C additionally abstains unless its own kick is within 0.3 s of the mini-map's K (two clocks for the same kick). Builder's call from the review: C without its own ball evidence would agree with B half the time by chance. One change: each tracked person gets one marker colour pooled from all his triangle readings in the window (most read colour, none if two colours were each read more than once), and C's per-frame votes use that pooled colour, so frames where his triangle wasn't read still count.

**Voter D, nearer the attacked goal (log only).** Of the scoring pair's two players (highlighted dots, or triangles in the picture), the one nearer the goal at K. It never counts toward a decision; it is logged so its accuracy can be measured on the 1080p night.

## The vote

- A voter says a colour (always one of the scoring pair's two) or "can't tell" with a reason.
- **Evidence for the colour:** A reads the colour from the mini-map's glow; B and C read it from the picture's triangles. A agreeing with B or C counts as two. B and C agreeing also counts as two: B finds the shooter on the mini-map, C from the picture's ball, so they share only the triangle reader (20 of 22 on held-out crops, no wrong colour). A and B share the mini-map's shooter step; that shared step is what the hold-back checks guard (shot must end at a goal mouth, no opponent as close).
- **Decide** when at least two of A, B, C say the same colour and none of A, B, C says the other colour. Otherwise hold back, with every voter's answer in `why`.
- Fallback when the mini-map isn't shown at the shot: A and B can't vote, so only C can speak and one voter is never enough: hold back. (The user accepts this is "a bit less accurate"; the mini-map should be there nearly all the time.)

## Measurement

- One run on the 7 goals, per voter: colour / can't tell with reason, and the vote's result. Development numbers only.
- Gate: any wrong colour from the vote, stop and report. A voter that is wrong on its own while the vote holds back is noted, not a stop.
- Left/right check (from the mini-map design): on the goals where both triangles and the map are visible at the kick, the picture's order must match the mini-map's (labelled by eye). If it fails, voter B is switched off (always "can't tell") and reported; A and C carry on. Builder's call: the vote design no longer depends on B alone.
- No thresholds tuned on the 7 goals' outcomes; values come from measurements on frames (cross colour, pitch box, glow colours), written down with their source.

## Later (not in this build)

- A 1080p night with 30+ goals labelled by eye: score every voter, then replace "two agree" with weights from those scores, and decide whether D can count.

## Constraints

- macOS M1 Pro, reader thread, a few seconds per goal (YOLO already runs at 15 fps over 4.5 s).
- AGPL project; no new dependency (own tracker, no `supervision`).
- Tests: plain scripts; voters and the vote are pure functions tested with made-up readings; image readers tested with drawn pictures (skip without the vision extras).

## Left to the builder

- Values measured from the recording (pitch box, cross and glow colours, speeds, margins), each written down with its source.
- How the shared readings are stored for the voters (one list of per-frame records is enough).
- The exact text of `why` (it must name each voter and its answer).
