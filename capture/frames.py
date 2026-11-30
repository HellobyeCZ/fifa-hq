"""Frames for analysis: decode a window of the buffered video into raw pictures, one at a time.

`best_buffer()` picks the analysis buffer (`hq/`, high quality) when it has video, else the clip
buffer. `levels` handles a picture whose colours arrive washed out: "as_tagged" trusts the video's own range flag
(ffmpeg then gives true 0-255 RGB), "expand" stretches 16-235 to 0-255 for a chain that sends limited range
flagged as full (the PS4's RGB Range against the capture card's). `levels()` tells which one a picture needs."""
import json
import subprocess
import tempfile
from pathlib import Path

from . import recorder

LEVELS = ("as_tagged", "expand")
LO, HI = 16 / 255, 235 / 255
EXPAND = ("colorlevels=" + ":".join(f"{c}imin={LO:.4f}" for c in "rgb") + ":"
          + ":".join(f"{c}imax={HI:.4f}" for c in "rgb"))


def command(listing: str, offset: float, duration: float, fps: float | None = None,
            size: tuple[int, int] | None = None, levels: str = "as_tagged", pix_fmt: str = "bgr24") -> list[str]:
    """ffmpeg reading `duration` seconds from `offset` into the concat `listing`, as raw `pix_fmt` frames on
    stdout; `fps` and `size` resample (None keeps the video's own)."""
    if levels not in LEVELS:
        raise ValueError(f"levels must be one of {', '.join(LEVELS)}")
    vf = ([f"fps={fps}"] if fps else []) + ([f"scale={size[0]}:{size[1]}"] if size else [])
    if levels == "expand":
        vf += ["format=rgb24", EXPAND]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing,
           "-ss", f"{offset:.2f}", "-t", f"{duration:.2f}"]
    if vf:
        cmd += ["-vf", ",".join(vf)]
    return cmd + ["-f", "rawvideo", "-pix_fmt", pix_fmt, "-"]


def best_buffer(seg_dir: Path) -> Path:
    """The analysis buffer when it has video in it, else the clip buffer."""
    hq = recorder.analysis_dir(seg_dir)
    return hq if recorder.read_segment_list(hq / "segs.csv") else Path(seg_dir)


def parse_size(probe_json: str) -> tuple[int, int]:
    """(width, height) from ffprobe's JSON (an MPEG-TS segment lists the stream under its program too)."""
    stream = json.loads(probe_json)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def picture_size(path: Path) -> tuple[int, int]:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "json", str(path)], capture_output=True, text=True)
    return parse_size(r.stdout)


def window(seg_dir: Path, segments, start: float, end: float, fps: float | None = None,
           size: tuple[int, int] | None = None, levels: str = "as_tagged", pix_fmt: str = "bgr24", bpp: int = 3):
    """Yield the frames between `start` and `end` (stream seconds) from the segments of `seg_dir`, as raw bytes
    of `size` (default: the video's own) with `bpp` bytes per pixel. Nothing if no segment covers the window."""
    chosen = [(n, s, e) for n, s, e in segments if e > start and s < end]
    if not chosen:
        return
    w, h = size or picture_size(Path(seg_dir) / chosen[0][0])
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        for n, _, _ in chosen:
            f.write(f"file '{(Path(seg_dir) / n).as_posix()}'\n")
        listing = f.name
    offset = max(0.0, start - chosen[0][1])
    p = subprocess.Popen(command(listing, offset, end - max(start, chosen[0][1]), fps, size, levels, pix_fmt),
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n = w * h * bpp
    try:
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                return
            yield buf
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
        Path(listing).unlink(missing_ok=True)


def histogram(buf: bytes) -> list[int]:
    return [buf.count(bytes([v])) for v in range(256)]


def levels(hist: list[int], tail: float = 0.0005) -> tuple[int, int, bool]:
    """(darkest, brightest, washed out) of a picture's 0-255 histogram, ignoring the last 0.05% at each end.
    Washed out: nothing near black AND nothing near white over seconds of gameplay (white lines and text are
    always there), the sign of limited range shown as full: set "levels": "expand"."""
    total = sum(hist)
    if not total:
        return 0, 0, False
    cut = total * tail
    acc, dark = 0, 0
    for v in range(256):
        acc += hist[v]
        if acc > cut:
            dark = v
            break
    acc, bright = 0, 255
    for v in range(255, -1, -1):
        acc += hist[v]
        if acc > cut:
            bright = v
            break
    return dark, bright, dark >= 8 and bright <= 247
