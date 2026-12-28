"""Capture agent: watch the PS4 picture, log goals on the live match and attach a clip to each.

    .venv/bin/python -m capture.agent                    # the capture card (name from data/config.json, default GC311)
    .venv/bin/python -m capture.agent --file match.mp4   # a recording, as fast as the machine allows
    .venv/bin/python -m capture.agent --list-devices
"""
import argparse
import queue
import threading
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import banner, frames, recorder
from .scorer_colour import AFTER as COLOUR_AFTER
from .client import HQClient, HQError
from .scorebug import ScoreReader
from .tracker import Goal, ScoreTracker

KICKOFF_WITHIN = 120   # a display whose clock is under 2:00 means a match has just started
KICKOFF_READS = 3      # readings with the same two codes before kicking off on /hq
CARD_READS = 3         # readings of a red card's banner (it stays about 7 s) before it is logged
RETRY = 5.0            # seconds of video between tries: a kick-off /hq refused, codes no waiting match has
JUST_STARTED = 300     # a live match the agent never saw, kicked off within this: tapped by mistake


def same_code(a: str | None, b: str | None) -> bool:
    """Codes match, also when one was read short ("RM" for "RMA")."""
    if not a or not b or min(len(a), len(b)) < 2:
        return False
    a, b = a.upper(), b.upper()
    return a == b or a.startswith(b) or b.startswith(a)


def team_code(side: dict) -> str | None:
    t = side.get("team") if side else None
    return t.get("code") if t else None


def orientation(live_match: dict, top_code: str | None, bottom_code: str | None) -> str | None:
    """"same" when the game's home side (top of the display) is the fixture's home pair, "swapped" when it's the
    away pair, None when the codes don't say."""
    h, a = team_code(live_match["home"]), team_code(live_match["away"])
    if same_code(top_code, h) and same_code(bottom_code, a):
        return "same"
    if same_code(top_code, a) and same_code(bottom_code, h):
        return "swapped"
    return None


def fixtures_of(matches: list[dict], code1: str, code2: str) -> list[dict]:
    """The matches waiting to be played between the clubs with these two codes."""
    return [m for m in matches if m["status"] == "scheduled" and m["home"].get("team") and m["away"].get("team")
            and orientation(m, code1, code2)]


def find_fixture(matches: list[dict], code1: str, code2: str, console: int = 1) -> dict | None:
    """The waiting fixture between the clubs with these two codes; this console's first, then the earliest."""
    found = fixtures_of(matches, code1, code2)
    found.sort(key=lambda m: ((m.get("console") or 1) != console, m.get("planned_start") or float("inf"), m["id"]))
    return found[0] if found else None


def flip(g: Goal) -> Goal:
    """A goal read in the game's orientation, turned into the fixture's."""
    return Goal("away" if g.side == "home" else "home", g.away, g.home, g.goal_time, g.minute, g.detected_at, g.freeze,
                g.ball_in)


def decide(live_match: dict | None, goal: Goal, oldest: bool = False) -> tuple[str, int | None | str]:
    """("add", None): post the goal. ("attach", event_id): the goal is already there (tapped by hand), only add
    the clip. ("skip", reason): nothing to do. `oldest`: for a recording processed after the match, fill the
    goals in the order they were scored instead of the one just tapped."""
    if not live_match:
        return "skip", "no live match"
    target = goal.home if goal.side == "home" else goal.away
    if live_match[f"{goal.side}_goals"] >= target:
        free = [e for e in live_match["events"] if e["type"] == "goal" and e["side"] == goal.side and not e.get("clip")]
        if free:
            return "attach", (min if oldest else max)(e["id"] for e in free)
        return "skip", "goal already has a clip"
    return "add", None


BANNER_FROM, BANNER_TO = 2, 50   # the scorer banner: seconds after the goal (Ligue 1 ~5 s, Premier League ~40 s)
LOOK_BACK = 10                   # the analysis buffer keeps this much before a pending goal (the shot)


