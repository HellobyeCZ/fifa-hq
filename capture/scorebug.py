"""Turn the text boxes read from the score display into a clock, the two scores and the two team codes.

Every league has its own display, but they come in two shapes:
- two stacked rows, "CODE score" over "CODE score" (LaLiga, the friendly one): top row = the game's home side;
- one row, "CODE score [logo] score CODE" (Premier League): left = home; some leagues show the club's name instead of
  a code ("PARIS SG 1 [logo] 1 PARIS SG", Ligue 1), accepted when the clock is on screen.
The shape is worked out from where the two team codes (or, without codes, two digits) sit, and remembered, so a
single digit read later can still be put on the right side. Boxes are (x, y, w, h, text), normalised to the crop,
y measured from the top.
"""
import re
from dataclasses import dataclass, field

CLOCK = re.compile(r"^(\d{1,3})[:.](\d{2})$")
CODE = re.compile(r"^[A-Z][A-Z0-9]{1,3}$")              # MCI, MIL, RMA, B04 (sometimes read short: "RM")
DIGIT = re.compile(r"^[^\w]*(\d{1,2})[^\d\s]{0,2}$")    # "2", "-1", "3=", "0F": a score with a bit of the logo
NAME = re.compile(r"^[A-Z][A-Z0-9.]*( [A-Z0-9.]+){0,2}$")  # a club's short name in place of a code: "PARIS SG"


@dataclass(frozen=True)
class Reading:
    clock: str | None
    clock_seconds: int | None
    home: int | None
    away: int | None
    home_code: str | None = field(default=None, compare=False)   # the game's home side (top or left)
    away_code: str | None = field(default=None, compare=False)
    card: tuple[str, str] | None = field(default=None, compare=False)   # a red card's banner: (footballer, team code)

    @property
    def visible(self) -> bool:
        """The score display is on screen (its clock was read)."""
        return self.clock is not None


@dataclass
class Layout:
    kind: str                                   # stacked | row
    home: tuple[float, float] | None = None     # centre of the home score, once seen
    away: tuple[float, float] | None = None
    size: float = 0.1                           # height of a score, for "close enough"
    gap: tuple[float, float, float, float] | None = None   # one row: between the codes (x0, y0, x1, y1)


def _centre(b):
    return b[0] + b[2] / 2, b[1] + b[3] / 2


