"""Who kicked the goal, from per-frame detections: follow the ball, find the kick, read the marker of the player
on the ball, and decide only when the clues agree (a wrong colour is worse than none: a person taps it then).

Positions are in frame heights (x / H, y / H) so the thresholds hold at 720p and 1080p; reach around a footballer
is in units of his own box height. All thresholds were fixed before measuring (2026-11-30), not tuned on goals.
Pure Python: no model or video here (`capture/scorer_colour.py` feeds it)."""
from dataclasses import dataclass, field, replace
from math import atan2, degrees, hypot

MAX_SPEED = 4.0      # frame heights per second: no shot on screen is faster
SLACK = 0.03         # detections wobble
MAX_GAP = 0.5        # seconds the ball may go unseen inside one track
SHOT_SPEED = 1.0     # frame heights per second: faster than any dribble
SHOT_MIN = 0.2       # seconds the fast run must last
REACH = 0.9          # the ball is "on" a footballer within this many of his heights from his feet
VOTE_BEFORE = 0.3    # seconds before the kick in which the shooter's marker is read
LINE_BACK = 0.4      # seconds the shot's line is drawn back from where it was first seen
STRAIGHT = 45        # degrees: a flying ball keeps its direction from one step to the next


@dataclass
class Person:
    box: tuple[float, float, float, float]   # x0, y0, x1, y1 in frame heights
    colour: str | None = None                # the marker above his head, if any
    track: int = -1                          # the same footballer across frames (capture.tracking), -1 until tracked
    kit: tuple | None = None                 # BGR median of his shirt (capture.scorer_colour), for shape-to-pair

    @property
    def feet(self):
        return (self.box[0] + self.box[2]) / 2, self.box[3]

    @property
    def height(self):
        return self.box[3] - self.box[1]


@dataclass
class Frame:
    t: float
    people: list[Person] = field(default_factory=list)
    balls: list[tuple[float, float, float]] = field(default_factory=list)   # x, y, confidence


def ball_track(frames: list[Frame], fps: float) -> list[tuple[float, float] | None]:
    """One ball per frame (None where unseen): the chain of detections with the best total confidence that never
    moves faster than a ball can, so a lone confident false ball (the net, a mini-map dot) is left out."""
    gap = int(MAX_GAP * fps)
    best: list[list[tuple[float, tuple[int, int] | None]]] = []   # per frame, per candidate: (score, back pointer)
    for i, f in enumerate(frames):
        row = []
        for (x, y, conf) in f.balls:
            score, back = conf + 0.3, None
            for j in range(max(0, i - gap - 1), i):
                reach = MAX_SPEED * (i - j) / fps + SLACK
                for b, (px, py, _) in enumerate(frames[j].balls):
                    if hypot(x - px, y - py) <= reach:
                        s = best[j][b][0] + conf + 0.3 - 0.1 * (i - j - 1)
                        if s > score:
                            score, back = s, (j, b)
            row.append((score, back))
        best.append(row)
    ends = [(s, (i, b)) for i, row in enumerate(best) for b, (s, _) in enumerate(row)]
    track: list[tuple[float, float] | None] = [None] * len(frames)
    if not ends:
        return track
    node = max(ends)[1]
    while node:
        i, b = node
        track[i] = frames[i].balls[b][:2]
        node = best[i][b][1]
    return track


