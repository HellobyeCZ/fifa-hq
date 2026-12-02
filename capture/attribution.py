"""Who kicked the goal, from per-frame detections: follow the ball, find the kick, read the marker of the player
on the ball, and decide only when the clues agree (a wrong colour is worse than none: a person taps it then).

Positions are in frame heights (x / H, y / H) so the thresholds hold at 720p and 1080p; reach around a footballer
is in units of his own box height. All thresholds were fixed before measuring (2026-11-30), not tuned on goals.
Pure Python: no model or video here (`capture/scorer_colour.py` feeds it)."""
from dataclasses import dataclass, field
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
