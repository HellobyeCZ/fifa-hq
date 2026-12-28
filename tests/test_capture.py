"""Capture agent logic that runs without Vision, ffmpeg or a server. Run: python -m tests.test_capture"""
import json
import os
import sys
import tempfile
import time
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from capture import recorder
from capture.agent import Agent, decide, find_fixture, flip, orientation
from capture.client import HQClient, HQError
from capture.scorebug import Reading, parse
from capture.tracker import Goal, ScoreTracker

# Real macOS Vision output from the test footage (x, y, w, h, text; y from the top), keyed by second.
FIXTURES = {
    125: [[0.214, 0.601, 0.161, 0.142, "02:09"], [0.396, 0.352, 0.107, 0.125, "BAR"], [0.4, 0.617, 0.071, 0.094, "RM"],
          [0.554, 0.328, 0.054, 0.148, "0"], [0.554, 0.586, 0.054, 0.156, "0"]],
    245: [[0.214, 0.601, 0.161, 0.142, "17:55"], [0.411, 0.125, 0.518, 0.156, "NISSAN"], [0.396, 0.352, 0.107, 0.125, "BAR"],
          [0.561, 0.328, 0.046, 0.141, "0"], [0.561, 0.586, 0.046, 0.148, "0"]],
    405: [[0.214, 0.601, 0.161, 0.15, "37:05"], [0.564, 0.344, 0.032, 0.125, "1"], [0.564, 0.602, 0.029, 0.125, "1"]],
    690: [[0.211, 0.602, 0.161, 0.141, "61:40"], [0.554, 0.32, 0.05, 0.172, "2"], [0.557, 0.531, 0.046, 0.195, "2"]],
    900: [],
    808: [[0.214, 0.6, 0.161, 0.143, "76:18"], [0.434, 0.159, 0.564, 0.169, "ср)-THE wONL"], [0.579, 0.344, 0.079, 0.141, "79"],
          [0.864, 0.352, 0.132, 0.117, "PASSE"], [0.579, 0.602, 0.079, 0.148, "87"], [0.836, 0.617, 0.161, 0.117, "ACCURA"]],
}


def R(clock=None, home=None, away=None):
    secs = None
    if clock:
        m, s = clock.split(":")
        secs = int(m) * 60 + int(s)
    return Reading(clock, secs, home, away)


# ---------------------------------------------------------------- parser

def test_parse_real_frames():
    assert parse(FIXTURES[125]) == Reading("02:09", 129, 0, 0)
    assert parse(FIXTURES[245]) == Reading("17:55", 1075, 0, 0)
    assert parse(FIXTURES[405]) == Reading("37:05", 2225, 1, 1)
    assert parse(FIXTURES[690]) == Reading("61:40", 3700, 2, 2)
    assert parse(FIXTURES[900]) == Reading(None, None, None, None)
    assert not parse(FIXTURES[900]).visible
    r = parse(FIXTURES[808])  # a pass-accuracy stat slid into the display
    assert r.clock == "76:18" and (r.home, r.away) == (79, 87)


def test_parse_ignores_left_side_digits():
    # a digit left of the clock is not a score; a lone digit with no codes and nothing remembered can't be placed
    r = parse([[0.2, 0.6, 0.16, 0.14, "45:00"], [0.1, 0.3, 0.05, 0.1, "7"], [0.56, 0.33, 0.05, 0.15, "3"]])
    assert (r.home, r.away) == (None, None)
    r = parse([[0.2, 0.6, 0.16, 0.14, "45:00"], [0.1, 0.3, 0.05, 0.1, "7"], [0.56, 0.33, 0.05, 0.15, "3"],
               [0.56, 0.58, 0.05, 0.15, "1"]])
    assert (r.home, r.away) == (3, 1)


# ---------------------------------------------------------------- tracker

def feed_all(tr, seq):
    """seq: list of (t, Reading); returns the goals."""
    return [g for t, r in seq for g in [tr.feed(t, r)] if g]


def steady(t0, t1, clock0, home, away, step=0.5):
    """Readings every `step` s with a running clock."""
    out, t = [], t0
    while t < t1:
        secs = clock0 + int((t - t0) * 6)  # the in-game clock runs ~6x real time
        out.append((t, R(f"{secs // 60:02d}:{secs % 60:02d}", home, away)))
        t += step
    return out


def hidden(t0, t1, step=0.5):
    out, t = [], t0
    while t < t1:
        out.append((t, R()))
        t += step
    return out


def test_tracker_goal_after_hidden_stretch():
    tr = ScoreTracker()
    tr.reset(0, 0)
    seq = steady(0, 30, 1200, 0, 0) + hidden(30, 45) + steady(45, 60, 1290, 0, 1)
    goals = feed_all(tr, seq)
    assert len(goals) == 1
    g = goals[0]
    assert (g.side, g.home, g.away) == ("away", 0, 1)
    assert g.goal_time == 30  # the display disappeared at the goal
    assert g.minute == 23  # last clock before the goal: 22:5x -> 23rd minute
    assert 48 <= g.detected_at <= 49  # held 3 s after first seen at 45


def test_tracker_ignores_noise():
    tr = ScoreTracker()
    tr.reset(2, 2)
    seq = steady(0, 10, 3600, 2, 2)
    seq += [(10.0, R("76:18", 79, 87)), (10.5, R("76:18", 79, 87))] * 1
    seq += steady(11, 20, 3700, 2, 2) + [(20.0, R("62:00", 3, 3))] + steady(20.5, 30, 3720, 2, 2)
    seq += steady(30, 32, 3800, 2, 3)  # +1 but only for 2 s: not held
    seq += steady(32, 40, 3812, 2, 2)
    assert feed_all(tr, seq) == []


def test_tracker_baseline_from_first_stable_reading():
    tr = ScoreTracker()
    seq = steady(0, 5, 600, 1, 0) + hidden(5, 20) + steady(20, 30, 700, 2, 0)
    goals = feed_all(tr, seq)
    assert [(g.side, g.home, g.away) for g in goals] == [("home", 2, 0)]


def test_tracker_hidden_without_change():
    tr = ScoreTracker()
    tr.reset(1, 1)
    seq = steady(0, 20, 600, 1, 1) + hidden(20, 60) + steady(60, 80, 900, 1, 1)
    assert feed_all(tr, seq) == []


def test_tracker_fallback_goal_time_without_gap():
    tr = ScoreTracker()
    tr.reset(0, 0)
    seq = steady(0, 20, 600, 0, 0) + steady(20, 30, 720, 1, 0)
    (g,) = feed_all(tr, seq)
    assert g.side == "home" and g.goal_time == 16  # first seen at 20, minus 4 s


def test_tracker_reset():
    tr = ScoreTracker()
    tr.reset(3, 1)
    tr.reset(0, 0)  # a new match kicked off
    seq = steady(0, 10, 0, 0, 0) + hidden(10, 20) + steady(20, 30, 200, 1, 0)
    assert [(g.home, g.away) for g in feed_all(tr, seq)] == [(1, 0)]


def test_tracker_two_goals():
    tr = ScoreTracker()
    tr.reset(0, 0)
    seq = steady(0, 10, 0, 0, 0) + hidden(10, 25) + steady(25, 40, 300, 1, 0) + hidden(40, 55) + steady(55, 70, 600, 1, 1)
    goals = feed_all(tr, seq)
    assert [(g.side, g.goal_time) for g in goals] == [("home", 10), ("away", 40)]


# ---------------------------------------------------------------- recorder

def test_segment_list_and_pick():
    d = Path(tempfile.mkdtemp())
    (d / "segs.csv").write_text("seg_000000.ts,0.000000,2.000000\nseg_000001.ts,2.000000,4.000000\n"
                                "seg_000002.ts,4.000000,6.000000\nseg_000003.ts,6.000000,8.000000\n")
    segs = recorder.read_segment_list(d / "segs.csv")
    assert segs[1] == ("seg_000001.ts", 2.0, 4.0)
    assert recorder.pick_segments(segs, 3.0, 5.5) == ["seg_000001.ts", "seg_000002.ts"]


