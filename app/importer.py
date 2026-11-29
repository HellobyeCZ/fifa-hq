"""One-off import of the old Andel tournament spreadsheets into the archive.

    .venv/bin/python -m app.importer [--dry-run] ~/Downloads/*_ANDEL_TOURNAMENT.xlsx

Every file is checked against what the spreadsheet itself calculated (tables, +/- corrections, bracket winners,
champion). A file that fails a check is reported and not saved. Re-running replaces what was imported before.
"""
import datetime
import sys
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

from . import archive
from .players import OWN_GOAL, canonical

NAME = "Andel FIFA tournament"

# Where the list of teams is on the main sheet: first row, and the columns for team name, club, +/- and players.
TEAMS = {
    "202306": dict(sheet="GROUP", row=4, name="A", club="F", adj="B"),
    "202308": dict(sheet="MAIN", row=2, name="B", club="A", adj="C"),
    "202312": dict(sheet="MAIN", row=2, name="B", club="A", adj="C"),
    "202404": dict(sheet="MAIN", row=2, name="D", club="C", adj="E", p1="A", p2="B"),
    "202408": dict(sheet="GROUP", row=4, name="B", club="A", adj="C"),
    "202412": dict(sheet="MAIN", row=2, name="D", club="C", adj="E", p1="A", p2="B"),
    "202505": dict(sheet="MAIN", row=2, name="C", club="B", adj="D"),
    "202508": dict(sheet="MAIN", row=2, name="C", club="B", adj="D"),
    "202604": dict(sheet="MAIN", row=2, name="C", club="B", adj="D"),
}

# Group matches level at full time and settled in extra time / golden goal ('et') or on penalties ('pens'):
# (winner, loser, how). The template gave 3-0 for these; the +/- column corrected it to 2-1.
ET_MATCHES = {
    "202306": [("Marcos&Jakub2", "Tadeas&Sebastian", "et")],     # note "draw"
    "202308": [],
    "202312": [("Sebastian&Kristian", "Akshay&Marco", "et")],    # note "pp" (po prodloužení)
    "202404": [("Vojta&Emiliano", "Martin2&Akshay", "et")],      # from +/- only
    "202408": [],
    "202412": [("Tadeas&Jan", "Vojta&Marco", "et"),              # from +/- only
               ("Emiliano&Martin2", "Jakub1&Sebastian", "et")],  # from +/- only
    "202505": [("Martin&Marco", "Tadeas&Emiliano", "et"),        # note "golden goal"
               ("Jakub2&Anastasia", "Jan&Marco2", "et")],        # note "golden goal"
    "202508": [("Jakub2&Emiliano", "Marcos&Kristian", "et")],    # from +/- only
    "202604": [("Marcos&Roman", "Ben&Kristian", "pens"),         # note "penalties"
               ("Ben&Kristian", "Jan&Alex", "et"),               # note "Overtime"
               ("Ben&Kristian", "Emiliano&Adam", "et")],         # note "Overtime"
}

# Names that only mean one player within one tournament.
CONTEXT = {"202505": {"jakub": "Jakub2"}}

# Team names that don't split into their players on "&".
TEAM_PLAYERS = {"202312": {"Jakub&Jakub": ["Jakub1", "Jakub2"]}}

# (champion, runner-up, champion's goals, runner-up's goals) in the final.
EXPECTED_FINALS = {
    "202306": ("Marco&Richard", "Tadeas&Sebastian", 7, 1),
    "202308": ("Kristian&Tadeas", "Jakub1&Julian", 3, 2),
    "202312": ("Jakub&Jakub", "Richard&Julian", 4, 1),
    "202404": ("Jakub1&Marcos", "Vojta&Emiliano", 5, 2),
    "202408": ("Kristian&Tadeas", "Jakub1&Emiliano", 5, 4),
    "202412": ("Jakub1&Sebastian", "Jakub2&Marco2", 2, 1),
    "202505": ("Tadeas&Emiliano", "Martin&Marco", 3, 2),
    "202508": ("Jakub2&Emiliano", "Jan&Martin", 5, 2),
    "202604": ("Jakub2&Akshay", "Ben&Kristian", 3, 2),
}

