"""Tournament logic: formats, fixtures, standings and knockout progression.

Formats (stored as JSON in settings.format):
  {"type": "league", "legs": 1|2}
  {"type": "league_playoff", "legs": 1|2, "playoff": 2|4|8}
  {"type": "groups_knockout", "groups": 2|4|8, "advance": 1|2}
  {"type": "groups_knockout", "groups": 2, "advance": 3}   group winners straight to the semis, 2nd v 3rd QFs
  {"type": "groups_knockout", "groups": 2, "advance": 4}   everyone (top 4) to the quarter-finals, 1st v 4th, 2nd v 3rd
  {"type": "knockout"}
Any format with a bracket can add "third_place": true (semi-final losers) and "fifth_place": true (quarter-final
losers: with two quarter-finals one 5th-place match, with four a 5th-8th place round, then 5th and 7th place).

Teams placed into later rounds are described by "sources":
  S<stage_id>:<group>:<position>   e.g. S1:A:2  = 2nd in group A
  W<match_id>                      winner of that match
  L<match_id>                      loser of that match (placement matches)
  BYE                              free pass (knockout with a non-power-of-two field)
"""
import json
import math
import random
import time
from contextlib import contextmanager

POINTS_WIN, POINTS_DRAW = 3, 1
POINTS_ET_WIN, POINTS_ET_LOSS = 2, 1   # league/group match settled in extra time or on penalties
GROUP_LETTERS = "ABCDEFGH"
KO_NAMES = {1: ("Final", "F"), 2: ("Semi-final", "SF"), 4: ("Quarter-final", "QF"), 8: ("Round of 16", "R16"), 16: ("Round of 32", "R32")}


class TournamentError(ValueError):
    pass


@contextmanager
def tx(conn):
    conn.execute("BEGIN")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


# ---------------------------------------------------------------- formats

def recommend(n: int) -> dict | None:
    """Default format by number of pairs, aiming for a tournament of a few hours."""
    if n < 2:
        return None
    if n <= 3:
        return {"type": "league", "legs": 2}
    if n <= 5:
        return {"type": "league_playoff", "legs": 1, "playoff": 2}
    if n == 6:  # the Andel classic: 2 groups of 3, winners straight to the semis
        return {"type": "groups_knockout", "groups": 2, "advance": 3}
    if n <= 11:
        return {"type": "groups_knockout", "groups": 2, "advance": 2}
    if n <= 23:
        return {"type": "groups_knockout", "groups": 4, "advance": 2}
    return {"type": "groups_knockout", "groups": 8, "advance": 2}


def _rr_count(k: int, legs: int) -> int:
    return legs * k * (k - 1) // 2


