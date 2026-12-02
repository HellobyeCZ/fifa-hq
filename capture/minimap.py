"""The game's mini-map (radar, bottom centre): the ball cross and every footballer as a dot, in pitch metres.

One team is drawn as circles, the other as triangles, in their kit colours. A controlled footballer's circle loses
its dark outline and glows in the controller's colour (yellow-green for yellow, orange-red for red). At 720p the
triangles' highlight can't be read, so triangles are never marked controlled. Needs numpy and opencv
(requirements-vision.txt).

Values measured on the 720p 2v2 final (2026-12-01/02), the mini-map crop being 221 x 141 px there; sizes scale with
the crop's width."""
from dataclasses import dataclass, field

RADAR = (0.414, 0.785, 0.586, 0.981)            # the mini-map on screen, fractions (x0, y0, x1, y1)
PITCH = (12.5 / 221, 12 / 141, 207.5 / 221, 117.5 / 141)   # the darker pitch box inside the crop (measured)
LENGTH, WIDTH = 105.0, 68.0                      # metres
REF_W = 221                                      # crop width at 720p: the sizes below are at that width
SHOWN_CONTRAST = 10                              # pitch box V ~116 against ~139 around it; faded: no difference
CROSS = ((15, 30), 120, 150, (10, 90))           # hue, min sat, min value, area (px): measured 23-26, 170-180, 195-200, ~30
CORE = (90, 200, (4, 40))                        # a circle's white core: max sat, min value, area (px)
RING = (2.5, 4.5)                                # the outline ring around a circle's core, px from its centre
PLAIN_RING_V = 72                                # ring's 10th-percentile value: plain (dark outline) <= 57, glowing >= 88
GLOW = {"red": [(0, 33), (165, 179)], "yellow": [(35, 47)], "blue": [(95, 125)], "violet": [(126, 164)]}   # ring hue
TRI_DARK_V = 95                                  # a triangle's dark centre
TRI_AREA = (2, 16)
OUTSIDE = 6                                      # px around the pitch box still searched: the ball in the net, a throw-in


@dataclass
class Dot:
    x: float                       # metres along the pitch length, from the mini-map's left end
    y: float                       # metres across, from its top
    shape: str                     # "circle" | "triangle"
    kit: tuple[int, int, int]      # BGR median of the dot's fill
    highlighted: bool = False      # a controlled footballer
    glow: str | None = None        # the controller's colour, when it can be told
    hidden: bool = False           # not seen: drawn under the ball cross (made up by attribution.map_shooter)


@dataclass
class MiniMap:
    shown: bool
    ball: tuple[float, float] | None = None
    dots: list[Dot] = field(default_factory=list)


def crop_box(width: int, height: int) -> tuple[int, int, int, int]:
    return int(RADAR[0] * width), int(RADAR[1] * height), int(RADAR[2] * width), int(RADAR[3] * height)


def to_metres(px: float, py: float, cw: int, ch: int) -> tuple[float, float]:
    """A point in the crop (pixels) in pitch metres."""
    return ((px / cw - PITCH[0]) / (PITCH[2] - PITCH[0]) * LENGTH,
            (py / ch - PITCH[1]) / (PITCH[3] - PITCH[1]) * WIDTH)


def to_pixels(xm: float, ym: float, width: int, height: int) -> tuple[int, int]:
    """A pitch point (metres) as a pixel of the full frame."""
    x0, y0, x1, y1 = crop_box(width, height)
    cw, ch = x1 - x0, y1 - y0
    return (int(round(x0 + (PITCH[0] + xm / LENGTH * (PITCH[2] - PITCH[0])) * cw)),
            int(round(y0 + (PITCH[1] + ym / WIDTH * (PITCH[3] - PITCH[1])) * ch)))


def _glow(hue: float) -> str | None:
    for colour, ranges in GLOW.items():
        if any(lo <= hue <= hi for lo, hi in ranges):
            return colour
    return None