def shot(track, fps: float) -> tuple[float, tuple[float, float]] | None:
    """(kick frame, velocity of the shot) for the last fast run of the ball lasting SHOT_MIN, or None. When the
    ball was unseen at the kick (hidden at the shooter's feet), the kick is placed inside the gap where the run,
    drawn back at its own speed, leaves the last place the ball was seen."""
    pts = [(i, p) for i, p in enumerate(track) if p is not None]
    segs = []   # (from index in pts, to index, speed)
    for a in range(1, len(pts)):
        (i0, p0), (i1, p1) = pts[a - 1], pts[a]
        segs.append((a - 1, a, hypot(p1[0] - p0[0], p1[1] - p0[1]) * fps / (i1 - i0)))
    def heading(seg):
        (_, a), (_, b) = pts[seg[0]], pts[seg[1]]
        return degrees(atan2(b[1] - a[1], b[0] - a[0]))

    runs, cur = [], []
    for s in segs:
        turn = abs((heading(s) - heading(cur[-1]) + 180) % 360 - 180) if cur else 0
        if s[2] >= SHOT_SPEED and turn <= STRAIGHT:
            cur.append(s)
        else:
            if cur:
                runs.append(cur)
            cur = [s] if s[2] >= SHOT_SPEED else []
    if cur:
        runs.append(cur)
    runs = [r for r in runs if (pts[r[-1][1]][0] - pts[r[0][0]][0]) / fps >= SHOT_MIN]
    if not runs:
        return None
    run = runs[-1]
    start, first_to = pts[run[0][0]], pts[run[0][1]]
    later = [s for s in run if pts[s[1]][0] - pts[s[0]][0] == 1] or run   # speed from frames side by side
    (i0, p0), (i1, p1) = pts[later[0][0]], pts[later[-1][1]]
    v = ((p1[0] - p0[0]) * fps / (i1 - i0), (p1[1] - p0[1]) * fps / (i1 - i0))
    k = float(start[0])
    if first_to[0] - start[0] > 1:   # the first fast step spans a gap: the kick is inside it
        speed = max(hypot(*v), 1e-6)
        dist = hypot(first_to[1][0] - start[1][0], first_to[1][1] - start[1][1])
        k = max(float(start[0]), first_to[0] - dist / speed * fps)
    return k, v


def _ball_at(track, i: int):
    """The ball at frame i: seen there, else the last place it was seen (a ball hidden at someone's feet)."""
    for j in range(min(i, len(track) - 1), -1, -1):
        if track[j] is not None:
            return track[j]
    return None


def _on_ball(people, ball):
    """Footballers with a marker within reach of the ball, nearest first: [(distance in heights, person)]."""
    out = []
    for p in people:
        if p.colour and p.height > 0:
            d = hypot(ball[0] - p.feet[0], ball[1] - p.feet[1]) / p.height
            if d <= REACH:
                out.append((d, p))
    return sorted(out, key=lambda x: x[0])


def decide(frames: list[Frame], fps: float, pair, others) -> tuple[str | None, str]:
    """(colour, why) for the scorer, colour one of `pair` (the scoring pair's two colours) or None with the
    reason. Decides only when: a shot is found; the same scoring-pair marker is on the ball in at least two
    frames of the last 0.3 s before the kick, with no other marker as close at the kick itself; and the shot's
    line drawn back does not point at someone else."""
    track = ball_track(frames, fps)
    found = shot(track, fps)
    if not found:
        return None, "no shot found"
    k, v = found
    ki = int(round(k))
    votes: dict[str, int] = {}
    for i in range(max(0, ki - int(VOTE_BEFORE * fps)), min(ki, len(frames) - 1) + 1):
        ball = _ball_at(track, i)
        near = _on_ball(frames[i].people, ball) if ball else []
        if near:
            votes[near[0][1].colour] = votes.get(near[0][1].colour, 0) + 1
        if i >= ki - 1 and len(near) > 1 and near[1][0] <= 1.5 * near[0][0] + 0.15:
            a, b = near[0][1].colour, near[1][1].colour
            if b in others or a in others:
                return None, "an opponent is on the ball at the kick"
            if {a, b} <= set(pair) and a != b:
                return None, "both of the pair are on the ball at the kick"
    if not votes:
        return None, "no marker near the ball at the kick"
    ranked = sorted(votes.items(), key=lambda x: -x[1])
    top, n = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0
    if top not in pair:
        return None, f"the marker on the ball is {top}, not the scoring pair's"
    if n < 2 or n < 2 * second:
        return None, f"{top} seen on the ball {n} times, not enough ({dict(votes)})"
    line = _line_colour(frames, track, k, v, fps)
    if line and line != top:
        return None, f"the kick says {top}, the shot's line points at {line}"
    return top, f"{top} on the ball {n} times before the kick" + (", the shot's line agrees" if line else "")