def test_pick_segments_clamps():
    segs = [("a.ts", 0.0, 2.0), ("b.ts", 2.0, 4.0)]
    assert recorder.pick_segments(segs, -15.0, 3.0) == ["a.ts", "b.ts"]
    assert recorder.pick_segments(segs, 10.0, 12.0) == []


def test_ffmpeg_command_shapes():
    cfg = {"read_fps": 2, "segment_seconds": 2, "crop": [0, 0, 0.22, 0.18], "read_width": 560}
    cmd = recorder.ffmpeg_command(recorder.Source("file", "/x/match.mp4"), Path("/tmp/segs"), cfg)
    s = " ".join(cmd)
    assert cmd[0] == "ffmpeg" and "-i /x/match.mp4" in s
    assert "-f segment" in s and "-segment_list /tmp/segs/segs.csv" in s and "h264_videotoolbox" in s
    assert "crop=iw*0.22:ih*0.18:iw*0:ih*0" in s and "fps=2" in s and "pipe:1" in s
    dev = " ".join(recorder.ffmpeg_command(recorder.Source("device", "1"), Path("/tmp/segs"), cfg))
    assert "-f avfoundation" in dev and "-i 1:1" in dev


# ---------------------------------------------------------------- deciding what to post

def live(home_goals, away_goals, events):
    return {"id": 7, "home_goals": home_goals, "away_goals": away_goals,
            "events": [{"id": i, "type": t, "side": s, "clip": c} for i, t, s, c in events]}


def test_decide():
    g = type("G", (), {"side": "away", "home": 0, "away": 1})
    assert decide(None, g) == ("skip", "no live match")
    assert decide(live(0, 0, []), g) == ("add", None)
    assert decide(live(0, 1, [(5, "goal", "away", None)]), g) == ("attach", 5)  # tapped by hand already


def test_agent_does_not_double_manual_goal():
    g = type("G", (), {"side": "home", "home": 2, "away": 0})
    m = live(2, 0, [(1, "goal", "home", "m7_1.mp4"), (2, "goal", "home", None), (3, "yellow", "home", None)])
    assert decide(m, g) == ("attach", 2)
    m = live(2, 0, [(1, "goal", "home", "a.mp4"), (2, "goal", "home", "b.mp4")])
    assert decide(m, g) == ("skip", "goal already has a clip")


# ---------------------------------------------------------------- client

class _Fake(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        _Fake.calls.append(("GET", self.path, self.headers.get("X-PIN"), None))
        self._send(200, {"id": 3} if self.path.startswith("/api/live") else None)

    def do_PATCH(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.calls.append(("PATCH", self.path, self.headers.get("X-PIN"), body))
        self._send(200, {"ok": True})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.calls.append(("POST", self.path, self.headers.get("X-PIN"), body))
        if self.path.endswith("/clip") and body["file"] == "missing.mp4":
            return self._send(400, {"detail": "Clip file not found in data/clips"})
        self._send(200, {"id": 42} if self.path.startswith("/api/live/events") else {"ok": True})


def test_client():
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = HQClient(f"http://127.0.0.1:{srv.server_port}", "1234")
        assert c.live() == {"id": 3}
        assert c.add_goal("away", 23) == 42
        c.attach_clip(42, "m3_0-1_1.mp4")
        assert _Fake.calls[1] == ("POST", "/api/live/events?console=1", "1234",
                                  {"type": "goal", "side": "away", "minute": 23, "source": "auto"})
        assert _Fake.calls[2][1] == "/api/events/42/clip"
        try:
            c.attach_clip(42, "missing.mp4")
            raise AssertionError("expected HQError")
        except HQError as e:
            assert e.status == 400 and "not found" in e.detail
    finally:
        srv.shutdown()


def test_tracker_ignores_clock_misreads():
    tr = ScoreTracker()
    tr.reset(2, 2)
    seq = steady(0, 20, 4200, 2, 2)                       # 70:00 onwards
    seq[-1] = (seq[-1][0], R("11:57", 2, 2))              # 71:57 read as 11:57 right before the goal
    seq += hidden(20, 40) + steady(40, 50, 4400, 2, 3)
    (g,) = feed_all(tr, seq)
    assert g.minute == 72, g.minute                        # from 71:54, the last clock that makes sense


def test_tracker_follows_a_clock_that_really_jumps():
    tr = ScoreTracker()
    tr.reset(0, 0)
    seq = steady(0, 10, 600, 0, 0) + steady(10, 20, 3000, 0, 0)   # 10:00, then 50:00 (second half shown)
    seq += hidden(20, 30) + steady(30, 40, 3200, 1, 0)
    (g,) = feed_all(tr, seq)
    assert g.minute == 51, g.minute


# Friendly display (the one the tournaments use): clock, team codes and stacked scores.
FRIENDLY = {
    300: [[0.26, 0.06, 0.2, 0.11, "FRENDLY"], [0.26, 0.26, 0.16, 0.13, "18:00"], [0.6, 0.27, 0.12, 0.12, "MCI"],
          [0.6, 0.48, 0.11, 0.12, "MIL"], [0.78, 0.47, 0.04, 0.12, "1"]],
    700: [[0.26, 0.06, 0.2, 0.1, "FRENDLY"], [0.26, 0.27, 0.16, 0.12, "53:37"], [0.6, 0.27, 0.12, 0.12, "MCI"],
          [0.61, 0.48, 0.1, 0.11, "MIL"], [0.78, 0.27, 0.04, 0.12, "1"], [0.78, 0.47, 0.04, 0.12, "2"]],
}


def test_parse_team_codes():
    r = parse(FRIENDLY[700])
    assert (r.home, r.away, r.home_code, r.away_code) == (1, 2, "MCI", "MIL")
    r = parse(FRIENDLY[300])
    assert (r.home, r.away, r.home_code, r.away_code) == (None, 1, "MCI", "MIL")
    r = parse(FIXTURES[125])  # LaLiga display: "RMA" read as "RM"
    assert (r.home_code, r.away_code) == ("BAR", "RM")
    assert parse(FIXTURES[808]).home_code is None  # ads and stats are not codes


def test_tracker_completes_a_missing_zero():
    """A lone 0 is often not read: at 0-0 a reading of only the away 1 still means 0-1."""
    tr = ScoreTracker()
    tr.reset(0, 0)
    seq = steady(0, 20, 600, None, None) + hidden(20, 35) + steady(35, 45, 700, None, 1)
    goals = feed_all(tr, seq)
    assert [(g.side, g.home, g.away, g.goal_time) for g in goals] == [("away", 0, 1, 20)]
    seq = steady(50, 60, 800, 0, None) + hidden(60, 75) + steady(75, 85, 900, None, 2)
    assert [(g.home, g.away) for g in feed_all(tr, seq)] == [(0, 2)]


def team(tid, name, code):
    return {"team": {"id": tid, "name": name, "code": code}}


def test_orientation():
    live = {"home": team(1, "City", "MCI"), "away": team(2, "Milan", "MIL")}
    assert orientation(live, "MCI", "MIL") == "same"
    assert orientation(live, "MIL", "MCI") == "swapped"
    assert orientation(live, "MI", "MCI") == "swapped"   # a code read short still counts
    assert orientation(live, "BAR", "RMA") is None
    assert orientation(live, None, "MIL") is None


def test_find_fixture():
    ms = [{"id": 1, "status": "confirmed", "console": 1, "planned_start": 1, **{"home": team(1, "City", "MCI"), "away": team(2, "Milan", "MIL")}},
          {"id": 2, "status": "scheduled", "console": 2, "planned_start": 5, "home": team(1, "City", "MCI"), "away": team(2, "Milan", "MIL")},
          {"id": 3, "status": "scheduled", "console": 1, "planned_start": 9, "home": team(2, "Milan", "MIL"), "away": team(1, "City", "MCI")},
          {"id": 4, "status": "scheduled", "console": 1, "planned_start": 2, "home": team(3, "Lille", "LIL"), "away": team(1, "City", "MCI")},
          {"id": 5, "status": "scheduled", "console": 1, "planned_start": 1, "home": {"team": None}, "away": team(1, "City", "MCI")}]
    assert find_fixture(ms, "MCI", "MIL", console=1)["id"] == 3   # waiting, these two clubs, on this PS4 first
    assert find_fixture(ms, "MIL", "MCI", console=2)["id"] == 2
    assert find_fixture(ms, "LIL", "MCI", console=1)["id"] == 4
    assert find_fixture(ms, "BAR", "RMA", console=1) is None


class FakeHQ:
    def __init__(self, matches):
        self.matches, self.started, self.goals, self.clips = matches, [], [], []
        self.live_match = None

    def live(self):
        return self.live_match

    def state(self):
        return {"matches": self.matches}

    def start(self, match_id, console):
        self.started.append((match_id, console))
        m = next(x for x in self.matches if x["id"] == match_id)
        self.live_match = {**m, "status": "live", "home_goals": 0, "away_goals": 0, "events": []}

    def add_goal(self, side, minute):
        self.goals.append((side, minute))
        self.live_match[f"{side}_goals"] += 1
        return len(self.goals)

    def attach_clip(self, event_id, file):
        self.clips.append((event_id, file))


def code_reading(clock, home_code, away_code, home=None, away=None):
    m, s = clock.split(":")
    return Reading(clock, int(m) * 60 + int(s), home, away, home_code, away_code)


def test_agent_kicks_off_and_handles_swapped_sides():
    """Milan are at home in the game, but the fixture has City at home: goals must go to the right pair."""
    hq = FakeHQ([{"id": 7, "status": "scheduled", "console": 1, "planned_start": 1,
                  "home": team(1, "City", "MCI"), "away": team(2, "Milan", "MIL")}])
    cfg = {"hold_seconds": 3, "before": 15, "after": 8, "segment_seconds": 2, "buffer_minutes": 5, "console": 1}
    agent = Agent(hq, cfg, Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()), log=lambda *a: None)
    agent.poll_every = 0
    t = 0.0
    for i in range(8):  # the display appears at kick-off: 00:0x, MIL on top
        agent.on_reading(t, code_reading(f"00:0{i}", "MIL", "MCI", 0, 0)); t += 0.5
    assert hq.started == [(7, 1)]
    for i in range(20):
        agent.on_reading(t, code_reading(f"10:{i:02d}", "MIL", "MCI", 0, 0)); t += 0.5
    for _ in range(20):
        agent.on_reading(t, Reading(None, None, None, None)); t += 0.5
    for i in range(10):  # the game's home side (Milan) scores
        agent.on_reading(t, code_reading(f"12:{i:02d}", "MIL", "MCI", 1, 0)); t += 0.5
    assert hq.goals == [("away", 11)], hq.goals  # Milan are the fixture's away pair


def test_decide_oldest_first_for_uploads():
    """A recording processed after the match fills the goals in the order they were scored."""
    g = type("G", (), {"side": "home", "home": 1, "away": 0})
    m = live(2, 0, [(4, "goal", "home", None), (9, "goal", "home", None)])
    assert decide(m, g) == ("attach", 9)                 # live: the goal just tapped by hand
    assert decide(m, g, oldest=True) == ("attach", 4)    # upload: the first goal of the match


class FakeMatchHQ(FakeHQ):
    """An uploaded video for match 7, already confirmed 1-0 with one unnamed goal event."""
    def __init__(self):
        super().__init__([])
        self.m = {"id": 7, "status": "confirmed", "home_goals": 1, "away_goals": 0,
                  "home": team(1, "City", "MCI"), "away": team(2, "Milan", "MIL"),
                  "events": [{"id": 31, "type": "goal", "side": "home", "clip": None}]}

    def match(self, match_id):
        return self.m

    def add_goal_to(self, match_id, side, minute):
        raise AssertionError("a confirmed match must not get new goals")


def test_agent_upload_mode_attaches_clips():
    hq = FakeMatchHQ()
    cfg = {"hold_seconds": 3, "before": 15, "after": 8, "segment_seconds": 2, "buffer_minutes": 5, "match_id": 7}
    agent = Agent(hq, cfg, Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()), log=lambda *a: None)
    agent.poll_every = 0
    t = 0.0
    for i in range(10):
        agent.on_reading(t, code_reading(f"05:{i:02d}", "MCI", "MIL", 0, 0)); t += 0.5
    for _ in range(20):
        agent.on_reading(t, Reading(None, None, None, None)); t += 0.5
    for i in range(10):
        agent.on_reading(t, code_reading(f"07:{i:02d}", "MCI", "MIL", 1, 0)); t += 0.5
    assert [j.event_id for j in agent.jobs] == [31]      # the clip goes to the existing goal
    assert hq.started == []                              # no kick-off in upload mode