NOT_NOTES = {"", "a", "b", "x"}   # group letters and stray marks in the note column
SCORER_SHEETS = ("TOP SCORERS",)
RED_SHEETS = ("Red cards", "RED CARDS", "Sinners")


@dataclass
class Parsed:
    key: str
    data: dict = field(default_factory=dict)
    players: list = field(default_factory=list)
    report: list = field(default_factory=list)
    errors: list = field(default_factory=list)


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _text(v) -> str:
    return " ".join(str(v).split()) if v is not None else ""


def _hhmm(v) -> str:
    if isinstance(v, datetime.time):
        return v.strftime("%H:%M")
    if isinstance(v, datetime.datetime):
        return v.strftime("%H:%M")
    return ""


# ---------------------------------------------------------------- pieces of a workbook

def _teams(ws, lay, key, p: Parsed) -> list[dict]:
    out, r = [], lay["row"]
    while True:
        name = _text(ws[f"{lay['name']}{r}"].value)
        if not name or name.startswith("Team") and name[4:].isdigit():
            break
        if "p1" in lay:
            raw = [_text(ws[f"{lay[c]}{r}"].value) for c in ("p1", "p2")]
        else:
            raw = TEAM_PLAYERS.get(key, {}).get(name) or name.split("&")
        players = [canonical(x, CONTEXT.get(key)) for x in raw if x.strip()]
        for a, b in zip(raw, players):
            if a.strip() != b:
                p.report.append(f"name: {a!r} -> {b!r}")
        out.append({"name": name, "players": players, "club": _text(ws[f"{lay['club']}{r}"].value),
                    "color": archive.TEAM_COLORS[len(out) % len(archive.TEAM_COLORS)],
                    "adjust": int(_num(ws[f"{lay['adj']}{r}"].value) or 0)})
        r += 1
    return out


def _fixtures(ws, names: set) -> list[dict]:
    """Rows with "home  away  hg : ag  note"; found by the ':' between the scores."""
    out = []
    for row in ws.iter_rows():
        for c in row:
            if c.value != ":" or c.column < 4:
                continue
            r, k = c.row, c.column
            home, away = _text(ws.cell(r, k - 3).value), _text(ws.cell(r, k - 2).value)
            hg, ag = _num(ws.cell(r, k - 1).value), _num(ws.cell(r, k + 1).value)
            if home in names and away in names and hg is not None and ag is not None:
                note = _text(ws.cell(r, k + 2).value)
                out.append({"home": home, "away": away, "hg": int(hg), "ag": int(ag),
                            "note": "" if note.lower() in NOT_NOTES else note, "time": _hhmm(ws.cell(r, 1).value)})
    return out


def _tables(wf, wv, names: set) -> list[list[dict]]:
    """The sheet's ranked tables: cells with an INDEX(...LARGE...) formula, followed by GP W D L GF GA GD PTS."""
    def formula(v):  # plain formulas are strings; array (Ctrl+Shift+Enter) formulas keep the text in .text
        return v if isinstance(v, str) else getattr(v, "text", "") or ""

    cells = sorted(((c.column, c.row) for row in wf.iter_rows() for c in row
                    if formula(c.value).upper().startswith("=INDEX(")))
    groups, last = [], None
    for colno, r in cells:
        name = _text(wv.cell(r, colno).value)
        if name not in names:
            continue
        if not last or last != (colno, r - 1):
            groups.append([])
        vals = [_num(wv.cell(r, colno + i).value) or 0 for i in range(1, 9)]
        groups[-1].append(dict(zip(("team", "p", "w", "d", "l", "gf", "ga", "gd", "pts"), [name] + [int(v) for v in vals])))
        last = (colno, r)
    return groups