def _group_sizes(n: int, g: int) -> list[int]:
    return [n // g + (1 if i < n % g else 0) for i in range(g)]


def validate(fmt: dict, n: int) -> None:
    t = fmt.get("type")
    if n < 2:
        raise TournamentError("Add at least 2 teams.")
    if t == "league":
        if fmt.get("legs") not in (1, 2):
            raise TournamentError("League legs must be 1 or 2.")
    elif t == "league_playoff":
        if fmt.get("legs") not in (1, 2) or fmt.get("playoff") not in (2, 4, 8):
            raise TournamentError("Invalid league + playoff settings.")
        if n < fmt["playoff"] + (1 if fmt["playoff"] == 2 else 0):
            raise TournamentError(f"Need more than {fmt['playoff']} teams for this playoff.")
    elif t == "groups_knockout":
        g, adv = fmt.get("groups"), fmt.get("advance")
        if g not in (2, 4, 8) or adv not in (1, 2, 3, 4):
            raise TournamentError("Invalid group settings.")
        if adv in (3, 4) and g != 2:
            raise TournamentError(f"Top {adv} going through works with 2 groups.")
        sizes = _group_sizes(n, g)
        if adv == 4 and (min(sizes) < 3 or max(sizes) < 4):   # 4 + 3 (7 pairs): the group of 4's winner gets a bye
            raise TournamentError("Top 4 going through needs groups of 4 or more.")
        if min(sizes) < (3 if adv in (3, 4) else max(3, adv + 1)):
            raise TournamentError(f"{g} groups need at least {g * 3} teams.")
    elif t == "knockout":
        pass
    else:
        raise TournamentError("Unknown format.")
    if fmt.get("third_place") and not third_place_ok(fmt, n):
        raise TournamentError("A 3rd-place match needs semi-finals.")
    if fmt.get("fifth_place") and not fifth_place_ok(fmt, n):
        raise TournamentError("A 5th-place match needs quarter-finals.")


def _bracket_entrants(fmt: dict, n: int) -> int:
    t = fmt.get("type")
    if t == "league_playoff":
        return fmt.get("playoff", 0)
    if t == "groups_knockout":
        return min(n, fmt.get("groups", 0) * fmt.get("advance", 0))   # 7 pairs, everyone through: 7, one bye
    if t == "knockout":
        return n
    return 0


def _played_quarter_finals(fmt: dict, n: int) -> int:
    """Quarter-finals actually played (byes excluded)."""
    if fmt.get("type") == "groups_knockout" and fmt.get("advance") == 3:
        return 2
    e = _bracket_entrants(fmt, n)
    size = 1 << math.ceil(math.log2(e)) if e > 1 else 0
    if size < 8:
        return 0
    return e - 4 if size == 8 else 4  # size 8: the first round is the quarter-finals, some of them byes


def third_place_ok(fmt: dict, n: int) -> bool:
    return _bracket_entrants(fmt, n) >= 4


def fifth_place_ok(fmt: dict, n: int) -> bool:
    """Two or four quarter-finals, or three after groups (the best two losers by group place play for 5th)."""
    qf = _played_quarter_finals(fmt, n)
    return qf in (2, 4) or (qf == 3 and fmt.get("type") == "groups_knockout")


def _placement_count(fmt: dict, n: int) -> int:
    """Extra matches for the quarter-final losers: one 5th-place match, or with four of them 5th-8th place
    (two matches, then 5th and 7th place)."""
    if not fmt.get("fifth_place"):
        return 0
    return 4 if _played_quarter_finals(fmt, n) == 4 else 1   # 2 or 3 quarter-finals: one 5th-place match


def match_count(fmt: dict, n: int) -> int:
    t = fmt["type"]
    extra = (1 if fmt.get("third_place") else 0) + _placement_count(fmt, n)
    if t == "league":
        return _rr_count(n, fmt["legs"])
    if t == "league_playoff":
        return _rr_count(n, fmt["legs"]) + fmt["playoff"] - 1 + extra
    if t == "groups_knockout":
        return sum(_rr_count(s, 1) for s in _group_sizes(n, fmt["groups"])) + _bracket_entrants(fmt, n) - 1 + extra
    return n - 1 + extra  # knockout, byes are not played


def describe(fmt: dict, n: int) -> str:
    fifth = "matches for 5th to 8th place" if _placement_count(fmt, n) == 4 else "a 5th-place match"
    extras = [x for x, on in (("a 3rd-place match", fmt.get("third_place")), (fifth, fmt.get("fifth_place"))) if on]
    text = _describe(fmt, n)
    return text + (f" Plus {' and '.join(extras)}." if extras else "")


def _describe(fmt: dict, n: int) -> str:
    t = fmt["type"]
    legs = "home and away" if fmt.get("legs") == 2 else "once"
    if t == "league":
        return f"League: everyone plays everyone {legs}. Top of the table wins."
    if t == "league_playoff":
        po = {2: "Top 2 play the final", 4: "Top 4 play semi-finals and a final", 8: "Top 8 play a knockout"}[fmt["playoff"]]
        return f"League: everyone plays everyone {legs}. {po}."
    if t == "groups_knockout":
        sizes = _group_sizes(n, fmt["groups"])
        size_txt = f"{min(sizes)}" if min(sizes) == max(sizes) else f"{min(sizes)}-{max(sizes)}"
        if fmt["advance"] == 3:
            return (f"2 groups of {size_txt}, top 3 go through: group winners go straight to the semi-finals, "
                    "2nd and 3rd play quarter-finals.")
        if fmt["advance"] == 4 and min(sizes) < 4:
            return (f"2 groups of {size_txt}, everyone goes through: the winner of the group of 4 has a bye to the "
                    "semi-finals, the other six play quarter-finals, 1st v 4th and 2nd v 3rd across the groups.")
        if fmt["advance"] == 4:
            return (f"2 groups of {size_txt}, top 4 go to the quarter-finals (with groups of 4, everyone): "
                    "1st v 4th and 2nd v 3rd across the groups.")
        adv = "winner" if fmt["advance"] == 1 else "top 2"
        return f"{fmt['groups']} groups of {size_txt}, {adv} of each group go to the knockout."
    size = 1 << math.ceil(math.log2(n))
    byes = size - n
    return "Straight knockout" + (f" ({byes} bye{'s' if byes > 1 else ''} in round 1)." if byes else ".")


def match_split(fmt: dict, n: int) -> tuple[int, int]:
    """(group or league matches, playoff matches)."""
    total = match_count(fmt, n)
    t = fmt["type"]
    if t == "knockout":
        return 0, total
    if t == "league":
        return total, 0
    group = _rr_count(n, fmt["legs"]) if t == "league_playoff" else sum(_rr_count(s, 1) for s in _group_sizes(n, fmt["groups"]))
    return group, total - group


def estimate_minutes(fmt: dict, n: int, group_min: int, playoff_min: int | None = None, break_min: int = 0,
                     consoles: int = 1) -> int:
    """Rough length of the night: matches spread over the consoles, playoffs longer, plus the break."""
    playoff_min = playoff_min or group_min
    g, k = match_split(fmt, n)
    rounds = max(1, math.ceil(math.log2(max(2, _bracket_entrants(fmt, n) or n)))) if k else 0
    ko = max(rounds, math.ceil(k / consoles)) * playoff_min if k else 0
    if consoles >= 2 and fmt.get("consoles_by_group") and fmt.get("type") == "groups_knockout":
        group_time = max(_rr_count(sz, 1) for sz in _group_sizes(n, fmt["groups"])) * group_min  # the longer group
    else:
        group_time = math.ceil(g / consoles) * group_min
    return group_time + ko + (break_min if g and k else 0)


def options(n: int, minutes_per_match: int, playoff_min: int | None = None, break_min: int = 0,
            consoles: int = 1) -> list[dict]:
    """All sensible formats for n teams, with match count and time estimate."""
    cands = [
        {"type": "league", "legs": 1},
        {"type": "league", "legs": 2},
        {"type": "league_playoff", "legs": 1, "playoff": 2},
        {"type": "league_playoff", "legs": 1, "playoff": 4},
        {"type": "league_playoff", "legs": 1, "playoff": 8},
        {"type": "groups_knockout", "groups": 2, "advance": 2},
        {"type": "groups_knockout", "groups": 2, "advance": 3},
        {"type": "groups_knockout", "groups": 2, "advance": 4},
        {"type": "groups_knockout", "groups": 4, "advance": 2},
        {"type": "groups_knockout", "groups": 8, "advance": 2},
        {"type": "knockout"},
    ]
    rec = recommend(n)
    out = []
    for f in cands:
        try:
            validate(f, n)
        except TournamentError:
            continue
        m = match_count(f, n)
        out.append({
            "format": f,
            "description": describe(f, n),
            "matches": m,
            "minutes": estimate_minutes(f, n, minutes_per_match, playoff_min, break_min, consoles),
            "recommended": f == rec,
            "third_place_ok": third_place_ok(f, n),
            "fifth_place_ok": fifth_place_ok(f, n),
            "placement_matches": _played_quarter_finals(f, n) == 4,   # 5th-8th place instead of one 5th-place match
        })
    out.sort(key=lambda o: (not o["recommended"], o["matches"]))
    return out


# ---------------------------------------------------------------- fixtures

def seed_order(size: int) -> list[int]:
    """Standard bracket seeding: 1 v size, 2 v size-1 ... top seeds meet as late as possible."""
    order = [1, 2]
    while len(order) < size:
        m = len(order) * 2
        order = [x for s in order for x in (s, m + 1 - s)]
    return order[:size]


def round_robin(team_ids: list[int], legs: int) -> list[tuple[int, int, int]]:
    """Circle method. Returns (round, home, away)."""
    t = list(team_ids)
    if len(t) % 2:
        t.append(None)
    n = len(t)
    first = []
    for r in range(n - 1):
        for i in range(n // 2):
            a, b = t[i], t[n - 1 - i]
            if a is None or b is None:
                continue
            if (i == 0 and r % 2 == 1) or (i > 0 and i % 2 == 1):
                a, b = b, a
            first.append((r + 1, a, b))
        t = [t[0], t[-1]] + t[1:-1]
    if legs == 2:
        rounds = n - 1
        first += [(r + rounds, b, a) for r, a, b in first]
    return first


def rest_order(items: list[dict]) -> list[dict]:
    """Keep the planned order, but avoid a pair playing two matches in a row where possible."""
    remaining = list(items)
    out, last = [], set()
    while remaining:
        window = remaining[:8]
        pick = next((m for m in window if m["home_id"] not in last and m["away_id"] not in last), remaining[0])
        remaining.remove(pick)
        out.append(pick)
        last = {pick["home_id"], pick["away_id"]}
    return out


def _ko_label(num_matches: int, slot: int) -> tuple[str, str]:
    name, short = KO_NAMES.get(num_matches, (f"Round of {num_matches * 2}", f"R{num_matches * 2}"))
    if num_matches == 1:
        return name, short
    return f"{name} {slot + 1}", f"{short}{slot + 1}"


class _Builder:
    def __init__(self, conn):
        self.c = conn
        self.seq = 0

    def stage(self, idx, kind, name):
        return self.c.execute("INSERT INTO stages(idx, kind, name) VALUES (?,?,?)", (idx, kind, name)).lastrowid

    def stage_team(self, sid, tid, grp=""):
        self.c.execute("INSERT INTO stage_teams(stage_id, team_id, grp) VALUES (?,?,?)", (sid, tid, grp))

    def match(self, **kw):
        self.seq += 1
        kw.setdefault("status", "scheduled")
        kw["seq"] = self.seq
        cols = ",".join(kw)
        return self.c.execute(f"INSERT INTO matches({cols}) VALUES ({','.join('?' * len(kw))})", tuple(kw.values())).lastrowid

    def knockout(self, sid, first_round):
        """first_round: list of (home_id, home_src, away_id, away_src)."""
        prev, num = [], len(first_round)
        for slot, (hid, hsrc, aid, asrc) in enumerate(first_round):
            label, short = _ko_label(num, slot)
            status = "bye" if "BYE" in (hsrc, asrc) else "scheduled"
            prev.append(self.match(stage_id=sid, round=1, slot=slot, label=label, short_label=short,
                                   home_id=hid, home_src=hsrc, away_id=aid, away_src=asrc, status=status))
        rnd = 2
        while len(prev) > 1:
            num, cur = len(prev) // 2, []
            for slot in range(num):
                label, short = _ko_label(num, slot)
                cur.append(self.match(stage_id=sid, round=rnd, slot=slot, label=label, short_label=short,
                                      home_src=f"W{prev[2 * slot]}", away_src=f"W{prev[2 * slot + 1]}"))
            prev, rnd = cur, rnd + 1

    def league_matches(self, sid, rr, grp="", label_prefix="Round"):
        items = [{"round": r, "home_id": h, "away_id": a} for r, h, a in rr]
        for m in rest_order(items):
            self.match(stage_id=sid, grp=grp, round=m["round"], home_id=m["home_id"], away_id=m["away_id"],
                       label=f"{label_prefix} {m['round']}" if not grp else f"Group {grp}",
                       short_label=f"R{m['round']}" if not grp else grp)


def _add_placing_matches(b: "_Builder", fmt: dict) -> None:
    """3rd place (semi-final losers) and 5th place (quarter-final losers: one match after two quarter-finals;
    after four, a 5th-8th place round, then 5th and 7th place); the final stays the last match."""
    if not (fmt.get("third_place") or fmt.get("fifth_place")):
        return
    c = b.c
    later = None
    ko = c.execute("SELECT id FROM stages WHERE kind='knockout' ORDER BY idx DESC LIMIT 1").fetchone()["id"]
    last = c.execute("SELECT MAX(round) FROM matches WHERE stage_id=?", (ko,)).fetchone()[0]
    rnd = lambda r: [m["id"] for m in c.execute(
        "SELECT id FROM matches WHERE stage_id=? AND round=? AND status<>'bye' AND slot<8 ORDER BY slot", (ko, r))]
    if fmt.get("fifth_place"):
        qf = rnd(last - 2)
        if len(qf) == 2:
            b.match(stage_id=ko, round=last - 1, slot=8, label="5th place", short_label="5P",
                    home_src=f"L{qf[0]}", away_src=f"L{qf[1]}")
        elif len(qf) == 3:  # a bye in the quarter-finals: the two losers with the best group places play for 5th
            losers = "LB" + ",".join(str(q) for q in qf)
            b.match(stage_id=ko, round=last - 1, slot=8, label="5th place", short_label="5P",
                    home_src=f"{losers}:1", away_src=f"{losers}:2")
        elif len(qf) == 4:  # the quarter-final losers play on: 5th-8th place, then 5th and 7th place
            p1 = b.match(stage_id=ko, round=last - 1, slot=8, label="5th-8th place 1", short_label="P1",
                         home_src=f"L{qf[0]}", away_src=f"L{qf[1]}")
            p2 = b.match(stage_id=ko, round=last - 1, slot=9, label="5th-8th place 2", short_label="P2",
                         home_src=f"L{qf[2]}", away_src=f"L{qf[3]}")
            later = (p1, p2)  # 5th and 7th place come after the 3rd-place match in the night's order
        else:
            raise TournamentError("A 5th-place match needs quarter-finals.")
    if fmt.get("third_place"):
        sf = rnd(last - 1)
        if len(sf) != 2:
            raise TournamentError("A 3rd-place match needs semi-finals.")
        b.match(stage_id=ko, round=last, slot=8, label="3rd place", short_label="3P",
                home_src=f"L{sf[0]}", away_src=f"L{sf[1]}")
    if later:
        p1, p2 = later
        b.match(stage_id=ko, round=last, slot=9, label="5th place", short_label="5P", home_src=f"W{p1}", away_src=f"W{p2}")
        b.match(stage_id=ko, round=last, slot=10, label="7th place", short_label="7P", home_src=f"L{p1}", away_src=f"L{p2}")
    b.seq += 1  # the final is played last
    c.execute("UPDATE matches SET seq=? WHERE stage_id=? AND round=? AND slot=0", (b.seq, ko, last))


def clear_tournament(conn) -> None:
    for t in ("votes", "events", "matches", "stage_teams", "stages"):
        conn.execute(f"DELETE FROM {t}")
    conn.execute("UPDATE settings SET value='' WHERE key IN ('format', 'archive_key')")


def generate(conn, fmt: dict, shuffle: bool = True, rng: random.Random | None = None) -> None:
    rng = rng or random.Random()
    ids = [r["id"] for r in conn.execute("SELECT id FROM teams ORDER BY id")]
    validate(fmt, len(ids))
    if shuffle:
        rng.shuffle(ids)
    with tx(conn):
        clear_tournament(conn)
        b = _Builder(conn)
        t = fmt["type"]
        if t in ("league", "league_playoff"):
            sid = b.stage(0, "league", "League")
            for tid in ids:
                b.stage_team(sid, tid)
            b.league_matches(sid, round_robin(ids, fmt["legs"]))
            if t == "league_playoff":
                p = fmt["playoff"]
                order = seed_order(p)
                ko = b.stage(1, "knockout", "Playoffs")
                b.knockout(ko, [(None, f"S{sid}::{order[i]}", None, f"S{sid}::{order[i + 1]}") for i in range(0, p, 2)])
        elif t == "groups_knockout":
            g, adv = fmt["groups"], fmt["advance"]
            letters = GROUP_LETTERS[:g]
            groups = {L: [] for L in letters}
            for i, tid in enumerate(ids):  # snake draw keeps group sizes even
                row, col = divmod(i, g)
                groups[letters[col] if row % 2 == 0 else letters[g - 1 - col]].append(tid)
            sid = b.stage(0, "groups", "Group stage")
            merged = []
            for gi, L in enumerate(letters):
                for tid in groups[L]:
                    b.stage_team(sid, tid, L)
                for k, (r, h, a) in enumerate(round_robin(groups[L], 1)):
                    merged.append({"round": r, "k": k, "gi": gi, "grp": L, "home_id": h, "away_id": a})
            merged.sort(key=lambda m: (m["round"], m["gi"], m["k"]))
            for m in rest_order(merged):
                b.match(stage_id=sid, grp=m["grp"], round=m["round"], home_id=m["home_id"], away_id=m["away_id"],
                        label=f"Group {m['grp']}", short_label=m["grp"])
            ko = b.stage(1, "knockout", "Knockout")
            src = lambda L, pos: f"S{sid}:{L}:{pos}"
            if adv == 3:  # winners straight to the semis; 2nd v 3rd (crossed) play quarter-finals
                qf1 = b.match(stage_id=ko, round=1, slot=0, label="Quarter-final 1", short_label="QF1",
                              home_src=src("B", 2), away_src=src("A", 3))
                qf2 = b.match(stage_id=ko, round=1, slot=1, label="Quarter-final 2", short_label="QF2",
                              home_src=src("A", 2), away_src=src("B", 3))
                sf1 = b.match(stage_id=ko, round=2, slot=0, label="Semi-final 1", short_label="SF1",
                              home_src=src("A", 1), away_src=f"W{qf1}")
                sf2 = b.match(stage_id=ko, round=2, slot=1, label="Semi-final 2", short_label="SF2",
                              home_src=src("B", 1), away_src=f"W{qf2}")
                b.match(stage_id=ko, round=3, slot=0, label="Final", short_label="F",
                        home_src=f"W{sf1}", away_src=f"W{sf2}")
            elif adv == 4:  # everyone (top 4) to the quarter-finals; each group's 1st and 2nd in opposite halves
                # a group of 3 has no 4th: the other group's winner gets a bye to the semi-finals (7 pairs)
                fourth = lambda L: src(L, 4) if len(groups[L]) >= 4 else "BYE"
                first = [(None, src("A", 1), None, fourth("B")), (None, src("B", 2), None, src("A", 3)),
                         (None, src("B", 1), None, fourth("A")), (None, src("A", 2), None, src("B", 3))]
            elif adv == 1:
                first = [(None, src(letters[i], 1), None, src(letters[i + 1], 1)) for i in range(0, g, 2)]
            else:
                pairs = [(letters[i], letters[i + 1]) for i in range(0, g, 2)]
                first = [(None, src(x, 1), None, src(y, 2)) for x, y in pairs] + \
                        [(None, src(y, 1), None, src(x, 2)) for x, y in pairs]
            if adv != 3:
                b.knockout(ko, first)
        else:  # knockout
            size = 1 << math.ceil(math.log2(len(ids)))
            sid = b.stage(0, "knockout", "Knockout")
            for tid in ids:
                b.stage_team(sid, tid)
            seeded = {i + 1: tid for i, tid in enumerate(ids)}
            order = seed_order(size)
            first = []
            for i in range(0, size, 2):
                a, z = seeded.get(order[i]), seeded.get(order[i + 1])
                first.append((a, None if a else "BYE", z, None if z else "BYE"))
            b.knockout(sid, first)
        _add_placing_matches(b, fmt)
        conn.execute("UPDATE settings SET value=? WHERE key='format'", (json.dumps(fmt),))
        resolve(conn)
        assign_consoles(conn)


# ---------------------------------------------------------------- results

ET_RULE_TEXT = "Drawn group matches go to extra time: pick extra time or penalties."


def check_result(knockout: bool, group_draws: str, hg: int, ag: int, decided: str | None,
                 pen_h: int | None, pen_a: int | None) -> tuple[str | None, int | None, int | None]:
    """Validate how a result was decided. Returns the (decided, pen_home, pen_away) to store."""
    level = hg == ag
    shootout = pen_h is not None and pen_a is not None and pen_h != pen_a
    if knockout:
        if level:
            if not shootout:
                raise TournamentError("Knockout draw: enter the penalty shoot-out score.")
            return "pens", pen_h, pen_a
        return ("et" if decided == "et" else None), None, None
    if group_draws != "extra_time":
        return None, None, None
    if level:
        if decided != "pens" or not shootout:
            raise TournamentError(ET_RULE_TEXT)
        return "pens", pen_h, pen_a
    if decided == "pens":
        raise TournamentError("Penalties need a level score.")
    return ("et" if decided == "et" else None), None, None

def winner_side(m) -> str | None:
    if m["status"] == "bye":
        return "home" if m["home_id"] else "away"
    if m["status"] != "confirmed":
        return None
    if m["home_goals"] != m["away_goals"]:
        return "home" if m["home_goals"] > m["away_goals"] else "away"
    if m["pen_home"] is not None and m["pen_away"] is not None and m["pen_home"] != m["pen_away"]:
        return "home" if m["pen_home"] > m["pen_away"] else "away"
    return None


def winner_id(conn, match_id: int) -> int | None:
    m = conn.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if not m:
        return None
    side = winner_side(m)
    return m[f"{side}_id"] if side else None


def loser_id(conn, match_id: int) -> int | None:
    m = conn.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if not m or m["status"] == "bye":
        return None
    side = winner_side(m)
    return m["away_id" if side == "home" else "home_id"] if side else None


def group_complete(conn, stage_id: int, grp: str) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) AS n, SUM(status='confirmed') AS done FROM matches WHERE stage_id=? AND grp=?",
        (stage_id, grp)).fetchone()
    return row["n"] > 0 and row["n"] == row["done"]