@dataclass
class BannerJob:
    event_id: int
    goal_time: float
    minute: int | None
    until: float | None = None   # stream seconds: BANNER_TO after the goal, or the next goal (FC 26's card has no minute)

    def __post_init__(self):
        if self.until is None:
            self.until = self.goal_time + BANNER_TO


@dataclass
class ColourJob:
    event_id: int
    goal_time: float
    ball_in: float             # when the ball was in the net: the shot is just before
    pair: tuple[str, ...]      # the scoring pair's colours, from the match's links at the goal
    others: tuple[str, ...]


@dataclass
class CardJob(ColourJob):
    """Who got a red card: `ball_in` is the foul."""
    footballer: str = ""


PALETTE = ("red", "blue", "violet", "yellow")


def pair_colours(match: dict, side: str) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """(the scoring side's colours, the other side's) from the match's colour links, or None when either pair
    has no linked colour (then a marker on the ball can't be told apart)."""
    links = match.get("colours") or {}

    def people(s):
        team = (match.get(s) or {}).get("team") or {}
        return {p.lower() for p in team.get("players", [])}

    other = "away" if side == "home" else "home"
    mine, theirs = people(side), people(other)
    pair = tuple(c for c in PALETTE if (links.get(c) or "").lower() in mine - theirs)
    others = tuple(c for c in PALETTE if (links.get(c) or "").lower() in theirs - mine)
    return (pair, others) if pair and others else None


class LazyFinder:
    """The colour finder, loaded (YOLO, a few seconds) in the reader thread the first time a goal needs it."""

    def __init__(self):
        self._finder = None

    def colour(self, *args, **kw):
        if self._finder is None:
            from .scorer_colour import Finder
            self._finder = Finder()
        return self._finder.colour(*args, **kw)

    def card(self, *args, **kw):
        if self._finder is None:
            from .scorer_colour import Finder
            self._finder = Finder()
        return self._finder.card(*args, **kw)


@dataclass
class Waiting:
    """The match on screen while /hq can't kick it off yet (the last one isn't confirmed): its goals are kept."""
    codes: tuple[str, str]
    match: dict
    goals: list[Goal]
    next_try: float
    told: bool = False      # why it waits was said once


@dataclass
class ClipJob:
    goal: Goal
    event_id: int
    match_id: int
    start: float
    end: float