def _bracket(ws, names: set) -> list[dict]:
    """Name cells in the same column 6 rows apart are one tie; each score is 5 columns to the right."""
    by_col: dict[int, list[int]] = {}
    for row in ws.iter_rows():
        for c in row:
            if _text(c.value) in names:
                by_col.setdefault(c.column, []).append(c.row)
    ties = []
    for colno, rows in sorted(by_col.items()):
        rows.sort()
        i = 0
        while i + 1 < len(rows):
            r1, r2 = rows[i], rows[i + 1]
            if r2 - r1 != 6:
                i += 1
                continue
            t = {"col": colno, "row": r1, "home": _text(ws.cell(r1, colno).value), "away": _text(ws.cell(r2, colno).value),
                 "hg": _num(ws.cell(r1, colno + 5).value), "ag": _num(ws.cell(r2, colno + 5).value)}
            heading = ""
            for hr in range(max(r1 - 3, 1), r1):
                for hc in range(max(colno - 3, 1), colno + 4):
                    v = _text(ws.cell(hr, hc).value).lower()
                    if v in ("3rd place", "5th place"):
                        heading = v
            t["heading"] = heading
            ties.append(t)
            i += 2
    return ties


def _tally(ws) -> tuple[dict[str, int], dict[str, list[tuple[str, int]]]]:
    """Per player: total and [(column label, goals)] from a top-scorer or red-card sheet."""
    header_row, labels, total_col = None, {}, None
    for row in ws.iter_rows(max_row=5):
        texts = {c.column: _text(c.value) for c in row}
        if any(t.startswith("Game") or t in ("Goals", "Column2") for t in texts.values()):
            header_row = row[0].row
            for colno, t in texts.items():
                if t.startswith("Game") or t in ("QF", "SF", "F"):
                    labels[colno] = t
                elif t in ("Sum", "Total", "Goals", "Column2"):
                    total_col = colno
            break
    start = header_row + 1 if header_row else 1
    if not header_row:
        total_col = 2  # "Sinners": name, count
    totals, per = {}, {}
    for r in range(start, ws.max_row + 1):
        name = _text(ws.cell(r, 1).value)
        if not name:
            continue
        games = [(lab, int(_num(ws.cell(r, colno).value) or 0)) for colno, lab in sorted(labels.items())
                 if _num(ws.cell(r, colno).value) is not None]
        tot = _num(ws.cell(r, total_col).value) if total_col else None
        totals[name] = int(tot) if tot is not None else sum(n for _, n in games)
        per[name] = games
    return totals, per


# ---------------------------------------------------------------- structure checks

def check_tables(names: set, groups: list[list[dict]], fixtures: list[dict]) -> list[str]:
    """Every team in exactly one table, tables in the sheet's ranking order, fixtures inside one group."""
    errors, where = [], {}
    for gi, g in enumerate(groups):
        for r in g:
            if r["team"] in where:
                errors.append(f"table: {r['team']} appears twice")
            where[r["team"]] = gi
        keys = [(r["pts"], r["gd"], r["gf"]) for r in g]
        if keys != sorted(keys, reverse=True):
            errors.append(f"table: group {gi + 1} isn't in points, goal difference, goals order")
    for n in sorted(names - set(where)):
        errors.append(f"table: {n} is missing from the tables")
    for f in fixtures:
        if where.get(f["home"]) != where.get(f["away"]):
            errors.append(f"fixture: {f['home']} v {f['away']} are in different groups")
    return errors


def check_entrants(main_rounds: list[list[dict]], groups: list[list[dict]]) -> list[str]:
    """A team in a later round either won its previous-round tie or is a group winner with no earlier tie (a bye)."""
    errors, played = [], set()
    winners = {g[0]["team"] for g in groups if g}
    prev_winners = None
    for r in main_rounds:
        for t in r:
            for team in (t["home"], t["away"]):
                if prev_winners is not None and team not in prev_winners and (team in played or team not in winners):
                    errors.append(f"bracket: {team} is in a later round without winning the round before or a bye")
        played |= {x for t in r for x in (t["home"], t["away"])}
        prev_winners = {t["home"] if t["hg"] > t["ag"] else t["away"] for t in r}
    return errors


# ---------------------------------------------------------------- whole file