def src_matches(src: str | None) -> list[int]:
    """The matches a winner/loser source depends on: W12 and L12 -> [12], LB3,4,5:1 -> [3, 4, 5]."""
    if not src:
        return []
    if src.startswith("LB"):
        return [int(x) for x in src[2:].split(":")[0].split(",")]
    if src[0] in "WL":
        return [int(src[1:])]
    return []


def _group_place(conn, team_id: int) -> tuple:
    """How well a pair did in its group, comparable across groups of different size: position, then points, goal
    difference and goals per match, then name."""
    row = conn.execute("SELECT st.stage_id, st.grp FROM stage_teams st JOIN stages s ON s.id = st.stage_id "
                       "WHERE st.team_id=? AND s.kind='groups'", (team_id,)).fetchone()
    if not row:
        return (99, 0, 0, 0, "")
    r = next(x for x in standings(conn, row["stage_id"], row["grp"]) if x["team_id"] == team_id)
    per = lambda v: v / max(1, r["p"])
    return (r["pos"], -per(r["pts"]), -per(r["gd"]), -per(r["gf"]), r["name"].lower())


def best_losers(conn, src: str) -> list[int] | None:
    """The losers of the matches in an LB source, best group place first; None until all of them are decided."""
    losers = [loser_id(conn, mid) for mid in src_matches(src)]
    if any(t is None for t in losers):
        return None
    return sorted(losers, key=lambda t: _group_place(conn, t))