def test_half_readings_dont_hide_the_celebration():
    """After a goal the display can come back half read (old score on one side only): the goal is still at the
    start of the celebration, not after it."""
    tr = ScoreTracker()
    tr.reset(2, 1)
    seq = steady(0, 20, 2700, 2, 1) + hidden(20, 60)
    seq += steady(60, 64, 2800, 2, None)          # only the home 2 read: says nothing about the new score
    seq += steady(64, 75, 2824, 2, 2)
    (g,) = feed_all(tr, seq)
    assert (g.home, g.away, g.goal_time) == (2, 2, 20), (g.home, g.away, g.goal_time)


def test_near_miss_replay_before_a_goal():
    """A replay of a near miss hides the display too. If the side that later scores is read with its old number
    after that replay, the goal is at the later celebration."""
    tr = ScoreTracker()
    tr.reset(0, 1)
    seq = steady(0, 20, 2000, 0, 1) + hidden(20, 38)          # near-miss replay
    seq += steady(38, 60, 2100, 0, None)                        # home still 0 (away unread)
    seq += hidden(60, 90)                                       # the goal and its celebration
    seq += steady(90, 100, 2300, None, 1) + steady(100, 110, 2360, 1, 1)
    (g,) = feed_all(tr, seq)
    assert (g.side, g.home, g.away, g.goal_time) == ("home", 1, 1, 60), (g.side, g.goal_time)


def test_score_shown_before_the_celebration():
    """Friendly display: the new score appears right at the goal, then the display hides for the celebration.
    An earlier near-miss replay must not be taken for the goal (the home 0 is never read here)."""
    tr = ScoreTracker()
    tr.reset(0, 1)
    seq = steady(0, 20, 2000, None, 1) + hidden(20, 31)       # near-miss replay
    seq += steady(31, 69, 2100, None, 1)                        # play on, only the away 1 readable
    seq += [(69.5, R("37:55", 1, 1)), (70.0, R("37:55", None, None)), (72.5, R("37:58", 1, None))]
    seq += hidden(73.5, 108.5) + steady(108.5, 115, 2350, 1, 1)
    (g,) = feed_all(tr, seq)
    assert (g.side, g.home, g.away) == ("home", 1, 1)
    assert 64 <= g.goal_time <= 69.5, g.goal_time


TESTS = [test_score_shown_before_the_celebration, test_near_miss_replay_before_a_goal, test_half_readings_dont_hide_the_celebration, test_decide_oldest_first_for_uploads, test_agent_upload_mode_attaches_clips, test_parse_team_codes, test_tracker_completes_a_missing_zero, test_orientation, test_find_fixture,
         test_agent_kicks_off_and_handles_swapped_sides, test_tracker_ignores_clock_misreads, test_tracker_follows_a_clock_that_really_jumps, test_parse_real_frames, test_parse_ignores_left_side_digits, test_tracker_goal_after_hidden_stretch,
         test_tracker_ignores_noise, test_tracker_baseline_from_first_stable_reading, test_tracker_hidden_without_change,
         test_tracker_fallback_goal_time_without_gap, test_tracker_reset, test_tracker_two_goals,
         test_segment_list_and_pick, test_pick_segments_clamps, test_ffmpeg_command_shapes, test_decide,
         test_agent_does_not_double_manual_goal, test_client]

def test_client_set_footballer():
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        HQClient(f"http://127.0.0.1:{srv.server_port}", "1234").set_footballer(7, "MBAPPE")
        assert _Fake.calls[-1] == ("PATCH", "/api/events/7", "1234", {"footballer_if_empty": "MBAPPE"})  # typed names win
    finally:
        srv.shutdown()


