"""A whole test night, played through the running FIFA HQ.

    .venv/bin/python -m tests.night --yes

Start FIFA HQ first. This REPLACES the current tournament and its pairs (the archive is never touched):
8 placeholder pairs in 2 groups of 4, everyone to the quarter-finals (1st v 4th, 2nd v 3rd), 3rd place and
5th-8th place, so every pair plays 6 matches. 2 PS4s,
17:00 start, group matches 15 min, playoffs 20 min, 10 min break. Each slot has two matches live at once.
The recordings in _testFootage/ play through the capture agent on the PS4 their match is planned on, as if from a
capture card (automatic kick-off, goals, clips, the scorer banner), each once; the 2v2 final (PSG v PSG, Ligue 1
display) runs with --crop 0,0,0.44,0.18 and the pairs' code "PARIS SG". A recording that isn't there is simulated. Every other match gets
made-up goals with scorers, cards, extra time and penalties. At the end the match and event times are set to the
17:00 timetable. FIFA_HQ_DATA=/path runs it against an app started on that data folder.

Colours, as on a real night: each of the four people holds a controller colour. At kick-off the links come
pre-filled from the pairs' last match, and in about half the matches they are shuffled (colours change between
matches). Most goals carry only the scorer's colour and get named from the links (sometimes a colour of the other
pair: an own goal); some are named by hand, and some get a footballer typed in. The recording goals get their
colour tapped afterwards; the capture agent adds the footballer when the display shows a scorer banner.
"""
import json
import os
import random
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("FIFA_HQ_DATA", ROOT / "data"))
CFG = json.loads((DATA / "config.json").read_text())
BASE = f"http://localhost:{CFG.get('port', 8000)}"
PIN = str(CFG["pin"])
rnd = random.Random(20261130)

TEAMS = [  # order matters: the snake draw puts them A, B, B, A, A, B, B, A
    ("Adam & Bara", "Adam", "Bara", "Manchester City"),
    ("Cyril & Dana", "Cyril", "Dana", "Barcelona"),
    ("Emil & Fanny", "Emil", "Fanny", "Real Madrid"),
    ("Gustav & Hana", "Gustav", "Hana", "Arsenal"),
    ("Igor & Jana", "Igor", "Jana", "Milan"),
    ("Karel & Lucie", "Karel", "Lucie", "Paris Saint-Germain"),
    ("Leo & Mia", "Leo", "Mia", "Paris Saint-Germain"),
    ("Oskar & Petra", "Oskar", "Petra", "Liverpool"),
]
if "--yes" not in sys.argv:
    print(__doc__)
    print("This replaces the current tournament. Run again with --yes to go ahead.")
    sys.exit(2)

FOOTAGE = {  # clubs on screen -> recording, extra agent options
    frozenset({"Barcelona", "Real Madrid"}): ("_testFootage/EA Sports FC 24 - PS4 Slim gameplay.mp4", []),
    frozenset({"Manchester City", "Arsenal"}): ("_testFootage/FC 24 - Man City vs Arsenal | Premier League 2023_24 - Gameplay PS4.mp4", []),
    frozenset({"Manchester City", "Milan"}): ("_testFootage/FC 24 PS4 - Man City vs Milan | Friendly Match 2024.mp4", []),
    # the 2v2 final, PSG v PSG on the Ligue 1 display: full names ("PARIS SG") on one wide row
    frozenset({"Paris Saint-Germain"}): ("_testFootage/EA FC24 2v2 Tournament 26.5.2024. - FINALS.mp4", ["--crop", "0,0,0.44,0.18"]),
}
FOOTAGE = {k: v for k, v in FOOTAGE.items() if (ROOT / v[0]).exists()}
CODES = {"Paris Saint-Germain": "PARIS SG"}   # as the Ligue 1 display shows it
PALETTE = ["red", "blue", "violet", "yellow"]
FOOTBALLERS = {
    "Manchester City": ["HAALAND", "FODEN", "DE BRUYNE", "ALVAREZ"], "Barcelona": ["LEWANDOWSKI", "YAMAL", "PEDRI", "RAPHINHA"],
    "Real Madrid": ["BELLINGHAM", "VINICIUS JR", "RODRYGO", "VALVERDE"], "Arsenal": ["SAKA", "ODEGAARD", "MARTINELLI", "HAVERTZ"],
    "Milan": ["LEAO", "GIROUD", "PULISIC", "REIJNDERS"], "Bayern Munich": ["KANE", "MUSIALA", "SANE", "GNABRY"],
    "Paris Saint-Germain": ["MBAPPE", "DEMBELE", "BARCOLA", "KOLO MUANI"], "Liverpool": ["SALAH", "NUNEZ", "DIAZ", "GAKPO"],
}
COUNT = {"by colour": 0, "own goal by colour": 0, "by hand": 0, "footballer typed": 0, "links shuffled": 0}