def _line_colour(frames, track, k, v, fps):
    """The marker of whoever the shot's line, drawn back from where the flying ball was first seen, meets."""
    after = [(i, p) for i, p in enumerate(track) if p is not None and i > k]
    if not after:
        return None
    i0, p0 = after[0]
    back = (i0 - k) / fps + LINE_BACK
    ki = min(max(int(round(k)), 0), len(frames) - 1)
    for step in range(0, 9):
        dt = back * step / 8
        pos = (p0[0] - v[0] * dt, p0[1] - v[1] * dt)
        near = _on_ball(frames[ki].people, pos)
        if near:
            return near[0][1].colour
    return None



# ---------------------------------------------------------------- the vote: mini-map and picture voters
#
# Four voters each say a colour (one of the scoring pair's two) or can't tell; a colour is written only when two of
# A, B, C agree and none says the other (spec: docs/superpowers/specs/2026-12-02-scorer-colour-voting-design.md).
# Mini-map values are in pitch metres; the speeds come from the spike on the 720p final (dribbles 3-11 m/s,
# shots 16-32 m/s on the mini-map).

MAP_SHOT_SPEED = 14.0   # m/s on the mini-map: faster than any dribble measured, slower than every shot
MAP_SHOT_MIN = 0.2      # seconds the run must last
MAP_GAP = 0.3           # seconds the cross may be unseen inside a run
MAP_TURN = 45           # degrees: a pass then the shot are two runs
GOAL_MARGIN = 4.0       # m: the run ends this close to a goal line, inside the goal width (7.32 m) plus this
REACH_M = 4.0           # m: the shooter's dot within this of the ball at the kick
CLOSE_RATIO = 1.5       # another dot within 1.5 x the shooter's distance (+ CLOSE_SLACK) is "as close"
CLOSE_SLACK = 1.0       # m: dots wobble about a metre
LEVEL_M = 3.0           # m along the pitch: S and P closer than this can't be told left from right
LEVEL_H = 0.5           # footballer heights: the two triangles closer than this along x can't either
KICK_AGREE = 0.3        # s: the picture's kick and the mini-map's must be this close for C to vote
NEAR_KICK = 0.2         # s around the kick in which B reads the pair's triangles
ORDER_CHECKED = False   # B's left/right rule not yet checked on real frames (gate in the design): B doesn't vote
KICK_MISMATCH = "the picture's kick is far from the mini-map's"
VOTE_BACK = 0.3         # s before the kick read by voters A and B
SOLO_BACK = 1.0         # s before the kick in which S looks at who is on the ball
SOLO_MIN = 3            # frames he must be the nearest to the ball
SEEN_MIN = 3            # readings that make a marker real ...
SEEN_SHARE = 0.4        # ... in this share of his track's frames: a red advert board behind someone is read now and then
KIT_MARGIN = 40.0       # BGR distance the right shape-to-pair pairing must win by


def _shown_ball(m):
    return m.ball if m is not None and m.shown and m.ball is not None else None


def map_shot(maps, fps: float) -> int | None:
    """The kick on the mini-map: the start of the last fast, straight run of the ball that ends at a goal mouth."""
    pts = [(i, _shown_ball(m)) for i, m in enumerate(maps) if _shown_ball(m)]
    steps = []
    for (i0, a), (i1, b) in zip(pts, pts[1:]):
        if (i1 - i0) / fps > MAP_GAP:
            steps.append(None)
            continue
        steps.append((i0, i1, a, b, hypot(b[0] - a[0], b[1] - a[1]) * fps / (i1 - i0)))
    runs, cur = [], []
    for st in steps:
        ok = st is not None and st[4] >= MAP_SHOT_SPEED
        if ok and cur:
            h0 = degrees(atan2(cur[-1][3][1] - cur[-1][2][1], cur[-1][3][0] - cur[-1][2][0]))
            h1 = degrees(atan2(st[3][1] - st[2][1], st[3][0] - st[2][0]))
            if abs((h1 - h0 + 180) % 360 - 180) > MAP_TURN:
                runs.append(cur)
                cur = []
        if ok:
            cur.append(st)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    for run in reversed(runs):
        if (run[-1][1] - run[0][0]) / fps < MAP_SHOT_MIN:
            continue
        ex, ey = run[-1][3]
        if (ex <= GOAL_MARGIN or ex >= 105.0 - GOAL_MARGIN) and abs(ey - 34.0) <= 3.66 + GOAL_MARGIN:
            return run[0][0]
    return None