def test_banner_job_runs_after_the_window():
    """The scorer banner is read once the buffered video reaches 50 s after the goal (or when a file ends)."""
    from capture import banner
    from capture.agent import BannerJob

    class HQ:
        sent = []

        def set_footballer(self, event_id, name):
            self.sent.append((event_id, name))

    seg_dir = Path(tempfile.mkdtemp())
    (seg_dir / "segs.csv").write_text("seg_000000.ts,0.0,140.0\n")
    windows = []
    real = banner.read
    banner.read = lambda d, segs, start, end, minute, **kw: windows.append((start, end, minute)) or "MBAPPE"
    try:
        hq = HQ()
        agent = Agent(hq, {"hold_seconds": 3, "before": 15, "after": 8, "buffer_minutes": 5}, seg_dir,
                      Path(tempfile.mkdtemp()), log=lambda *a: None)
        agent.banner_jobs.append(BannerJob(5, 80.0, 20))
        agent.run_jobs(140)
        agent.wait_for_banners()
        assert hq.sent == [(5, "MBAPPE")] and windows == [(82.0, 130.0, 20)]
        agent.banner_jobs.append(BannerJob(6, 95.0, 30))
        agent.run_jobs(140)
        agent.wait_for_banners()
        assert hq.sent == [(5, "MBAPPE")]  # the video doesn't reach 145 s yet
        agent.run_jobs(140, final=True)
        assert hq.sent == [(5, "MBAPPE"), (6, "MBAPPE")] and not agent.banner_jobs
    finally:
        banner.read = real


def test_banner_reading_does_not_block_the_frame_loop():
    """Reading the banner takes seconds of OCR: it runs beside the frame loop, which must keep reading the
    capture card (ffmpeg blocks when the pipe isn't read)."""
    import time as _t
    from capture import banner
    from capture.agent import BannerJob

    class HQ:
        sent = []

        def set_footballer(self, event_id, name):
            self.sent.append((event_id, name))

    seg_dir = Path(tempfile.mkdtemp())
    (seg_dir / "segs.csv").write_text("seg_000000.ts,0.0,140.0\n")
    real = banner.read
    banner.read = lambda *a, **kw: _t.sleep(0.6) or "MBAPPE"
    try:
        hq = HQ()
        agent = Agent(hq, {"hold_seconds": 3, "before": 15, "after": 8, "buffer_minutes": 5}, seg_dir,
                      Path(tempfile.mkdtemp()), log=lambda *a: None)
        agent.banner_jobs.append(BannerJob(9, 80.0, 20))
        t0 = _t.monotonic()
        agent.run_jobs(140)
        assert _t.monotonic() - t0 < 0.3, "the frame loop waited for the banner read"
        agent.run_jobs(140, final=True)   # the end of a file waits for the reads in progress
        assert hq.sent == [(9, "MBAPPE")]
    finally:
        banner.read = real


def test_crop_option():
    from capture.agent import parse_crop
    assert parse_crop("0,0,0.44,0.18") == [0.0, 0.0, 0.44, 0.18]
    for bad in ("0,0,0.44", "0,0,1.2,0.18", "a,b,c,d", "0,0,0,0.18"):
        try:
            parse_crop(bad)
            raise AssertionError(f"expected an error for {bad}")
        except ValueError:
            pass


def frozen(t0, t1, clock, home, away, step=0.5):
    """Readings with the clock stopped (after a goal, before the display hides)."""
    out, t = [], t0
    while t < t1:
        out.append((t, R(f"{clock // 60:02d}:{clock % 60:02d}", home, away)))
        t += step
    return out


def test_tracker_times_the_clock_stopping():
    """The clock stops when the ball goes in: the shot is just before it, so the scorer's colour is looked for
    there. A goal remembers when the stopped clock was first read (None when the clock wasn't read)."""
    tr = ScoreTracker()
    tr.reset(0, 0)
    seq = steady(0, 28, 1200, 0, 0) + frozen(28, 31, 1368, 0, 0) + hidden(31, 45) + steady(45, 60, 1370, 0, 1)
    g = feed_all(tr, seq)[0]
    assert g.freeze == 28 and g.goal_time == 31
    # the friendly display: the new score shows at once, the stopped clock with it
    tr = ScoreTracker()
    tr.reset(0, 0)
    seq = steady(0, 28, 1200, 0, 0) + frozen(28, 34, 1368, 1, 0) + hidden(34, 45) + steady(45, 60, 1370, 1, 0)
    g = feed_all(tr, seq)[0]
    assert g.freeze == 28, g.freeze
    tr = ScoreTracker()
    tr.reset(0, 0)
    g = feed_all(tr, steady(0, 20, 1200, 0, 0) + steady(20, 30, 1320, 1, 0))[0]   # never read stopped
    assert g.freeze is None
    assert flip(g).freeze is None and flip(Goal("home", 1, 0, 5.0, 3, 9.0, 4.5)).freeze == 4.5
    assert flip(Goal("home", 1, 0, 5.0, 3, 9.0, 4.5, 4.0)).ball_in == 4.0


TESTS += [test_tracker_times_the_clock_stopping, test_crop_option, test_client_set_footballer, test_banner_job_runs_after_the_window, test_banner_reading_does_not_block_the_frame_loop]

def segs_csv(d: Path, ends):
    d.mkdir(parents=True, exist_ok=True)
    (d / "segs.csv").write_text("".join(f"seg_{i:06d}.ts,{e - 2:.1f},{e:.1f}\n" for i, e in enumerate(ends)))
    for i, _ in enumerate(ends):
        (d / f"seg_{i:06d}.ts").write_bytes(b"x")


def analysis_agent(seg_dir, analysis=True, **cfg):
    class HQ:
        sent = []

        def set_footballer(self, event_id, name):
            self.sent.append((event_id, name))

    base = {"hold_seconds": 3, "before": 15, "after": 8, "buffer_minutes": 5, "analysis": analysis,
            "analysis_seconds": 120, "levels": "as_tagged"}
    return Agent(HQ(), {**base, **cfg}, seg_dir, Path(tempfile.mkdtemp()), log=lambda *a: None)


def test_banner_reads_the_analysis_buffer():
    """With the analysis buffer on, the banner is read from it (cleaner picture), with the configured levels."""
    from capture import banner
    from capture.agent import BannerJob
    seg_dir = Path(tempfile.mkdtemp())
    segs_csv(seg_dir, [140.0])
    segs_csv(seg_dir / "hq", [140.0])
    seen = []
    real = banner.read
    banner.read = lambda d, segs, start, end, minute, **kw: seen.append((Path(d), kw)) or "MBAPPE"
    try:
        agent = analysis_agent(seg_dir, levels="expand")
        agent.banner_jobs.append(BannerJob(5, 80.0, 20))
        agent.run_jobs(140)
        agent.wait_for_banners()
        assert seen == [(seg_dir / "hq", {"levels": "expand"})]
        assert agent.client.sent == [(5, "MBAPPE")]
    finally:
        banner.read = real


def test_jobs_wait_for_the_analysis_buffer():
    """The analysis encoder can lag the clip encoder: a goal's window must be in both before it is read."""
    from capture import banner
    from capture.agent import BannerJob
    seg_dir = Path(tempfile.mkdtemp())
    segs_csv(seg_dir, [140.0])
    segs_csv(seg_dir / "hq", [100.0])
    real = banner.read
    banner.read = lambda *a, **kw: "MBAPPE"
    try:
        agent = analysis_agent(seg_dir)
        agent.banner_jobs.append(BannerJob(5, 80.0, 20))
        agent.run_jobs(140)
        agent.wait_for_banners()
        assert agent.client.sent == [] and agent.banner_jobs       # hq only reaches 100 s, the window ends at 130
        segs_csv(seg_dir / "hq", [100.0, 130.0])
        agent.run_jobs(141)
        agent.wait_for_banners()
        assert agent.client.sent == [(5, "MBAPPE")]
        # with the analysis buffer off, only the clip buffer counts
        off = analysis_agent(seg_dir, analysis=False)
        segs_csv(seg_dir / "hq", [10.0])
        off.banner_jobs.append(BannerJob(6, 80.0, 20))
        off.run_jobs(140)
        off.wait_for_banners()
        assert off.client.sent == [(6, "MBAPPE")]
    finally:
        banner.read = real


