"""Archive of finished tournaments: frozen JSON snapshots plus per-player rows for all-time stats."""
import json
import time
from collections import Counter

from . import db, engine
from .players import OWN_GOAL, canonical, canonical_club

TEAM_COLORS = ["#2f80ed", "#eb5757", "#27ae60", "#f2c94c", "#9b51e0", "#f2994a",
               "#56ccf2", "#e84393", "#6fcf97", "#bb6bd9", "#ff7f50", "#00b894",
               "#fdcb6e", "#74b9ff", "#a29bfe", "#fab1a0"]

PLAYER_COLS = ("player", "team", "partner", "finish", "played", "won", "drawn", "lost", "goals", "reds")


# ---------------------------------------------------------------- storage

def _final_score(data: dict, champ: str, runner: str) -> str:
    """Score of the final from the champion's side; empty when the tournament had no final (league only)."""
    stages = data.get("stages", [])
    for m in reversed(data.get("matches", [])):
        stage = stages[m["stage"]] if m["stage"] < len(stages) else {}
        if stage.get("kind") != "bracket" or {m["home"], m["away"]} != {champ, runner}:
            continue
        home = m["home"] == champ
        cg, rg = (m["hg"], m["ag"]) if home else (m["ag"], m["hg"])
        out = f"{cg}–{rg}"
        if m.get("pen_home") is not None and m.get("pen_away") is not None:
            cp, rp = (m["pen_home"], m["pen_away"]) if home else (m["pen_away"], m["pen_home"])
            out += f" ({cp}–{rp} pens)"
        return out
    return ""