def _colour_of(p, pooled):
    return pooled.get(p.track, p.colour) if pooled is not None and p.track >= 0 else p.colour


def _kit_distance(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def pair_shapes(maps, frames, pair, others, pooled=None) -> dict | None:
    """Which mini-map shape is the scoring pair's: the shape whose dots' colour is nearer the kit under the pair's
    triangles in the picture (and the other shape nearer the other pair's), by a clear margin; None if unclear."""
    def median(cols):
        cols = sorted(cols)
        return tuple(sorted(c[i] for c in cols)[len(cols) // 2] for i in range(3)) if cols else None
    shape_kit = {sh: median([d.kit for m in maps if m and m.shown for d in m.dots if d.shape == sh])
                 for sh in ("circle", "triangle")}
    side_kit = {}
    for name, colours in (("pair", pair), ("others", others)):
        side_kit[name] = median([p.kit for f in frames for p in f.people
                                 if p.kit is not None and _colour_of(p, pooled) in colours])
    if None in shape_kit.values() or None in side_kit.values():
        return None
    straight = _kit_distance(shape_kit["circle"], side_kit["pair"]) + _kit_distance(shape_kit["triangle"], side_kit["others"])
    swapped = _kit_distance(shape_kit["triangle"], side_kit["pair"]) + _kit_distance(shape_kit["circle"], side_kit["others"])
    if abs(straight - swapped) < KIT_MARGIN:
        return None
    return {"pair": "circle", "others": "triangle"} if straight < swapped else {"pair": "triangle", "others": "circle"}


def map_shooter(maps, k: int, shapes: dict, pair=None):
    """(S, P) on the mini-map at frame k: the scoring pair's controlled dot nearest the ball and the other one; or
    the reason to hold back. With `pair`, both glows must be read, be the pair's and differ (a false highlight can't
    stand in), and the ball must not pass the partner on its way to goal (a pass then a first-time shot)."""
    m = maps[k] if 0 <= k < len(maps) else None
    ball = _shown_ball(m)
    if ball is None:
        return "the mini-map isn't shown at the kick"
    mine = [d for d in m.dots if d.shape == shapes["pair"] and d.highlighted]
    if len(mine) != 2:
        return f"the scoring pair isn't exactly two controlled dots on the mini-map ({len(mine)} found)"
    dist = lambda d, at=ball: hypot(d.x - at[0], d.y - at[1])
    s, p = sorted(mine, key=dist)
    if dist(s) > REACH_M:
        return "nobody of the scoring pair is at the ball on the mini-map"
    close = CLOSE_RATIO * dist(s) + CLOSE_SLACK
    if any(d.shape == shapes["others"] and dist(d) <= close for d in m.dots):
        return "an opponent is as close to the ball on the mini-map"
    if dist(p) <= close:
        return "the partner is about as close to the ball on the mini-map"
    if pair is not None:
        if s.glow not in pair or p.glow not in pair or s.glow == p.glow:
            return "the pair's two glows aren't read as its two colours"
        for later in maps[k + 1:]:
            b2 = _shown_ball(later)
            if b2 is None:
                continue
            for d in later.dots:
                if (d.shape == shapes["pair"] and d.highlighted and dist(d, b2) <= REACH_M
                        and hypot(d.x - s.x, d.y - s.y) > REACH_M):
                    return "the ball passes the partner on its way to goal (a pass, then the shot?)"
            if b2[0] <= GOAL_MARGIN or b2[0] >= 105.0 - GOAL_MARGIN:
                break
    return s, p


def voter_a(maps, k: int, shapes: dict, pair, fps: float = 15.0) -> tuple[str | None, str]:
    """A: the glow of the shooter's dot on the mini-map, in the frames up to the kick."""
    if not shapes:
        return None, "which shape is which pair is unclear"
    first = map_shooter(maps, k, shapes, pair)
    if isinstance(first, str):
        return None, first
    glows = []
    for i in range(max(0, k - max(1, int(round(VOTE_BACK * fps)))), k + 1):
        found = map_shooter(maps, i, shapes, pair)
        if not isinstance(found, str) and found[0].glow:
            glows.append(found[0].glow)
    if len(glows) < 2:
        return None, "the shooter's glow wasn't read twice"
    if len(set(glows)) > 1:
        return None, f"the shooter's glow changes ({', '.join(sorted(set(glows)))})"
    if glows[0] not in pair:
        return None, f"the shooter glows {glows[0]}, not the scoring pair's"
    return glows[0], f"the shooter glows {glows[0]} on the mini-map"


def voter_b(maps, frames, k: int, shapes: dict, pair, fps: float = 15.0, pooled=None,
            checked: bool = ORDER_CHECKED) -> tuple[str | None, str]:
    """B: the shooter's side of his partner on the mini-map, matched to the pair's two triangles in the picture."""
    if not checked:
        return None, "the left/right order isn't checked on real frames yet"
    if not shapes:
        return None, "which shape is which pair is unclear"
    found = map_shooter(maps, k, shapes, pair)
    if isinstance(found, str):
        return None, found
    s, p = found
    if abs(s.x - p.x) < LEVEL_M:
        return None, "the shooter and his partner are level on the mini-map"
    if pooled is None:
        from .tracking import pooled_colours
        pooled = pooled_colours(frames)
    w = int(round(NEAR_KICK * fps))
    near = range(max(0, k - w), min(len(frames), k + w + 1))
    xs, hs = {}, []
    for i in near:
        for person in frames[i].people:
            c = _colour_of(person, pooled)
            if c in pair:
                xs.setdefault(c, []).append(person.feet[0])
                hs.append(person.height)
    if len(xs) < 2:
        return None, "only one of the pair's triangles is in the picture at the kick"
    mid = {c: sorted(v)[len(v) // 2] for c, v in xs.items()}
    (lc, lx), (rc, rx) = sorted(mid.items(), key=lambda kv: kv[1])
    if rx - lx < LEVEL_H * (sorted(hs)[len(hs) // 2]):
        return None, "the pair's two triangles are level in the picture"
    colour = rc if s.x > p.x else lc
    return colour, f"{colour} is on the shooter's side ({'right' if s.x > p.x else 'left'}) in the picture"


def voter_c(frames, fps: float, pair, others, k: int | None, pooled=None) -> tuple[str | None, str]:
    """C: stage 2's picture kick, with each tracked footballer's pooled marker colour; only with the picture's own
    shot, and within KICK_AGREE of the mini-map's kick when there is one."""
    if pooled is None:
        from .tracking import pooled_colours
        pooled = pooled_colours(frames)
    pooled_frames = [replace(f, people=[replace(p, colour=_colour_of(p, pooled)) for p in f.people]) for f in frames]
    own = shot(ball_track(pooled_frames, fps), fps)
    if not own:
        return None, "no shot in the picture"
    if k is not None and abs(own[0] - k) > KICK_AGREE * fps:
        return None, f"{KICK_MISMATCH} ({abs(own[0] - k) / fps:.1f} s)"
    return decide(pooled_frames, fps, pair, others)


def voter_d(maps, k: int, shapes: dict, pair) -> tuple[str | None, str]:
    """D (logged only): of the pair's two controlled dots, the one nearer the attacked goal."""
    if not shapes or not (0 <= k < len(maps)) or _shown_ball(maps[k]) is None:
        return None, "no mini-map at the kick"
    later = [_shown_ball(m) for m in maps[k:] if _shown_ball(m)]
    goal_x = 105.0 if later[-1][0] >= 52.5 else 0.0
    mine = [d for d in maps[k].dots if d.shape == shapes["pair"] and d.highlighted and d.glow in pair]
    if len(mine) != 2 or mine[0].glow == mine[1].glow:
        return None, "the pair's two glows aren't both read"
    nearer = min(mine, key=lambda d: abs(d.x - goal_x))
    return nearer.glow, f"{nearer.glow} is nearer the attacked goal"


def vote(a, b, c, d) -> tuple[str | None, str]:
    """Two of A, B, C naming the same colour and none naming the other decides; D is only logged."""
    said = [v[0] for v in (a, b, c) if v[0]]
    cant = "can't tell"   # not inside the f-string: Python 3.10 and 3.11 refuse a backslash there
    why = "; ".join(f"{name}: {v[0] or cant} ({v[1]})" for name, v in zip("ABCD", (a, b, c, d)))
    if c[1].startswith(KICK_MISMATCH):
        return None, "the picture's kick and the mini-map's disagree. " + why
    if len(said) >= 2 and len(set(said)) == 1:
        return said[0], f"{len(said)} voters agree. {why}"
    return None, ("the voters disagree. " if len(set(said)) > 1 else "fewer than two voters. ") + why


def controlled(frames, pair) -> set[str]:
    """The colours of `pair` that a footballer really carries in these frames (tracked: `capture.tracking`)."""
    length, read = {}, {}
    for f in frames:
        for p in f.people:
            length[p.track] = length.get(p.track, 0) + 1
            if p.colour in pair:
                read[p.track, p.colour] = read.get((p.track, p.colour), 0) + 1
    return {c for (t, c), n in read.items() if n >= SEEN_MIN and n >= SEEN_SHARE * length[t]}


def _at_ball(frames, k: int, fps: float) -> dict[str, int]:
    """How many frames of the second up to frame `k` each marker colour was the nearest to the ball."""
    on = {}
    for f in frames[max(0, k - int(SOLO_BACK * fps)):k + 2]:
        near = [(hypot(b[0] - p.feet[0], b[1] - p.feet[1]) / p.height, p.colour) for b in f.balls for p in f.people if p.height > 0]
        d, c = min(near, key=lambda x: x[0], default=(REACH + 1, None))
        if d <= REACH and c:
            on[c] = on.get(c, 0) + 1
    return on


def voter_s(frames, k: int | None, pair, fps: float = 15.0) -> tuple[str | None, str]:
    """S: only one of the scoring pair's colours is in the picture, and he is the nearest to the ball in the second
    before the kick; when the kick isn't known (the mini-map faded, or its kick is off), in the last second any
    marker was at the ball. The ball's carrier always has a marker when a person plays him, so a goal with no marker
    of the pair at the ball is the computer's. With both partners in the picture it says nothing: the vote decides."""
    seen = controlled(frames, pair)
    if len(seen) != 1:
        return None, "both of the pair are in the picture" if seen else "none of the pair's markers is in the picture"
    colour = seen.pop()
    if k is not None:
        on = _at_ball(frames, k, fps)
        n = on.get(colour, 0)
        if n >= SOLO_MIN:
            if any(m >= n for c, m in on.items() if c != colour):
                return None, "an opponent is at the ball as often"
            return colour, f"only {colour} of the pair is in the picture, at the ball in {n} frames before the kick"
    for last in range(len(frames) - 2, int(SOLO_BACK * fps) - 1, -1):   # who was at the ball last
        on = _at_ball(frames, last, fps)
        n = on.get(colour, 0)
        if any(m >= SOLO_MIN and m >= n for c, m in on.items() if c not in pair):
            return None, "an opponent was at the ball last"
        if n >= SOLO_MIN:
            return colour, f"only {colour} of the pair is in the picture and the last at the ball ({n} frames)"
    return None, f"{colour} is alone in the picture but never at the ball"


def settle(a, b, c, d, s) -> tuple[str | None, str]:
    """The vote; when it can't decide, S, unless a voter named the partner. When the two contradict each other: nothing."""
    colour, why = vote(a, b, c, d)
    said = {v[0] for v in (a, b, c) if v[0]}
    if colour is None and s[0] and said <= {s[0]}:
        return s[0], f"{s[1]}. {why}"
    if colour and s[0] and s[0] != colour:
        return None, f"the vote says {colour}, but {s[1]}. {why}"
    return colour, f"{why}; S: {s[0] or 'no answer'} ({s[1]})"