def test_prune_keeps_the_analysis_buffer_short():
    """The analysis buffer is big (high quality): it keeps `analysis_seconds`, the clip buffer `buffer_minutes`.
    A goal still waiting for its banner keeps the analysis video from 10 s before it (the shot)."""
    from capture.agent import BannerJob
    seg_dir = Path(tempfile.mkdtemp())
    ends = [float(e) for e in range(2, 402, 2)]     # 400 s of video in both buffers
    segs_csv(seg_dir, ends)
    segs_csv(seg_dir / "hq", ends)
    agent = analysis_agent(seg_dir)
    agent._prune(400)
    left = lambda d: sorted(float(r.split(",")[2]) for r in (d / "segs.csv").read_text().split() if (d / r.split(",")[0]).exists())
    assert min(left(seg_dir)) >= 100 and min(left(seg_dir)) <= 102          # 5 minutes
    assert min(left(seg_dir / "hq")) >= 280 and min(left(seg_dir / "hq")) <= 282   # 120 s
    segs_csv(seg_dir / "hq", ends)
    agent.banner_jobs.append(BannerJob(5, 250.0, 20))
    agent._prune(400)
    assert min(left(seg_dir / "hq")) <= 242                                  # from 240 s: 10 s before the goal


TESTS += [test_banner_reads_the_analysis_buffer, test_jobs_wait_for_the_analysis_buffer,
          test_prune_keeps_the_analysis_buffer_short]


# ---------------------------------------------------------------- the scorer's colour from the video

def links_match(colours=None):
    """A live match: Kuba & Petr at home, Ota & Eva away."""
    return {"id": 3, "home_goals": 0, "away_goals": 0, "events": [], "colours": colours or {},
            "home": {"team": {"name": "Kuba & Petr", "code": "MCI", "players": ["Kuba", "Petr"]}},
            "away": {"team": {"name": "Ota & Eva", "code": "ARS", "players": ["Ota", "Eva"]}}}


def test_pair_colours():
    from capture.agent import pair_colours
    m = links_match({"blue": "Kuba", "red": "petr", "yellow": "Ota", "violet": "Eva"})
    assert pair_colours(m, "home") == (("red", "blue"), ("violet", "yellow"))
    assert pair_colours(m, "away") == (("violet", "yellow"), ("red", "blue"))
    # one pair linked only: the other side's colours are unknown, so nothing can be told apart
    assert pair_colours(links_match({"blue": "Kuba", "red": "Petr"}), "home") is None
    assert pair_colours(links_match(), "home") is None


def test_client_set_colour():
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        HQClient(f"http://127.0.0.1:{srv.server_port}", "1234").set_colour(7, "blue")
        assert _Fake.calls[-1] == ("PATCH", "/api/events/7", "1234", {"color_if_empty": "blue"})  # a tapped colour wins
    finally:
        srv.shutdown()


class ColourHQ:
    def __init__(self):
        self.sent = []

    def set_colour(self, event_id, colour):
        self.sent.append((event_id, colour))

    def set_footballer(self, event_id, name):
        pass


class FakeFinder:
    def __init__(self, answer=("blue", "blue on the ball 3 times")):
        self.answer, self.calls = answer, []

    def colour(self, seg_dir, segments, ball_in, pair, others, levels="as_tagged"):
        self.calls.append((Path(seg_dir), ball_in, pair, others, levels))
        return self.answer


def test_colour_job_waits_for_the_shot_and_sends_the_colour():
    """After a goal, once the buffer reaches the clock stopping (+ a margin), the finder looks; a colour found is
    sent as the agent's guess, none found sends nothing."""
    from capture.agent import ColourJob
    seg_dir = Path(tempfile.mkdtemp())
    segs_csv(seg_dir, [100.0])
    agent = Agent(ColourHQ(), {"hold_seconds": 3, "before": 15, "after": 8, "buffer_minutes": 5, "levels": "expand"},
                  seg_dir, Path(tempfile.mkdtemp()), log=lambda *a: None)
    agent.colour_finder = FakeFinder()
    agent.colour_jobs.append(ColourJob(5, 98.0, 99.0, ("red", "blue"), ("violet", "yellow")))
    agent.run_jobs(100)
    agent.wait_for_banners()
    assert agent.client.sent == [] and agent.colour_jobs          # the video reaches 100 s, the job needs 100.5 + 1
    segs_csv(seg_dir, [100.0, 102.0])
    agent.run_jobs(102)
    agent.wait_for_banners()
    assert agent.client.sent == [(5, "blue")]
    assert agent.colour_finder.calls == [(seg_dir, 99.0, ("red", "blue"), ("violet", "yellow"), "expand")]
    agent.colour_finder = FakeFinder((None, "no shot found"))
    agent.colour_jobs.append(ColourJob(6, 98.0, 99.0, ("red", "blue"), ("violet", "yellow")))
    agent.run_jobs(102, final=True)
    assert agent.client.sent == [(5, "blue")] and not agent.colour_jobs


def test_goal_makes_a_colour_job_only_when_it_can_tell():
    """A colour job needs the colour links of both pairs and the finder; otherwise the goal is left for a tap."""
    from capture.tracker import Goal as G
    seg_dir = Path(tempfile.mkdtemp())

    class HQ(ColourHQ):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def live(self):
            return self.m

        def add_goal(self, side, minute):
            return 11

    four = {"blue": "Kuba", "red": "Petr", "yellow": "Ota", "violet": "Eva"}
    for links, finder, made in ((four, FakeFinder(), True), ({}, FakeFinder(), False), (four, None, False)):
        agent = Agent(HQ(links_match(links)), {"hold_seconds": 3, "before": 15, "after": 8, "buffer_minutes": 5},
                      seg_dir, Path(tempfile.mkdtemp()), log=lambda *a: None)
        agent.colour_finder = finder
        agent.on_goal(G("home", 1, 0, 50.0, 10, 60.0, 53.0, 52.0))
        assert bool(agent.colour_jobs) == made, (links, finder)
        if made:
            j = agent.colour_jobs[0]
            assert (j.event_id, j.ball_in, j.pair, j.others) == (11, 52.0, ("red", "blue"), ("violet", "yellow"))


def test_colour_job_keeps_its_video():
    """A goal waiting for its colour keeps the video from 10 s before the clock stopped, in both buffers."""
    from capture.agent import ColourJob
    seg_dir = Path(tempfile.mkdtemp())
    ends = [float(e) for e in range(2, 402, 2)]
    segs_csv(seg_dir, ends)
    segs_csv(seg_dir / "hq", ends)
    agent = analysis_agent(seg_dir, buffer_minutes=1)
    agent.colour_jobs.append(ColourJob(5, 248.0, 250.0, ("red", "blue"), ("violet", "yellow")))
    agent._prune(400)
    left = lambda d: min(float(r.split(",")[2]) for r in (d / "segs.csv").read_text().split() if (d / r.split(",")[0]).exists())
    assert left(seg_dir) <= 242 and left(seg_dir / "hq") <= 242


TESTS += [test_pair_colours, test_client_set_colour, test_colour_job_waits_for_the_shot_and_sends_the_colour,
          test_goal_makes_a_colour_job_only_when_it_can_tell, test_colour_job_keeps_its_video]


def test_ball_in_when_the_score_shows_first():
    """FC 26: the new score shows a second or two after the ball went in and the clock runs on until the celebration,
    so the shot is timed from the score, not from the clock stopping."""
    tr = ScoreTracker()
    tr.reset(0, 0)
    seq = steady(0, 50, 1213, 0, 0) + steady(50, 53, 1263, 1, 0) + frozen(53, 56, 1266, 1, 0) + hidden(56, 80)
    g = feed_all(tr, seq)[0]
    assert g.ball_in == 49, g
    # its minute: the clock drops to real time when the ball goes in (35:58), though the score shows at 36:02
    slow = [(549 + i / 2, R(f"{(2158 + i // 2) // 60:02d}:{(2158 + i // 2) % 60:02d}", 0 if i < 8 else 1, 0)) for i in range(16)]
    tr = ScoreTracker()
    tr.reset(0, 0)
    g = feed_all(tr, steady(530, 549, 2044, 0, 0) + slow)[0]
    assert g.minute == 36, g
    # the clock read stopped before the new score: the earlier of the two
    tr = ScoreTracker()
    tr.reset(0, 0)
    g = feed_all(tr, steady(0, 28, 1200, 0, 0) + frozen(28, 31, 1368, 0, 0) + frozen(31, 36, 1368, 1, 0) + hidden(36, 50))[0]
    assert g.ball_in == 28, g


