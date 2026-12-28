"""ffmpeg: record the picture in short segments (a rolling buffer) and pipe the score corner out for reading.

Two buffers: the clip buffer (`seg_*.ts` + `segs.csv`, small H.264 4:2:0 that browsers play) and, with
`analysis` on, the analysis buffer in `hq/` (the same picture at high quality, in the colour format the card
sends, for reading the small player indicators). Both are rolling: old segments are pruned."""
import csv
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Source:
    kind: str    # device | file
    value: str   # avfoundation device index or name, or a file path


ANALYSIS = "hq"   # the analysis buffer's folder inside the run's segment folder


def analysis_dir(seg_dir: Path) -> Path:
    return Path(seg_dir) / ANALYSIS


MODE = re.compile(r"(\d+)x(\d+)@\[([\d.]+) ([\d.]+)\]fps")


def parse_modes(text: str) -> list[tuple[int, int, float, float]]:
    """The modes avfoundation lists when asked for one the device lacks: (width, height, min fps, max fps)."""
    return [(int(w), int(h), float(lo), float(hi)) for w, h, lo, hi in MODE.findall(text)]


def best_mode(modes, want: str = "1920x1080", max_fps: float = 60) -> tuple[str, float] | None:
    """(size, fps) to capture at: the wanted size at the highest rate up to `max_fps` (the rate as the device
    lists it: avfoundation refuses 60 for 60.00024), else the largest picture. None if nothing fits."""
    slack = 0.01   # 60.00024 counts as 60
    ok = [(w, h, hi if hi <= max_fps + slack else float(max_fps)) for w, h, lo, hi in modes if lo <= max_fps + slack]
    if not ok:
        return None
    wanted = [m for m in ok if f"{m[0]}x{m[1]}" == want]
    if wanted:
        w, h, fps = max(wanted, key=lambda m: m[2])
    else:
        w, h, fps = max(ok, key=lambda m: (m[0] * m[1], m[2]))
    return f"{w}x{h}", fps


def probe_modes(device: str) -> list[tuple[int, int, float, float]]:
    """Ask the capture device for its modes (asks for an impossible size: avfoundation then lists them)."""
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-f", "avfoundation", "-framerate", "1", "-video_size", "1x1",
                            "-i", f"{device}:none", "-t", "0.1", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return parse_modes(r.stderr)


def resolve_mode(cfg: dict, device: str, probe=probe_modes) -> tuple[str, float]:
    """(video size, frame rate) for the card. `framerate` "auto" asks the card and takes the configured size at its
    highest rate up to 60 fps; 30 fps if the card doesn't answer. A number in the config is used as it is."""
    size = cfg.get("video_size", "1920x1080")
    if cfg.get("framerate", "auto") != "auto":
        return size, cfg["framerate"]
    return best_mode(probe(device), want=size) or (size, 30)


def ffmpeg_command(source: Source, out_dir: Path, cfg: dict) -> list[str]:
    n = cfg.get("segment_seconds", 2)
    x, y, w, h = cfg.get("crop", [0, 0, 0.22, 0.18])
    width, height = cfg.get("read_width", 560), cfg.get("read_height", 256)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    rate = []
    if source.kind == "device":
        audio = cfg.get("audio_device") or source.value
        fps = cfg.get("framerate", 30)
        cmd += ["-f", "avfoundation", "-framerate", str(30 if fps == "auto" else fps),
                "-video_size", cfg.get("video_size", "1920x1080")]
        # avfoundation reports some cards at 1,000,000 fps: without a rate every segment fills with copies of each frame
        rate = ["-r", f"{round(30 if fps == 'auto' else fps, 2):g}"]
        if cfg.get("pixel_format"):
            cmd += ["-pixel_format", cfg["pixel_format"]]
        if cfg.get("sound_pipe"):   # recorded by capture.sound: avfoundation in ffmpeg loses about 15% of the card's sound
            cmd += ["-i", f"{source.value}:none", "-thread_queue_size", "1024", "-f", "s16le", "-ar", "48000", "-ac", "2",
                    "-i", cfg["sound_pipe"]]
        else:
            cmd += ["-i", f"{source.value}:{audio}"]
    else:
        cmd += ["-i", source.value]
    cmd += ["-map", "0:v:0", "-map", "1:a:0" if source.kind == "device" and cfg.get("sound_pipe") else "0:a:0?",
            "-c:v", "h264_videotoolbox", *rate, "-b:v", cfg.get("bitrate", "6M"), "-pix_fmt", "yuv420p",
            "-force_key_frames", f"expr:gte(t,n_forced*{n})", "-c:a", "aac", "-b:a", "160k",
            "-f", "segment", "-segment_time", str(n), "-segment_format", "mpegts",
            "-segment_list", str(out_dir / "segs.csv"), "-segment_list_type", "csv", "-reset_timestamps", "1",
            str(out_dir / "seg_%06d.ts")]
    if cfg.get("analysis"):
        hq = analysis_dir(out_dir)
        # the card's own colour format (4:2:0 or 4:2:2): converting it would only resample the colours
        cmd += ["-map", "0:v:0", "-c:v", "libx264", *rate, "-preset", "ultrafast", "-crf", str(cfg.get("analysis_crf", 14)),
                "-force_key_frames", f"expr:gte(t,n_forced*{n})",
                "-f", "segment", "-segment_time", str(n), "-segment_format", "mpegts",
                "-segment_list", str(hq / "segs.csv"), "-segment_list_type", "csv", "-reset_timestamps", "1",
                str(hq / "seg_%06d.ts")]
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
