"""Statistics of the running tournament: every player and pair, records, and the awards (golden boot and the rest).

`compute(state)` works on `main.build_state()` and stores nothing: a corrected result corrects the statistics. Only
confirmed matches count. A goal's place in the match (opening, winning, comeback) counts only when the order is really
known: minutes on every goal, or goals tapped one after another; a result typed in afterwards has none."""
from collections import Counter

OWN = "own goal"
LATE = 80            # from this minute a goal is a late one
TAPPED_APART = 5.0   # seconds between two goals tapped live; a typed-in sheet writes them all at once
MVP = {"goals": ("Goals", 2), "winning_goals": ("Winning goals", 2), "knockout_goals": ("Knockout goals", 1),
       "won": ("Matches won", 1), "red": ("Red cards", -2)}
CHAMPION_POINTS = 3


def _ordered(goals: list[dict]) -> list[dict] | None:
    """The match's goals as they fell, or None when nobody knows."""
    if len(goals) < 2:
        return list(goals)
    if all(g["minute"] is not None for g in goals):
        return sorted(goals, key=lambda g: (g["minute"], g["id"]))
    by_time = sorted(goals, key=lambda g: g["created_at"] or 0)
    if all((b["created_at"] or 0) - (a["created_at"] or 0) >= TAPPED_APART for a, b in zip(by_time, by_time[1:])):
        return by_time
    return None


def _run(results: list[bool]) -> int:
    best = now = 0
    for r in results:
        now = now + 1 if r else 0
        best = max(best, now)
    return best


def _title(name: str) -> str:
    return " ".join(w[:1].upper() + w[1:].lower() for w in name.split())


