"""Tournament logic: formats, fixtures, standings and knockout progression.

Formats (stored as JSON in settings.format):
  {"type": "league", "legs": 1|2}
  {"type": "league_playoff", "legs": 1|2, "playoff": 2|4|8}
  {"type": "groups_knockout", "groups": 2|4|8, "advance": 1|2}
  {"type": "knockout"}

Teams placed into later rounds are described by "sources":
  S<stage_id>:<group>:<position>   e.g. S1:A:2  = 2nd in group A
  W<match_id>                      winner of that match
  BYE                              free pass (knockout with a non-power-of-two field)
"""
import json
import math
import random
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
    if n == 6:
        return {"type": "league_playoff", "legs": 1, "playoff": 4}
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
        if g not in (2, 4, 8) or adv not in (1, 2):
            raise TournamentError("Invalid group settings.")
        if min(_group_sizes(n, g)) < max(3, adv + 1):
            raise TournamentError(f"{g} groups need at least {g * 3} teams.")
    elif t == "knockout":
        pass
    else:
        raise TournamentError("Unknown format.")


def match_count(fmt: dict, n: int) -> int:
    t = fmt["type"]
    if t == "league":
        return _rr_count(n, fmt["legs"])
    if t == "league_playoff":
        return _rr_count(n, fmt["legs"]) + fmt["playoff"] - 1
    if t == "groups_knockout":
        return sum(_rr_count(s, 1) for s in _group_sizes(n, fmt["groups"])) + fmt["groups"] * fmt["advance"] - 1
    return n - 1  # knockout, byes are not played


def describe(fmt: dict, n: int) -> str:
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
        adv = "winner" if fmt["advance"] == 1 else "top 2"
        return f"{fmt['groups']} groups of {size_txt}, {adv} of each group go to the knockout."
    size = 1 << math.ceil(math.log2(n))
    byes = size - n
    return "Straight knockout" + (f" ({byes} bye{'s' if byes > 1 else ''} in round 1)." if byes else ".")


def options(n: int, minutes_per_match: int) -> list[dict]:
    """All sensible formats for n teams, with match count and time estimate."""
    cands = [
        {"type": "league", "legs": 1},
        {"type": "league", "legs": 2},
        {"type": "league_playoff", "legs": 1, "playoff": 2},
        {"type": "league_playoff", "legs": 1, "playoff": 4},
        {"type": "league_playoff", "legs": 1, "playoff": 8},
        {"type": "groups_knockout", "groups": 2, "advance": 2},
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
            "minutes": m * minutes_per_match,
            "recommended": f == rec,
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
            if adv == 1:
                first = [(None, src(letters[i], 1), None, src(letters[i + 1], 1)) for i in range(0, g, 2)]
            else:
                pairs = [(letters[i], letters[i + 1]) for i in range(0, g, 2)]
                first = [(None, src(x, 1), None, src(y, 2)) for x, y in pairs] + \
                        [(None, src(y, 1), None, src(x, 2)) for x, y in pairs]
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
        conn.execute("UPDATE settings SET value=? WHERE key='format'", (json.dumps(fmt),))
        resolve(conn)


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


def group_complete(conn, stage_id: int, grp: str) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) AS n, SUM(status='confirmed') AS done FROM matches WHERE stage_id=? AND grp=?",
        (stage_id, grp)).fetchone()
    return row["n"] > 0 and row["n"] == row["done"]


def resolve_src(conn, src: str) -> int | None:
    if not src or src == "BYE":
        return None
    if src[0] == "W":
        return winner_id(conn, int(src[1:]))
    if src[0] == "S":
        sid, grp, pos = src[1:].split(":")
        sid, pos = int(sid), int(pos)
        if not group_complete(conn, sid, grp):
            return None
        table = standings(conn, sid, grp)
        return table[pos - 1]["team_id"] if len(table) >= pos else None
    return None


def resolve(conn) -> None:
    """Re-derive which teams play the not-yet-started knockout matches."""
    conn.execute("UPDATE matches SET home_id=NULL WHERE status='scheduled' AND home_src IS NOT NULL AND home_src<>'BYE'")
    conn.execute("UPDATE matches SET away_id=NULL WHERE status='scheduled' AND away_src IS NOT NULL AND away_src<>'BYE'")
    for _ in range(12):
        changed = False
        for m in conn.execute("SELECT * FROM matches WHERE status='scheduled' ORDER BY seq").fetchall():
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


def describe_src(conn, src: str | None) -> str:
    if not src:
        return ""
    if src == "BYE":
        return "Bye"
    if src[0] == "W":
        m = conn.execute("SELECT short_label FROM matches WHERE id=?", (int(src[1:]),)).fetchone()
        return f"Winner {m['short_label']}" if m else "Winner"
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
        final = conn.execute("SELECT id FROM matches WHERE stage_id=? ORDER BY round DESC LIMIT 1", (last["id"],)).fetchone()
        return winner_id(conn, final["id"]) if final else None
    if group_complete(conn, last["id"], ""):
        table = standings(conn, last["id"], "")
        return table[0]["team_id"] if table else None
    return None
