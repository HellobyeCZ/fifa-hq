"""Match recordings uploaded on /hq: saved to data/uploads and read by the capture agent for that one match.

The agent runs as a separate process (`python -m capture.agent --file ... --match ID`), exactly as it would for a
recording on the command line, and posts goals and clips back to this server. macOS only (it uses Vision).
"""
import os
import subprocess
import sys
import time
from pathlib import Path

from . import config

UPLOADS = config.DATA_DIR / "uploads"
JOBS: dict[int, dict] = {}


def supported() -> bool:
    return sys.platform == "darwin"


def new_path(match_id: int, filename: str) -> Path:
    UPLOADS.mkdir(parents=True, exist_ok=True)
    ext = Path(filename or "").suffix.lower()
    ext = ext if ext in (".mp4", ".mov", ".m4v", ".mkv", ".ts", ".webm") else ".mp4"
    return UPLOADS / f"m{match_id}_{time.strftime('%Y%m%d-%H%M%S')}{ext}"


def running(match_id: int) -> bool:
    j = JOBS.get(match_id)
    return bool(j and j["proc"].poll() is None)


def start(match_id: int, path: Path, port: int) -> None:
    log = path.with_suffix(".log")
    cmd = [sys.executable, "-m", "capture.agent", "--file", str(path), "--match", str(match_id),
           "--server", f"http://localhost:{port}"]
    with open(log, "w") as out:
        proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, cwd=config.ROOT, env=os.environ.copy())
    JOBS[match_id] = {"proc": proc, "log": log, "file": path.name, "started": time.time()}


def status() -> dict[int, dict]:
    """Per match: state (running, done, failed), goals found so far, and the last line the agent printed."""
    out = {}
    for mid, j in JOBS.items():
        rc = j["proc"].poll()
        try:
            lines = [ln.strip() for ln in j["log"].read_text(errors="replace").splitlines() if ln.strip()]
        except OSError:
            lines = []
        out[mid] = {"state": "running" if rc is None else "done" if rc == 0 else "failed",
                    "goals": sum(ln.startswith("GOAL") for ln in lines),
                    "line": lines[-1] if lines else "", "file": j["file"]}
    return out
