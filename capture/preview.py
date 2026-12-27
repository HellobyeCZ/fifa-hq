"""See what the vision model sees: the picture with footballers, controller triangles, the ball and its path, and the
mini-map as it is read, drawn on top. For looking only: it logs nothing and needs no FIFA HQ.

    .venv/bin/python -m capture.preview                                  # the capture card, live (q closes it)
    .venv/bin/python -m capture.preview --file match.mkv --at 1060       # a recording, in the window
    .venv/bin/python -m capture.preview --file match.mkv --at 1060 --seconds 12 --out seen.mp4   # to a video

Don't run it while the capture agent reads the card. Live, it shows the newest frame and skips what it can't keep up
with. Needs requirements-vision.txt."""
import argparse
import subprocess
import threading
import time
from collections import deque
from math import hypot

import cv2
import numpy as np

from . import attribution, config, minimap, recorder, scorer_colour, tracking
from .agent import resolve_device, stop

W, H = 1920, 1080
FPS = 15
BGR = {"red": (60, 60, 255), "blue": (255, 150, 40), "yellow": (40, 225, 255), "violet": (255, 90, 190)}
PLAIN, WHITE, DARK, BALL = (165, 165, 165), (255, 255, 255), (28, 20, 14), (90, 255, 90)
MAP = (1360, 760, 525, 290)   # the mini-map as read, drawn big: x, y, width, height


class Newest:
    """The newest frame of a live source: a reader thread keeps ffmpeg's pipe empty, so the picture never lags."""

    def __init__(self, pipe, size):
        self.pipe, self.size, self.buf, self.n, self.ended = pipe, size, None, 0, False
        self.fresh = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while True:
            buf = self.pipe.read(self.size)
            with self.fresh:
                if len(buf) < self.size:
                    self.ended = True
                else:
                    self.buf, self.n = buf, self.n + 1
                self.fresh.notify()
            if self.ended:
                return

    def next(self, after: int):
        with self.fresh:
            self.fresh.wait_for(lambda: self.n > after or self.ended, timeout=10)
            return (self.buf, self.n) if self.n > after else (None, after)


def text(img, s, at, colour=WHITE, size=0.7, thick=2):
    cv2.putText(img, s, at, cv2.FONT_HERSHEY_SIMPLEX, size, DARK, thick + 3, cv2.LINE_AA)
    cv2.putText(img, s, at, cv2.FONT_HERSHEY_SIMPLEX, size, colour, thick, cv2.LINE_AA)


def at_ball(frame, ball):
    """(footballer nearest the ball, within reach) or None."""
    near = [(hypot(ball[0] - p.feet[0], ball[1] - p.feet[1]) / p.height, p) for p in frame.people if p.height > 0] if ball else []
    d, p = min(near, key=lambda x: x[0], default=(9, None))
    return p if d <= attribution.REACH else None


