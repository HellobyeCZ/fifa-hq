"""Turn the text boxes read from the top-left corner into a clock and a score.

The display (any league's style) has the match clock on the left and two stacked score boxes on the right:
home on top, away below. Boxes are (x, y, w, h, text), normalised to the crop, y measured from the top.
"""
import re
from dataclasses import dataclass, field

CLOCK = re.compile(r"^(\d{1,3})[:.](\d{2})$")
SCORE = re.compile(r"^\d{1,2}$")
CODE = re.compile(r"^[A-Z][A-Z0-9]{1,3}$")   # MCI, MIL, RMA, B04 (sometimes read short: "RM")
CODE_X = (0.3, 0.8)  # codes sit between the clock and the scores
SCORE_MIN_X = 0.45   # scores sit in the right half of the crop
HOME_MAX_Y = 0.47    # centre above this line is the home score


@dataclass(frozen=True)
class Reading:
    clock: str | None
    clock_seconds: int | None
    home: int | None
    away: int | None
    home_code: str | None = field(default=None, compare=False)   # top code in the game's display
    away_code: str | None = field(default=None, compare=False)

    @property
    def visible(self) -> bool:
        """The score display is on screen (its clock was read)."""
        return self.clock is not None


def parse(boxes) -> Reading:
    clock = clock_s = None
    home = away = None
    codes: dict[str, tuple[float, str]] = {}
    best = {"clock": 0.0, "home": 0.0, "away": 0.0}
    for x, y, w, h, text in boxes:
        t = text.strip()
        area = w * h
        m = CLOCK.match(t)
        if m:
            if area > best["clock"]:
                best["clock"], clock, clock_s = area, f"{m.group(1)}:{m.group(2)}", int(m.group(1)) * 60 + int(m.group(2))
            continue
        if CODE.match(t) and not t.isdigit() and CODE_X[0] < x + w / 2 < CODE_X[1]:
            side = "home" if y + h / 2 < HOME_MAX_Y else "away"
            if area > codes.get(side, (0.0, ""))[0]:
                codes[side] = (area, t)
            continue
        if SCORE.match(t) and x + w / 2 > SCORE_MIN_X:
            side = "home" if y + h / 2 < HOME_MAX_Y else "away"
            if area > best[side]:
                best[side] = area
                if side == "home":
                    home = int(t)
                else:
                    away = int(t)
    return Reading(clock, clock_s, home, away, codes.get("home", (0, None))[1], codes.get("away", (0, None))[1])
