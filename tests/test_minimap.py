"""The game's mini-map: the ball cross, the footballers' dots (circles and triangles), which are controlled (a
glowing circle with no dark outline) and in which colour. Drawn mini-maps with the colours measured in the 720p
2v2 final. Needs the vision extras (numpy, opencv): skipped without them.

    .venv/bin/python -m tests.test_minimap
"""
try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None

W, H = 1280, 720


def bgr(h, s, v):
    return tuple(int(c) for c in cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0])


def blank(shown=True):
    """A 720p frame with the mini-map at the bottom centre: lighter grass around, the darker pitch box inside."""
    from capture import minimap
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = bgr(48, 140, 139)
    if shown:
        x0, y0, x1, y1 = minimap.crop_box(W, H)
        px0, py0, px1, py1 = minimap.PITCH
        cw, ch = x1 - x0, y1 - y0
        cv2.rectangle(img, (int(x0 + px0 * cw), int(y0 + py0 * ch)), (int(x0 + px1 * cw), int(y0 + py1 * ch)), bgr(48, 140, 116), -1)
    return img


def at(m):
    """Pixel position of a pitch point (metres) on the drawn mini-map."""
    from capture import minimap
    return minimap.to_pixels(m[0], m[1], W, H)


def circle(img, m, kind="plain"):
    x, y = at(m)
    if kind == "plain":
        cv2.circle(img, (x, y), 4, (40, 40, 40), -1)
        cv2.circle(img, (x, y), 2, (255, 255, 255), -1)
    elif kind == "yellow":
        cv2.circle(img, (x, y), 4, bgr(41, 105, 145), -1)
        cv2.circle(img, (x, y), 2, bgr(40, 45, 252), -1)
    elif kind == "red":
        cv2.circle(img, (x, y), 4, bgr(22, 95, 110), -1)
        cv2.circle(img, (x, y), 2, bgr(165, 25, 255), -1)


def triangle(img, m):
    x, y = at(m)
    pts = np.array([(x - 4, y + 3), (x + 4, y + 3), (x, y - 4)], np.int32)
    cv2.fillPoly(img, [pts], (200, 200, 200))
    inner = np.array([(x - 2, y + 2), (x + 2, y + 2), (x, y - 1)], np.int32)
    cv2.fillPoly(img, [inner], (90, 40, 30))


def cross(img, m):
    """The ball: an orange plus with a dark outline, about 30 coloured pixels at 720p as measured."""
    x, y = at(m)
    cv2.rectangle(img, (x - 5, y - 2), (x + 5, y + 2), (20, 20, 20), -1)
    cv2.rectangle(img, (x - 2, y - 5), (x + 2, y + 5), (20, 20, 20), -1)
    c = bgr(24, 175, 198)
    cv2.rectangle(img, (x - 4, y - 1), (x + 4, y + 1), c, -1)
    cv2.rectangle(img, (x - 1, y - 4), (x + 1, y + 4), c, -1)


def test_ball_in_metres():
    from capture import minimap
    img = blank()
    cross(img, (52.5, 34))
    m = minimap.read(img)
    assert m.shown and m.ball is not None
    assert abs(m.ball[0] - 52.5) < 2 and abs(m.ball[1] - 34) < 2, m.ball


def test_ball_in_the_goal():
    """The ball just past the goal line (in the net) is still the ball: the moment the shot ends."""
    from capture import minimap
    img = blank()
    cross(img, (106.5, 34))
    m = minimap.read(img)
    assert m.ball is not None and m.ball[0] > 104, m.ball


def test_shapes():
    from capture import minimap
    img = blank()
    circle(img, (20, 20))
    circle(img, (40, 50))
    triangle(img, (70, 20))
    triangle(img, (90, 50))
    m = minimap.read(img)
    shapes = sorted((d.shape, round(d.x / 10)) for d in m.dots)
    assert shapes == [("circle", 2), ("circle", 4), ("triangle", 7), ("triangle", 9)], shapes


def test_highlighted_circles():
    from capture import minimap
    img = blank()
    circle(img, (20, 20), "red")
    circle(img, (50, 30), "yellow")
    circle(img, (80, 40), "plain")
    m = minimap.read(img)
    got = sorted((round(d.x / 10), d.highlighted, d.glow) for d in m.dots if d.shape == "circle")
    assert got == [(2, True, "red"), (5, True, "yellow"), (8, False, None)], got


def test_cross_glow_is_not_a_highlight():
    """A plain circle touching the ball: the cross's orange must not read as a red glow."""
    from capture import minimap
    img = blank()
    circle(img, (47.5, 34), "plain")   # 5 m away: its ring overlaps the cross's orange and dark outline
    cross(img, (52.5, 34))
    m = minimap.read(img)
    circles = [d for d in m.dots if d.shape == "circle"]
    assert m.ball is not None and len(circles) == 1 and not circles[0].highlighted, (m.ball, circles)


def test_not_shown():
    from capture import minimap
    m = minimap.read(blank(shown=False))
    assert not m.shown and m.ball is None and m.dots == []


def test_scales_to_1080p():
    from capture import minimap
    small = blank()
    cross(small, (30, 20))
    circle(small, (60, 40), "yellow")
    big = cv2.resize(small, (1920, 1080), interpolation=cv2.INTER_LINEAR)
    m = minimap.read(big)
    assert m.ball and abs(m.ball[0] - 30) < 2.5 and abs(m.ball[1] - 20) < 2.5, m.ball
    assert [(d.shape, d.glow) for d in m.dots] == [("circle", "yellow")], m.dots


TESTS = [test_ball_in_metres, test_ball_in_the_goal, test_shapes, test_highlighted_circles, test_cross_glow_is_not_a_highlight, test_not_shown,
         test_scales_to_1080p]

if __name__ == "__main__":
    if cv2 is None:
        print("SKIP - minimap (no numpy/opencv: pip install -r requirements-vision.txt)")
    else:
        for t in TESTS:
            t()
        print(f"OK - minimap ({len(TESTS)} tests)")
