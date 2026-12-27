"""The scorer's controller colour from the video of a goal, by a vote (`attribution.vote`). Per frame: YOLO finds the
footballers and the ball, `indicators` reads the marker above each footballer and `kit_colour` his shirt,
`minimap.read` reads the game's mini-map; `tracking` follows the footballers across the window. Voters A and B
use the mini-map's shot and shooter, C the picture's own kick (stage 2), D is logged only; S
answers when only one of the pair is in the picture. Needs
requirements-vision.txt and the model file; `available()` says whether it can run.

Ultralytics YOLO is AGPL-3.0, like this project."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import attribution, frames as framesmod, minimap, tracking

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "models" / "yolo" / "yolo11s.pt"
BEFORE, AFTER = 4.0, 0.5   # seconds around the ball being in the net (the shot is 0-3 s before; after, celebrations)
FPS = 15
PITCH = (0.11, 0.86)                  # the score display above and the name bars below are not the pitch
RADAR = (0.414, 0.785, 0.586, 0.981)  # the mini-map, bottom centre (x0, y0, x1, y1 as fractions)
BALL_MAX_W = 0.025                    # of the picture's width: a bigger "ball" is a crest or a head
PERSON_MAX_H = 0.25                   # of the picture's height: bigger is a close-up (replay, celebration)


WHITE_R = 5 / 720          # the patch looked at around a ball guess: radius, of the picture's height
WHITE_MIN = 2              # white pixels needed in it, at 720p (scaled with the picture's area)
WHITE_CLEAR = 35           # and at 1080p, where the ball shows clearly: balls have 39 and more, the light middle of a
                           # controller triangle, a boot or a glove up to 29
BALL_ASPECT = 1.7          # width / height at most: the penalty spot, flat on the grass, is 1.9 and more, balls to 1.5
STRIP = (0.09, 0.92)       # the rows of the picture the model gets: the stands above cost time and hold no player
POOL = ThreadPoolExecutor(4)   # reading the triangles, shirts and mini-map: OpenCV works side by side
BARS = (0.88, 0.94)        # the rows of the bars naming the footballers being played
BATCH = 4                  # pictures per call: the graphics chip works better on a few at once


def looks_white(img, cx: float, cy: float) -> bool:
    """A ball guess with white around it. YOLO's false balls in EA FC (dark grass patches, worn marks, yellow
    boots, the coloured triangles) aren't white; measured on 385 guesses labelled by eye in the 720p final: 24 of
    25 real balls kept, 320 of 360 false ones dropped. (An orange winter ball would be dropped too.)"""
    import cv2
    from . import indicators
    h = img.shape[0]
    r = max(2, round(WHITE_R * h))
    x, y = int(round(cx)), int(round(cy))
    patch = img[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    white = int(((hsv[..., 1] < 70) & (hsv[..., 2] > 170)).sum())
    return white >= (WHITE_CLEAR * (h / 1080) ** 2 if h >= indicators.CLEAR_FROM else WHITE_MIN * (h / 720) ** 2)


def ball_like(img, box) -> bool:
    """Whether a ball guess (pixels: x0, y0, x1, y1) can be the ball: as good as round, with white in it."""
    x0, y0, x1, y1 = box
    return x1 - x0 <= BALL_ASPECT * (y1 - y0) and looks_white(img, (x0 + x1) / 2, (y0 + y1) / 2)


def names_on_bar(img) -> str:
    """The names on the bars at the bottom (the footballers being played), as one string without accents. macOS."""
    import cv2
    from . import vision
    from .banner import _name
    bgra = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    words = [w for b in vision.read(bgra.tobytes(), img.shape[1], img.shape[0]) for w in [b[4].lstrip("0123456789 ")]]
    return " | ".join(n for n in map(_name, words) if n)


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


def kit_colour(img, box) -> tuple[int, int, int] | None:
    """A footballer's shirt colour: the BGR median of the upper half of his box (pixels), grass left out; None when
    it's nearly all grass."""
    import cv2
    import numpy as np
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, y0 = max(0, x0), max(0, y0)
    top = img[y0:max(y0 + 1, (y0 + y1) // 2), x0:x1]
    if top.size == 0:
        return None
    hsv = cv2.cvtColor(top, cv2.COLOR_BGR2HSV)
    grass = (hsv[..., 0] >= 35) & (hsv[..., 0] <= 65) & (hsv[..., 1] > 60)
    shirt = top[~grass]
    if len(shirt) < 0.15 * grass.size:
        return None
    return tuple(int(c) for c in np.median(shirt, axis=0))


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
        return self.detect_all([(img, t)])[0]

    def detect_all(self, pictures) -> list[attribution.Frame]:
        """The same for a few pictures of one size at once: [(BGR array, stream seconds)]."""
        import numpy as np
        h, w = pictures[0][0].shape[:2]
        top, bottom = int(STRIP[0] * h), int(STRIP[1] * h)
        found = self.model.predict([np.ascontiguousarray(img[top:bottom]) for img, _ in pictures], imgsz=self.imgsz, conf=0.05,
                                   classes=[0, 32], device=self.device, quantize=16 if self.device == "mps" else None, verbose=False)
        return list(POOL.map(lambda x: self._frame(*x[0], x[1], top), zip(pictures, found)))

    @staticmethod
    def _frame(img, t: float, r, top: int) -> attribution.Frame:
        from . import indicators
        h, w = img.shape[:2]
        f = attribution.Frame(t)
        for c, p, b in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist()):
            x0, y0, x1, y1 = b = [b[0], b[1] + top, b[2], b[3] + top]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if not on_pitch(cx, cy, w, h):
                continue
            if int(c) == 32 and x1 - x0 <= BALL_MAX_W * w and ball_like(img, b):
                f.balls.append((cx / h, cy / h, p))
            elif int(c) == 0 and p >= 0.25 and y1 - y0 <= PERSON_MAX_H * h:
                f.people.append(attribution.Person((x0 / h, y0 / h, x1 / h, y1 / h), indicators.marker(img, b),
                                                   kit=kit_colour(img, b)))
        return f

    def frames(self, pictures, size, t0: float, fps: float = FPS):
        """(picture readings, mini-map) per frame."""
        import numpy as np
        w, h = size
        few, i = [], 0
        for buf in pictures:
            few.append((np.frombuffer(buf, np.uint8).reshape(h, w, 3), t0 + i / fps))
            i += 1
            if len(few) == BATCH:
                yield from self._read(few)
                few = []
        if few:
            yield from self._read(few)

    def _read(self, few):
        maps = POOL.map(lambda x: minimap.read(x[0]), few)   # on the processor, while the graphics chip runs the model
        yield from zip(self.detect_all(few), maps)

    def decide(self, seen, maps, pair, others, fps: float = FPS):
        """The vote over one goal's readings."""
        tracking.track(seen, fps)
        pooled = tracking.pooled_colours(seen)
        shapes = attribution.pair_shapes(maps, seen, pair, others, pooled)   # per goal: kits change between matches
        k = attribution.map_shot(maps, fps)
        if k is None:
            why = "the mini-map isn't shown" if not any(m.shown for m in maps) else "no shot on the mini-map"
            a = b = d = (None, why)
        else:
            a = attribution.voter_a(maps, k, shapes, pair, fps)
            b = attribution.voter_b(maps, seen, k, shapes, pair, fps, pooled)
            d = attribution.voter_d(maps, k, shapes, pair)
        c = attribution.voter_c(seen, fps, pair, others, k, pooled)
        s = attribution.voter_s(seen, k, pair, fps)
        return attribution.settle(a, b, c, d, s)

    def card(self, seg_dir, segments, foul: float, pair, footballer: str, levels: str = "as_tagged"):
        """(colour or None, why): who of the pair got the red card. Only when a person was playing that footballer (his
        name is on the bar at the bottom just before the foul) and only one of the pair is in the picture."""
        import numpy as np
        start, end = max(0.0, foul - BEFORE), foul + AFTER
        chosen = [s for s in segments if s[2] > start and s[1] < end]
        if not chosen:
            return None, "no video buffered around the foul"
        w, h = size = framesmod.picture_size(Path(seg_dir) / chosen[0][0])
        pictures = framesmod.window(seg_dir, segments, start, end, fps=FPS, size=size, levels=levels)
        seen, bars = [], []
        try:
            few = []
            for i, buf in enumerate(pictures):
                img = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
                few.append((img, start + i / FPS))
                if i % 8 == 0:
                    bars.append(img[int(BARS[0] * h):int(BARS[1] * h)].copy())
                if len(few) == BATCH:
                    seen += self.detect_all(few)
                    few = []
            seen += self.detect_all(few) if few else []
        finally:
            pictures.close()
        if not seen:
            return None, "the video around the foul couldn't be read"
        if not any(footballer in names for names in map(names_on_bar, bars)):
            return None, f"{footballer} wasn't the footballer anybody was playing"
        tracking.track(seen, FPS)
        colours = attribution.controlled(seen, pair)
        if len(colours) != 1:
            return None, "both of the pair are in the picture" if colours else "none of the pair's markers is in the picture"
        colour = colours.pop()
        return colour, f"only {colour} of the pair is in the picture, playing {footballer}"

    def colour(self, seg_dir, segments, ball_in: float | None, pair, others, levels: str = "as_tagged"):
        """(colour or None, why) for the goal whose ball was in the net by `ball_in` (stream seconds), in the buffered
        video. Without that time it doesn't guess: looking past the goal finds the celebration, not the shot."""
        if ball_in is None:
            return None, "it isn't known when the ball went in"
        start, end = max(0.0, ball_in - BEFORE), ball_in + AFTER
        chosen = [(n, s, e) for n, s, e in segments if e > start and s < end]
        if not chosen:
            return None, "no video buffered around the goal"
        size = framesmod.picture_size(Path(seg_dir) / chosen[0][0])
        pictures = framesmod.window(seg_dir, segments, start, end, fps=FPS, size=size, levels=levels)
        try:
            read = list(self.frames(pictures, size, start))
        finally:
            pictures.close()
        if not read:
            return None, "the video around the goal couldn't be read"
        return self.decide([r[0] for r in read], [r[1] for r in read], pair, others)