class Agent:
    def __init__(self, client: HQClient, cfg: dict, seg_dir: Path, clips_dir: Path, log=print):
        self.client, self.cfg, self.seg_dir, self.clips_dir, self.log = client, cfg, seg_dir, clips_dir, log
        self.tracker = ScoreTracker(hold_seconds=cfg["hold_seconds"])
        self.reader = ScoreReader()   # learns the display's shape (stacked or one row) as it reads
        self.live, self.match_id, self.last_poll = None, None, float("-inf")
        self.poll_every = 2.0
        self.console = cfg.get("console", 1)
        self.swap = None          # True when the game's home side is the fixture's away pair
        self.kick = (None, 0)     # (codes on screen, readings) while waiting for a match to start
        self.no_fixture: dict[tuple[str, str], float] = {}   # codes no waiting match has -> when to look again
        self.waiting: Waiting | None = None
        self.stranger = ((None, None), 0)   # (codes that aren't the live match's, readings in a row)
        self.strange = None       # those codes, once they are known to be another waiting match's: no goals then
        self.cards: dict[tuple[str, str], int] = {}   # red-card banners of this match -> readings
        self.seen_live = False    # the live match's own codes were read on screen
        self.fixed = cfg.get("match_id")   # an uploaded recording of one match: no kick-off, starts at 0-0
        self.jobs: list[ClipJob] = []
        self.banner_jobs: list[BannerJob] = []      # waiting for the video to reach goal + 50 s, or the next goal
        self.colour_jobs: list[ColourJob] = []      # waiting for the video to pass the goal
        self.colour_finder = None                   # set by main() when the vision extras are installed
        self._banners: queue.Queue = queue.Queue()  # handed to the reader thread (OCR takes seconds)
        self._reading: list[BannerJob] = []         # being read now: their video must not be pruned
        self._reader: threading.Thread | None = None
        self.clip_count = 0

    def poll(self, force=False):
        if not force and time.monotonic() - self.last_poll < self.poll_every:
            return
        self.last_poll = time.monotonic()
        try:
            self.live = self.client.match(self.fixed) if self.fixed else self.client.live()
        except (HQError, OSError) as e:
            self.log(f"can't reach FIFA HQ: {e}")
            return
        mid = self.live["id"] if self.live else None
        if mid != self.match_id:
            self.match_id = mid
            self.strange, self.stranger, self.seen_live, self.cards = None, ((None, None), 0), False, {}
            if self.waiting and self.live and orientation(self.live, *self.waiting.codes):
                self._waited()   # its score is being followed already
                return
            self.swap = None  # learnt from the codes on screen
            self.reader = ScoreReader()  # a new match may use another league's display
            if self.live:
                self.tracker.reset(*self._baseline())
                h, a = self.live["home"]["team"]["name"], self.live["away"]["team"]["name"]
                self.log(f"live match: {h} v {a} ({self.live['home_goals']}-{self.live['away_goals']})")
            else:
                self.log("no live match: watching, not logging goals")

    def on_reading(self, t: float, reading) -> None:
        self.poll()
        if not self.fixed:
            if self.waiting:
                self._wait(t, reading)
            elif self.live is None:
                self._maybe_kick_off(t, reading)
            else:
                self._watch_codes(t, reading)
        if self.live and self.swap is None and reading.home_code and reading.away_code:
            o = orientation(self.live, reading.home_code, reading.away_code)
            if o:
                self.swap = o == "swapped"
                if self.swap:  # count from the server's score, turned the way the game shows it
                    self.tracker.reset(*self._baseline())
                    self.log(f"{reading.home_code} are at home in the game, so goals are turned round for /hq")
        goal = self.tracker.feed(t, reading)
        if goal and self.waiting:
            self.waiting.goals.append(goal)
            self.log(f"goal {goal.home}-{goal.away} kept for {' v '.join(self.waiting.codes)} until it is kicked off")
        elif goal and self.strange:
            self.log(f"goal {goal.home}-{goal.away} not logged: {' v '.join(self.strange)} is on screen, not the live match")
        elif goal:
            self.on_goal(flip(goal) if self.swap else goal)
        if getattr(reading, "card", None):
            self._see_card(t, reading.card)
        self.run_jobs(t)

    def _baseline(self) -> tuple[int, int]:
        """The score to count from, in the game's orientation: 0-0 for a recording, else the server's score."""
        if self.fixed:
            return 0, 0
        h, a = self.live["home_goals"], self.live["away_goals"]
        return (a, h) if self.swap else (h, a)

    def _maybe_kick_off(self, t: float, r) -> None:
        """A match just started on screen: kick off its fixture on /hq, whichever is planned next, so live tracking
        starts by itself. When /hq refuses (the last match isn't confirmed yet), follow it and keep trying."""
        if not (r.visible and r.clock_seconds is not None and r.clock_seconds < KICKOFF_WITHIN
                and r.home_code and r.away_code):
            return
        codes = (r.home_code, r.away_code)
        self.kick = (codes, self.kick[1] + 1) if self.kick[0] == codes else (codes, 1)
        if self.kick[1] < KICKOFF_READS:
            return
        m = self._waiting_match(t, codes)
        if not m:
            return
        self.kick = (None, 0)
        self.tracker.reset(0, 0)
        self.waiting = Waiting(codes, m, [], t)
        self._try_kick_off(t)

    def _waiting_match(self, t: float, codes) -> dict | None:
        """The fixture waiting to be played between the clubs on screen; asked again only every RETRY seconds."""
        if t < self.no_fixture.get(codes, float("-inf")):
            return None
        try:
            matches = self.client.state()["matches"]
        except (HQError, OSError) as e:
            self.no_fixture[codes] = t + RETRY
            self.log(f"can't reach FIFA HQ: {e}")
            return None
        m = find_fixture(matches, *codes, console=self.console)
        if m:
            self.no_fixture.pop(codes, None)
            pairs = lambda x: {x["home"]["team"]["id"], x["away"]["team"]["id"]}
            if any(pairs(x) != pairs(m) for x in fixtures_of(matches, *codes)):
                self.log(f"careful: more than one waiting match is {codes[0]} v {codes[1]} (two pairs with the same club). "
                         f"Taking {m['home']['team']['name']} v {m['away']['team']['name']}, planned first")
            return m
        if codes not in self.no_fixture:
            self.log(f"{codes[0]} v {codes[1]} is on screen, but no waiting match has those clubs (check the codes on the Teams tab)")
        self.no_fixture[codes] = t + RETRY
        return None

    def _try_kick_off(self, t: float) -> None:
        w = self.waiting
        name = f"{w.match['home']['team']['name']} v {w.match['away']['team']['name']}"
        try:
            self.client.start(w.match["id"], self.console)
        except (HQError, OSError) as e:
            if not w.told:
                w.told = True
                self.log(f"{name} has started on screen, but /hq can't kick it off yet: {e} Its goals are kept until then.")
            w.next_try = t + RETRY
            return
        self.log(f"kick-off seen: started {name} on PS4 {self.console}")
        self.poll(force=True)

    def _wait(self, t: float, r) -> None:
        """Following a match /hq couldn't kick off: try again, unless yet another match comes on screen."""
        w = self.waiting
        if r.home_code and r.away_code and not self._same_clubs(w.match, r):
            self.kick = ((r.home_code, r.away_code), self.kick[1] + 1) if self.kick[0] == (r.home_code, r.away_code) \
                else ((r.home_code, r.away_code), 1)
            if self.kick[1] >= KICKOFF_READS and self._waiting_match(t, self.kick[0]):
                if w.goals:
                    self.log(f"{' v '.join(w.codes)} was never kicked off on /hq: enter its {len(w.goals)} goals by hand")
                self.waiting = None
            return
        self.kick = (None, 0)
        if t >= w.next_try:
            self._try_kick_off(t)

    def _waited(self) -> None:
        """The match followed so far is live on /hq now: log the goals scored meanwhile."""
        w, self.waiting = self.waiting, None
        self.swap = orientation(self.live, *w.codes) == "swapped"
        self.seen_live = True
        self.log(f"live match: {self.live['home']['team']['name']} v {self.live['away']['team']['name']}")
        for g in w.goals:
            self.on_goal(flip(g) if self.swap else g)

    @staticmethod
    def _same_clubs(match: dict, r) -> bool:
        return orientation(match, r.home_code, r.away_code) is not None

    def _watch_codes(self, t: float, r) -> None:
        """The clubs on screen aren't the live match's: matches are played in another order, or the last one was
        never ended on /hq. Only a waiting match with both clubs counts (codes are misread, or typed wrong). At its
        kick-off the live match gives way: ended when it was played, back to waiting when it was tapped by mistake."""
        if not (r.home_code and r.away_code):
            return
        if self._same_clubs(self.live, r):
            self.seen_live, self.strange, self.stranger = True, None, ((None, None), 0)
            return
        codes = (r.home_code, r.away_code)
        self.stranger = (codes, self.stranger[1] + 1) if self.stranger[0] == codes else (codes, 1)
        if self.stranger[1] < KICKOFF_READS or (self.strange != codes and not self._waiting_match(t, codes)):
            return
        if self.strange != codes:
            self.strange = codes
            self.log(f"{codes[0]} v {codes[1]} is on screen, not the live match: no goals are logged to that one")
        if r.clock_seconds is None or r.clock_seconds >= KICKOFF_WITHIN:
            return
        old = self.live
        name = f"{old['home']['team']['name']} v {old['away']['team']['name']}"
        untouched = not old["events"] and not old["home_goals"] and not old["away_goals"]
        fresh = time.time() - (old.get("started_at") or 0) < JUST_STARTED
        try:
            if untouched and fresh and not self.seen_live:
                self.client.reset(old["id"])
                self.log(f"{name} was kicked off but isn't being played: back to waiting")
            else:
                self.client.end(old["id"])
                self.log(f"{name} is over: confirm its result on /hq")
        except (HQError, OSError) as e:
            self.log(f"couldn't end {name}: {e}")
            return
        self.poll(force=True)
        self.kick = (codes, KICKOFF_READS)
        self._maybe_kick_off(t, r)

    def on_goal(self, goal: Goal) -> None:
        self.poll(force=True)
        action, arg = decide(self.live, goal, oldest=bool(self.fixed))
        where = f"{fmt(goal.goal_time)} (seen {fmt(goal.detected_at)})"
        if action == "skip":
            self.log(f"score {goal.home}-{goal.away} at {where}: {arg}")
            return
        try:
            if action != "add":
                event_id = arg
            elif self.fixed:
                event_id = self.client.add_goal_to(self.fixed, goal.side, goal.minute)
            else:
                event_id = self.client.add_goal(goal.side, goal.minute)
        except (HQError, OSError) as e:
            self.log(f"couldn't log the goal {goal.home}-{goal.away}: {e}")
            return
        self.log(f"GOAL {goal.side} {goal.home}-{goal.away}, minute {goal.minute}, at {where}"
                 f"{' (already logged by hand)' if action == 'attach' else ''}")
        self.jobs.append(ClipJob(goal, event_id, self.match_id, goal.goal_time - self.cfg["before"],
                                 goal.goal_time + self.cfg["after"]))
        for job in self.banner_jobs + [j for j in self._reading if isinstance(j, BannerJob)]:
            job.until = min(job.until, goal.goal_time)
        self.banner_jobs.append(BannerJob(event_id, goal.goal_time, goal.minute))
        self._colour_job(goal, event_id)

    def _see_card(self, t: float, card: tuple[str, str]) -> None:
        """A red card's banner is up. Logged once per footballer, after CARD_READS readings."""
        self.cards[card] = self.cards.get(card, 0) + 1
        if self.cards[card] != CARD_READS:
            return
        footballer, code = card
        if self.waiting or self.strange or not self.live:
            self.log(f"red card for {footballer} ({code}) not logged: enter it on /hq")
            return
        self.poll(force=True)
        sides = [s for s in ("home", "away") if self.live and same_code(code, team_code(self.live[s]))]
        if len(sides) != 1:
            self.log(f"red card for {footballer}: whose team is {code}? Enter it on /hq")
            return
        side, stop = sides[0], self.tracker.last_stop(t)
        clock = stop[1] if stop else self.tracker.last_clock
        minute = clock // 60 + 1 if clock is not None else None
        there = [e for e in self.live["events"] if e["type"] == "red" and e["side"] == side
                 and (e.get("footballer") or footballer).upper() == footballer]
        try:
            if there:
                event_id = there[-1]["id"]
                self.client.set_footballer(event_id, footballer)
            else:
                event_id = self.client.add_red(self.live["id"], side, minute, footballer)
        except (HQError, OSError) as e:
            self.log(f"couldn't log the red card for {footballer}: {e}")
            return
        self.log(f"RED CARD {side}: {footballer}, minute {minute}{' (already entered by hand)' if there else ''}")
        pairs = pair_colours(self.live, side)
        if self.colour_finder and stop and pairs:
            self.colour_jobs.append(CardJob(event_id, stop[0], stop[0], *pairs, footballer))

    def _colour_job(self, goal: Goal, event_id: int) -> None:
        """Look for the scorer's colour in the video, when it can be told: the finder installed, the moment
        the ball went in known (the shot is just before), both pairs' colours linked."""
        if not self.colour_finder:
            return
        if goal.ball_in is None:
            self.log(f"no scorer colour for the goal at {fmt(goal.goal_time)}: it isn't known when the ball went in")
            return
        sides = pair_colours(self.live or {}, goal.side)
        if not sides:
            self.log(f"no scorer colour for the goal at {fmt(goal.goal_time)}: link both pairs' colours on /hq")
            return
        self.colour_jobs.append(ColourJob(event_id, goal.goal_time, goal.ball_in, *sides))

    def run_jobs(self, t: float, final=False) -> None:
        if not self.jobs and not self.banner_jobs and not self.colour_jobs:
            if final:
                self.wait_for_banners()   # reads still running in the reader thread
            if int(t) % 30 == 0:
                self._prune(t)
            return
        segs = recorder.read_segment_list(self.seg_dir / "segs.csv")
        written_to = segs[-1][2] if segs else 0.0
        self._run_banner_jobs(min(written_to, self._analysis_written()), final)
        self._run_colour_jobs(min(written_to, self._analysis_written()), final)
        for job in list(self.jobs):
            if not final and written_to < job.end:
                continue
            self.jobs.remove(job)
            self.clip_count += 1
            g = job.goal
            name = f"m{job.match_id}_{g.home}-{g.away}_{self.clip_count}.mp4"
            try:
                if recorder.cut_clip(self.seg_dir, segs, max(job.start, 0), job.end, self.clips_dir / name):
                    self.client.attach_clip(job.event_id, name)
                    self.log(f"clip {name} ({fmt(max(job.start, 0))}-{fmt(job.end)}) attached")
                else:
                    self.log(f"no video buffered for the goal at {fmt(g.goal_time)}")
            except (RuntimeError, HQError, OSError) as e:
                self.log(f"clip for {g.home}-{g.away} failed: {e}")

    def _analysis_written(self) -> float:
        """How far the analysis buffer is written (it can lag the clip buffer); no limit when it is off."""
        if not self.cfg.get("analysis"):
            return float("inf")
        segs = recorder.read_segment_list(recorder.analysis_dir(self.seg_dir) / "segs.csv")
        return segs[-1][2] if segs else 0.0

    def _run_banner_jobs(self, written_to: float, final: bool) -> None:
        """Hand each goal whose banner window is buffered to the reader thread, so the frame loop keeps reading
        the capture card meanwhile. At the end of a file, wait for every read."""
        for job in list(self.banner_jobs):
            if not final and written_to < job.until:
                continue
            self.banner_jobs.remove(job)
            self._reading.append(job)
            self._start_reader()
            self._banners.put(job)
        if final:
            self.wait_for_banners()

    def _run_colour_jobs(self, written_to: float, final: bool) -> None:
        for job in list(self.colour_jobs):
            if not final and written_to < job.ball_in + COLOUR_AFTER + 1:
                continue
            self.colour_jobs.remove(job)
            self._reading.append(job)
            self._start_reader()
            self._banners.put(job)
        if final:
            self.wait_for_banners()

    def _start_reader(self) -> None:
        if self._reader is None:
            self._reader = threading.Thread(target=self._read_banners, daemon=True)
            self._reader.start()

    def wait_for_banners(self) -> None:
        """Block until every banner handed to the reader thread is read."""
        self._banners.join()

    def _read_banners(self) -> None:
        while True:
            job = self._banners.get()
            if isinstance(job, ColourJob):
                self._read_colour(job)
                continue
            try:
                d = frames.best_buffer(self.seg_dir) if self.cfg.get("analysis") else self.seg_dir
                segs = recorder.read_segment_list(Path(d) / "segs.csv")
                name = banner.read(d, segs, job.goal_time + BANNER_FROM, job.until, job.minute,
                                   levels=self.cfg.get("levels", "as_tagged"))
                if name:
                    self.client.set_footballer(job.event_id, name)
                    self.log(f"scorer banner: {name} (goal at {fmt(job.goal_time)})")
                else:
                    self.log(f"no scorer banner read for the goal at {fmt(job.goal_time)}")
            except Exception as e:  # never let the reader thread die
                self.log(f"scorer banner for the goal at {fmt(job.goal_time)} failed: {e}")
            finally:
                self._reading.remove(job)
                self._banners.task_done()

    def _read_colour(self, job: ColourJob) -> None:
        what = "red card" if isinstance(job, CardJob) else "scorer"
        when = f"the foul at {fmt(job.goal_time)}" if isinstance(job, CardJob) else f"goal at {fmt(job.goal_time)}"
        try:
            d = frames.best_buffer(self.seg_dir) if self.cfg.get("analysis") else self.seg_dir
            segs = recorder.read_segment_list(Path(d) / "segs.csv")
            levels = self.cfg.get("levels", "as_tagged")
            if isinstance(job, CardJob):
                colour, why = self.colour_finder.card(d, segs, job.ball_in, job.pair, job.footballer, levels=levels)
            else:
                colour, why = self.colour_finder.colour(d, segs, job.ball_in, job.pair, job.others, levels=levels)
            if colour:
                self.client.set_colour(job.event_id, colour)
                self.log(f"{what} colour: {colour} ({when}: {why})")
            else:
                self.log(f"no {what} colour for the {when.removeprefix('the ')}: {why}")
        except Exception as e:  # never let the reader thread die
            self.log(f"{what} colour for the {when.removeprefix('the ')} failed: {e}")
        finally:
            self._reading.remove(job)
            self._banners.task_done()

    def _prune(self, t: float) -> None:
        keep_after = t - self.cfg["buffer_minutes"] * 60
        if self.jobs:
            keep_after = min(keep_after, min(j.start for j in self.jobs))
        pending = self.banner_jobs + self.colour_jobs + list(self._reading)
        if self.waiting and self.waiting.goals:   # their clips, colours and names come after the kick-off
            keep_after = min(keep_after, self.waiting.goals[0].goal_time - self.cfg["before"])
        if pending:
            keep_after = min(keep_after, min(keep_from(j) for j in pending))
        recorder.prune(self.seg_dir, recorder.read_segment_list(self.seg_dir / "segs.csv"), keep_after)
        if self.cfg.get("analysis"):
            hq = recorder.analysis_dir(self.seg_dir)
            keep_hq = t - self.cfg.get("analysis_seconds", 120)
            if self.waiting and self.waiting.goals:
                keep_hq = min(keep_hq, self.waiting.goals[0].goal_time - LOOK_BACK)
            if pending:
                keep_hq = min(keep_hq, min(keep_from(j) for j in pending), min(j.goal_time - LOOK_BACK for j in pending))
            recorder.prune(hq, recorder.read_segment_list(hq / "segs.csv"), keep_hq)