def test_ball_in_when_the_display_hides_first():
    """LaLiga: the score comes back after the celebration, so only the stopped clock says when; unread, nothing."""
    tr = ScoreTracker()
    tr.reset(0, 0)
    g = feed_all(tr, steady(0, 28, 1200, 0, 0) + frozen(28, 31, 1368, 0, 0) + hidden(31, 45) + steady(45, 60, 1370, 0, 1))[0]
    assert g.ball_in == 28, g
    tr = ScoreTracker()
    tr.reset(0, 0)
    g = feed_all(tr, steady(0, 31, 1200, 0, 0) + hidden(31, 45) + steady(45, 60, 1370, 0, 1))[0]
    assert g.ball_in is None, g


def test_an_older_hidden_stretch_is_not_the_goal():
    """The other side's 0 is never read (FC 26). A break hid the display, the old score was read again after it, and
    then a goal came: it belongs just before the new score, not to the break (goal 3 of the first FC 26 match was
    timed 40 s early)."""
    tr = ScoreTracker()
    tr.reset(2, 0)
    seq = steady(0, 20, 900, 2, None) + hidden(20, 50) + steady(50, 60, 945, 2, None) + steady(60, 70, 955, 3, None)
    g = feed_all(tr, seq)[0]
    assert (g.home, g.away, g.goal_time) == (3, 0, 56.0), g


def test_banner_window_ends_at_the_next_goal():
    """The FC 26 card has no minute: a goal whose card was skipped must not take the next goal's name."""
    from capture.tracker import Goal as G
    agent = Agent(ColourHQ(), {"hold_seconds": 3, "before": 15, "after": 8, "buffer_minutes": 5},
                  Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()), log=lambda *a: None)
    agent.client.live = lambda: links_match({})
    agent.client.add_goal = lambda side, minute: 11
    agent.on_goal(G("home", 1, 0, 100.0, 10, 108.0))
    agent.on_goal(G("home", 2, 0, 124.0, 12, 132.0))
    assert [j.until for j in agent.banner_jobs] == [124.0, 174.0], agent.banner_jobs


def test_the_card_is_opened_by_name():
    """macOS renumbers the cameras (an iPhone comes and goes), so a number can open the webcam: use the name."""
    from capture import agent as mod
    old = mod.recorder.list_devices
    mod.recorder.list_devices = lambda: "\n".join(["AVFoundation video devices:", "[0] HD kamera FaceTime",
                                                   "[1] StreamLine Mini+ GC311G2", "AVFoundation audio devices:",
                                                   "[0] StreamLine Mini+ GC311G2"])
    try:
        assert mod.resolve_device("GC311") == "StreamLine Mini+ GC311G2"
        assert mod.resolve_device("1") == "1"
    finally:
        mod.recorder.list_devices = old


TESTS += [test_ball_in_when_the_score_shows_first, test_ball_in_when_the_display_hides_first,
          test_an_older_hidden_stretch_is_not_the_goal, test_banner_window_ends_at_the_next_goal,
          test_the_card_is_opened_by_name]


def test_card_sound_comes_from_the_card_by_default():
    """`audio_device` is None by default: the card's own sound, not a device called "None"."""
    from capture.config import DEFAULTS
    from capture.recorder import Source, ffmpeg_command
    src = Source("device", "StreamLine Mini+ GC311G2")
    given = lambda cfg: (lambda c: c[c.index("-i") + 1])(ffmpeg_command(src, Path("/tmp/x"), cfg))
    piped = ffmpeg_command(src, Path("/tmp/x"), {**DEFAULTS, "sound_pipe": "/tmp/s.pipe"})   # the agent's way: through macOS
    assert [piped[k + 1] for k, a in enumerate(piped) if a == "-i"] == ["StreamLine Mini+ GC311G2:none", "/tmp/s.pipe"]
    assert "1:a:0" in piped and "0:a:0?" not in piped
    assert given(dict(DEFAULTS)) == "StreamLine Mini+ GC311G2:StreamLine Mini+ GC311G2"
    assert given({**DEFAULTS, "audio_device": "none"}) == "StreamLine Mini+ GC311G2:none"


TESTS += [test_card_sound_comes_from_the_card_by_default]


def test_card_video_is_written_at_the_cards_rate():
    """avfoundation reports the GC311G2 at 1,000,000 fps, and a segmented recording then fills it with copies of
    each frame: both buffers are told the real rate. A file keeps its own."""
    from capture.config import DEFAULTS
    from capture.recorder import Source, ffmpeg_command
    cfg = {**DEFAULTS, "framerate": 60.00024}
    cmd = ffmpeg_command(Source("device", "GC311"), Path("/tmp/x"), cfg)
    after = cmd[cmd.index("-i") + 2:]
    outs = [i for i, a in enumerate(after) if a == "-c:v"]
    assert len(outs) == 2 and [after[i + 2:i + 4] for i in outs] == [["-r", "60"]] * 2, after
    assert "-r" not in ffmpeg_command(Source("file", "x.mp4"), Path("/tmp/x"), cfg)


TESTS += [test_card_video_is_written_at_the_cards_rate]


def test_data_folder_is_absolute():
    """FIFA_HQ_DATA may be given relative ("data/livetest"): ffmpeg's lists live in the temp folder, so a relative
    path there finds no video (no clip, no colour, no banner)."""
    import subprocess
    out = subprocess.run([sys.executable, "-c", "from app import config; print(config.DATA_DIR.is_absolute())"],
                         env={**os.environ, "FIFA_HQ_DATA": "data/x"}, capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parent.parent).stdout.strip()
    assert out == "True", out


def test_a_stuck_recorder_is_killed():
    """Ctrl+C: an ffmpeg that doesn't stop (busy, or the card gone) must not live on and hold the card."""
    import subprocess
    from capture.agent import stop
    p = subprocess.Popen([sys.executable, "-c", "import signal,time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint(1, flush=True)\ntime.sleep(60)"],
                         stdout=subprocess.PIPE)
    p.stdout.readline()
    stop(p, wait=0.5)
    assert p.poll() is not None


def test_unreadable_video_says_so():
    from capture import scorer_colour as sc
    old = sc.framesmod.window, sc.framesmod.picture_size
    sc.framesmod.window, sc.framesmod.picture_size = (lambda *a, **k: (x for x in ())), (lambda p: (1920, 1080))
    try:
        class Bare:
            frames = sc.Finder.frames
        colour, why = sc.Finder.colour(Bare(), Path("/tmp"), [("a.ts", 0.0, 20.0)], 10.0, ("red",), ("blue",))
    finally:
        sc.framesmod.window, sc.framesmod.picture_size = old
    assert colour is None and "couldn't be read" in why, why


TESTS += [test_data_folder_is_absolute, test_a_stuck_recorder_is_killed, test_unreadable_video_says_so]


def test_a_new_score_is_accepted_after_a_second():
    """A goal is logged a second after its score shows (46 goals in six recorded matches: none missed, none false);
    a score misread twice in a row is still not a goal."""
    from capture.config import DEFAULTS
    tr = ScoreTracker(hold_seconds=DEFAULTS["hold_seconds"])
    tr.reset(0, 0)
    assert feed_all(tr, steady(0, 20, 1200, 0, 0) + steady(20, 21, 1320, 1, 0) + steady(21, 30, 1326, 0, 0)) == []
    g = feed_all(tr, steady(30, 40, 1380, 1, 0))
    assert len(g) == 1 and g[0].detected_at == 31, g


TESTS += [test_a_new_score_is_accepted_after_a_second]


# ---------------------------------------------------------------- matches played in another order than planned