class ScoreReader:
    """Reads one display after another and remembers its shape."""

    def __init__(self):
        self.layout: Layout | None = None

    # ---------------------------------------------------------------- pieces
    @staticmethod
    def _clock(boxes):
        best = None
        for b in boxes:
            m = CLOCK.match(b[4].strip())
            if m and (best is None or b[2] * b[3] > best[0][2] * best[0][3]):
                best = (b, m)
        if not best:
            return None, None, None
        b, m = best
        return f"{m.group(1)}:{m.group(2)}", int(m.group(1)) * 60 + int(m.group(2)), b

    @staticmethod
    def _codes(boxes, names=False):
        """The two team codes and the shape they make: ("row" | "stacked", home box, away box). With `names`
        (the clock is on screen), short club names ("PARIS SG") count too."""
        def label(t):
            return (CODE.match(t) or (names and len(t) <= 12 and NAME.match(t))) and not t.replace(" ", "").isdigit()
        cands = [b for b in boxes if label(b[4].strip())]
        pairs = []
        for i, a in enumerate(cands):
            for b in cands[i + 1:]:
                (ax, ay), (bx, by) = _centre(a), _centre(b)
                h = max(a[3], b[3])
                if abs(ay - by) < 0.6 * h and 0.15 < abs(ax - bx) < 0.85:
                    pairs.append(("row",) + ((a, b) if ax < bx else (b, a)))
                elif abs(ax - bx) < 0.1 and 0.6 * h < abs(ay - by) < 3 * h and CODE.match(a[4].strip()) and CODE.match(b[4].strip()):
                    pairs.append(("stacked",) + ((a, b) if ay < by else (b, a)))   # full names only come in one row
        # the two real codes are set in the same font: prefer the pair closest in size (a garbled "KEOF" isn't)
        pairs.sort(key=lambda p: (abs(p[1][3] - p[2][3]) + abs(p[1][2] - p[2][2]) * 0.5,
                                  -(p[1][2] * p[1][3] + p[2][2] * p[2][3])))
        return pairs[0] if pairs else None

    @staticmethod
    def _digits(boxes, clock_box):
        out = []
        for b in boxes:
            if b is clock_box:
                continue
            m = DIGIT.match(b[4].strip())
            if m:
                cx, cy = _centre(b)
                out.append((cx, cy, b[2] * b[3], int(m.group(1)), b[3]))
        return out

    # ---------------------------------------------------------------- placing the scores
    def _place(self, digits, codes, layout, clock_box):
        """The digit box placed on each side: (home digit, away digit), either may be None."""
        chosen = {"home": None, "away": None}

        def put(side, d):
            if chosen[side] is None or d[2] > chosen[side][2]:
                chosen[side] = d

        if codes and codes[0] == "stacked":
            _, hc, ac = codes
            left = min(hc[0], ac[0]) + min(hc[2], ac[2]) * 0.5
            for d in digits:
                if d[0] <= left:
                    continue
                for side, c in (("home", hc), ("away", ac)):
                    if abs(d[1] - _centre(c)[1]) < 0.6 * c[3]:
                        put(side, d)
        elif codes and codes[0] == "row":
            _, hc, ac = codes
            lo, hi = hc[0] + hc[2], ac[0]
            row_y = (_centre(hc)[1] + _centre(ac)[1]) / 2
            for d in digits:
                if lo - 0.03 < d[0] < hi + 0.03 and abs(d[1] - row_y) < max(hc[3], ac[3]):
                    put("home" if d[0] < (lo + hi) / 2 else "away", d)
        elif layout and layout.home and layout.away:
            for d in digits:  # no codes on screen (crests): use where the scores were before
                dist = {s: abs(d[0] - a[0]) + abs(d[1] - a[1]) for s, a in (("home", layout.home), ("away", layout.away))}
                side = min(dist, key=dist.get)
                if dist[side] < layout.size:
                    put(side, d)
        else:
            # nothing known yet: two digits stacked right of the clock are home over away
            right = _centre(clock_box)[0] if clock_box else 0.0
            ds = [d for d in digits if d[0] > right]
            for i, a in enumerate(ds):
                for b in ds[i + 1:]:
                    if abs(a[0] - b[0]) < 0.06 and abs(a[1] - b[1]) > 0.6 * max(a[4], b[4]):
                        top, bottom = (a, b) if a[1] < b[1] else (b, a)
                        put("home", top)
                        put("away", bottom)
        return chosen["home"], chosen["away"]

    def _anchor(self, h, a):
        """Remember where the two scores sit, once both were read (by the boxes placed, not by their values:
        at 0-0 both are a 0)."""
        if h is None or a is None or h is a or not self.layout:
            return
        self.layout.home, self.layout.away = (h[0], h[1]), (a[0], a[1])
        self.layout.size = max(h[4], a[4]) * 1.5

    # ---------------------------------------------------------------- reading
    def read(self, boxes, extra=None) -> Reading:
        """`boxes`: the normal read. `extra`: a second read of the inverted picture (logo blanked for one-row
        styles), used only for a score the first one missed."""
        clock, clock_s, clock_box = self._clock(boxes)
        codes = self._codes(boxes, names=clock is not None)
        if codes:
            _, hc, ac = codes
            if not self.layout or self.layout.kind != codes[0]:
                self.layout = Layout(codes[0])
            if codes[0] == "row":
                self.layout.gap = (hc[0] + hc[2], min(hc[1], ac[1]), ac[0], max(hc[1] + hc[3], ac[1] + ac[3]))
        digits = self._digits(boxes, clock_box)
        hd, ad = self._place(digits, codes, self.layout, clock_box)
        if not codes and hd and ad and not self.layout:
            self.layout = Layout("stacked")
        self._anchor(hd, ad)
        if extra and (hd is None or ad is None):
            _, _, extra_clock = self._clock(extra)
            h2, a2 = self._place(self._digits(extra, extra_clock), codes, self.layout, clock_box)
            hd, ad = hd or h2, ad or a2
        home, away = (hd[3] if hd else None), (ad[3] if ad else None)
        hc_text = codes[1][4].strip() if codes else None
        ac_text = codes[2][4].strip() if codes else None
        return Reading(clock, clock_s, home, away, hc_text, ac_text)

    def logo_area(self):
        """Where a league logo sits between the two scores of a one-row display (to blank it for the second
        read), or None."""
        if not self.layout or self.layout.kind != "row" or not self.layout.gap:
            return None
        x0, y0, x1, y1 = self.layout.gap
        w = x1 - x0
        return x0 + w * 0.36, y0 - 0.15, x0 + w * 0.60, y1 + 0.1


def red_card(boxes) -> tuple[str, str] | None:
    """FC 26's banner beside the score some seconds after a red card: the footballer, his team's code and "RED CARD"
    stacked under each other. (footballer, team code) or None."""
    from .banner import _name
    for m in boxes:
        if not re.match(r"^RED ?CARD$", m[4].strip().upper()):
            continue
        above = sorted((b for b in boxes if b is not m and abs(b[0] - m[0]) < 0.06 and 0.1 < m[1] - b[1] < 0.6), key=lambda b: b[1])
        if len(above) == 2:
            name, code = _name(above[0][4]), re.match(r"^[A-Z][A-Z0-9]{1,3}", above[1][4].strip())
            if name and code:
                return name, code.group(0)
    return None


def parse(boxes) -> Reading:
    """One display read on its own, with nothing remembered."""
    return ScoreReader().read(boxes)