def resolve_src(conn, src: str) -> int | None:
    if not src or src == "BYE":
        return None
    if src.startswith("LB"):
        ranked = best_losers(conn, src)
        rank = int(src.split(":")[1])
        return ranked[rank - 1] if ranked and len(ranked) >= rank else None
    if src[0] == "W":
        return winner_id(conn, int(src[1:]))
    if src[0] == "L":
        return loser_id(conn, int(src[1:]))
    if src[0] == "S":
        sid, grp, pos = src[1:].split(":")
        sid, pos = int(sid), int(pos)
        if not group_complete(conn, sid, grp):
            return None
        table = standings(conn, sid, grp)
        return table[pos - 1]["team_id"] if len(table) >= pos else None
    return None


def project_src(conn, src: str, cache: dict | None = None) -> int | None:
    """Who would fill a group-position slot if the group ended now ("S1:A:2" -> 2nd in group A today), once the
    group has a confirmed result. Winner/loser slots aren't guessed."""
    if not src or src[0] != "S":
        return None
    sid, grp, pos = src[1:].split(":")
    key = (int(sid), grp)
    if cache is None or key not in cache:
        played = conn.execute("SELECT 1 FROM matches WHERE stage_id=? AND grp=? AND status='confirmed' LIMIT 1",
                              key).fetchone()
        table = standings(conn, *key) if played else []
        if cache is not None:
            cache[key] = table
    else:
        table = cache[key]
    pos = int(pos)
    return table[pos - 1]["team_id"] if len(table) >= pos else None


