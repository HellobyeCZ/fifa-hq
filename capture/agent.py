"""Capture agent: watch the PS4 picture, log goals on the live match and attach a clip to each.

    .venv/bin/python -m capture.agent                    # the capture card (name from data/config.json, default GC311)
    .venv/bin/python -m capture.agent --file match.mp4   # a recording, as fast as the machine allows
    .venv/bin/python -m capture.agent --list-devices
"""
import argparse
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import recorder
from .client import HQClient, HQError
from .scorebug import parse
from .tracker import Goal, ScoreTracker


def decide(live_match: dict | None, goal: Goal) -> tuple[str, int | None | str]:
    """("add", None): post the goal. ("attach", event_id): the goal is already there (tapped by hand), only add
    the clip. ("skip", reason): nothing to do."""
    if not live_match:
        return "skip", "no live match"
    target = goal.home if goal.side == "home" else goal.away
    if live_match[f"{goal.side}_goals"] >= target:
        free = [e for e in live_match["events"] if e["type"] == "goal" and e["side"] == goal.side and not e.get("clip")]
        if free:
            return "attach", max(e["id"] for e in free)
        return "skip", "goal already has a clip"
    return "add", None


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
        self.live, self.match_id, self.last_poll = None, None, 0.0
        self.jobs: list[ClipJob] = []
        self.clip_count = 0

    def poll(self, force=False):
        if not force and time.monotonic() - self.last_poll < 2:
            return
        self.last_poll = time.monotonic()
        try:
            self.live = self.client.live()
        except (HQError, OSError) as e:
            self.log(f"can't reach FIFA HQ: {e}")
            return
        mid = self.live["id"] if self.live else None
        if mid != self.match_id:
            self.match_id = mid
            if self.live:
                self.tracker.reset(self.live["home_goals"], self.live["away_goals"])
                h, a = self.live["home"]["team"]["name"], self.live["away"]["team"]["name"]
                self.log(f"live match: {h} v {a} ({self.live['home_goals']}-{self.live['away_goals']})")
            else:
                self.log("no live match: watching, not logging goals")

    def on_reading(self, t: float, reading) -> None:
        self.poll()
        goal = self.tracker.feed(t, reading)
        if goal:
            self.on_goal(goal)
        self.run_jobs(t)

    def on_goal(self, goal: Goal) -> None:
        self.poll(force=True)
        action, arg = decide(self.live, goal)
        where = f"{fmt(goal.goal_time)} (seen {fmt(goal.detected_at)})"
        if action == "skip":
            self.log(f"score {goal.home}-{goal.away} at {where}: {arg}")
            return
        try:
            event_id = self.client.add_goal(goal.side, goal.minute) if action == "add" else arg
        except (HQError, OSError) as e:
            self.log(f"couldn't log the goal {goal.home}-{goal.away}: {e}")
            return
        self.log(f"GOAL {goal.side} {goal.home}-{goal.away}, minute {goal.minute}, at {where}"
                 f"{' (already logged by hand)' if action == 'attach' else ''}")
        self.jobs.append(ClipJob(goal, event_id, self.match_id, goal.goal_time - self.cfg["before"],
                                 goal.goal_time + self.cfg["after"]))

    def run_jobs(self, t: float, final=False) -> None:
        if not self.jobs:
            if int(t) % 30 == 0:
                self._prune(t)
            return
        segs = recorder.read_segment_list(self.seg_dir / "segs.csv")
        written_to = segs[-1][2] if segs else 0.0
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

    def _prune(self, t: float) -> None:
        keep_after = t - self.cfg["buffer_minutes"] * 60
        if self.jobs:
            keep_after = min(keep_after, min(j.start for j in self.jobs))
        recorder.prune(self.seg_dir, recorder.read_segment_list(self.seg_dir / "segs.csv"), keep_after)


def fmt(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 60:02d}:{t % 60:02d}"


def resolve_device(fragment: str) -> str:
    """avfoundation index for a device name fragment ("GC311"); an index is returned as is."""
    if str(fragment).isdigit():
        return str(fragment)
    for line in recorder.list_devices().splitlines():
        if fragment.lower() in line.lower() and line.startswith("["):
            return line[1:line.index("]")]
    raise SystemExit(f"No capture device matching {fragment!r}. Is the card plugged in? Try --list-devices.")


def main(argv=None) -> int:
    from . import config
    p = argparse.ArgumentParser(prog="capture.agent", description="Read the score from the PS4 picture and log goals.")
    p.add_argument("--file", help="read a recording instead of the capture card")
    p.add_argument("--device", help="capture device name fragment or index (default from config: GC311)")
    p.add_argument("--server", help="FIFA HQ address (default http://localhost:<port>)")
    p.add_argument("--list-devices", action="store_true", help="list capture devices and exit")
    p.add_argument("--keep-segments", action="store_true", help="don't delete the buffer when stopping")
    args = p.parse_args(argv)
    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg is needed: brew install ffmpeg")
    if args.list_devices:
        print(recorder.list_devices())
        return 0
    from . import vision  # macOS only

    cfg = config.load()
    source = recorder.Source("file", args.file) if args.file else \
        recorder.Source("device", resolve_device(args.device or cfg["device"]))
    seg_dir = Path(cfg["segments_dir"]) / time.strftime("%Y%m%d-%H%M%S")
    seg_dir.mkdir(parents=True, exist_ok=True)
    client = HQClient(args.server or cfg["server"], cfg["pin"])
    agent = Agent(client, cfg, seg_dir, Path(cfg["clips_dir"]))
    w, h, fps = cfg["read_width"], cfg["read_height"], cfg["read_fps"]
    size = w * h * 4
    print(f"Capture agent: reading {'file ' + args.file if args.file else 'device ' + source.value}, "
          f"FIFA HQ at {client.base}. Ctrl+C to stop.")
    proc = subprocess.Popen(recorder.ffmpeg_command(source, seg_dir, cfg), stdout=subprocess.PIPE)
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            agent.on_reading(i / fps, parse(vision.read(buf, w, h)))
            i += 1
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        proc.terminate() if proc.poll() is None else None
        proc.wait()
        agent.run_jobs(i / fps, final=True)
        if not args.keep_segments:
            shutil.rmtree(seg_dir, ignore_errors=True)
    print(f"done: {fmt(i / fps)} of video read")
    return 0


if __name__ == "__main__":
    sys.exit(main())
