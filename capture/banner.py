"""The game's scorer banner: after a goal EA FC shows the minute and the footballer who scored. It depends on
the league's display: Ligue 1 shows "20' MBAPPE" on one line a few seconds after the goal; the Premier League shows
"Goal 8'" with the name stacked below it ("Julián" / "Alvarez") after the replay, ~40 s later; the generic friendly
display shows none. `scorer()` finds it in text boxes read from several frames; `read()` reads those frames from
the buffered video. Boxes are (x, y, w, h, text), normalised, y from the top, as `vision.read` gives them."""
import re
import subprocess
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path

# a minute mark: "20'", or "Goal 8" / "Gool 8°" (the apostrophe is often lost in a re-encoded picture: allowed only
# after the word, so a bare shirt number never passes for a minute)
MINUTE = re.compile(r"^(?:(\d{1,3})(\+\d{1,2})?\s*['’°]|g[o0][oa]?l\s+(\d{1,3})(\+\d{1,2})?\s*['’°]?)$", re.I)
# the scorer line under the score after the restart: "ALVAREZ 8'"
NAME_MINUTE = re.compile(r"^(.{3,}?)\s+(\d{1,3})(\+\d{1,2})?\s*['’°]$")
LOOKALIKES = str.maketrans("АВЕКМНОРСТХаеокрсх", "ABEKMHOPCTXAEOKPCX")
IGNORE = ("LIGUE", "UBER", "EATS", "PARIS SG", "SPORTS", "AIRWAYS", "QATAR", ".COM")
W, H = 1280, 720   # frames are read at this size whatever the source


def _name(text: str) -> str | None:
    t = unicodedata.normalize("NFKD", text.translate(LOOKALIKES))
    t = "".join(c for c in t if not unicodedata.combining(c))   # Á, Ä and A are read for the same letter
    t = re.sub(r"\s+", " ", t.upper()).strip().rstrip(".-' ")
    letters = t.replace(" ", "").replace(".", "").replace("-", "").replace("'", "")
    if len(t) < 3 or not t[0].isalpha() or not letters.isalpha() or any(word in t for word in IGNORE):
        return None
    return t


def _dist(found: str, minute: int | None) -> int:
    return 0 if minute is None else abs(int(found) - minute)


def _in_frame(boxes, minute: int | None) -> tuple[int, str] | None:
    """The scorer in one frame, as (minutes off the goal's minute, name), closest minute first. Three layouts:
    a "NAME 8'" line (within 1 minute: older scorers' lines linger under the score), a name beside a minute mark
    ("20' MBAPPE"), or a name stacked below one ("Goal 8'" / "Julián" / "Alvarez": the tallest line). A mark that
    lost its apostrophe ("Goal 8") only counts with a stacked name, so a bare word beside it can't pass."""
    found = []
    for b in boxes:
        hit = NAME_MINUTE.match(b[4].strip())
        if hit and _dist(hit.group(2), minute) <= 1 and _name(hit.group(1)):
            found.append((_dist(hit.group(2), minute), _name(hit.group(1))))
    for m in boxes:
        text = m[4].strip()
        hit = MINUTE.match(text)
        if not hit or _dist(hit.group(1) or hit.group(3), minute) > 2:
            continue
        marked = text[-1] in "'’°"
        my = m[1] + m[3] / 2
        beside, below = None, None
        for b in boxes:
            if b is m:
                continue
            name = _name(b[4])
            if not name:
                continue
            if abs((b[1] + b[3] / 2) - my) < 0.6 * max(b[3], m[3]):
                gap = b[0] - (m[0] + m[2]) if b[0] >= m[0] else m[0] - (b[0] + b[2])
                if marked and gap <= 0.2 and (beside is None or gap < beside[0]):
                    beside = (gap, name)
            elif 0 < b[1] - (m[1] + m[3] / 2) < 0.1 and abs(b[0] - m[0]) < 0.1:
                if below is None or b[3] > below[0]:
                    below = (b[3], name)
        if beside or below:
            found.append((_dist(hit.group(1) or hit.group(3), minute), (beside or below)[1]))
    return min(found, key=lambda f: f[0]) if found else None


def scorer(frames, minute: int | None, sure: int = 3) -> str | None:
    """The scorer's name read in the most frames (at least two agreeing; the closest minute in each frame), the
    earliest on a tie; None if unsure. Stops reading as soon as `sure` frames agree (`frames` may be a generator)."""
    names, counts = [], Counter()
    for boxes in frames:
        hit = _in_frame(boxes, minute)
        if not hit:
            continue
        names.append(hit[1])
        counts[hit[1]] += 1
        if counts[hit[1]] >= sure:
            return hit[1]
    if not counts or max(counts.values()) < 2:
        return None
    top = max(counts.values())
    return next(n for n in names if counts[n] == top)


def read(seg_dir, segments, start: float, end: float, minute: int | None, fps: float = 2.0) -> str | None:
    """Read the banner from the buffered segments between `start` and `end` (stream seconds)."""
    from . import vision  # macOS only; scorer() runs anywhere

    chosen = [(n, s, e) for n, s, e in segments if e > start and s < end]
    if not chosen:
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        for n, _, _ in chosen:
            f.write(f"file '{(Path(seg_dir) / n).as_posix()}'\n")
        listing = f.name
    offset = max(0.0, start - chosen[0][1])
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing,
           "-ss", f"{offset:.2f}", "-t", f"{end - max(start, chosen[0][1]):.2f}",
           "-vf", f"fps={fps},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgra", "-"]
    size = W * H * 4
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def frames():  # one frame at a time: a 50 s window is ~350 MB of raw pictures
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                return
            yield vision.read(buf, W, H)

    try:
        return scorer(frames(), minute)
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
        Path(listing).unlink(missing_ok=True)
