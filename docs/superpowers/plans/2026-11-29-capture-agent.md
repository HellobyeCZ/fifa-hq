# Capture agent: implementation plan

> Executed inline (superpowers:executing-plans), as the owner chose for the archive work. Steps are TDD: failing test, then code, then a passing run.

**Goal:** `python -m capture.agent` reads the score from the PS4 picture, logs goals on the live match and attaches a clip to each.
**Spec:** `docs/superpowers/specs/2026-11-29-capture-agent-design.md`
**Tech:** Python 3.12 venv, ffmpeg (Homebrew, VideoToolbox), pyobjc Vision/Quartz, urllib (no new HTTP dependency).

## Global constraints
- Timing uses stream time only: frame number / read fps. Never wall time.
- The agent never changes a score directly. It only posts goal events (`source: "auto"`) and clips.
- Tests are plain scripts with `assert`, run as `.venv/bin/python -m tests.test_capture`. They must not need Vision, ffmpeg or a server.
- The rest of the app stays importable on Windows: `capture/` imports Vision only inside `capture/vision.py`.

## Review focus
1. A misread frame (for example the clock read as "79–87") must never become a goal. Test: `test_tracker_ignores_noise`.
2. A goal tapped by hand before the agent sees it must not be doubled. The clip goes to the existing goal. Test: `test_agent_does_not_double_manual_goal`.
3. Kick-off of a new match mid-run resets the baseline to the server score. Test: `test_tracker_reset`.
4. A clip whose window starts before the buffer (a goal in the first 15 s) uses what exists. Test: `test_pick_segments_clamps`.
5. The display hidden for a long time with no goal (a replay of a near miss) must not create a goal. Test: `test_tracker_hidden_without_change`.

## Tasks

### 1. Parser — `capture/scorebug.py`
- `Reading(clock: str | None, clock_seconds: int | None, home: int | None, away: int | None)` (dataclass).
  - `visible` is a property: `clock is not None`.
- `parse(boxes: list[tuple[float, float, float, float, str]]) -> Reading`.
  - Boxes are (x, y, w, h, text), normalised with y from the top.
  - Clock: `^\d{1,3}[:.]\d{2}$`.
  - Scores: `^\d{1,2}$` with centre x > 0.45. Centre y < 0.47 is home, otherwise away.
  - If more than one candidate matches, take the one with the largest box.
- Tests use the Vision output recorded from the footage spike.

### 2. Tracker — `capture/tracker.py`
- `Goal(side: str, home: int, away: int, goal_time: float, minute: int | None, detected_at: float)`.
- `ScoreTracker(hold_seconds=3.0, min_reads=3, min_gap=3.0, fallback_lead=10.0)`, with these methods:
  - `reset(home, away)`
  - `feed(t: float, r: Reading) -> Goal | None`
- Spec rules: exactly +1 on one side; held for hold_seconds and min_reads; goal time at the start of the last hidden stretch of at least min_gap since the old score was last seen, else first-seen minus fallback_lead; minute = last clock minute before goal_time, plus 1.
- The baseline comes from `reset`, or from the first reading that holds for hold_seconds.

### 3. Recorder and clips — `capture/recorder.py`
- `ffmpeg_command(source: Source, out_dir: Path, cfg: dict) -> list[str]`.
  - `Source(kind="device"|"file", value)`.
  - One input. Output 1: a segment muxer (`-f segment -segment_time N -segment_list segs.csv -segment_list_type csv -reset_timestamps 1`, mpegts, `h264_videotoolbox`, keyframes forced every N s, aac).
  - Output 2: the crop scaled to 560 px wide, `fps=read_fps`, `-f rawvideo -pix_fmt bgra pipe:1`.
- `read_segment_list(path) -> list[tuple[str, float, float]]`.
- `pick_segments(segments, start, end) -> list[str]`: segments overlapping [start, end], clamped to what exists.
- `cut_clip(seg_dir, names, start_offset, duration, out_path)`: concat demuxer, re-muxed to MP4 with `-c copy -movflags +faststart`. The tight trim uses `-ss`/`-t` on the concatenated input.
- `prune(seg_dir, segments, keep_after: float)`: deletes old segments.

### 4. HQ client — `capture/client.py`
- `HQClient(base_url, pin)`, with:
  - `live() -> dict | None`
  - `add_goal(side, minute) -> int`
  - `attach_clip(event_id, file) -> None`
- Uses urllib and JSON, with the `X-PIN` header. Raises `HQError(status, detail)`.

### 5. Agent — `capture/agent.py`, `capture/vision.py`, `capture/calibrate.py`, `capture/config.py`
- `config.load() -> dict`: the defaults merged with `data/config.json["capture"]`, plus the server URL and PIN from the app config.
- `vision.read(bgra: bytes, width, height) -> list[box]`, using a CGImage built from the raw buffer.
- `Agent(client, tracker, clips_dir, cfg)`, with `on_reading(t, reading)` and `on_goal(goal)`. Clip jobs are queued and cut when the stream time passes `goal_time + after + segment_seconds`.
  - It polls the live match at most every 2 s of wall time. A change of live match id resets the tracker to the server score.
  - A goal while no match is live is logged and ignored.
- The goal posting logic (manual already counted → attach to the newest clipless goal on that side) lives in a pure function, `decide(live_match, goal) -> ("add", None) | ("attach", event_id) | ("skip", reason)`, which is tested.
- CLI: `--file PATH`, `--device NAME`, `--list-devices`, `--server URL`, `--keep-segments`.
- `calibrate`: grabs one frame (`--file`/`--device`, `--at SECONDS`), saves the crop PNG and prints the Vision boxes and the parsed Reading.

### 6. End to end
- Scratch FIFA HQ (`FIFA_HQ_DATA` scratch folder, port 8010) with two teams and match 1 live.
- `python -m capture.agent --file _testFootage/... --server http://localhost:8010`.
- Expected: 5 auto goal events (away, home, home, away, away), each with a clip of about 23 s that shows the goal. The final score is 2–3.

### 7. Docs and release
- README "Capture agent" section and the CLAUDE.md "next phase" updated to what's built.
- `requirements.txt` gets the pyobjc packages with the `sys_platform == "darwin"` marker.
- `.gitignore` gets `data/` (already there).
- Commit and push.
