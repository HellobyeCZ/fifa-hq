"""Check the picture the analysis gets: the card's modes, the frame rate that really arrives, washed-out colours,
and a full-resolution still to look at the player indicators.

    .venv/bin/python -m capture.check                       # the capture card (a few seconds of a match on screen)
    .venv/bin/python -m capture.check --file match.mp4 --at 165
    .venv/bin/python -m capture.check --levels expand       # the still as it looks with "levels": "expand"
"""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

from . import config, frames, recorder
from .agent import resolve_device


def main(argv=None):
    p = argparse.ArgumentParser(prog="capture.check")
    p.add_argument("--file")
    p.add_argument("--at", type=float, default=0, help="seconds into the file")
    p.add_argument("--device")
    p.add_argument("--seconds", type=float, default=4)
    p.add_argument("--levels", choices=frames.LEVELS, help="default from config")
    p.add_argument("--out", default="check.png")
    args = p.parse_args(argv)
    cfg = config.load()
    levels = args.levels or cfg.get("levels", "as_tagged")
    if args.file:
        src = ["-ss", str(args.at), "-i", args.file]
        fps = None
    else:
        dev = resolve_device(args.device or cfg["device"])
        modes = recorder.probe_modes(dev)
        if modes:
            print("the card offers:")
            for w, h, lo, hi in modes:
                print(f"  {w}x{h} at {lo:g}-{hi:g} fps")
        else:
            print("the card didn't list its modes (plugged in? camera access allowed for Terminal?)")
        size, fps = recorder.resolve_mode(cfg, dev)
        print(f"capturing at {size}, {fps:g} fps" + ("" if cfg.get("framerate") == "auto" else " (set in config)"))
        src = ["-f", "avfoundation", "-framerate", str(fps), "-video_size", size]
        if cfg.get("pixel_format"):
            src += ["-pixel_format", cfg["pixel_format"]]
        src += ["-i", f"{dev}:none"]

    with tempfile.TemporaryDirectory() as tmp:
        clip = Path(tmp) / "check.mkv"
        r = subprocess.run(["ffmpeg", "-hide_banner", "-y", *src, "-t", str(args.seconds), "-an", "-c:v", "libx264",
                            "-preset", "ultrafast", "-crf", str(cfg.get("analysis_crf", 14)), str(clip)], capture_output=True, text=True)
        if r.returncode != 0 or not clip.exists():
            raise SystemExit(f"couldn't read the picture: {r.stderr.strip()[-400:]}")
        stream = re.search(r"Stream #0:0.*?Video: (.*)", r.stderr)
        if stream:
            print(f"the picture arrives as: {stream.group(1).strip()}")
        probe = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height,nb_read_frames,color_range", "-of", "csv=p=0", str(clip)],
                               capture_output=True, text=True).stdout.strip().split(",")
        w, h, rng, n = probe[0], probe[1], probe[2], int(probe[3])
        print(f"recorded {w}x{h}, range {rng}: {n} frames in {args.seconds:g} s = {n / args.seconds:.1f} fps"
              + (f" (asked for {fps:g})" if fps else ""))
        vf = "fps=2,scale=960:540" + (f",format=rgb24,{frames.EXPAND}" if levels == "expand" else "")
        raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(clip), "-vf", vf,
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        dark, bright, washed = frames.levels(frames.histogram(raw))
        print(f"darkest {dark}, brightest {bright} (0-255) with levels {levels!r}")
        if washed:
            print('  washed out: nothing near black or white. Set the PS4 RGB Range to Limited, or add '
                  '"levels": "expand" to the capture section of data/config.json')
        else:
            print("  levels look right")
        still = ["-vf", f"format=rgb24,{frames.EXPAND}"] if levels == "expand" else []
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-sseof", "-0.5", "-i", str(clip),
                        *still, "-frames:v", "1", args.out], check=True)
    print(f"still saved to {Path(args.out).resolve()}: zoom in on a player indicator to check its colour")


if __name__ == "__main__":
    main()
