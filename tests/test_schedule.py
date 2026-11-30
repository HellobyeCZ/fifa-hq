"""Timetable and consoles. Run: python -m tests.test_schedule"""
import random

from app import db, engine
from tests.test_engine import play_out

T0 = 1_800_000_000.0  # a fixed "start of the night" (epoch seconds)


def setup(n, fmt, consoles=1, group=15, playoff=25, brk=10):
    conn = db.connect(":memory:")
    for i in range(n):
        conn.execute("INSERT INTO teams(name, short) VALUES (?, ?)", (f"Team {i + 1}", f"T{i + 1:02d}"))
    for k, v in (("consoles", consoles), ("minutes_per_match", group), ("minutes_per_playoff", playoff),
                 ("break_minutes", brk)):
        db.set_setting(conn, k, v)
    engine.generate(conn, fmt, shuffle=False)
    return conn


def plan(conn, now=T0):
    return {p["id"]: p for p in engine.timetable(conn, now=now, start=T0)}


def matches(conn):
    return {m["id"]: m for m in conn.execute("SELECT * FROM matches")}


def overlap(a, b):
    return a["start"] < b["end"] and b["start"] < a["end"]


def test_one_console_runs_back_to_back():
    conn = setup(4, {"type": "league_playoff", "legs": 1, "playoff": 2}, group=15, playoff=25, brk=10)
    p = plan(conn)
    ms = matches(conn)
    league = sorted((x for x in p.values() if ms[x["id"]]["label"] != "Final"), key=lambda x: x["start"])
    assert [x["start"] for x in league] == [T0 + i * 15 * 60 for i in range(6)]
    final = next(x for x in p.values() if ms[x["id"]]["label"] == "Final")
    assert final["start"] == T0 + 6 * 15 * 60 + 10 * 60  # break before the playoffs
    assert final["end"] - final["start"] == 25 * 60      # playoff matches are longer
    assert {x["console"] for x in p.values()} == {1}


def test_two_consoles_fixed_in_advance():
    conn = setup(6, {"type": "groups_knockout", "groups": 2, "advance": 3, "third_place": True, "fifth_place": True},
                 consoles=2)
    ms = matches(conn)
    assert {m["console"] for m in ms.values() if m["status"] != "bye"} == {1, 2}  # stored at generate
    p = plan(conn)
    assert sorted(x["start"] for x in p.values())[:2] == [T0, T0]                 # both consoles start at once
    items = list(p.values())
    for a in items:
        for b in items:
            if a["id"] < b["id"] and overlap(a, b):
                assert a["console"] != b["console"]
                ta = {ms[a["id"]]["home_src"] or ms[a["id"]]["home_id"], ms[a["id"]]["away_src"] or ms[a["id"]]["away_id"]}
                tb = {ms[b["id"]]["home_src"] or ms[b["id"]]["home_id"], ms[b["id"]]["away_src"] or ms[b["id"]]["away_id"]}
                assert not (ta & tb), "a pair can't play on both consoles at once"
    by = {ms[i]["short_label"]: x for i, x in p.items()}
    last_group = max(x["end"] for i, x in p.items() if ms[i]["grp"])
    assert by["QF1"]["start"] >= last_group + 10 * 60
    assert by["SF1"]["start"] >= by["QF1"]["end"] and by["SF2"]["start"] >= by["QF2"]["end"]
    assert by["F"]["start"] >= max(by["SF1"]["end"], by["SF2"]["end"])
    assert by["F"]["start"] == max(x["start"] for x in p.values())  # the final is last


def test_times_follow_reality():
    conn = setup(4, {"type": "league", "legs": 1})
    first = conn.execute("SELECT * FROM matches ORDER BY seq LIMIT 1").fetchone()
    late = T0 + 30 * 60  # started half an hour late
    conn.execute("UPDATE matches SET status='live', started_at=? WHERE id=?", (late, first["id"]))
    p = plan(conn, now=late + 5 * 60)
    nxt = sorted(p.values(), key=lambda x: x["start"])[1]
    assert nxt["start"] == late + 15 * 60
    # an overrunning match pushes the next one to "now"
    p = plan(conn, now=late + 40 * 60)
    assert p[first["id"]]["end"] == late + 40 * 60
    assert sorted(p.values(), key=lambda x: x["start"])[1]["start"] == late + 40 * 60


def test_replan_consoles():
    conn = setup(4, {"type": "league", "legs": 1}, consoles=1)
    db.set_setting(conn, "consoles", 2)
    engine.assign_consoles(conn)
    assert {m["console"] for m in matches(conn).values()} == {1, 2}
    rng = random.Random(1)
    play_out(conn, rng)  # still plays to a champion
    assert engine.champion_id(conn)


def test_started_early_follows_reality():
    conn = setup(4, {"type": "league", "legs": 1})
    first = conn.execute("SELECT * FROM matches ORDER BY seq LIMIT 1").fetchone()
    early = T0 - 3 * 3600  # kicked off three hours before the planned start
    conn.execute("UPDATE matches SET status='live', started_at=? WHERE id=?", (early, first["id"]))
    p = plan(conn, now=early + 60)
    assert sorted(p.values(), key=lambda x: x["start"])[1]["start"] == early + 15 * 60


TESTS = [test_started_early_follows_reality, test_one_console_runs_back_to_back, test_two_consoles_fixed_in_advance, test_times_follow_reality,
         test_replan_consoles]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - schedule ({len(TESTS)} tests)")
