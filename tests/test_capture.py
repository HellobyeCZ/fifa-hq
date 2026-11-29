"""Capture agent logic that runs without Vision, ffmpeg or a server. Run: python -m tests.test_capture"""
import json
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from capture import recorder
from capture.agent import decide
from capture.client import HQClient, HQError
from capture.scorebug import Reading, parse
from capture.tracker import ScoreTracker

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
    r = parse([[0.2, 0.6, 0.16, 0.14, "45:00"], [0.1, 0.3, 0.05, 0.1, "7"], [0.56, 0.33, 0.05, 0.15, "3"]])
    assert (r.home, r.away) == (3, None)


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
    assert g.side == "home" and g.goal_time == 10  # first seen at 20, minus 10 s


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
        self._send(200, None if self.path != "/api/live" else {"id": 3})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.calls.append(("POST", self.path, self.headers.get("X-PIN"), body))
        if self.path.endswith("/clip") and body["file"] == "missing.mp4":
            return self._send(400, {"detail": "Clip file not found in data/clips"})
        self._send(200, {"id": 42} if self.path == "/api/live/events" else {"ok": True})


def test_client():
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = HQClient(f"http://127.0.0.1:{srv.server_port}", "1234")
        assert c.live() == {"id": 3}
        assert c.add_goal("away", 23) == 42
        c.attach_clip(42, "m3_0-1_1.mp4")
        assert _Fake.calls[1] == ("POST", "/api/live/events", "1234",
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


TESTS = [test_tracker_ignores_clock_misreads, test_tracker_follows_a_clock_that_really_jumps, test_parse_real_frames, test_parse_ignores_left_side_digits, test_tracker_goal_after_hidden_stretch,
         test_tracker_ignores_noise, test_tracker_baseline_from_first_stable_reading, test_tracker_hidden_without_change,
         test_tracker_fallback_goal_time_without_gap, test_tracker_reset, test_tracker_two_goals,
         test_segment_list_and_pick, test_pick_segments_clamps, test_ffmpeg_command_shapes, test_decide,
         test_agent_does_not_double_manual_goal, test_client]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - capture ({len(TESTS)} tests)")