def parse(path) -> Parsed:
    path = Path(path)
    key = path.name[:6]
    p = Parsed(key=key)
    if key not in TEAMS:
        p.errors.append(f"no layout for {key}")
        return p
    lay = TEAMS[key]
    wv = openpyxl.load_workbook(path, data_only=True)
    wf = openpyxl.load_workbook(path)
    main_v, main_f = wv[lay["sheet"]], wf[lay["sheet"]]

    teams = _teams(main_v, lay, key, p)
    names = {t["name"] for t in teams}
    team_by = {t["name"]: t for t in teams}
    fixtures = _fixtures(main_v, names)
    groups = _tables(main_f, main_v, names)
    if not fixtures or not groups:
        p.errors.append("fixtures or tables not found")
        return p

    p.errors += check_tables(names, groups, fixtures)

    # ---- group stage
    group_of = {r["team"]: gi for gi, g in enumerate(groups) for r in g}
    gname = (lambda gi: f"Group {gi + 1}") if len(groups) > 1 else (lambda gi: "League")
    et = {}
    for w, l, how in ET_MATCHES.get(key, []):
        et[frozenset((w, l))] = (w, how)
    matches = []
    for f in fixtures:
        m = {"stage": 0, "group": gname(group_of.get(f["home"], 0)) if len(groups) > 1 else "", "time": f["time"],
             "round": "", "home": f["home"], "away": f["away"],
             "home_club": team_by[f["home"]]["club"], "away_club": team_by[f["away"]]["club"],
             "hg": f["hg"], "ag": f["ag"], "decided": None, "pen_home": None, "pen_away": None,
             "winner": "home" if f["hg"] > f["ag"] else "away" if f["ag"] > f["hg"] else None, "note": f["note"],
             "scorers": {"home": {}, "away": {}}, "reds": {"home": {}, "away": {}}}
        hit = et.pop(frozenset((f["home"], f["away"])), None)
        if hit:
            w, how = hit
            if m["winner"] is None or m[m["winner"]] != w:
                p.errors.append(f"extra-time list says {w} won {f['home']} {f['hg']}-{f['ag']} {f['away']}")
            m["decided"] = how
        matches.append(m)
    for pair in et:
        p.errors.append(f"extra-time match not found: {sorted(pair)}")

    # (b) +/- explained by the extra-time list
    expect_adj = {n: 0 for n in names}
    for w, l, _ in ET_MATCHES.get(key, []):
        expect_adj[w] -= 1
        expect_adj[l] += 1
    for t in teams:
        if expect_adj[t["name"]] != t["adjust"]:
            p.errors.append(f"+/- for {t['name']} is {t['adjust']}, extra-time list explains {expect_adj[t['name']]}")

    # (a) tables recomputed from the fixtures match the sheet
    for g in groups:
        for row in g:
            n = row["team"]
            calc = dict(p=0, w=0, d=0, l=0, gf=0, ga=0)
            for m in matches:
                if n not in (m["home"], m["away"]):
                    continue
                mine, theirs = (m["hg"], m["ag"]) if m["home"] == n else (m["ag"], m["hg"])
                calc["p"] += 1; calc["gf"] += mine; calc["ga"] += theirs
                calc["w" if mine > theirs else "d" if mine == theirs else "l"] += 1
            calc["pts"] = 3 * calc["w"] + calc["d"] + team_by[n]["adjust"]
            for k, v in calc.items():
                if row[k] != v:
                    p.errors.append(f"table: {n} {k} is {row[k]} in the sheet, {v} from the fixtures")
            row["adjust"] = team_by[n]["adjust"]
    tables = [[{k: r[k] for k in ("team", "p", "w", "d", "l", "gf", "ga", "gd", "adjust", "pts")} for r in g] for g in groups]

    # ---- bracket
    ties = _bracket(wv["PLAYOFF"], names)
    played, dropped = [], []
    for t in ties:
        if t["hg"] is None or t["ag"] is None:
            dropped.append(t)
        else:
            played.append(t)
    for t in dropped:
        p.report.append(f"dropped unplayed {t['heading'] or 'match'}: {t['home']} v {t['away']}")
    cols = sorted({t["col"] for t in played})
    last = cols[-1]
    final = min((t for t in played if t["col"] == last and not t["heading"]), key=lambda t: t["row"], default=None)
    if final is None:
        p.errors.append("no final found")
        return p
    main_rounds = [[t for t in played if t["col"] == c and not t["heading"] and (c != last or t is final)] for c in cols]
    main_rounds = [r for r in main_rounds if r]
    losers_of = [{(t["away"] if t["hg"] > t["ag"] else t["home"]) for t in r} for r in main_rounds]
    placing = []
    for t in played:
        if t["col"] != last or t is final:
            continue
        pair = {t["home"], t["away"]}
        kind = "3rd place" if len(losers_of) > 1 and pair <= losers_of[-2] else \
               "5th place" if len(losers_of) > 2 and pair <= losers_of[-3] else ""
        if t["heading"] and t["heading"] != kind:
            p.errors.append(f"bracket: {t['home']} v {t['away']} is headed {t['heading']!r} but its teams say {kind!r}")
        if not kind:
            p.errors.append(f"bracket: can't place {t['home']} v {t['away']}")
            continue
        placing.append((kind, t))
    placing.sort(key=lambda x: x[0])

    def round_name(i):  # counted back from the final: a round with byes has fewer matches than its name suggests
        back = len(main_rounds) - 1 - i
        return ("Final", "Semi-finals", "Quarter-finals")[back] if back < 3 else f"Round of {2 ** (back + 1)}"

    rounds = []
    for r in main_rounds:
        for t in r:
            if t["hg"] == t["ag"]:
                p.errors.append(f"bracket: level score {t['home']} {t['hg']}-{t['ag']} {t['away']}")
    # (c) winners go on: every main-round winner (except the final's) plays in the next main round
    for i, r in enumerate(main_rounds[:-1]):
        nxt = {x for t in main_rounds[i + 1] for x in (t["home"], t["away"])}
        for t in r:
            w = t["home"] if t["hg"] > t["ag"] else t["away"]
            if w not in nxt:
                p.errors.append(f"bracket: {w} won {t['home']} v {t['away']} but isn't in the next round")
    p.errors += check_entrants(main_rounds, groups)
    for i, r in enumerate(main_rounds):
        rounds.append((round_name(i), r))
    rounds += [(kind, [t]) for kind, t in placing]
    out_rounds = []
    for name, r in rounds:
        idx = []
        for t in r:
            idx.append(len(matches))
            matches.append({"stage": 1, "group": "", "time": "", "round": name, "home": t["home"], "away": t["away"],
                            "home_club": team_by[t["home"]]["club"], "away_club": team_by[t["away"]]["club"],
                            "hg": int(t["hg"]), "ag": int(t["ag"]), "decided": None, "pen_home": None,
                            "pen_away": None, "winner": "home" if t["hg"] > t["ag"] else "away", "note": "",
                            "scorers": {"home": {}, "away": {}}, "reds": {"home": {}, "away": {}}})
        out_rounds.append({"name": name, "matches": idx})

    # ---- placings, (d) the final
    placings = []
    for name, base in (("Final", 1), ("3rd place", 3), ("5th place", 5)):
        for r in out_rounds:
            if r["name"] == name:
                m = matches[r["matches"][0]]
                w, l = (m["home"], m["away"]) if m["winner"] == "home" else (m["away"], m["home"])
                placings += [{"pos": base, "team": w}, {"pos": base + 1, "team": l}]
    fm = matches[out_rounds[[r["name"] for r in out_rounds].index("Final")]["matches"][0]]
    champ, runner = (fm["home"], fm["away"]) if fm["winner"] == "home" else (fm["away"], fm["home"])
    cg, rg = (fm["hg"], fm["ag"]) if fm["home"] == champ else (fm["ag"], fm["hg"])
    if (champ, runner, cg, rg) != EXPECTED_FINALS.get(key):
        p.errors.append(f"final: {champ} {cg}-{rg} {runner}, expected {EXPECTED_FINALS.get(key)}")

    # ---- scorers and red cards
    data = {"teams": teams, "stages": [], "matches": matches, "placings": placings}
    stage_name = "Group stage" if len(groups) > 1 else "League"
    data["stages"] = [{"name": stage_name, "kind": "table",
                       "groups": [{"name": gname(gi) if len(groups) > 1 else stage_name, "table": t}
                                  for gi, t in enumerate(tables)]},
                      {"name": "Playoffs", "kind": "bracket", "rounds": out_rounds}]
    owner = {pl: t["name"] for t in teams for pl in t["players"]}
    for what, sheets in (("scorers", SCORER_SHEETS), ("reds", RED_SHEETS)):
        sheet = next((s for s in sheets if s in wv.sheetnames), None)
        data[f"{what}_recorded"] = sheet is not None
        data[what] = {}
        if not sheet:
            continue
        totals, per = _tally(wv[sheet])
        clean_per = {}
        for raw, n in totals.items():
            name = canonical(raw, CONTEXT.get(key))
            if name != raw:
                p.report.append(f"{what}: {raw!r} -> {name!r}")
            if name != OWN_GOAL and name not in owner:
                p.report.append(f"{what}: {name!r} isn't in any team")
            data[what][name] = data[what].get(name, 0) + n
            clean_per[name] = per[raw]
        _split(p, what, data, clean_per, owner)
    p.data = data
    p.players = archive.players_rows(data)
    return p