def read(frame) -> MiniMap:
    """The mini-map in a full BGR frame."""
    import cv2   # the vision extras; the dataclasses above import without them
    import numpy as np
    x0, y0, x1, y1 = crop_box(frame.shape[1], frame.shape[0])
    crop = frame[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]
    k = cw / REF_W
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h, s, v = (hsv[..., i].astype(int) for i in range(3))
    bx0, by0, bx1, by1 = int(PITCH[0] * cw), int(PITCH[1] * ch), int(PITCH[2] * cw), int(PITCH[3] * ch)
    inside = np.zeros((ch, cw), bool)
    inside[by0:by1, bx0:bx1] = True
    around = np.ones((ch, cw), bool)
    pad = max(2, int(2 * k))
    around[max(0, by0 - pad):by1 + pad, max(0, bx0 - pad):bx1 + pad] = False
    if not around.any() or np.median(v[around]) - np.median(v[inside]) < SHOWN_CONTRAST:
        return MiniMap(False)

    out = MiniMap(True)
    m = int(round(OUTSIDE * k))
    search = np.zeros((ch, cw), bool)
    search[max(0, by0 - m):by1 + m, max(0, bx0 - m):bx1 + m] = True
    # the ball cross
    (hlo, hhi), smin, vmin, (amin, amax) = CROSS
    cross = ((h >= hlo) & (h <= hhi) & (s >= smin) & (v >= vmin) & search).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(cross, connectivity=8)
    blobs = [i for i in range(1, n) if amin * k * k <= st[i][4] <= amax * k * k]
    cross_mask = np.zeros((ch, cw), bool)
    if blobs:
        i = max(blobs, key=lambda j: st[j][4])
        out.ball = to_metres(cen[i][0], cen[i][1], cw, ch)
        grow = max(2, int(round(2 * k)))
        cross_mask = cv2.dilate((lab == i).astype(np.uint8), np.ones((2 * grow + 1, 2 * grow + 1), np.uint8)).astype(bool)

    yy, xx = np.mgrid[:ch, :cw]
    # circles: a white core with a dark outline ring (plain) or a glowing one (controlled)
    smax, vmin_c, (amin, amax) = CORE
    core = ((s < smax) & (v > vmin_c) & search & ~cross_mask).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(core, connectivity=8)
    circle_areas = np.zeros((ch, cw), bool)
    for i in range(1, n):
        if not amin * k * k <= st[i][4] <= amax * k * k:
            continue
        cx, cy = cen[i]
        d = np.hypot(xx - cx, yy - cy)
        circle_areas |= d <= RING[1] * k + 1
        ring = (d >= RING[0] * k) & (d <= RING[1] * k) & ~cross_mask
        if ring.sum() < 6 * k * k:
            continue
        glowing = np.percentile(v[ring], 10) > PLAIN_RING_V
        kit = tuple(int(c) for c in np.median(crop[lab == i], axis=0))
        out.dots.append(Dot(*to_metres(cx, cy, cw, ch), "circle", kit, bool(glowing),
                            _glow(float(np.median(h[ring]))) if glowing else None))
    # triangles: a small dark centre inside a light outline
    dark = ((v < TRI_DARK_V) & inside & ~cross_mask & ~circle_areas).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(dark, connectivity=8)
    for i in range(1, n):
        if not TRI_AREA[0] * k * k <= st[i][4] <= TRI_AREA[1] * k * k:
            continue
        cx, cy = cen[i]
        d = np.hypot(xx - cx, yy - cy)
        rim = (d >= 2 * k) & (d <= 3.5 * k) & (lab != i)
        if not rim.any() or np.median(v[rim]) < np.median(v[lab == i]) + 40:
            continue
        kit = tuple(int(c) for c in np.median(crop[lab == i], axis=0))
        out.dots.append(Dot(*to_metres(cx, cy, cw, ch), "triangle", kit))
    return out
