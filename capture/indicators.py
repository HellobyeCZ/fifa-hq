"""The player indicator: the small downward triangle in a controller colour that EA FC draws above the footballer
each person controls. `marker(frame, box)` reads it above one footballer's head, or None.

Only a window just above the head is searched (kits, socks, ad boards and the crowd elsewhere don't count), and a
blob of the colour must look like the triangle: its size scaled to the footballer's height, a triangle's fill of
its bounding box, wider at the top than at the bottom. Needs numpy and opencv (requirements-vision.txt)."""
import cv2
import numpy as np

# OpenCV HSV (hue 0-179): (hue ranges, min saturation, min value)
COLOURS = {
    "red": ([(0, 8), (166, 179)], 110, 120),
    "yellow": ([(18, 38)], 100, 170),
    "blue": ([(90, 114)], 110, 120),
    "violet": ([(128, 162)], 80, 110),
}
# measured on 32 markers labelled by eye in the 720p final (2026-12-01): 4-6 px of colour inside a dark outline
# (area 0.0025-0.011 of the footballer's height squared), its centre 0.25-0.4 heights above the head, centred on him
AREA = (0.002, 0.05)    # squared footballer heights (room for the Large indicator size and close cameras)
FILL = 0.4              # of its bounding box, at least
ASPECT = (0.5, 2.2)     # width / height
ABOVE = (0.1, 0.6)      # its centre, in footballer heights above the top of his box
BESIDE = 0.25           # its centre at most this many heights left or right of his box
SHAPE_FROM = 8          # px: smaller blobs are too few pixels to show a triangle's shape
CLEAR_FROM = 1000       # px of picture height: from here on (1080p) the triangle shows its shape and size
CLEAR_MIN = 6 / 1080    # its width and height at least, of the picture's height (it keeps its size on screen: 8-11 px wide)
CLEAR_TOP, CLEAR_TIP = 0.6, 0.5   # share of its width coloured in the top two rows (at least) and bottom two (at most)
# measured on 380 marks in 9 goals of the first FC 26 matches: real ones 0.9-1.0 and 0.17-0.28
EXPECT = 0.3            # where it usually sits (heights above the head): the nearest blob to it wins


def head_window(box, width: int, height: int):
    """The part of the picture where a footballer's marker can be: above his head, a little wider than him."""
    x0, y0, x1, y1 = box
    h = y1 - y0
    return (int(max(0, x0 - 0.35 * h)), int(max(0, y0 - 0.9 * h)), int(min(width, x1 + 0.35 * h)),
            int(min(height, y0 + 0.05 * h)))


def _mask(hsv, colour):
    ranges, s_min, v_min = COLOURS[colour]
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    hue = np.zeros(h.shape, bool)
    for lo, hi in ranges:
        hue |= (h >= lo) & (h <= hi)
    return (hue & (s >= s_min) & (v >= v_min)).astype(np.uint8)


def _outlined(value, blob) -> bool:
    """The game draws its marker with a dark outline: the ring around the colour is darker than the colour. A
    letter on a board or a bright kit has light around it."""
    ring = cv2.dilate(blob.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2).astype(bool) & ~blob
    return bool(ring.any()) and np.percentile(value[ring], 25) < 0.6 * np.median(value[blob])


def marker(frame, box) -> str | None:
    """The controller colour of the triangle above the footballer in `box` (pixels: x0, y0, x1, y1), or None."""
    bx0, by0, bx1, by1 = box
    hgt = by1 - by0
    if hgt <= 0:
        return None
    wx0, wy0, wx1, wy1 = head_window(box, frame.shape[1], frame.shape[0])
    if wx1 - wx0 < 3 or wy1 - wy0 < 3:
        return None
    hsv = cv2.cvtColor(frame[wy0:wy1, wx0:wx1], cv2.COLOR_BGR2HSV)
    value = hsv[..., 2]
    best = None
    for colour in COLOURS:
        n, lab, stats, cent = cv2.connectedComponentsWithStats(_mask(hsv, colour), connectivity=8)
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            cx, cy = cent[i][0] + wx0, cent[i][1] + wy0
            above = (by0 - cy) / hgt
            if not (AREA[0] <= area / hgt ** 2 <= AREA[1] and area / (w * h) >= FILL and ASPECT[0] <= w / h <= ASPECT[1]
                    and ABOVE[0] <= above <= ABOVE[1] and bx0 - BESIDE * hgt <= cx <= bx1 + BESIDE * hgt):
                continue
            blob = lab == i
            if h >= SHAPE_FROM:
                inner = blob[y:y + h, x:x + w]
                third = max(1, h // 3)
                if inner[:third].sum() < 1.3 * inner[-third:].sum():   # points down: wide top, narrow tip
                    continue
            if frame.shape[0] >= CLEAR_FROM:
                rows = blob[y:y + h, x:x + w].sum(axis=1) / w
                least = CLEAR_MIN * frame.shape[0]
                if w < least or h < least or rows[:2].mean() < CLEAR_TOP or rows[-2:].mean() > CLEAR_TIP:
                    continue
            if not _outlined(value, blob):
                continue
            off = abs(above - EXPECT) + abs(cx - (bx0 + bx1) / 2) / hgt
            if best is None or off < best[0]:
                best = (off, colour)
    return best[1] if best else None
