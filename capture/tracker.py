"""Decide when the score really changed, and when the goal happened.

A goal is a score exactly one higher on one side than the accepted score, read for at least `hold_seconds`
and `min_reads` readings. When the goal happened depends on the game's display style:
- some styles (the friendly one) show the new score straight away and hide for the celebration a few seconds
  later: the goal is just before the new score was first seen;
- others (LaLiga) hide straight away and show the new score after the celebration: the goal is at the start of
  the last hidden stretch since the old score was last seen, if that stretch ended shortly before the new score.
"""
from dataclasses import dataclass

from .scorebug import Reading


@dataclass(frozen=True)
class Goal:
    side: str            # home | away
    home: int            # score after the goal
    away: int
    goal_time: float     # stream seconds when the goal happened (best estimate)
    minute: int | None   # match minute as FC shows it
    detected_at: float   # stream seconds when the new score was accepted
    freeze: float | None = None   # stream seconds when the stopped clock was first read, if read
    ball_in: float | None = None  # stream seconds by which the ball was in the net: the shot is just before it


class ScoreTracker:
    SCORE_FIRST_WINDOW = 12.0   # a celebration starting this soon after the new score means "score shown first"
    SCORE_LAG = 1.0             # FC 26 shows the new score at least this long after the ball went in
    GAP_TO_SCORE = 30.0         # the new score shows this soon after a celebration that hid the display

    def __init__(self, hold_seconds=3.0, min_reads=3, min_gap=3.0, fallback_lead=4.0):
        self.hold, self.min_reads, self.min_gap, self.lead = hold_seconds, min_reads, min_gap, fallback_lead
        self.reset(None, None)

    def reset(self, home, away) -> None:
        """Start from a known score (a new match kicked off), or from nothing (None, None)."""
        self.base = (home, away) if home is not None and away is not None else None
        self.cand, self.cand_first, self.cand_reads = None, 0.0, 0
        self.last_seen_base = float("-inf")
        self.last_seen_side = {"home": float("-inf"), "away": float("-inf")}   # that side's old score read alone
        self.hidden_since = None
        self.gaps: list[tuple[float, float]] = []
        self.clocks: list[tuple[float, int]] = []
        self.last_clock: int | None = None
        self.odd_clocks: list[int] = []

    def _held(self, t) -> bool:
        return self.cand_reads >= self.min_reads and t - self.cand_first >= self.hold

    def _see(self, t, score) -> bool:
        if score != self.cand:
            self.cand, self.cand_first, self.cand_reads = score, t, 1
        else:
            self.cand_reads += 1
        return self._held(t)

    def _clock_ok(self, secs: int | None) -> bool:
        """A clock that jumps implausibly (71:57 read as 11:57) is ignored, unless three readings in a row agree."""
        if secs is None:
            return False
        if self.last_clock is None or self.last_clock - 60 <= secs <= self.last_clock + 900:
            self.last_clock, self.odd_clocks = secs, []
            return True
        if self.odd_clocks and not self.odd_clocks[-1] <= secs <= self.odd_clocks[-1] + 60:
            self.odd_clocks = []
        self.odd_clocks.append(secs)
        if len(self.odd_clocks) >= 3:
            self.last_clock, self.odd_clocks = secs, []
            return True
        return False

    FREEZE_NEAR = 15.0   # the clock stops this close to the goal time

    def _stopped(self, goal_time: float, now: float) -> float | None:
        """When the clock was first read stopped: the start of the last run of two or more equal clock readings
        (a running clock changes between readings) near the goal. None if the clock wasn't read stopped."""
        found, run_start, prev = None, None, None
        for ts, c in self.clocks:
            if ts > now:
                break
            if prev is not None and c == prev[1]:
                if run_start is None:
                    run_start = prev[0]
                if abs(run_start - goal_time) <= self.FREEZE_NEAR:
                    found = run_start
            else:
                run_start = None
            prev = (ts, c)
        return found

    def _slowed(self) -> float | None:
        """When the clock dropped from match speed (about 7x) to real time, in the seconds before the new score: FC 26
        does that the moment the ball goes in. None when it kept its speed (other displays stop it instead)."""
        near = [(ts, c) for ts, c in self.clocks if self.cand_first - 6 <= ts <= self.cand_first]
        for ts, c in near:
            if ts <= self.cand_first - 1 and near[-1][1] - c <= 1.5 * (near[-1][0] - ts) + 1:
                return ts
        return None

    def last_stop(self, t: float, within: float = 90.0) -> tuple[float, int] | None:
        """(stream seconds, clock) when play last stopped before `t`: the start of the last stretch in which the clock
        wasn't running at match speed (stopped, in real time, or hidden), at least 5 s long. A red card's banner comes
        half a minute after the foul."""
        seen = [(ts, c) for ts, c in self.clocks if t - within <= ts <= t]
        found, start = None, None
        for (a, ca), (b, cb) in zip(seen, seen[1:]):
            if cb - ca <= 2.5 * (b - a):   # match speed is about 7 clock seconds a second
                start = (a, ca) if start is None else start
                if b - start[0] >= 5:
                    found = start
            else:
                start = None
        return found

    def feed(self, t: float, r: Reading) -> Goal | None:
        if not r.visible:
            if self.hidden_since is None:
                self.hidden_since = t
            return None
        if self.hidden_since is not None:
            if t - self.hidden_since >= self.min_gap:
                self.gaps.append((self.hidden_since, t))
                self.gaps = [g for g in self.gaps if g[1] > t - 900]
            self.hidden_since = None
        if self._clock_ok(r.clock_seconds):
            self.clocks.append((t, r.clock_seconds))
            self.clocks = self.clocks[-2000:]
        if r.home is None and r.away is None:
            return None
        partial = r.home is None or r.away is None
        if partial:
            if self.base is None:
                return None
            # a lone 0 is often not read: take the unread side from the score we already know
            score = (self.base[0] if r.home is None else r.home, self.base[1] if r.away is None else r.away)
        else:
            score = (r.home, r.away)
        if self.base is not None:
            for i, side in enumerate(("home", "away")):
                if (r.home, r.away)[i] == self.base[i]:
                    self.last_seen_side[side] = t

        if self.base is None:  # no known score yet: take the first one that holds
            if self._see(t, score):
                self.base, self.last_seen_base, self.cand = score, t, None
            return None
        if score == self.base:
            if not partial:  # half a reading can't tell the old score from the new one
                self.last_seen_base, self.cand = t, None
            return None
        dh, da = score[0] - self.base[0], score[1] - self.base[1]
        if (dh, da) not in ((1, 0), (0, 1)):
            return None  # a misread or a stat in the display: ignore it
        if not self._see(t, score):
            return None

        side = "home" if dh else "away"
        old_seen = max(self.last_seen_base, self.last_seen_side[side])
        after = [g for g in self.gaps if self.cand_first < g[0] <= self.cand_first + self.SCORE_FIRST_WINDOW]
        before = [g for g in self.gaps if g[0] >= old_seen and g[1] <= self.cand_first + 0.001
                  and g[1] >= self.cand_first - self.GAP_TO_SCORE]
        if after:      # new score shown first, celebration right after
            goal_time = self.cand_first - self.lead
        elif before:   # hidden for the celebration, new score after it
            goal_time = before[-1][0]
        else:
            goal_time = self.cand_first - self.lead
        freeze = self._stopped(goal_time, t)
        # The new score showed first: the ball was in by then (FC 26 lets the clock run on, so the clock stopping can
        # be seconds late). Hidden first: only the stopped clock says when.
        shown_first = bool(after) or not before
        marks = [m for m in (freeze, self.cand_first - self.SCORE_LAG if shown_first else None) if m is not None]
        minute_at = self._slowed() if shown_first else None
        if minute_at is None:
            minute_at = goal_time
        before = [c for ts, c in self.clocks if ts <= minute_at and c is not None]
        minute = before[-1] // 60 + 1 if before else None
        goal = Goal(side, score[0], score[1], goal_time, minute, t, freeze, min(marks) if marks else None)
        self.base, self.last_seen_base, self.cand = score, t, None
        return goal