class NightHQ:
    """The app's rules for one PS4: one live or unconfirmed match at a time; goals go to the live one."""

    def __init__(self, *matches):
        self.m, self.n = {m["id"]: m for m in matches}, 100

    def state(self):
        return {"matches": list(self.m.values())}

    def match(self, mid):
        return self.m[mid]

    def live(self):
        return next((m for m in self.m.values() if m["status"] == "live"), None)

    def start(self, mid, console):
        if any(m["status"] in ("live", "finished") for m in self.m.values() if m["id"] != mid):
            raise HQError(409, "Finish and confirm the match on PS4 1 first.")
        self.m[mid].update(status="live", started_at=time.time())

    def end(self, mid):
        assert self.m[mid]["status"] == "live"
        self.m[mid]["status"] = "finished"

    def reset(self, mid):
        assert not self.m[mid]["events"]
        self.m[mid].update(status="scheduled", started_at=None)

    def add_goal(self, side, minute):
        self.n += 1
        m = self.live()
        m[f"{side}_goals"] += 1
        m["events"].append({"id": self.n, "type": "goal", "side": side, "clip": None})
        return self.n

    named, coloured = (), ()

    def add_red(self, mid, side, minute, footballer):
        self.n += 1
        self.m[mid]["events"].append({"id": self.n, "type": "red", "side": side, "minute": minute, "footballer": footballer, "clip": None})
        return self.n

    def set_footballer(self, event_id, name):
        self.named = [*self.named, (event_id, name)]

    def set_colour(self, event_id, colour):
        self.coloured = [*self.coloured, (event_id, colour)]

    def score(self, mid):
        return self.m[mid]["status"], self.m[mid]["home_goals"], self.m[mid]["away_goals"]


def fixture(mid, home, away, status="scheduled", planned=None, started=None):
    return {"id": mid, "status": status, "console": 1, "planned_start": planned or mid, "started_at": started,
            "home": team(mid * 10, home, home), "away": team(mid * 10 + 1, away, away), "home_goals": 0, "away_goals": 0,
            "events": [], "colours": {}}


class Tv:
    """Plays score displays into an agent."""

    def __init__(self, hq):
        self.t, self.said = 0.0, []
        self.agent = Agent(hq, {"hold_seconds": 1, "before": 15, "after": 8, "buffer_minutes": 5}, Path(tempfile.mkdtemp()),
                           Path(tempfile.mkdtemp()), log=lambda *a: self.said.append(" ".join(map(str, a))))
        self.agent.poll_every = 0

    def show(self, clock, home, away, h, a, seconds=6):
        c = int(clock.split(":")[0]) * 60 + int(clock.split(":")[1])
        for i in range(int(seconds * 2)):
            s = c + i * 3
            self.agent.on_reading(self.t, Reading(f"{s // 60:02d}:{s % 60:02d}", s, h, a, home, away))
            self.t += 0.5


def test_reordered_match_is_the_one_kicked_off():
    hq = NightHQ(fixture(1, "ATM", "PSG"), fixture(2, "MCI", "RMA"), fixture(3, "BAR", "LIV"))
    Tv(hq).show("00:01", "LIV", "BAR", 0, 0)
    assert [hq.score(i)[0] for i in (1, 2, 3)] == ["scheduled", "scheduled", "live"]


def test_goals_never_go_to_the_previous_match():
    """The last match was never ended on /hq and the next one is on screen: the old one is ended, and once somebody
    confirms it the new one is kicked off with the goals scored meanwhile."""
    hq = NightHQ(fixture(1, "ATM", "PSG"), fixture(2, "MCI", "RMA"))
    tv = Tv(hq)
    tv.show("00:01", "ATM", "PSG", 0, 0)
    tv.show("30:00", "ATM", "PSG", 1, 0)
    assert hq.score(1) == ("live", 1, 0)
    tv.show("00:01", "RMA", "MCI", 0, 0)                       # the next match, the other way round
    assert hq.score(1) == ("finished", 1, 0) and hq.score(2)[0] == "scheduled"
    tv.show("10:00", "RMA", "MCI", 1, 0)
    tv.show("20:00", "RMA", "MCI", 1, 1)
    assert hq.score(1) == ("finished", 1, 0), "goals went to the old match"
    assert any("confirm" in x.lower() for x in tv.said), tv.said
    hq.m[1]["status"] = "confirmed"
    tv.show("21:00", "RMA", "MCI", 1, 1)
    assert hq.score(2) == ("live", 1, 1), hq.score(2)
    assert [e["side"] for e in hq.m[2]["events"]] == ["away", "home"]
    assert len(tv.agent.jobs) + len(tv.agent.banner_jobs) >= 4      # their clips and names are still looked for
    tv.show("30:00", "RMA", "MCI", 2, 1)
    assert hq.score(2) == ("live", 1, 2) and len(hq.m[2]["events"]) == 3


def test_unconfirmed_match_only_delays_the_next():
    hq = NightHQ(fixture(1, "ATM", "PSG", status="finished"), fixture(2, "MCI", "RMA"))
    tv = Tv(hq)
    tv.show("00:01", "MCI", "RMA", 0, 0)
    assert hq.score(2)[0] == "scheduled"
    tv.show("05:00", "MCI", "RMA", 1, 0, seconds=20)
    assert sum("can't kick it off" in x for x in tv.said) == 1, tv.said     # said once, tried again quietly
    hq.m[1]["status"] = "confirmed"
    tv.show("06:00", "MCI", "RMA", 1, 0)
    assert hq.score(2) == ("live", 1, 0)


def test_wrong_match_kicked_off_by_hand_goes_back():
    """Somebody tapped Kick off on the planned match, but another pair plays: nothing happened in it yet."""
    hq = NightHQ(fixture(1, "ATM", "PSG", status="live", started=time.time() - 20), fixture(2, "MCI", "RMA"))
    Tv(hq).show("00:01", "MCI", "RMA", 0, 0)
    assert hq.score(1)[0] == "scheduled" and hq.score(2)[0] == "live"


def test_a_played_goalless_match_is_ended_not_reset():
    hq = NightHQ(fixture(1, "ATM", "PSG"), fixture(2, "MCI", "RMA"))
    tv = Tv(hq)
    tv.show("00:01", "ATM", "PSG", 0, 0)
    tv.show("88:00", "ATM", "PSG", 0, 0)
    tv.show("00:01", "MCI", "RMA", 0, 0)
    assert hq.score(1)[0] == "finished"


def test_unknown_codes_change_nothing():
    """Misread or wrongly typed codes: only a waiting match with both clubs can take over."""
    hq = NightHQ(fixture(1, "ATM", "PSG", status="live", started=time.time() - 20), fixture(2, "MCI", "RMA"))
    tv = Tv(hq)
    tv.show("00:01", "EA", "FC26", 0, 0)
    tv.show("05:00", "ATL", "PAR", 0, 0)
    tv.show("10:00", "ATL", "PAR", 1, 0)
    assert hq.score(1) == ("live", 1, 0) and hq.score(2)[0] == "scheduled"


def test_another_match_seen_late_gets_no_goals_in_the_live_one():
    """The agent was started in the middle of a match that isn't the live one: it says so and logs nothing."""
    hq = NightHQ(fixture(1, "ATM", "PSG", status="live", started=time.time() - 900), fixture(2, "MCI", "RMA"))
    tv = Tv(hq)
    tv.show("40:00", "MCI", "RMA", 0, 0)
    tv.show("50:00", "MCI", "RMA", 1, 0)
    assert hq.score(1) == ("live", 0, 0) and any("RMA" in x for x in tv.said), tv.said


def test_two_pairs_with_one_club_are_pointed_out():
    hq = NightHQ(fixture(1, "ATM", "PSG"), fixture(2, "ATM", "PSG"))
    tv = Tv(hq)
    tv.show("00:01", "ATM", "PSG", 0, 0)
    assert hq.score(1)[0] == "live" and any("same club" in x for x in tv.said), tv.said


NIGHT = [test_two_pairs_with_one_club_are_pointed_out, test_reordered_match_is_the_one_kicked_off, test_goals_never_go_to_the_previous_match,
         test_unconfirmed_match_only_delays_the_next, test_wrong_match_kicked_off_by_hand_goes_back,
         test_a_played_goalless_match_is_ended_not_reset, test_unknown_codes_change_nothing,
         test_another_match_seen_late_gets_no_goals_in_the_live_one]