def api(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-PIN": PIN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path} -> {e.code} {e.read().decode()}")


def state():
    st = api("GET", "/api/state")
    st["by"] = {m["id"]: m for m in st["matches"]}
    return st


def clubs(m):
    return frozenset({m["home"]["team"]["club"], m["away"]["team"]["club"]}) if m["home"]["team"] and m["away"]["team"] else None


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ set up
api("POST", "/api/tournament/reset")
for t in state()["teams"]:
    api("DELETE", f"/api/teams/{t['id']}")
api("PUT", "/api/settings", {"tournament_name": "Test night", "consoles": 2, "start_time": "17:00",
                             "minutes_per_match": 15, "minutes_per_playoff": 20, "break_minutes": 10,
                             "group_draws": "extra_time", "results_by": "card"})   # Start over sets hand mode
for name, p1, p2, club in TEAMS:
    api("POST", "/api/teams", {"name": name, "player1": p1, "player2": p2, "club": club, **({"code": CODES[club]} if club in CODES else {})})
api("POST", "/api/tournament/generate", {"format": {"type": "groups_knockout", "groups": 2, "advance": 4,
                                                    "third_place": True, "fifth_place": True}, "shuffle": False})
st = state()
for g in st["stages"][0]["groups"]:
    log(f"Group {g['grp']}:", ", ".join(r["name"] for r in g["table"]))

# each recording plays on the PS4 its match is planned on (a capture card per PS4: --console 1 or 2)
db = sqlite3.connect(DATA / "fifa.db")
plan = {m["id"]: (m["planned_start"], m["planned_end"], m["console"]) for m in st["matches"]}
for m in sorted(st["matches"], key=lambda m: (m["planned_start"], m["console"])):
    log(f"plan {time.strftime('%H:%M', time.localtime(m['planned_start']))} PS4 {m['console']} {m['label']}: "
        f"{m['home']['team']['name'] if m['home']['team'] else m['home']['label']} v "
        f"{m['away']['team']['name'] if m['away']['team'] else m['away']['label']}"
        f"{'  [recording]' if clubs(m) in FOOTAGE else ''}")


# ------------------------------------------------------------------ playing
def players(side):
    return side["team"]["players"]


def set_colours(m):
    """After kick-off: the links pre-filled from the last match stay, or (first match, or ~half the time) the four
    people get a new shuffle of the colours."""
    m = state()["by"][m["id"]]
    people = players(m["home"]) + players(m["away"])
    if len(m["colours"]) < len(people) or rnd.random() < 0.5:
        cols = rnd.sample(PALETTE, len(people))
        api("PUT", f"/api/matches/{m['id']}/colours", {"colours": dict(zip(cols, people))})
        COUNT["links shuffled"] += 1
    m = state()["by"][m["id"]]
    log("   colours: " + ", ".join(f"{c} {p}" for c, p in m["colours"].items()))
    return m["colours"]