def save(conn, *, key: str, name: str, held: str, source: str, data: dict, players: list[dict]) -> int:
    places = {p["pos"]: p["team"] for p in data.get("placings", []) if p["pos"] in (1, 2)}
    champ, runner = places.get(1, ""), places.get(2, "")
    final = _final_score(data, champ, runner) if champ and runner else ""
    seen = set()
    for p in players:
        if p["player"] in seen:
            raise engine.TournamentError(f"Two players are called {p['player']}. "
                                         "Rename one on the Teams tab, then archive again.")
        seen.add(p["player"])
    with engine.tx(conn):
        row = conn.execute("SELECT id FROM archive_tournaments WHERE key=?", (key,)).fetchone()
        values = (name, held, source, champ, runner, final, len(data.get("teams", [])), json.dumps(data))
        if row:
            tid = row["id"]
            conn.execute("UPDATE archive_tournaments SET name=?, held=?, source=?, champion=?, runner_up=?, "
                         "final_score=?, pairs=?, data=? WHERE id=?", values + (tid,))
            conn.execute("DELETE FROM archive_players WHERE tournament_id=?", (tid,))
        else:
            tid = conn.execute("INSERT INTO archive_tournaments(name, held, source, champion, runner_up, final_score, "
                               "pairs, data, key, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                               values + (key, time.time())).lastrowid
        for p in players:
            conn.execute(f"INSERT INTO archive_players(tournament_id, {', '.join(PLAYER_COLS)}) "
                         f"VALUES (?{', ?' * len(PLAYER_COLS)})", (tid,) + tuple(p[c] for c in PLAYER_COLS))
    # Fold the write-ahead log into fifa.db so copying that one file is a complete backup.
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return tid


def list_all(conn) -> list[dict]:
    rows = conn.execute("SELECT id, key, name, held, source, champion, runner_up, final_score, pairs, created_at "
                        "FROM archive_tournaments ORDER BY held DESC, key DESC").fetchall()
    return [dict(r) for r in rows]


def get(conn, key: str) -> dict | None:
    r = conn.execute("SELECT * FROM archive_tournaments WHERE key=?", (key,)).fetchone()
    if not r:
        return None
    out = dict(r)
    out["data"] = json.loads(r["data"])
    return out


def _snapshots(conn):
    for r in conn.execute("SELECT id, key, held, data FROM archive_tournaments ORDER BY held DESC, key DESC"):
        yield r["id"], r["key"], r["held"], json.loads(r["data"])


def _team_results(data: dict) -> dict[str, dict]:
    """Per team that night: played, won, drawn, lost, goals for and against (extra time / penalties count as W/L)."""
    out = {t["name"]: {"played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0} for t in data["teams"]}
    for m in data["matches"]:
        for side, team, f, a in (("home", m["home"], m["hg"], m["ag"]), ("away", m["away"], m["ag"], m["hg"])):
            s = out.setdefault(team, {"played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0})
            s["played"] += 1
            s["gf"] += f
            s["ga"] += a
            s["won" if m["winner"] == side else "drawn" if m["winner"] is None else "lost"] += 1
    return out


def club_stats(conn) -> list[dict]:
    """Every EA FC club picked in the archive: who played it, its record and each night it was picked (newest first)."""
    clubs = {}
    for _, key, held, data in _snapshots(conn):
        results = _team_results(data)
        last_round = {}  # team -> the last bracket round it played in
        for st in data.get("stages", []):
            for rnd in st.get("rounds", []):
                for i in rnd["matches"]:
                    m = data["matches"][i]
                    last_round[m["home"]] = last_round[m["away"]] = rnd["name"]
        finish = {}
        for p in data.get("placings", []):
            finish.setdefault(p["team"], p["pos"])
        for t in data["teams"]:
            name = canonical_club(t.get("club", ""))
            if not name:
                continue
            c = clubs.setdefault(name, {"club": name, "nights": 0, "titles": 0, "finals": 0, "podiums": 0,
                                        "best_finish": None, "played": 0, "won": 0, "drawn": 0, "lost": 0,
                                        "gf": 0, "ga": 0, "players": {}, "history": []})
            r, f = results.get(t["name"], {}), finish.get(t["name"])
            c["nights"] += 1
            for k in ("played", "won", "drawn", "lost", "gf", "ga"):
                c[k] += r.get(k, 0)
            if f is not None:
                c["titles"] += f == 1
                c["finals"] += f <= 2
                c["podiums"] += f <= 3
                c["best_finish"] = f if c["best_finish"] is None else min(c["best_finish"], f)
            for p in t["players"]:
                c["players"][p] = c["players"].get(p, 0) + 1
            c["history"].append({"key": key, "held": held, "team": t["name"], "players": t["players"], "finish": f,
                                 "out_in": None if f is not None else last_round.get(t["name"]),
                                 "pairs": len(data["teams"]), **{k: r.get(k, 0) for k in ("played", "won", "drawn", "lost", "gf", "ga")}})
    out = []
    for c in clubs.values():
        c["players"] = [{"player": p, "nights": n} for p, n in sorted(c["players"].items(), key=lambda x: (-x[1], x[0].lower()))]
        out.append(c)
    out.sort(key=lambda c: (-c["nights"], -c["titles"], -c["finals"], c["club"].lower()))
    return out


def golden_boot(data: dict) -> tuple[list[str], int]:
    """(top scorers of that night, their goals): the award given that night, or for older nights the most goals."""
    for a in (data.get("stats") or {}).get("awards", []):
        if a["key"] == "boot":
            names = [canonical(w["name"]) for w in a["winners"]]
            return names, max((data["scorers"].get(n, 0) for n in names), default=0)
    goals = {p: n for p, n in (data.get("scorers") or {}).items() if p != OWN_GOAL and n > 0} if data.get("scorers_recorded") else {}
    top = max(goals.values(), default=0)
    return sorted(p for p, n in goals.items() if n == top), top


def all_time(conn) -> list[dict]:
    clubs_of: dict[str, dict[str, int]] = {}
    for _, _, _, data in _snapshots(conn):
        for t in data["teams"]:
            club = canonical_club(t.get("club", ""))
            if club:
                for p in t["players"]:
                    clubs_of.setdefault(p, {})
                    clubs_of[p][club] = clubs_of[p].get(club, 0) + 1
    boots: Counter = Counter()
    for _, _, _, data in _snapshots(conn):
        boots.update(golden_boot(data)[0])
    by = {}
    for r in conn.execute("SELECT * FROM archive_players"):
        a = by.setdefault(r["player"], {"player": r["player"], "nights": 0, "titles": 0, "finals": 0, "podiums": 0,
                                         "played": 0, "won": 0, "drawn": 0, "lost": 0, "goals": None,
                                         "goal_nights": 0, "goal_matches": 0, "reds": None, "red_nights": 0,
                                         "pairs": []})
        a["nights"] += 1
        f = r["finish"]
        if f is not None:
            a["titles"] += f == 1
            a["finals"] += f <= 2
            a["podiums"] += f <= 3
        for c in ("played", "won", "drawn", "lost"):
            a[c] += r[c]
        if r["goals"] is not None:
            a["goals"] = (a["goals"] or 0) + r["goals"]
            a["goal_nights"] += 1
            a["goal_matches"] += r["played"]
        if r["reds"] is not None:
            a["reds"] = (a["reds"] or 0) + r["reds"]
            a["red_nights"] += 1
        if r["team"] not in a["pairs"]:
            a["pairs"].append(r["team"])
    out = []
    for a in by.values():
        gm = a.pop("goal_matches")
        a["boots"] = boots.get(a["player"], 0)
        a["goals_per_match"] = round(a["goals"] / gm, 2) if a["goals"] is not None and gm else None
        a["clubs"] = [{"club": c, "nights": n} for c, n in
                      sorted(clubs_of.get(a["player"], {}).items(), key=lambda x: (-x[1], x[0].lower()))]
        out.append(a)
    out.sort(key=lambda a: (-a["titles"], -a["finals"], -a["podiums"], -a["nights"], a["player"].lower()))
    return out


# ---------------------------------------------------------------- live tournament

def _clock(ts) -> str:
    return time.strftime("%H:%M", time.localtime(ts)) if ts else ""


def snapshot_live(conn) -> tuple[dict, list[dict]]:
    teams = {t["id"]: t for t in conn.execute("SELECT * FROM teams ORDER BY id")}
    names = {tid: t["name"] for tid, t in teams.items()}
    roster = {tid: [canonical(p) for p in (t["player1"], t["player2"]) if p.strip()] for tid, t in teams.items()}
    stages = conn.execute("SELECT * FROM stages ORDER BY idx").fetchall()
    stage_pos = {s["id"]: i for i, s in enumerate(stages)}
    kinds = {s["id"]: s["kind"] for s in stages}
    rows = conn.execute("SELECT * FROM matches WHERE status='confirmed' ORDER BY seq").fetchall()
    events = conn.execute("SELECT * FROM events ORDER BY created_at, id").fetchall()
    scorers_recorded = any(e["type"] == "goal" and e["player"] for e in events)
    reds_recorded = scorers_recorded or any(e["type"] == "red" for e in events)

    clubs: dict[int, list[str]] = {tid: [] for tid in teams}
    matches, index = [], {}
    for m in rows:
        ev = [e for e in events if e["match_id"] == m["id"]]
        tally = {k: {"home": {}, "away": {}} for k in ("goal", "red")}
        for e in ev:
            if e["type"] in tally and e["player"]:
                d = tally[e["type"]][e["side"]]
                p = canonical(e["player"])
                d[p] = d.get(p, 0) + 1
        for side in ("home", "away"):
            c = m[f"{side}_club"]
            if c and c not in clubs[m[f"{side}_id"]]:
                clubs[m[f"{side}_id"]].append(c)
        index[m["id"]] = len(matches)
        grp = m["grp"]
        matches.append({
            "stage": stage_pos[m["stage_id"]], "group": f"Group {grp}" if grp else "", "time": _clock(m["started_at"]),
            "round": m["label"] if kinds[m["stage_id"]] == "knockout" else "",
            "home": names[m["home_id"]], "away": names[m["away_id"]],
            "home_club": m["home_club"], "away_club": m["away_club"],
            "hg": m["home_goals"], "ag": m["away_goals"], "decided": m["decided"],
            "pen_home": m["pen_home"], "pen_away": m["pen_away"], "winner": engine.winner_side(m), "note": m["note"],
            "scorers": tally["goal"], "reds": tally["red"],
        })

    out_stages = []
    for s in stages:
        if s["kind"] in ("league", "groups"):
            groups = []
            for g in conn.execute("SELECT DISTINCT grp FROM stage_teams WHERE stage_id=? ORDER BY grp", (s["id"],)):
                table = [{"team": r["name"], "p": r["p"], "w": r["w"], "d": r["d"], "l": r["l"], "gf": r["gf"],
                          "ga": r["ga"], "gd": r["gd"], "adjust": 0, "pts": r["pts"]}
                         for r in engine.standings(conn, s["id"], g["grp"])]
                groups.append({"name": f"Group {g['grp']}" if g["grp"] else s["name"], "table": table})
            out_stages.append({"name": s["name"], "kind": "table", "groups": groups})
        else:
            rounds = []
            for r in conn.execute("SELECT round, COUNT(*) AS n FROM matches WHERE stage_id=? GROUP BY round ORDER BY round",
                                  (s["id"],)).fetchall():
                ids = [x["id"] for x in conn.execute("SELECT id FROM matches WHERE stage_id=? AND round=? AND "
                                                    "status='confirmed' ORDER BY slot", (s["id"], r["round"]))]
                name = {1: "Final", 2: "Semi-finals", 4: "Quarter-finals"}.get(r["n"], f"Round of {r['n'] * 2}")
                rounds.append({"name": name, "matches": [index[i] for i in ids]})
            out_stages.append({"name": s["name"], "kind": "bracket", "rounds": rounds})

    placings = _live_placings(conn, stages, names)
    goals, reds = {}, {}
    for m in matches:
        for side in ("home", "away"):
            for p, n in m["scorers"][side].items():
                goals[p] = goals.get(p, 0) + n
            for p, n in m["reds"][side].items():
                reds[p] = reds.get(p, 0) + n

    data = {
        "teams": [{"name": t["name"], "players": roster[tid], "club": t["club"] or ", ".join(clubs[tid]), "color": t["color"],
                   "adjust": 0} for tid, t in teams.items()],
        "stages": out_stages, "matches": matches, "scorers": goals, "reds": reds,
        "scorers_recorded": scorers_recorded, "reds_recorded": reds_recorded, "placings": placings,
    }
    return data, players_rows(data)


def _live_placings(conn, stages, names) -> list[dict]:
    last = stages[-1] if stages else None
    if not last:
        return []
    if last["kind"] == "knockout":
        played = conn.execute("SELECT * FROM matches WHERE stage_id=? AND status='confirmed'", (last["id"],)).fetchall()
        by = {m["short_label"]: m for m in played}
        sides = lambda m: ((m["home_id"], m["away_id"]) if engine.winner_side(m) == "home" else (m["away_id"], m["home_id"]))
        out = []
        for key, pos in (("F", 1), ("3P", 3), ("5P", 5), ("7P", 7)):  # winner takes pos, loser pos + 1
            if key in by and engine.winner_side(by[key]):
                w, lose = sides(by[key])
                out += [{"pos": pos, "team": names[w]}, {"pos": pos + 1, "team": names[lose]}]
        five = by.get("5P")
        if five and (five["home_src"] or "").startswith("LB"):  # 7 pairs: the quarter-final loser left out of 5th place
            losers = [engine.loser_id(conn, mid) for mid in engine.src_matches(five["home_src"])]
            left = [t for t in losers if t and t not in (five["home_id"], five["away_id"])]
            if len(left) == 1:
                out.append({"pos": 7, "team": names[left[0]]})
        if "F" in by and "3P" not in by:  # no 3rd-place match: both semi-final losers are 3rd
            for sf in (m for m in played if m["short_label"].startswith("SF") and engine.winner_side(m)):
                out.append({"pos": 3, "team": names[sides(sf)[1]]})
        return out
    table = engine.standings(conn, last["id"], "")
    return [{"pos": r["pos"], "team": r["name"]} for r in table[:4]]


def players_rows(data: dict) -> list[dict]:
    """archive_players rows from a snapshot (shared by live archiving and the importer)."""
    finish = {}
    for p in data.get("placings", []):
        finish.setdefault(p["team"], p["pos"])
    stats = {}
    for m in data["matches"]:
        for side, team in (("home", m["home"]), ("away", m["away"])):
            s = stats.setdefault(team, {"played": 0, "won": 0, "drawn": 0, "lost": 0})
            s["played"] += 1
            if m["winner"] is None:
                s["drawn"] += 1
            elif m["winner"] == side:
                s["won"] += 1
            else:
                s["lost"] += 1
    rows = []
    for t in data["teams"]:
        ps = t["players"]
        for p in ps:
            s = stats.get(t["name"], {"played": 0, "won": 0, "drawn": 0, "lost": 0})
            rows.append({
                "player": p, "team": t["name"], "partner": next((q for q in ps if q != p), ""),
                "finish": finish.get(t["name"]), **s,
                "goals": data["scorers"].get(p, 0) if data.get("scorers_recorded") else None,
                "reds": data["reds"].get(p, 0) if data.get("reds_recorded") else None,
            })
    return [r for r in rows if r["player"] != OWN_GOAL]


def _free_key(conn, base: str) -> str:
    key, n = base, 1
    while conn.execute("SELECT 1 FROM archive_tournaments WHERE key=?", (key,)).fetchone():
        n += 1
        key = f"{base}-{n}"
    return key


def archive_current(conn, stats: dict | None = None) -> str:
    if engine.champion_id(conn) is None:
        raise engine.TournamentError("Finish the tournament first: there's no champion yet.")
    key = db.get_setting(conn, "archive_key")
    existing = get(conn, key) if key else None
    if not existing:
        key = _free_key(conn, time.strftime("%Y%m"))
    held = existing["held"] if existing else time.strftime("%Y-%m")
    data, players = snapshot_live(conn)
    if stats:   # frozen with the night: awards, players, pairs, records (app/stats.py)
        data["stats"] = stats
    save(conn, key=key, name=db.get_setting(conn, "tournament_name"), held=held, source="live", data=data,
         players=players)
    db.set_setting(conn, "archive_key", key)
    return key