def _s(n, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _score(m) -> str:
    out = f"{m['home_goals']}–{m['away_goals']}"
    if m["pen_home"] is not None and m["pen_away"] is not None:
        out += f" ({m['pen_home']}–{m['pen_away']} pens)"
    return out


def compute(state: dict) -> dict:
    played = sorted((m for m in state["matches"] if m["status"] == "confirmed" and m["home"]["team"] and m["away"]["team"]),
                    key=lambda m: (m["started_at"] or m["ended_at"] or 0, m["seq"]))
    champion = (state["tournament"].get("champion") or {}).get("id")
    pairs = {t["id"]: {"id": t["id"], "name": t["name"], "color": t["color"], "club": t["club"], "players": t["players"],
                       "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "clean_sheets": 0, "red": 0,
                       "comebacks": 0, "comeback_from": 0, "_unbeaten": []} for t in state["teams"]}
    players: dict[tuple[int, str], dict] = {}
    for t in state["teams"]:
        for p in t["players"]:
            players[t["id"], p.lower()] = {
                "name": p, "pair_id": t["id"], "pair": t["name"], "color": t["color"], "club": t["club"],
                "goals": 0, "knockout_goals": 0, "opening_goals": 0, "winning_goals": 0, "late_goals": 0, "hat_tricks": 0,
                "best_match": 0, "scored_in": 0, "fastest": None, "red": 0, "_scored": [], "_footballers": Counter()}
    who = lambda team, e: players.get((team["id"], (e["player"] or "").strip().lower()))
    totals = {"matches": len(played), "goals": 0, "unnamed": 0, "own_goals": 0, "red": 0, "with_minute": 0}
    quarters, footballers, fastest = [0] * 6, {}, []

    for m in played:
        teams = {s: m[s]["team"] for s in ("home", "away")}
        goals = [e for e in m["events"] if e["type"] == "goal"]
        here = Counter()
        for s, o in (("home", "away"), ("away", "home")):
            r = pairs[teams[s]["id"]]
            r["played"] += 1
            r["gf"] += m[f"{s}_goals"]
            r["ga"] += m[f"{o}_goals"]
            r["clean_sheets"] += m[f"{o}_goals"] == 0
            r["won" if m["winner"] == s else "drawn" if m["winner"] is None else "lost"] += 1
            r["_unbeaten"].append(m["winner"] != o)
        for e in m["events"]:
            if e["type"] not in ("goal", "red"):   # yellow cards aren't tracked
                continue
            p = who(teams[e["side"]], e)
            if e["type"] != "goal":
                totals[e["type"]] += 1
                pairs[teams[e["side"]]["id"]][e["type"]] += 1
                if p:
                    p[e["type"]] += 1
                continue
            totals["goals"] += 1
            if e["minute"] is not None:
                totals["with_minute"] += 1
                quarters[min(5, max(0, e["minute"] - 1) // 15)] += 1
            if (e["player"] or "").strip().lower() == OWN:
                totals["own_goals"] += 1
                continue
            name = (e["footballer"] or "").strip()
            if name:
                f = footballers.setdefault(name.lower(), {"name": _title(name), "goals": 0, "by": Counter()})
                f["goals"] += 1
                if p:
                    f["by"][p["name"]] += 1
                    p["_footballers"][_title(name)] += 1
            if not p:
                totals["unnamed"] += 1
                continue
            here[teams[e["side"]]["id"], p["name"].lower()] += 1
            p["goals"] += 1
            p["knockout_goals"] += bool(m["knockout"])
            if e["minute"] is not None:
                p["late_goals"] += e["minute"] >= LATE
                p["fastest"] = e["minute"] if p["fastest"] is None else min(p["fastest"], e["minute"])
                fastest.append((e["minute"], p, m, e))
        for s in ("home", "away"):
            for name in teams[s]["players"]:
                p = players[teams[s]["id"], name.lower()]
                n = here[teams[s]["id"], name.lower()]
                p["_scored"].append(n > 0)
                p["best_match"] = max(p["best_match"], n)
                p["scored_in"] += n > 0
                p["hat_tricks"] += n >= 3

        order = _ordered(goals)
        if not order or len(order) != m["home_goals"] + m["away_goals"]:
            continue
        first = who(teams[order[0]["side"]], order[0])
        if first:
            first["opening_goals"] += 1
        w = m["winner"]
        if w and m["home_goals"] != m["away_goals"]:
            o = "away" if w == "home" else "home"
            mine = [e for e in order if e["side"] == w]
            decider = who(teams[w], mine[m[f"{o}_goals"]])
            if decider:
                decider["winning_goals"] += 1
        if w:
            down = worst = 0
            for e in order:
                down += -1 if e["side"] == w else 1
                worst = max(worst, down)
            if worst:
                r = pairs[teams[w]["id"]]
                r["comebacks"] += 1
                r["comeback_from"] = max(r["comeback_from"], worst)

    for r in pairs.values():
        n = r["played"]
        r.update(gd=r["gf"] - r["ga"], gf_per_match=round(r["gf"] / n, 2) if n else None, ga_per_match=round(r["ga"] / n, 2) if n else None,
                 win_rate=round(100 * r["won"] / n) if n else None, unbeaten=_run(r.pop("_unbeaten")), champion=r["id"] == champion)
    for p in players.values():
        r = pairs[p["pair_id"]]
        own = sum(q["goals"] for q in players.values() if q["pair_id"] == p["pair_id"])
        fav = p.pop("_footballers").most_common(1)
        p.update({k: r[k] for k in ("played", "won", "drawn", "lost", "win_rate", "champion")})
        p.update(per_match=round(p["goals"] / r["played"], 2) if r["played"] else None, streak=_run(p.pop("_scored")),
                 pair_share=round(100 * p["goals"] / own) if own else None,
                 footballer={"name": fav[0][0], "goals": fav[0][1]} if fav else None)
        p["points_from"] = [(label, p[k] * worth) for k, (label, worth) in MVP.items() if p[k]]
        if p["champion"]:
            p["points_from"].append(("Champion", CHAMPION_POINTS))
        p["points"] = sum(n for _, n in p["points_from"])
    ps = sorted(players.values(), key=lambda p: (-p["goals"], -p["knockout_goals"], p["played"], p["name"].lower()))
    rs = sorted(pairs.values(), key=lambda r: (-(r["win_rate"] or 0), -r["gd"], -r["gf"], r["name"].lower()))
    return {"totals": totals | {"per_match": round(totals["goals"] / len(played), 2) if played else None},
            "players": ps, "pairs": rs, "awards": _awards(ps, rs, played, state, fastest) if played else [],
            "records": _records(played, rs), "quarters": quarters if totals["with_minute"] else None,
            "footballers": [{"name": f["name"], "goals": f["goals"], "by": f["by"].most_common(1)[0][0] if f["by"] else ""}
                            for f in sorted(footballers.values(), key=lambda f: (-f["goals"], f["name"]))[:10]]}


def _awards(ps, rs, played, state, fastest) -> list[dict]:
    out = []
    face = lambda x: {"name": x["name"], "pair": x.get("pair", ""), "color": x["color"], "club": x["club"]}

    def give(key, name, rows, value, text, about, least=1, why="", high=True, runners=True):
        """The award to whoever has the most (or least) of `value`; everybody level shares it."""
        rows = [(value(r), r) for r in rows if value(r) is not None]
        if not rows:
            return
        best = (max if high else min)(v for v, _ in rows)
        if least is not None and best < least:
            return
        won = [r for v, r in rows if v == best]
        if len(won) > 3:      # shared by half the room is no award
            return
        behind = sorted((x for x in rows if x[0] != best and (least is None or x[0] >= least)), key=lambda x: x[0], reverse=high)[:2] if runners else []
        out.append({"key": key, "name": name, "about": about, "winners": [face(r) for r in won], "value": text(won[0]), "why": why,
                    "next": [{**face(r), "value": text(r)} for _, r in behind]})

    top = max((p["goals"] for p in ps), default=0)
    if top:
        level = [p for p in ps if p["goals"] == top]
        why = ""
        if len(level) > 1:
            ko = [p for p in level if p["knockout_goals"] == max(q["knockout_goals"] for q in level)]
            fewer = [p for p in ko if p["played"] == min(q["played"] for q in ko)]
            why = "level on goals, more of them in the knockout" if len(ko) < len(level) and len(ko) == len(fewer) else \
                "level on goals, in fewer matches" if len(fewer) < len(level) else "level on everything"
            level = fewer
        rest = [p for p in ps if p not in level and p["goals"]][:4]
        text = lambda p: _s(p["goals"], "goal")
        out.append({"key": "boot", "name": "Golden boot", "about": "Most goals", "winners": [face(p) for p in level], "value": text(level[0]),
                    "why": why, "next": [{**face(p), "value": text(p)} for p in rest]})
    give("mvp", "Player of the tournament", ps, lambda p: p["points"], lambda p: _s(p["points"], "point"),
         "Goals 2, winning goals 2 more, knockout goals 1 more, wins 1, champion 3, red card −2")
    if out and out[-1]["key"] == "mvp" and len(out[-1]["winners"]) == 1:   # where the points come from
        best = max(ps, key=lambda p: p["points"])
        parts = ", ".join(f"{label} {n}".replace("-", "−") for label, n in best["points_from"]).lower()
        out[-1]["detail"] = parts[:1].upper() + parts[1:]
    give("clutch", "Match winner", ps, lambda p: p["winning_goals"], lambda p: _s(p["winning_goals"], "winning goal"), "Most goals that decided a match")
    give("big_game", "Big-game player", ps, lambda p: p["knockout_goals"], lambda p: _s(p["knockout_goals"], "knockout goal"), "Most goals in the knockout")
    give("hattrick", "Best single match", ps, lambda p: p["best_match"], lambda p: f"{p['best_match']} goals in one match", "Most goals in one match", least=2)
    give("streak", "Hot streak", ps, lambda p: p["streak"], lambda p: f"scored in {p['streak']} matches in a row", "Longest run of matches with a goal", least=2)
    give("opener", "Ice breaker", ps, lambda p: p["opening_goals"], lambda p: _s(p["opening_goals"], "opening goal"), "Most first goals of a match")
    if fastest:
        first = min(x[0] for x in fastest)
        rows = {id(x[1]): x for x in fastest if x[0] == first}.values()
        if len(rows) <= 3:
            out.append({"key": "fastest", "name": "Fastest goal", "about": "Earliest goal of the tournament", "value": f"{first}'", "next": [],
                        "winners": [face(x[1]) for x in rows], "why": next(iter(rows))[2]["label"]})
    give("late", "Late show", ps, lambda p: p["late_goals"], lambda p: _s(p["late_goals"], "late goal"), f"Most goals from the {LATE}th minute on")
    enough = max(r["played"] for r in rs) / 2      # one lucky match is no award
    regular = [r for r in rs if r["played"] and r["played"] >= enough]
    give("glove", "Golden glove", regular, lambda r: r["ga_per_match"], lambda r: f"{r['ga_per_match']:g} conceded a match, {_s(r['clean_sheets'], 'clean sheet')}",
         "Fewest goals conceded per match", least=None, high=False)
    give("attack", "Best attack", regular, lambda r: r["gf_per_match"], lambda r: f"{r['gf_per_match']:g} goals a match", "Most goals per match", least=0.01)
    give("comeback", "Comeback kings", rs, lambda r: r["comebacks"], lambda r: f"{_s(r['comebacks'], 'win')} from behind" + (f", once from {r['comeback_from']} down" if r["comeback_from"] > 1 else ""),
         "Most matches won after being behind")
    split = lambda r: (lambda g: min(g) / sum(g) if len(g) == 2 and sum(g) >= 4 else None)([p["goals"] for p in ps if p["pair_id"] == r["id"]])
    give("duo", "Perfect partners", rs, lambda r: split(r) or None, lambda r: " and ".join(str(p["goals"]) for p in ps if p["pair_id"] == r["id"]) + " goals",
         "Goals split most evenly between partners", least=0.35, runners=False)
    give("cards", "Hothead", ps, lambda p: p["red"], lambda p: _s(p["red"], "red card"), "Most red cards")
    votes = {int(k): n for k, n in (state.get("votes") or {}).items()}
    goals = [(votes[e["id"]], e, m) for m in played for e in m["events"] if e["type"] == "goal" and votes.get(e["id"])]
    if goals:
        most = max(n for n, _, _ in goals)
        best = [(e, m) for n, e, m in goals if n == most]
        named = [next((p for p in ps if p["pair_id"] == m[e["side"]]["team"]["id"] and p["name"].lower() == (e["player"] or "").lower()), None) for e, m in best]
        if len(best) <= 3 and all(named):
            out.append({"key": "goal_of_night", "name": "Goal of the tournament", "about": "The most votes on Highlights", "value": _s(most, "vote"), "next": [],
                        "winners": [face(p) for p in named], "why": best[0][1]["label"], "clip_url": best[0][0]["clip_url"]})
    return out


def _records(played, rs) -> list[dict]:
    if not played:
        return []
    line = lambda m: f"{m['home']['team']['name']} {_score(m)} {m['away']['team']['name']}"
    out = []
    margin = lambda m: abs(m["home_goals"] - m["away_goals"])
    big = max(played, key=lambda m: (margin(m), m["home_goals"] + m["away_goals"]))
    if margin(big) > 1:
        out.append({"key": "biggest_win", "name": "Biggest win", "value": line(big), "about": big["label"], "match_id": big["id"]})
    most = max(played, key=lambda m: m["home_goals"] + m["away_goals"])
    if most["home_goals"] + most["away_goals"]:
        out.append({"key": "most_goals", "name": "Most goals in a match", "value": line(most), "about": most["label"], "match_id": most["id"]})
    run = max(rs, key=lambda r: r["unbeaten"])
    if run["unbeaten"] > 1:
        out.append({"key": "unbeaten", "name": "Longest unbeaten run", "value": run["name"], "about": _s(run["unbeaten"], "match", "matches"), "match_id": None})
    extra = sum(m["decided"] == "et" for m in played), sum(m["decided"] == "pens" for m in played)
    if any(extra):
        out.append({"key": "extra", "name": "Went the distance", "value": f"{extra[0]} in extra time, {extra[1]} on penalties", "about": "Matches not settled in normal time", "match_id": None})
    return out