def goal_body(m, side, links):
    """A goal as /hq would log it: mostly just the scorer's colour; now and then a colour of the other pair
    (own goal), or a name picked by hand; sometimes the footballer typed in."""
    other = "away" if side == "home" else "home"
    mine = [c for c, p in links.items() if p in players(m[side])]
    theirs = [c for c, p in links.items() if p in players(m[other])]
    r = rnd.random()
    if r < 0.07 and theirs:
        body = {"color": rnd.choice(theirs)}
        COUNT["own goal by colour"] += 1
    elif r < 0.85 and mine:
        body = {"color": rnd.choice(mine)}
        COUNT["by colour"] += 1
    else:
        body = {"player": rnd.choice(players(m[side]))}
        COUNT["by hand"] += 1
    if rnd.random() < 0.5:
        body["footballer"] = rnd.choice(FOOTBALLERS.get(m[side]["team"]["club"], ["SUBSTITUTE"]))
        COUNT["footballer typed"] += 1
    return body


def simulate(m):
    """A made-up match: goals with scorers (by colour), a few cards, then the result to confirm."""
    ko = m["knockout"]
    links = set_colours(m)
    hg, ag = rnd.choice([0, 1, 1, 2, 2, 3, 4]), rnd.choice([0, 1, 1, 2, 2, 3])
    mins = sorted(rnd.sample(range(3, 90), hg + ag))
    sides = ["home"] * hg + ["away"] * ag
    rnd.shuffle(sides)
    for minute, side in zip(mins, sides):
        api("POST", f"/api/matches/{m['id']}/events", {"type": "goal", "side": side, "minute": minute,
                                                       **goal_body(m, side, links)})
    for _ in range(rnd.choice([0, 1, 1, 2])):
        side = rnd.choice(["home", "away"])
        api("POST", f"/api/matches/{m['id']}/events", {"type": "yellow", "side": side, "minute": rnd.randint(5, 88),
                                                       "player": rnd.choice(players(m[side]))})
    if rnd.random() < 0.08:
        side = rnd.choice(["home", "away"])
        api("POST", f"/api/matches/{m['id']}/events", {"type": "red", "side": side, "minute": rnd.randint(40, 88),
                                                       "player": rnd.choice(players(m[side]))})
    result = {"home_goals": hg, "away_goals": ag}
    if hg == ag:  # level: house rule for groups, always for the knockout
        if not ko and rnd.random() < 0.5:
            side = rnd.choice(["home", "away"])
            api("POST", f"/api/matches/{m['id']}/events", {"type": "goal", "side": side, "minute": rnd.randint(93, 112),
                                                           **goal_body(m, side, links)})
            result = {"home_goals": hg + (side == "home"), "away_goals": ag + (side == "away"),
                      "decided": "et", "note": "golden goal"}
        else:
            ph = rnd.randint(2, 5)
            pa = ph + rnd.choice([-2, -1, 1, 2])
            result |= {"decided": "pens", "pen_home": ph, "pen_away": max(pa, 0)}
            if result["pen_away"] == ph:
                result["pen_away"] = ph + 1
    return result


def name_scorers(m):
    """The agent logs goals without a name: tap the scorer's colour on each (the links name them)."""
    links = set_colours(m)
    for e in m["events"]:
        if e["type"] == "goal" and not e["player"]:
            mine = [c for c, p in links.items() if p in players(m[e["side"]])]
            api("PATCH", f"/api/events/{e['id']}", {"color": rnd.choice(mine)})
            COUNT["by colour"] += 1


def run_recording(m, console):
    path, extra = FOOTAGE[clubs(m)]
    path = str(ROOT / path)
    log(f"capture agent on PS4 {console}: {Path(path).name}")
    out = subprocess.run([sys.executable, "-m", "capture.agent", "--file", path, "--server", BASE, "--console", str(console), *extra],
                         capture_output=True, text=True, cwd=ROOT)
    for line in out.stdout.splitlines():
        if any(k in line for k in ("kick-off", "GOAL", "turned", "live match", "couldn't", "banner")):
            log("   agent:", line.strip())
    if out.returncode:
        log("   agent failed:", out.stderr[-800:])
        raise SystemExit(1)


