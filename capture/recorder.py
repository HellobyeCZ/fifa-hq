"""ffmpeg: record the picture in short segments (a rolling buffer) and pipe the score corner out for reading."""
import csv
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Source:
    kind: str    # device | file
    value: str   # avfoundation device index or name, or a file path


def ffmpeg_command(source: Source, out_dir: Path, cfg: dict) -> list[str]:
    n = cfg.get("segment_seconds", 2)
    x, y, w, h = cfg.get("crop", [0, 0, 0.22, 0.18])
    width, height = cfg.get("read_width", 560), cfg.get("read_height", 256)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    if source.kind == "device":
        audio = cfg.get("audio_device", source.value)
        cmd += ["-f", "avfoundation", "-framerate", str(cfg.get("framerate", 30)),
                "-video_size", cfg.get("video_size", "1920x1080"), "-i", f"{source.value}:{audio}"]
    else:
        cmd += ["-i", source.value]
    cmd += ["-map", "0:v:0", "-map", "0:a:0?",
            "-c:v", "h264_videotoolbox", "-b:v", cfg.get("bitrate", "6M"), "-pix_fmt", "yuv420p",
            "-force_key_frames", f"expr:gte(t,n_forced*{n})", "-c:a", "aac", "-b:a", "160k",
            "-f", "segment", "-segment_time", str(n), "-segment_format", "mpegts",
            "-segment_list", str(out_dir / "segs.csv"), "-segment_list_type", "csv", "-reset_timestamps", "1",
            str(out_dir / "seg_%06d.ts")]
    cmd += ["-map", "0:v:0", "-vf", f"fps={cfg.get('read_fps', 2)},crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},"
            f"scale={width}:{height}:flags=lanczos", "-f", "rawvideo", "-pix_fmt", "bgra", "pipe:1"]
    return cmd


def read_segment_list(path: Path) -> list[tuple[str, float, float]]:
    if not Path(path).exists():
        return []
    with open(path, newline="") as f:
        return [(r[0], float(r[1]), float(r[2])) for r in csv.reader(f) if len(r) >= 3]


def pick_segments(segments, start: float, end: float) -> list[str]:
    """Segments overlapping [start, end]; whatever exists when the window reaches past the buffer."""
    return [name for name, s, e in segments if e > start and s < end]


def cut_clip(seg_dir: Path, segments, start: float, end: float, out_path: Path) -> bool:
    """Join the buffered segments covering [start, end] into one MP4 (no re-encoding). False if none exist."""
    chosen = [(n, s, e) for n, s, e in segments if e > start and s < end]
    if not chosen:
        return False
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        for n, _, _ in chosen:
            f.write(f"file '{(Path(seg_dir) / n).as_posix()}'\n")
        listing = f.name
    offset = max(0.0, start - chosen[0][1])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".part.mp4")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                        "-i", listing, "-ss", f"{offset:.2f}", "-t", f"{end - max(start, chosen[0][1]):.2f}",
                        "-c", "copy", "-movflags", "+faststart", str(tmp)], capture_output=True, text=True)
    Path(listing).unlink(missing_ok=True)
    if r.returncode != 0 or not tmp.exists():
        raise RuntimeError(f"ffmpeg could not cut the clip: {r.stderr.strip()[:300]}")
    tmp.replace(out_path)
    return True


def prune(seg_dir: Path, segments, keep_after: float) -> None:
    """Delete buffered segments that end before `keep_after` (stream seconds)."""
    for name, _, end in segments:
        if end < keep_after:
            (Path(seg_dir) / name).unlink(missing_ok=True)


def list_devices() -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                       capture_output=True, text=True)
    return "\n".join(line.split("] ", 1)[-1] for line in r.stderr.splitlines() if "AVFoundation" in line or "] [" in line)
