"""The player indicator above a footballer's head: a small downward triangle in a controller colour. Drawn
pictures, no video. Needs the vision extras (numpy, opencv): skipped without them.

    .venv/bin/python -m tests.test_indicators
"""
try:
    import cv2
    import numpy as np
except ImportError:  # the optional vision install
    cv2 = None

HSV = {"red": (0, 220, 230), "blue": (102, 220, 230), "violet": (148, 180, 220), "yellow": (30, 200, 240)}
GRASS = (60, 150, 120)


def bgr(hsv):
    return tuple(int(v) for v in cv2.cvtColor(np.uint8([[hsv]]), cv2.COLOR_HSV2BGR)[0, 0])


def pitch(w=400, h=300):
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = bgr(GRASS)
    return img


def footballer(img, x, feet, h=60, kit=(255, 255, 255)):
    """A footballer-ish box from the head (feet - h) to the feet; returns its box in pixels."""
    cv2.rectangle(img, (x - 10, feet - h), (x + 10, feet), kit, -1)
    return (x - 10, feet - h, x + 10, feet)


def triangle(img, x, tip_y, colour, w=16, h=13, down=True, outline=True):
    """The game's marker: a downward triangle with a dark outline (as measured on the 720p final: 4-6 px of
    colour inside the outline, a third of the footballer's height above his head)."""
    pts = [(x - w // 2, tip_y - h), (x + w // 2, tip_y - h), (x, tip_y)] if down else \
          [(x - w // 2, tip_y), (x + w // 2, tip_y), (x, tip_y - h)]
    pts = np.array(pts, np.int32)
    if outline:
        cv2.fillPoly(img, [pts], (20, 20, 20))
        cv2.polylines(img, [pts], True, (20, 20, 20), 2)
        inner = ((pts - pts.mean(0)) * 0.6 + pts.mean(0)).astype(np.int32)
        cv2.fillPoly(img, [inner], bgr(HSV[colour]))
    else:
        cv2.fillPoly(img, [pts], bgr(HSV[colour]))


def test_reads_each_colour():
    from capture import indicators
    for colour in HSV:
        img = pitch()
        box = footballer(img, 200, 200)
        triangle(img, 200, 200 - 60 - 8, colour)
        assert indicators.marker(img, box) == colour, colour


def test_no_marker():
    from capture import indicators
    img = pitch()
    assert indicators.marker(img, footballer(img, 200, 200)) is None


def test_ignores_things_that_are_not_the_triangle():
    from capture import indicators
    # a red block above the head (an ad board, a kit behind): wrong shape
    img = pitch()
    box = footballer(img, 200, 200)
    cv2.rectangle(img, (192, 120), (208, 132), bgr(HSV["red"]), -1)
    assert indicators.marker(img, box) is None
    # an upward triangle
    img = pitch()
    box = footballer(img, 200, 200)
    triangle(img, 200, 200 - 60 - 8, "blue", down=False)
    assert indicators.marker(img, box) is None
    # a speck
    img = pitch()
    box = footballer(img, 200, 200)
    triangle(img, 200, 200 - 60 - 8, "yellow", w=3, h=3)
    assert indicators.marker(img, box) is None
    # the footballer's own red kit is below the head: not read
    img = pitch()
    box = footballer(img, 200, 200, kit=bgr(HSV["red"]))
    assert indicators.marker(img, box) is None


def test_reads_the_tiny_720p_marker():
    """At 720p the colour inside the outline is about 5 x 5 pixels over a footballer 50 px tall."""
    from capture import indicators
    for colour in HSV:
        img = pitch()
        box = footballer(img, 200, 200, h=50)
        triangle(img, 200, 200 - 50 - 9, colour, w=9, h=8)
        assert indicators.marker(img, box) == colour, colour


def test_not_another_footballers_marker():
    """A marker high above (a footballer further up the pitch) or off to the side is not his."""
    from capture import indicators
    img = pitch()
    box = footballer(img, 200, 200)
    triangle(img, 200, 200 - 60 - 45, "red")      # 0.75 of his height above the head
    assert indicators.marker(img, box) is None
    img = pitch()
    box = footballer(img, 200, 200)
    triangle(img, 245, 200 - 60 - 8, "red")       # beside him
    assert indicators.marker(img, box) is None


def test_not_a_letter_on_a_board():
    """A blue piece between white letters (the LIGUE board): no dark outline, bright around it."""
    from capture import indicators
    img = pitch()
    box = footballer(img, 200, 200)
    cv2.rectangle(img, (180, 112), (220, 140), (245, 245, 245), -1)
    triangle(img, 200, 200 - 60 - 8, "blue", outline=False)
    assert indicators.marker(img, box) is None


def test_scales_with_the_footballer():
    """A bigger footballer (1080p, or a closer camera) has a bigger triangle."""
    from capture import indicators
    img = pitch(600, 450)
    box = footballer(img, 300, 300, h=90)
    triangle(img, 300, 300 - 90 - 12, "violet", w=24, h=20)
    assert indicators.marker(img, box) == "violet"


def test_white_ball():
    """A ball guess counts only with white around it: the false ones (dark grass patches, worn marks, yellow
    boots, the coloured triangles) aren't white. Measured on 385 guesses labelled by eye: 24 of 25 real balls
    kept, 320 of 360 false ones dropped."""
    from capture import scorer_colour
    img = pitch(1280, 720)
    cv2.circle(img, (200, 200), 4, (235, 235, 235), -1)          # the ball, about 8 px at 720p
    cv2.circle(img, (400, 200), 4, (40, 70, 40), -1)             # a dark patch of grass
    cv2.circle(img, (600, 200), 4, bgr(HSV["yellow"]), -1)       # a yellow boot
    triangle(img, 800, 205, "blue", w=9, h=8)                    # a controller marker
    assert scorer_colour.looks_white(img, 200, 200)
    for x in (400, 600, 800):
        assert not scorer_colour.looks_white(img, x, 200), x
    # 1080p: the same ball, 1.5 times bigger, still counts; a 2 px glint on grass doesn't
    big = pitch(1920, 1080)
    cv2.circle(big, (300, 300), 6, (235, 235, 235), -1)
    big[500:501, 500:502] = (240, 240, 240)
    assert scorer_colour.looks_white(big, 300, 300) and not scorer_colour.looks_white(big, 500, 500)


def test_kit_colour():
    """The shirt colour under a footballer's triangle (for telling which mini-map shape is which pair): the upper
    half of his box, the grass around him left out."""
    from capture import scorer_colour
    img = pitch()
    box = footballer(img, 200, 200, kit=(235, 235, 235))      # a narrow white footballer in a wider box
    wide = (box[0] - 8, box[1], box[2] + 8, box[3])
    kit = scorer_colour.kit_colour(img, wide)
    assert all(c > 200 for c in kit), kit
    img = pitch()
    box = footballer(img, 200, 200, kit=(110, 40, 30))        # navy
    kit = scorer_colour.kit_colour(img, (box[0] - 8, box[1], box[2] + 8, box[3]))
    assert kit[0] > kit[2] + 40 and max(kit) < 160, kit
    assert scorer_colour.kit_colour(pitch(), (100, 100, 120, 160)) is None     # only grass


def test_a_scrap_of_flag_is_not_a_triangle_at_1080p():
    """Photographers behind the boards with a red flag above their heads read as "red" in the first live test, and a
    lone player seemed to have a partner. At 1080p the triangle shows its shape: a full top row, a pointed tip."""
    from capture.indicators import marker
    red = (50, 40, 225)
    for w, h in ((9, 5), (5, 8), (14, 14), (4, 4)):                       # scraps: a bar, a post, a square, a dot
        img = pitch(1920, 1080)
        box = footballer(img, 900, 600, h=80)
        cv2.rectangle(img, (900 - w // 2 - 2, 490), (900 + w // 2 + 2, 490 + h + 4), (10, 10, 10), -1)
        cv2.rectangle(img, (900 - w // 2, 492), (900 - w // 2 + w - 1, 492 + h - 1), red, -1)
        assert marker(img, box) is None, (w, h, marker(img, box))
    img = pitch(1920, 1080)
    box = footballer(img, 900, 600, h=80)
    pts = lambda g: np.array([[900 - 5 - g, 490 - g], [900 + 5 + g, 490 - g], [900, 499 + g]], np.int32)
    cv2.fillConvexPoly(img, pts(2), (10, 10, 10))
    cv2.fillConvexPoly(img, pts(0), red)
    assert marker(img, box) == "red"


def test_the_penalty_spot_is_not_the_ball():
    """The spot is painted flat on the grass, so the camera sees it twice as wide as tall; the ball is round.
    Measured on 357 finds in the first live test: balls up to 1.5, spots from 1.9."""
    from capture.scorer_colour import ball_like
    img = pitch(1920, 1080)
    cv2.ellipse(img, (600, 500), (7, 2), 0, 0, 360, (235, 240, 235), -1)
    assert not ball_like(img, (592, 496.5, 608, 503.5))
    cv2.circle(img, (900, 500), 6, (240, 240, 240), -1)
    assert ball_like(img, (893, 493, 907, 507))


def test_a_controller_triangle_is_not_the_ball():
    """The small triangles with a light middle: some white pixels, far fewer than a ball at 1080p."""
    from capture.scorer_colour import ball_like
    img = pitch(1920, 1080)
    pts = lambda g: np.array([[600 - g, 500 - g // 2 - 2], [600 + g, 500 - g // 2 - 2], [600, 500 + g]], np.int32)
    cv2.fillConvexPoly(img, pts(6), (60, 40, 200))
    cv2.fillConvexPoly(img, pts(3), (235, 230, 245))
    assert not ball_like(img, (594, 494, 607, 506))


TESTS = [test_the_penalty_spot_is_not_the_ball, test_a_controller_triangle_is_not_the_ball, test_a_scrap_of_flag_is_not_a_triangle_at_1080p, test_kit_colour, test_white_ball, test_reads_each_colour, test_no_marker, test_ignores_things_that_are_not_the_triangle, test_reads_the_tiny_720p_marker,
         test_not_another_footballers_marker, test_not_a_letter_on_a_board, test_scales_with_the_footballer]

if __name__ == "__main__":
    if cv2 is None:
        print("SKIP - indicators (no numpy/opencv: pip install -r requirements-vision.txt)")
    else:
        for t in TESTS:
            t()
        print(f"OK - indicators ({len(TESTS)} tests)")