def resolve(conn) -> None:
    """Re-derive which teams play the not-yet-started knockout matches (and who walks through a bye whose pair
    comes from a group table: 7 pairs, everyone through)."""
    open_ = "status IN ('scheduled','bye')"
    # A bye is part of the drawn bracket: once a knockout match has been played (or started), the pair walking
    # through keeps it, like a played match keeps its pairs; an empty bye is still filled.
    started = conn.execute("SELECT 1 FROM matches WHERE (home_src IS NOT NULL OR away_src IS NOT NULL) "
                           "AND status NOT IN ('scheduled','bye') LIMIT 1").fetchone()
    redraw = "status='scheduled'" if started else open_
    conn.execute(f"UPDATE matches SET home_id=NULL WHERE {redraw} AND home_src IS NOT NULL AND home_src<>'BYE'")
    conn.execute(f"UPDATE matches SET away_id=NULL WHERE {redraw} AND away_src IS NOT NULL AND away_src<>'BYE'")
    for _ in range(12):
        changed = False
        for m in conn.execute(f"SELECT * FROM matches WHERE {open_} ORDER BY seq").fetchall():
            for side in ("home", "away"):
                src = m[f"{side}_src"]
                if m[f"{side}_id"] is None and src and src != "BYE":
                    tid = resolve_src(conn, src)
                    if tid:
                        conn.execute(f"UPDATE matches SET {side}_id=? WHERE id=?", (tid, m["id"]))
                        changed = True
        if not changed:
            break