def draw(img, seen, mini, note: str):
    """The last readings (oldest first) and the current mini-map on the current picture."""
    now = seen[-1]
    tracking.track(list(seen), FPS)
    trail = attribution.ball_track(list(seen), FPS)
    px = lambda p: (int(p[0] * H), int(p[1] * H))
    for f in now.people:   # where he came from
        way = [px(p.feet) for g in seen for p in g.people if p.track == f.track]
        if len(way) > 1:
            cv2.polylines(img, [np.array(way, np.int32)], False, BGR.get(f.colour, PLAIN), 2, cv2.LINE_AA)
    owner = at_ball(now, trail[-1])
    for p in now.people:
        x0, y0, x1, y1 = (int(v * H) for v in p.box)
        c = BGR.get(p.colour, PLAIN)
        cv2.rectangle(img, (x0, y0), (x1, y1), c, 4 if p.colour else 1, cv2.LINE_AA)
        if p.colour:
            text(img, p.colour, (x0 - 6, y1 + 26), c)
        if p is owner:
            cv2.ellipse(img, px(p.feet), (34, 13), 0, 0, 360, BALL, 3, cv2.LINE_AA)
    pts = [px(b) for b in trail if b]
    for i in range(1, len(pts)):
        cv2.line(img, pts[i - 1], pts[i], BALL, 1 + 3 * i // len(pts), cv2.LINE_AA)
    for x, y, _ in now.balls:
        cv2.circle(img, px((x, y)), 14, (120, 160, 120), 1, cv2.LINE_AA)
    if trail[-1]:
        cv2.circle(img, px(trail[-1]), 17, BALL, 3, cv2.LINE_AA)

    x, y, w, h = MAP
    img[y:y + h, x:x + w] = (img[y:y + h, x:x + w] * 0.25 + np.array(DARK) * 0.75).astype(np.uint8)
    cv2.rectangle(img, (x, y), (x + w, y + h), PLAIN, 1)
    cv2.line(img, (x + w // 2, y), (x + w // 2, y + h), (90, 90, 90), 1)
    spot = lambda a, b: (int(x + a / 105 * w), int(y + b / 68 * h))
    if mini.shown:
        for d in mini.dots:
            c = BGR.get(d.glow, WHITE if d.highlighted else PLAIN)
            if d.shape == "circle":
                cv2.circle(img, spot(d.x, d.y), 8, c, -1 if d.highlighted else 2, cv2.LINE_AA)
            else:
                cv2.drawMarker(img, spot(d.x, d.y), c, cv2.MARKER_TRIANGLE_UP, 15, 2, cv2.LINE_AA)
        if mini.ball:
            cv2.drawMarker(img, spot(*mini.ball[:2]), BALL, cv2.MARKER_CROSS, 20, 3, cv2.LINE_AA)
    text(img, "Mini-map as read" if mini.shown else "Mini-map: faded or hidden", (x + 8, y - 10), size=0.65)

    cv2.rectangle(img, (560, 14), (1360, 104), DARK, -1)
    text(img, f"YOLO11s: {len(now.people)} people, ball {'seen' if now.balls else 'not seen'}. {note}", (576, 48), size=0.65)
    who = "nobody" if owner is None else owner.colour or "a player with no triangle read"
    text(img, f"At the ball: {who}", (576, 88), BGR.get(owner.colour if owner else None, WHITE), 0.75)
    return img


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="capture.preview", description="Show what the vision model sees.")
    p.add_argument("--file", help="a recording instead of the capture card")
    p.add_argument("--at", type=float, default=0, help="seconds into the file")
    p.add_argument("--seconds", type=float, help="stop after this many seconds")
    p.add_argument("--out", help="write a video instead of opening a window (every frame, with --file)")
    p.add_argument("--device")
    args = p.parse_args(argv)
    why = scorer_colour.available()
    if why:
        raise SystemExit(why)
    cfg = config.load()
    live = not args.file
    if live:
        dev = resolve_device(args.device or cfg["device"])
        size, fps = recorder.resolve_mode(cfg, dev)
        src = ["-f", "avfoundation", "-framerate", str(fps), "-pixel_format", cfg.get("pixel_format") or "uyvy422",
               "-video_size", size, "-i", f"{dev}:none"]
    else:
        src = [*([] if args.out else ["-re"]), "-ss", str(args.at), "-i", args.file]
    limit = ["-t", str(args.seconds)] if args.seconds else []
    print("loading the model...")
    finder = scorer_colour.Finder()
    finder.detect(np.zeros((H, W, 3), np.uint8), 0)
    proc = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", *src, *limit, "-vf",
                             f"fps={FPS},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"], stdout=subprocess.PIPE)
    n = W * H * 3
    newest = None if args.out else Newest(proc.stdout, n)
    writer = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                               "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-vf", "scale=1280:-2", "-c:v", "libx264", "-crf", "21",
                               "-pix_fmt", "yuv420p", "-movflags", "+faststart", args.out], stdin=subprocess.PIPE) if args.out else None
    seen, times, count, at = deque(maxlen=FPS), deque(maxlen=30), 0, 0
    title = "FIFA HQ: what the model sees (q closes)"
    if not args.out:
        print("showing it; press q in the window to close")
        cv2.namedWindow(title, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(title, 1280, 720)
    try:
        while True:
            if newest:
                buf, at = newest.next(at)
            else:
                buf = proc.stdout.read(n)
            if not buf or len(buf) < n:
                break
            began = time.monotonic()
            img = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
            seen.append(finder.detect(img, count / FPS))
            mini = minimap.read(img)
            times.append(time.monotonic() - began)
            count += 1
            ms = 1000 * sum(times) / len(times)
            draw(img, seen, mini, f"{ms:.0f} ms a frame")
            if writer:
                writer.stdin.write(img.tobytes())
                continue
            cv2.imshow(title, img)
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27) or cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) < 1:
                break
    except KeyboardInterrupt:
        pass
    finally:
        stop(proc)
        if writer:
            writer.stdin.close()
            writer.wait()
        else:
            cv2.destroyAllWindows()
    print(f"{count} frames" + (f", saved to {args.out}" if args.out else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