played, USED = 0, set()
while True:
    st = state()
    if st["tournament"].get("champion"):
        break
    slot = []
    for cs in st["console_state"]:
        m = st["by"].get(cs["next_id"])
        if m and m["home"]["team"] and m["away"]["team"] and not cs["live_id"] and not cs["finished_id"]:
            slot.append((cs["console"], m))
    if not slot:
        raise SystemExit("nothing to play, but no champion yet")
    rec = [(c, m) for c, m in slot if clubs(m) in FOOTAGE and clubs(m) not in USED]   # each recording plays once
    sims = [(c, m) for c, m in slot if (c, m) not in rec]
    results = {}
    for c, m in sims:  # kick off by hand, like pressing Kick off on /hq
        api("POST", f"/api/matches/{m['id']}/start", {"console": c})
        log(f"kick-off PS4 {c}: {m['label']} {m['home']['team']['name']} v {m['away']['team']['name']}")
    for c, m in rec:   # the agent sees the match start on screen and kicks it off itself
        USED.add(clubs(m))
        run_recording(m, c)
    for c, m in sims:
        results[m["id"]] = simulate(m)
    st = state()
    for c, m in slot:
        m = st["by"][m["id"]]
        if m["status"] != "live":
            raise SystemExit(f"{m['label']} is {m['status']}, expected live (did the agent kick it off?)")
        api("POST", f"/api/matches/{m['id']}/end")
        if m["id"] not in results:
            name_scorers(m)
            results[m["id"]] = {"home_goals": m["home_goals"], "away_goals": m["away_goals"]}
        api("POST", f"/api/matches/{m['id']}/result", results[m["id"]])
        r = results[m["id"]]
        extra = f" ({r['pen_home']}-{r['pen_away']} pens)" if r.get("decided") == "pens" else " aet" if r.get("decided") == "et" else ""
        log(f"   result PS4 {c}: {m['home']['team']['name']} {r['home_goals']}-{r['away_goals']} {m['away']['team']['name']}{extra}"
            f"{'  [recording, ' + str(sum(1 for e in m['events'] if e['clip_url'])) + ' clips]' if m['id'] not in [x['id'] for _, x in sims] else ''}")
        played += 1

# ------------------------------------------------------------------ the 17:00 timetable
# the plan starts at "now" once 17:00 has passed: move the whole night so its first match is at 17:00 today
lt = time.localtime()
five = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 17, 0, 0, 0, 0, -1))
shift = five - min(p[0] for p in plan.values())
st = state()
for m in st["matches"]:
    if m["status"] != "confirmed":
        continue
    start, end = plan[m["id"]][0] + shift, plan[m["id"]][1] + shift
    t0 = start + rnd.randint(20, 120)
    t1 = end - rnd.randint(30, 150)
    db.execute("UPDATE matches SET started_at=?, ended_at=? WHERE id=?", (t0, t1, m["id"]))
    for e in m["events"]:
        frac = min((e["minute"] if e["minute"] is not None else rnd.randint(1, 89)) / 100, 0.99)
        db.execute("UPDATE events SET created_at=? WHERE id=?", (t0 + frac * (t1 - t0), e["id"]))
db.commit()
api("PUT", "/api/settings", {"tournament_name": "Test night"})
st = state()
log(f"done: {played} matches, champion {st['tournament']['champion']['name']}")
last = max(m["ended_at"] for m in st["matches"] if m["ended_at"])
log("night ends", time.strftime("%H:%M", time.localtime(last)))
goals = [e for m in st["matches"] for e in m["events"] if e["type"] == "goal"]
log(f"goals {len(goals)}: named from a colour {sum(e['player_source'] == 'color' for e in goals)} "
    f"(own goals {sum(e['player_source'] == 'color' and e['player'] == 'own goal' for e in goals)}), "
    f"named by hand {sum(bool(e['player']) and e['player_source'] != 'color' for e in goals)}, "
    f"unnamed {sum(not e['player'] for e in goals)}, with a footballer {sum(bool(e['footballer']) for e in goals)}")
log("script: " + ", ".join(f"{k} {v}" for k, v in COUNT.items()))