def _result_points(m, side: str) -> tuple[int, str]:
    """Points and W/D/L for one side of a confirmed league or group match."""
    win = winner_side(m)
    if win is None:
        return POINTS_DRAW, "D"
    if m["decided"] in ("et", "pens"):
        return (POINTS_ET_WIN, "W") if win == side else (POINTS_ET_LOSS, "L")
    return (POINTS_WIN, "W") if win == side else (0, "L")


def standings(conn, stage_id: int, grp: str = "") -> list[dict]:
    teams = conn.execute(
        "SELECT t.* FROM stage_teams st JOIN teams t ON t.id = st.team_id WHERE st.stage_id=? AND st.grp=?",
        (stage_id, grp)).fetchall()
    rows = {t["id"]: {"team_id": t["id"], "name": t["name"], "short": t["short"], "color": t["color"],
                      "p": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "gd": 0, "pts": 0, "form": []}
            for t in teams}
    played = conn.execute(
        "SELECT * FROM matches WHERE stage_id=? AND grp=? AND status='confirmed' ORDER BY seq",
        (stage_id, grp)).fetchall()
    for m in played:
        h, a = rows.get(m["home_id"]), rows.get(m["away_id"])
        if not h or not a:
            continue
        hg, ag = m["home_goals"], m["away_goals"]
        for r, side, f, ag_ in ((h, "home", hg, ag), (a, "away", ag, hg)):
            pts, res = _result_points(m, side)
            r["p"] += 1
            r["gf"] += f
            r["ga"] += ag_
            r["pts"] += pts
            r[{"W": "w", "D": "d", "L": "l"}[res]] += 1
            r["form"].append(res)
    for r in rows.values():
        r["gd"] = r["gf"] - r["ga"]
        r["form"] = r["form"][-5:]

    ordered = sorted(rows.values(), key=lambda r: (-r["pts"], -r["gd"], -r["gf"], r["name"].lower()))
    # Head-to-head among teams still level on points, goal difference and goals scored
    out, i = [], 0
    while i < len(ordered):
        j = i
        key = lambda r: (r["pts"], r["gd"], r["gf"])
        while j + 1 < len(ordered) and key(ordered[j + 1]) == key(ordered[i]):
            j += 1
        cluster = ordered[i:j + 1]
        if len(cluster) > 1:
            ids = {r["team_id"] for r in cluster}
            h2h = {tid: [0, 0, 0] for tid in ids}  # pts, gd, gf
            for m in played:
                if m["home_id"] in ids and m["away_id"] in ids:
                    hg, ag = m["home_goals"], m["away_goals"]
                    for tid, side, f, a in ((m["home_id"], "home", hg, ag), (m["away_id"], "away", ag, hg)):
                        h2h[tid][0] += _result_points(m, side)[0]
                        h2h[tid][1] += f - a
                        h2h[tid][2] += f
            cluster.sort(key=lambda r: (-h2h[r["team_id"]][0], -h2h[r["team_id"]][1], -h2h[r["team_id"]][2], r["name"].lower()))
        out.extend(cluster)
        i = j + 1
    for pos, r in enumerate(out, 1):
        r["pos"] = pos
    return out