TESTS += NIGHT


# ---------------------------------------------------------------- red cards from the banner beside the score

BANNER = [(0.29, 0.33, 0.09, 0.09, "ATM"), (0.29, 0.45, 0.09, 0.09, "PSG"), (0.28, 0.58, 0.12, 0.1, "66:57"),
          (0.21, 0.72, 0.1, 0.06, "Síguenos en"), (0.77, 0.35, 0.1, 0.09, "DOUÉ"), (0.77, 0.52, 0.06, 0.06, "PSGi"), (0.76, 0.76, 0.14, 0.07, "RED CARD")]


def test_red_card_banner():
    """As read from the first recorded FC 26 match (67', Doué)."""
    from capture.scorebug import red_card
    assert red_card(BANNER) == ("DOUE", "PSG")
    assert red_card([b for b in BANNER if b[4] != "RED CARD"]) is None
    assert red_card([(*b[:4], "YELLOW CARD") if b[4] == "RED CARD" else b for b in BANNER]) is None
    assert red_card([b for b in BANNER if b[4] not in ("DOUÉ", "PSGi")]) is None        # nobody named: nothing


def card_reading(clock, card=None, home="ATM", away="PSG", h=0, a=0):
    c = int(clock.split(":")[0]) * 60 + int(clock.split(":")[1])
    return Reading(clock, c, h, a, home, away, card)


def carded(hq):
    """A foul at 66:24, half a minute of scenes, play on at 66:48 and the banner a few seconds later."""
    tv = Tv(hq)
    tv.show("00:01", "ATM", "PSG", 0, 0)
    tv.show("66:00", "ATM", "PSG", 0, 0, seconds=4)
    foul = tv.t
    for _ in range(50):
        tv.agent.on_reading(tv.t, Reading(None, None, None, None)); tv.t += 0.5
    tv.show("66:48", "ATM", "PSG", 0, 0, seconds=3)
    for i in range(12):
        tv.agent.on_reading(tv.t, card_reading(f"67:{10 + i}", ("DOUE", "PSG"))); tv.t += 0.5
    return tv, foul


def test_red_card_is_logged_once():
    hq = NightHQ(fixture(1, "ATM", "PSG"))
    carded(hq)
    (e,) = hq.m[1]["events"]
    assert (e["type"], e["side"], e["minute"], e["footballer"]) == ("red", "away", 67, "DOUE"), e


def test_red_card_with_the_sides_swapped():
    """PSG are the fixture's home pair: the card goes to them, not to the game's away side."""
    hq = NightHQ(fixture(1, "PSG", "ATM"))
    carded(hq)
    assert [e["side"] for e in hq.m[1]["events"]] == ["home"]


def test_red_card_entered_by_hand_is_not_doubled():
    hq = NightHQ(fixture(1, "ATM", "PSG"))
    tv = Tv(hq)
    tv.show("00:01", "ATM", "PSG", 0, 0)
    hq.m[1]["events"].append({"id": 9, "type": "red", "side": "away", "clip": None, "footballer": "", "player": "Eva"})
    for i in range(12):
        tv.agent.on_reading(tv.t, card_reading(f"67:{10 + i}", ("DOUE", "PSG"))); tv.t += 0.5
    assert len(hq.m[1]["events"]) == 1 and hq.named == [(9, "DOUE")]


def test_a_misread_banner_is_not_a_card():
    hq = NightHQ(fixture(1, "ATM", "PSG"))
    tv = Tv(hq)
    tv.show("00:01", "ATM", "PSG", 0, 0)
    for i in range(2):
        tv.agent.on_reading(tv.t, card_reading(f"67:{10 + i}", ("DOUE", "PSG"))); tv.t += 0.5
    tv.show("68:00", "ATM", "PSG", 0, 0)
    assert hq.m[1]["events"] == []


def test_card_job_looks_at_the_foul():
    """With the colours linked, the seconds before the foul are looked at for who it was; a colour found is sent."""
    from capture.agent import CardJob
    hq = NightHQ(fixture(1, "ATM", "PSG"))
    hq.m[1]["home"]["team"]["players"], hq.m[1]["away"]["team"]["players"] = ["Kuba", "Petr"], ["Ota", "Eva"]
    hq.m[1]["colours"] = {"blue": "Kuba", "red": "Petr", "yellow": "Ota", "violet": "Eva"}

    class Finder(FakeFinder):
        def card(self, seg_dir, segments, foul, pair, footballer, levels="as_tagged"):
            self.calls.append((foul, pair, footballer))
            return "violet", "only violet of the pair"

    real = Agent.__init__
    finder = Finder()
    def init(self, *a, **k):
        real(self, *a, **k)
        self.colour_finder = finder
    Agent.__init__ = init
    try:
        tv, foul = carded(hq)
    finally:
        Agent.__init__ = real
    (job,) = tv.agent.colour_jobs
    assert isinstance(job, CardJob) and foul - 2 <= job.ball_in <= foul, (job, foul)
    tv.agent.run_jobs(tv.t, final=True)
    assert finder.calls == [(job.ball_in, ("violet", "yellow"), "DOUE")] and hq.coloured == [(hq.m[1]["events"][0]["id"], "violet")]


TESTS += [test_red_card_banner, test_red_card_is_logged_once, test_red_card_with_the_sides_swapped, test_red_card_entered_by_hand_is_not_doubled, test_a_misread_banner_is_not_a_card, test_card_job_looks_at_the_foul]


def fed(pieces, close_after=0.0):
    """What ffmpeg would get from a Sound that recorded `pieces` [(seconds after the start, bytes)]."""
    from collections import deque
    from capture import sound
    s = sound.Sound.__new__(sound.Sound)
    s._fresh, s._pieces, s._have, s.closed, s.opened = threading.Condition(), deque(), 0, False, None
    fifo, got = sound.make_fifo(tempfile.mkdtemp()), []
    t = threading.Thread(target=s.feed, args=(fifo, 0.5), daemon=True)
    t.start()
    with open(fifo, "rb", buffering=0) as f:
        r = threading.Thread(target=lambda: got.extend(iter(lambda: f.read(1 << 16), b"")), daemon=True)
        r.start()
        t0 = time.monotonic()
        for at, piece in pieces:
            time.sleep(max(0, t0 + at - time.monotonic()))
            with s._fresh:
                s._pieces.append((time.monotonic(), piece))
                s._fresh.notify()
        time.sleep(close_after)
        s.closed = True
        with s._fresh:
            s._fresh.notify_all()
        t.join(3)
    r.join(1)
    return b"".join(got)


def test_sound_is_passed_on_complete():
    from capture.sound import FRAME, RATE
    piece = lambda n: bytes([n % 250 + 1]) * (RATE // 50 * FRAME)      # 20 ms
    out = fed([(n / 50, piece(n)) for n in range(40)])
    assert out == b"".join(piece(n) for n in range(40)), len(out)


def test_missing_sound_never_holds_up_the_picture():
    """The card's sound stops (unplugged, the game restarts): ffmpeg waits for it and the video would stand still, so
    silence is sent in its place, and the sound is in step again when it comes back."""
    from capture.sound import FRAME, RATE
    piece = b"\x01" * (RATE // 50 * FRAME)
    out = fed([(n / 50, piece) for n in range(10)] + [(1.2 + n / 50, piece) for n in range(10)], close_after=0.05)
    seconds = len(out) / FRAME / RATE
    assert 1.2 <= seconds <= 1.6 and out.count(b"\x01") >= 19 * len(piece), seconds


def test_sound_drift_is_corrected():
    """The card's clock and the Mac's differ a little: hours later the sound must still fit the picture."""
    from capture.sound import FRAME, RATE
    piece = b"\x01" * (RATE // 50 * FRAME)
    out = fed([(n / 100, piece) for n in range(100)])                   # twice as much sound as time
    assert len(out) / FRAME / RATE < 1.25, len(out) / FRAME / RATE


TESTS += [test_sound_is_passed_on_complete, test_missing_sound_never_holds_up_the_picture, test_sound_drift_is_corrected]


if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - capture ({len(TESTS)} tests)")
