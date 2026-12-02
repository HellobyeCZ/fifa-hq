"""Follow the footballers across the frames of a goal's window, so readings of one footballer (his marker) add up.

A small tracker of our own (the idea of ByteTrack, not its code): each footballer is matched to where a track was
heading (its last feet plus its last step), nearest first, within MATCH footballer heights, and a track survives
up to GAP seconds unseen. Pure Python."""
from collections import Counter
from math import hypot

MATCH = 1.5     # footballer heights between where a track was heading and a detection
GAP = 0.3       # seconds a track may go unseen


def track(frames, fps: float) -> None:
    """Set `Person.track` on every footballer of every frame."""
    tracks = []   # [id, last frame, feet (x, y), step (dx, dy) per frame, height]
    next_id = 0
    for i, f in enumerate(frames):
        live = [t for t in tracks if i - t[1] <= GAP * fps + 1]
        pairs = []
        for t in live:
            gap = i - t[1]
            px, py = t[2][0] + t[3][0] * gap, t[2][1] + t[3][1] * gap
            for j, p in enumerate(f.people):
                d = hypot(p.feet[0] - px, p.feet[1] - py) / max(p.height, t[4], 1e-6)
                if d <= MATCH:
                    pairs.append((d, id(t), j, t))
        used_t, used_p = set(), set()
        for d, tid, j, t in sorted(pairs, key=lambda x: x[0]):
            if tid in used_t or j in used_p:
                continue
            used_t.add(tid)
            used_p.add(j)
            p = f.people[j]
            gap = i - t[1]
            t[3] = ((p.feet[0] - t[2][0]) / gap, (p.feet[1] - t[2][1]) / gap)
            t[1], t[2], t[4] = i, p.feet, p.height
            p.track = t[0]
        for j, p in enumerate(f.people):
            if j not in used_p:
                tracks.append([next_id, i, p.feet, (0.0, 0.0), p.height])
                p.track = next_id
                next_id += 1


def pooled_colours(frames) -> dict[int, str | None]:
    """Each tracked footballer's marker colour from all its readings in the window: the colour read, or None when a
    second colour was read too (two footballers mixed up in one track; the triangle reader measured no wrong
    colours, so a second colour means a mix-up)."""
    counts: dict[int, Counter] = {}
    for f in frames:
        for p in f.people:
            c = counts.setdefault(p.track, Counter())
            if p.colour:
                c[p.colour] += 1
    out = {}
    for tid, c in counts.items():
        ranked = c.most_common()
        if len(ranked) != 1:
            out[tid] = None
        else:
            out[tid] = ranked[0][0]
    return out