def _ordinal(n: int) -> str:
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n if n < 20 else n % 10, 'th') }"


def bracket_warnings(conn) -> list[str]:
    """Played matches whose slot now points at another pair, after a correction (they keep the pair that played):
    a group's order, a winner or loser, or the best quarter-final losers changed. One sentence each."""
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM teams")}
    labels = {r["id"]: r["label"] for r in conn.execute("SELECT id, label FROM matches")}
    out = []
    for m in conn.execute("SELECT * FROM matches WHERE status IN ('live','finished','confirmed','bye') ORDER BY seq"):
        for side in ("home", "away"):
            src, played = m[f"{side}_src"], m[f"{side}_id"]
            if not src or src == "BYE" or not played:
                continue
            if src.startswith("LB"):
                # the pairs who played for the place against the pairs who would now: a swap between them is fine
                ranked = best_losers(conn, src) or []
                lb = [s for s in ("home", "away") if (m[f"{s}_src"] or "").startswith("LB")]
                ranks = [int(m[f"{s}_src"].split(":")[1]) for s in lb]
                should = {ranked[r - 1] for r in ranks if len(ranked) >= r}
                if not should or played in should:
                    continue
                now = next(iter(should - {m[f"{s}_id"] for s in lb}), None)
            else:
                now = resolve_src(conn, src)
            if now is None or now == played:
                continue
            who = names.get(played, "?")
            if src[0] == "S":
                sid, grp, pos = src[1:].split(":")
                table = standings(conn, int(sid), grp)
                where = next((r["pos"] for r in table if r["team_id"] == played), None)
                now_txt = f"are now {_ordinal(where)}" if where else "are no longer in it"
                did = f"had the bye as {grp}{pos}" if m["status"] == "bye" else f"played {m['label']} as {grp}{pos}"
                out.append(f"Group {grp} has changed since the playoffs were drawn: {who} {now_txt} but {did}.")
            elif src.startswith("LB"):
                out.append(f"The quarter-final losers have changed since {m['label']} was played: "
                           f"{names.get(now, '?')} should have played it instead of {who}.")
            else:
                feeder = labels.get(int(src[1:]), "Its earlier match")
                verb = "won" if src[0] == "W" else "lost"
                out.append(f"{feeder} has changed since {m['label']} was played: {names.get(now, '?')} {verb} it, "
                           f"but {who} played {m['label']}.")
    return out


def describe_src(conn, src: str | None) -> str:
    if not src:
        return ""
    if src == "BYE":
        return "Bye"
    if src.startswith("LB"):
        return {1: "Best quarter-final loser", 2: "2nd best quarter-final loser"}.get(int(src.split(":")[1]), "Quarter-final loser")
    if src[0] == "W":
        m = conn.execute("SELECT short_label FROM matches WHERE id=?", (int(src[1:]),)).fetchone()
        return f"Winner {m['short_label']}" if m else "Winner"
    if src[0] == "L":
        m = conn.execute("SELECT short_label FROM matches WHERE id=?", (int(src[1:]),)).fetchone()
        return f"Loser {m['short_label']}" if m else "Loser"
    if src[0] == "S":
        _, grp, pos = src[1:].split(":")
        pos = int(pos)
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(pos if pos < 20 else pos % 10, "th")
        return f"Group {grp} {pos}{suffix}" if grp else f"League {pos}{suffix}"
    return src


def champion_id(conn) -> int | None:
    last = conn.execute("SELECT * FROM stages ORDER BY idx DESC LIMIT 1").fetchone()
    if not last:
        return None
    if last["kind"] == "knockout":
        final = conn.execute("SELECT id FROM matches WHERE stage_id=? AND short_label='F'", (last["id"],)).fetchone() or \
            conn.execute("SELECT id FROM matches WHERE stage_id=? ORDER BY round DESC, slot LIMIT 1", (last["id"],)).fetchone()
        return winner_id(conn, final["id"]) if final else None
    if group_complete(conn, last["id"], ""):
        table = standings(conn, last["id"], "")
        return table[0]["team_id"] if table else None
    return None