def _split(p: Parsed, what: str, data: dict, per: dict, owner: dict) -> None:
    """Tie each player's GameN goals to their pair's Nth match where every match of the pair adds up."""
    matches = data["matches"]
    labelled = any(lab in ("QF", "SF", "F") for games in per.values() for lab, _ in games)
    if not any(per.values()):
        if what == "scorers":
            p.report.append("scorers: totals only")
        return
    for t in data["teams"]:
        mine = [i for i, m in enumerate(matches) if t["name"] in (m["home"], m["away"])]
        group = [i for i in mine if matches[i]["stage"] == 0]
        ko = {matches[i]["round"]: i for i in mine if matches[i]["stage"] == 1}

        def target(lab):
            if labelled:
                if lab.startswith("Game"):
                    n = int(lab[4:]) - 1
                    return group[n] if n < len(group) else None
                return {"QF": ko.get("Quarter-finals"), "SF": ko.get("Semi-finals"),
                        "F": ko.get("Final", ko.get("3rd place", ko.get("5th place")))}[lab]
            n = int(lab[4:]) - 1
            return mine[n] if n < len(mine) else None

        split = {i: {} for i in mine}
        ok = True
        for pl in t["players"]:
            for lab, n in per.get(pl, []):
                i = target(lab)
                if i is None:
                    ok = ok and n == 0
                    continue
                if n:
                    split[i][pl] = split[i].get(pl, 0) + n
        if what == "scorers":
            for i in mine:
                m = matches[i]
                side_goals = m["hg"] if m["home"] == t["name"] else m["ag"]
                if sum(split[i].values()) != side_goals:
                    ok = False
        if not ok:
            if what == "scorers":
                p.report.append(f"scorers: {t['name']} per-game goals don't add up to their scores, totals only")
            continue
        for i, counts in split.items():
            side = "home" if matches[i]["home"] == t["name"] else "away"
            matches[i][what][side] = counts


def save(conn, p: Parsed) -> int:
    return archive.save(conn, key=p.key, name=NAME, held=f"{p.key[:4]}-{p.key[4:]}", source="import",
                        data=p.data, players=p.players)


def main(argv: list[str]) -> int:
    dry = "--dry-run" in argv
    files = [a for a in argv if not a.startswith("--")]
    if not files:
        print(__doc__)
        return 2
    conn = None
    if not dry:
        from . import config, db
        config.load()
        conn = db.connect(config.DB_PATH)
    failed = 0
    for f in sorted(files):
        p = parse(f)
        status = "FAILED" if p.errors else "OK"
        print(f"{status} {p.key}  {Path(f).name}")
        for e in p.errors:
            print(f"    error: {e}")
        for r in p.report:
            print(f"    {r}")
        if p.errors:
            failed += 1
        elif conn is not None:
            save(conn, p)
            print(f"    saved: champion {p.data['placings'][0]['team']}")
    print(f"\n{len(files) - failed} of {len(files)} files {'checked' if dry else 'imported'}" +
          (f", {failed} failed" if failed else "."))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