def keep_from(job) -> float:
    """The earliest stream second a pending job still needs."""
    return job.ball_in - LOOK_BACK if isinstance(job, ColourJob) else job.goal_time + BANNER_FROM


def fmt(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 60:02d}:{t % 60:02d}"


def open_sound(cfg: dict, source, seg_dir: Path):
    """The card's sound, recorded through macOS and handed to ffmpeg (`cfg["sound_pipe"]`); None for a file, when the
    sound is turned off (`audio_device` "none"), or when macOS refuses (then ffmpeg records it itself)."""
    if source.kind != "device" or cfg.get("audio_device") == "none":
        return None
    from . import sound
    try:
        heard = sound.Sound(cfg.get("audio_device") or source.value)
    except (OSError, AttributeError) as e:
        print(f"sound: {e}; ffmpeg records it instead, with small gaps")
        return None
    cfg["sound_pipe"] = sound.make_fifo(seg_dir)
    threading.Thread(target=heard.feed, args=(cfg["sound_pipe"], sound.LEAD), daemon=True).start()
    return heard


def stop(proc, wait: float = 5) -> None:
    """End the recording; one that doesn't stop is killed, or it would live on and hold the capture card."""
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(wait)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        proc.kill()
        proc.wait()


def resolve_device(fragment: str) -> str:
    """The device's full name for a name fragment ("GC311"); an index is returned as is. The name, not its index:
    macOS renumbers the cameras when one comes or goes (an iPhone nearby), and a stale index opens the webcam."""
    if str(fragment).isdigit():
        return str(fragment)
    for line in recorder.list_devices().splitlines():
        if fragment.lower() in line.lower() and line.startswith("["):
            return line[line.index("]") + 1:].strip()
    raise SystemExit(f"No capture device matching {fragment!r}. Is the card plugged in? Try --list-devices.")