# ---------------------------------------------------------------- timetable and consoles

def _setting(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row and row["value"] != "" else default


def planned_start(conn) -> float:
    """Epoch seconds of the start_time setting today ("17:30"), or now if it isn't set or is unreadable."""
    hhmm = _setting(conn, "start_time")
    try:
        h, m = (int(x) for x in hhmm.split(":"))
        lt = time.localtime()
        return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 0, 0, 0, -1))
    except (ValueError, AttributeError):
        return time.time()


def _plan(conn, now: float, start: float, fixed: bool) -> dict[int, dict]:
    """Start, end and console for every match that is played (byes excluded).

    Played matches keep their real times. Scheduled ones go in play order onto their console (or, when not
    fixed, the console that frees first), never before both pairs are free, the matches they depend on are
    over, the group stage plus the break is over (for playoffs), and every other match is over (for the final).
    """
    group = int(_setting(conn, "minutes_per_match", "15")) * 60
    playoff = int(_setting(conn, "minutes_per_playoff", str(group // 60))) * 60
    brk = int(_setting(conn, "break_minutes", "0")) * 60
    consoles = max(1, min(2, int(_setting(conn, "consoles", "1"))))
    kinds = {r["id"]: r["kind"] for r in conn.execute("SELECT id, kind FROM stages")}
    has_groups = any(k != "knockout" for k in kinds.values())
    rows = conn.execute("SELECT * FROM matches WHERE status<>'bye' ORDER BY seq").fetchall()
    started = any(m["status"] != "scheduled" for m in rows)
    base = now if started else max(now, start)  # once the night has begun, the planned start no longer matters
    free = {c: base for c in range(1, consoles + 1)}
    team_free: dict[int, float] = {}
    end_of: dict[int, float] = {}
    plan: dict[int, dict] = {}
    group_end = 0.0

    def dur(m):
        return playoff if kinds.get(m["stage_id"]) == "knockout" else group

    # each group on its own PS4 (2 groups, 2 PS4s): group A on PS4 1, group B on PS4 2; playoffs on either
    try:
        fmt = json.loads(_setting(conn, "format", "") or "{}")
    except ValueError:
        fmt = {}
    own = {}
    if consoles == 2 and fmt.get("consoles_by_group"):
        letters = sorted({r["grp"] for r in rows if r["grp"]})
        own = {L: i + 1 for i, L in enumerate(letters) if i < consoles}

    for m in rows:  # what has happened (or is happening) keeps its real time
        if m["status"] == "scheduled":
            continue
        c = min(m["console"] or 1, consoles)
        st = m["started_at"] or m["ended_at"] or now
        if m["status"] == "live":
            end = max(now, st + dur(m))
        else:
            end = m["ended_at"] or st + dur(m)
        if m["status"] in ("live", "finished"):
            free[c] = max(free[c], end)
            for t in (m["home_id"], m["away_id"]):
                team_free[t] = max(team_free.get(t, 0), end)
        end_of[m["id"]] = end
        if kinds.get(m["stage_id"]) != "knockout":
            group_end = max(group_end, end)
        plan[m["id"]] = {"id": m["id"], "console": c, "start": st, "end": end, "status": m["status"]}

    scheduled = [m for m in rows if m["status"] == "scheduled"]
    final_ids = {m["id"] for m in rows if m["short_label"] == "F"}
    for m in scheduled:
        earliest = base
        for t in (m["home_id"], m["away_id"]):
            if t:
                earliest = max(earliest, team_free.get(t, 0))
        for src in (m["home_src"], m["away_src"]):
            for dep in src_matches(src):
                earliest = max(earliest, end_of.get(dep, 0))
        knockout = kinds.get(m["stage_id"]) == "knockout"
        if knockout and has_groups:
            earliest = max(earliest, group_end + brk)
        if m["id"] in final_ids:
            earliest = max([earliest] + [p["end"] for p in plan.values()])
        if m["grp"] in own:
            c = own[m["grp"]]
        elif fixed and m["console"] and m["console"] <= consoles:
            c = m["console"]
        else:
            c = min(free, key=lambda k: (max(free[k], earliest), k))
        st = max(free[c], earliest)
        end = st + dur(m)
        free[c] = end
        for t in (m["home_id"], m["away_id"]):
            if t:
                team_free[t] = end
        end_of[m["id"]] = end
        if not knockout:
            group_end = max(group_end, end)
        plan[m["id"]] = {"id": m["id"], "console": c, "start": st, "end": end, "status": "scheduled"}
    return plan


def assign_consoles(conn) -> None:
    """Give every match that hasn't started a console, planned so both PS4s stay busy (called at generate and
    when the number of consoles changes)."""
    plan = _plan(conn, now=time.time(), start=planned_start(conn), fixed=False)
    for mid, p in plan.items():
        if p["status"] == "scheduled":
            conn.execute("UPDATE matches SET console=? WHERE id=?", (p["console"], mid))
    conn.execute("UPDATE matches SET console=1 WHERE console IS NULL")


def timetable(conn, now: float | None = None, start: float | None = None) -> list[dict]:
    """Every match with its console and planned (or real) start and end, in time order."""
    now = time.time() if now is None else now
    start = planned_start(conn) if start is None else start
    return sorted(_plan(conn, now, start, fixed=True).values(), key=lambda p: (p["start"], p["console"]))
