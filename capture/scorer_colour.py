"""The scorer's controller colour from the video of a goal: YOLO finds the footballers and the ball in each frame,
`indicators` reads the marker above each footballer, `attribution.decide` follows the ball to the kick and decides
(or says why not). Needs requirements-vision.txt and the model file; `available()` says whether it can run.

Ultralytics YOLO is AGPL-3.0, like this project."""
from pathlib import Path

from . import attribution, frames as framesmod

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "models" / "yolo" / "yolo11s.pt"
BEFORE, AFTER = 4.0, 0.5   # seconds around the clock stopping (the shot is 1-3 s before; after it, celebrations)
FPS = 15
PITCH = (0.11, 0.86)                  # the score display above and the name bars below are not the pitch
RADAR = (0.414, 0.785, 0.586, 0.981)  # the mini-map, bottom centre (x0, y0, x1, y1 as fractions)
BALL_MAX_W = 0.025                    # of the picture's width: a bigger "ball" is a crest or a head
PERSON_MAX_H = 0.25                   # of the picture's height: bigger is a close-up (replay, celebration)


WHITE_R = 5 / 720          # the patch looked at around a ball guess: radius, of the picture's height
WHITE_MIN = 2              # white pixels needed in it, at 720p (scaled with the picture's area)


def looks_white(img, cx: float, cy: float) -> bool:
    """A ball guess with white around it. YOLO's false balls in EA FC (dark grass patches, worn marks, yellow
    boots, the coloured triangles) aren't white; measured on 385 guesses labelled by eye in the 720p final: 24 of
    25 real balls kept, 320 of 360 false ones dropped. (An orange winter ball would be dropped too.)"""
    import cv2
    h = img.shape[0]
    r = max(2, round(WHITE_R * h))
    x, y = int(round(cx)), int(round(cy))
    patch = img[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    white = int(((hsv[..., 1] < 70) & (hsv[..., 2] > 170)).sum())
    return white >= WHITE_MIN * (h / 720) ** 2


def available(model: Path = MODEL) -> str | None:
    """None when it can run, else why not."""
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
        import ultralytics  # noqa: F401
    except ImportError:
        return "the vision extras aren't installed (pip install -r requirements-vision.txt)"
    if not Path(model).exists():
        return f"no model at {model}"
    return None


def on_pitch(cx: float, cy: float, w: int, h: int) -> bool:
    if not PITCH[0] * h <= cy <= PITCH[1] * h:
        return False
    return not (RADAR[0] * w <= cx <= RADAR[2] * w and RADAR[1] * h <= cy <= RADAR[3] * h)


class Finder:
    def __init__(self, model: Path = MODEL, imgsz: int = 1280):
        from ultralytics import YOLO, settings
        settings.update({"sync": False})   # no analytics
        import torch
        self.model = YOLO(str(model))
        self.imgsz = imgsz
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"

    def detect(self, img, t: float) -> attribution.Frame:
        """One picture (BGR array) as footballers with their markers and ball candidates, in frame heights."""
        from . import indicators
        h, w = img.shape[:2]
        r = self.model.predict(img, imgsz=self.imgsz, conf=0.05, classes=[0, 32], device=self.device, verbose=False)[0]
        f = attribution.Frame(t)
        for c, p, b in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist()):
            x0, y0, x1, y1 = b
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if not on_pitch(cx, cy, w, h):
                continue
            if int(c) == 32 and x1 - x0 <= BALL_MAX_W * w and looks_white(img, cx, cy):
                f.balls.append((cx / h, cy / h, p))
            elif int(c) == 0 and p >= 0.25 and y1 - y0 <= PERSON_MAX_H * h:
                f.people.append(attribution.Person((x0 / h, y0 / h, x1 / h, y1 / h), indicators.marker(img, b)))
        return f

    def frames(self, pictures, size, t0: float, fps: float = FPS):
        import numpy as np
        w, h = size
        for i, buf in enumerate(pictures):
            yield self.detect(np.frombuffer(buf, np.uint8).reshape(h, w, 3), t0 + i / fps)

    def colour(self, seg_dir, segments, freeze: float | None, pair, others, levels: str = "as_tagged"):
        """(colour or None, why) for the goal whose clock stopped at `freeze` (stream seconds), in the buffered
        video. Without that time it doesn't guess: looking past the goal finds the celebration, not the shot."""
        if freeze is None:
            return None, "the clock wasn't read stopped"
        start, end = max(0.0, freeze - BEFORE), freeze + AFTER
        chosen = [(n, s, e) for n, s, e in segments if e > start and s < end]
        if not chosen:
            return None, "no video buffered around the goal"
        size = framesmod.picture_size(Path(seg_dir) / chosen[0][0])
        pictures = framesmod.window(seg_dir, segments, start, end, fps=FPS, size=size, levels=levels)
        try:
            seen = list(self.frames(pictures, size, start))
        finally:
            pictures.close()
        return attribution.decide(seen, FPS, pair, others)