def parse_crop(text: str) -> list[float]:
    """"x,y,w,h" as fractions of the picture: where the score display is. ValueError if it doesn't fit."""
    try:
        x, y, w, h = (float(v) for v in text.split(","))
    except ValueError:
        raise ValueError("--crop takes four numbers: x,y,width,height as fractions, e.g. 0,0,0.44,0.18") from None
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w and 0 < h and x + w <= 1 and y + h <= 1):
        raise ValueError("--crop must stay inside the picture: x,y,width,height between 0 and 1")
    return [x, y, w, h]


def main(argv=None) -> int:
    from . import config
    p = argparse.ArgumentParser(prog="capture.agent", description="Read the score from the PS4 picture and log goals.")
    p.add_argument("--file", help="read a recording instead of the capture card")
    p.add_argument("--device", help="capture device name fragment or index (default from config: GC311)")
    p.add_argument("--server", help="FIFA HQ address (default http://localhost:<port>)")
    p.add_argument("--list-devices", action="store_true", help="list capture devices and exit")
    p.add_argument("--keep-segments", action="store_true", help="don't delete the buffer when stopping")
    p.add_argument("--match", type=int, help="with --file: a recording of this match (goals and clips go to it)")
    p.add_argument("--console", type=int, default=1, help="the PS4 the capture card is connected to (default 1)")
    p.add_argument("--crop", help="where the score display is, x,y,width,height as fractions (default from config: "
                   "0,0,0.30,0.18; a wide one-row display like Ligue 1's needs 0,0,0.44,0.18)")
    args = p.parse_args(argv)
    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg is needed: brew install ffmpeg")
    if args.list_devices:
        print(recorder.list_devices())
        return 0
    from . import vision  # macOS only

    cfg = config.load()
    cfg["console"] = args.console
    if args.crop:
        try:
            cfg["crop"] = parse_crop(args.crop)
        except ValueError as e:
            p.error(str(e))
    if args.match:
        if not args.file:
            raise SystemExit("--match needs --file (a recording of that match)")
        cfg["match_id"] = args.match
    source = recorder.Source("file", args.file) if args.file else \
        recorder.Source("device", resolve_device(args.device or cfg["device"]))
    if source.kind == "device":
        cfg["video_size"], cfg["framerate"] = recorder.resolve_mode(cfg, source.value)
        print(f"capture card: {cfg['video_size']} at {cfg['framerate']:g} fps")
    seg_dir = Path(cfg["segments_dir"]) / time.strftime("%Y%m%d-%H%M%S")
    seg_dir.mkdir(parents=True, exist_ok=True)
    if cfg.get("analysis"):
        recorder.analysis_dir(seg_dir).mkdir(exist_ok=True)
    client = HQClient(args.server or cfg["server"], cfg["pin"], console=args.console)
    agent = Agent(client, cfg, seg_dir, Path(cfg["clips_dir"]))
    if cfg.get("scorer_colour"):
        from . import scorer_colour
        why = scorer_colour.available()
        if why:
            print(f"scorer colours from the video: off ({why})")
        else:
            agent.colour_finder = LazyFinder()
            print("scorer colours from the video: on (filled only when sure; a tapped colour always wins)")
    w, h, fps = cfg["read_width"], cfg["read_height"], cfg["read_fps"]
    size = w * h * 4
    print(f"Capture agent: reading {'file ' + args.file if args.file else 'device ' + source.value}, "
          f"FIFA HQ at {client.base}. Ctrl+C to stop.")
    listening = open_sound(cfg, source, seg_dir)
    proc = subprocess.Popen(recorder.ffmpeg_command(source, seg_dir, cfg), stdout=subprocess.PIPE)
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            agent.on_reading(i / fps, vision.read_frame(agent.reader, buf, w, h))
            i += 1
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        stop(proc)
        if listening:
            listening.close()
        agent.run_jobs(i / fps, final=True)
        if not args.keep_segments:
            shutil.rmtree(seg_dir, ignore_errors=True)
    print(f"done: {fmt(i / fps)} of video read")
    return 0


if __name__ == "__main__":
    sys.exit(main())
