"""Check the score crop on a real picture: saves the crop and prints what is read from it.

    .venv/bin/python -m capture.calibrate --file match.mp4 --at 125
    .venv/bin/python -m capture.calibrate            # one frame from the capture card
"""
import argparse
import subprocess
from pathlib import Path

from . import config, recorder
from .agent import resolve_device
from .scorebug import ScoreReader


def main(argv=None):
    p = argparse.ArgumentParser(prog="capture.calibrate")
    p.add_argument("--file")
    p.add_argument("--device")
    p.add_argument("--at", type=float, default=0, help="seconds into the file")
    p.add_argument("--out", default="calibration.png")
    args = p.parse_args(argv)
    from . import vision
    cfg = config.load()
    x, y, w, h = cfg["crop"]
    vf = f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},scale={cfg['read_width']}:{cfg['read_height']}:flags=lanczos"
    if args.file:
        src = ["-ss", str(args.at), "-i", args.file]
    else:
        dev = resolve_device(args.device or cfg["device"])
        size, fps = recorder.resolve_mode(cfg, dev)
        src = ["-f", "avfoundation", "-framerate", str(fps), "-video_size", size, "-i", f"{dev}:none"]
    base = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + src + ["-frames:v", "1", "-vf", vf]
    subprocess.run(base + [args.out], check=True)
    raw = subprocess.run(base + ["-f", "rawvideo", "-pix_fmt", "bgra", "pipe:1"], check=True, capture_output=True).stdout
    boxes = vision.read(raw, cfg["read_width"], cfg["read_height"])
    print(f"crop saved to {Path(args.out).resolve()} (crop {cfg['crop']} of the picture)")
    for b in boxes:
        print(f"  x={b[0]:.2f} y={b[1]:.2f} w={b[2]:.2f} h={b[3]:.2f}  {b[4]!r}")
    print(f"reading: {vision.read_frame(ScoreReader(), raw, cfg['read_width'], cfg['read_height'])}")


if __name__ == "__main__":
    main()
