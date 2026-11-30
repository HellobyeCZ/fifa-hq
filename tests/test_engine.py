"""Simulates complete tournaments for every format and team count.

Run from the project folder:  python -m tests.test_engine
"""
import random

from app import db, engine


def play_out(conn, rng):
    """Play every match in order with random scores, the way the HQ page does it."""
    while True:
        m = conn.execute("SELECT * FROM matches WHERE status='scheduled' AND home_id IS NOT NULL "
                         "AND away_id IS NOT NULL ORDER BY seq LIMIT 1").fetchone()
        if not m:
            break
        ko = conn.execute("SELECT kind FROM stages WHERE id=?", (m["stage_id"],)).fetchone()["kind"] == "knockout"
        hg, ag = rng.randint(0, 4), rng.randint(0, 4)
        ph = pa = decided = None
        if ko and hg == ag:
            ph, pa = rng.choice([(5, 4), (3, 4), (4, 2)])
            decided = "pens"
        elif not ko:
            roll = rng.random()
            if roll < 0.15:  # golden goal: one-goal margin
                ag = hg + 1 if rng.random() < 0.5 else max(hg - 1, 0)
                hg, ag = (hg, ag) if hg != ag else (hg + 1, ag)
                decided = "et"
            elif roll < 0.25:  # level after extra time, settled on penalties
                ag = hg
                ph, pa = rng.choice([(5, 4), (3, 4), (4, 2)])
                decided = "pens"
        conn.execute("UPDATE matches SET home_goals=?, away_goals=?, pen_home=?, pen_away=?, decided=?, status='confirmed' "
                     "WHERE id=?", (hg, ag, ph, pa, decided, m["id"]))
        engine.resolve(conn)


def back_to_back(conn) -> int:
    rows = conn.execute("SELECT home_id, away_id FROM matches WHERE status<>'bye' ORDER BY seq").fetchall()
    return sum(1 for a, b in zip(rows, rows[1:]) if {a[0], a[1]} & {b[0], b[1]})


def test_et_points():
    """Extra-time or penalties result: 2 points for the winner, 1 for the loser."""
    conn = db.connect(":memory:")
    for name in ("A", "B", "C"):
        conn.execute("INSERT INTO teams(name, short) VALUES (?, ?)", (name, name))
    engine.generate(conn, {"type": "league", "legs": 1}, shuffle=False)
    ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM teams")}

    def confirm(h, a, hg, ag, decided=None, ph=None, pa=None):
        m = conn.execute("SELECT * FROM matches WHERE (home_id=? AND away_id=?) OR (home_id=? AND away_id=?)",
                         (ids[h], ids[a], ids[a], ids[h])).fetchone()
        if m["home_id"] != ids[h]:
            hg, ag, ph, pa = ag, hg, pa, ph
        conn.execute("UPDATE matches SET home_goals=?, away_goals=?, pen_home=?, pen_away=?, decided=?, "
                     "status='confirmed' WHERE id=?", (hg, ag, ph, pa, decided, m["id"]))

    confirm("A", "B", 2, 1, "et")
    confirm("B", "C", 1, 1, "pens", 3, 4)
    confirm("A", "C", 3, 0)
    sid = conn.execute("SELECT id FROM stages").fetchone()["id"]
    table = engine.standings(conn, sid, "")
    pts = {r["name"]: r["pts"] for r in table}
    assert pts == {"A": 5, "B": 2, "C": 2}, pts
    assert table[0]["name"] == "A"
    wdl = {r["name"]: (r["w"], r["d"], r["l"]) for r in table}
    assert wdl == {"A": (2, 0, 0), "B": (0, 0, 2), "C": (1, 0, 1)}, wdl


def test_et_decided_play_out():
    """With extra-time and penalty results mixed in, the decided winner always gets 2 and the loser 1."""
    rng = random.Random(11)
    for n in (4, 6, 9):
        conn = db.connect(":memory:")
        for i in range(n):
            conn.execute("INSERT INTO teams(name, short) VALUES (?, ?)", (f"Team {i + 1}", f"T{i + 1:02d}"))
        engine.generate(conn, engine.recommend(n), rng=rng)
        play_out(conn, rng)
        assert engine.champion_id(conn)
        for s in conn.execute("SELECT * FROM stages WHERE kind<>'knockout'").fetchall():
            for g in conn.execute("SELECT DISTINCT grp FROM stage_teams WHERE stage_id=?", (s["id"],)).fetchall():
                table = engine.standings(conn, s["id"], g["grp"])
                ms = conn.execute("SELECT * FROM matches WHERE stage_id=? AND grp=?", (s["id"], g["grp"])).fetchall()
                expect = {r["team_id"]: 0 for r in table}
                for m in ms:
                    side = engine.winner_side(m)
                    win, lose = (m["home_id"], m["away_id"]) if side == "home" else (m["away_id"], m["home_id"])
                    if m["decided"]:
                        expect[win] += 2; expect[lose] += 1
                    elif side:
                        expect[win] += 3
                    else:
                        expect[m["home_id"]] += 1; expect[m["away_id"]] += 1
                assert {r["team_id"]: r["pts"] for r in table} == expect


def _teams(conn, n):
    for i in range(n):
        conn.execute("INSERT INTO teams(name, short) VALUES (?, ?)", (f"Team {i + 1}", f"T{i + 1:02d}"))


def _by_label(conn):
    return {m["short_label"]: m for m in conn.execute("SELECT * FROM matches")}


def test_andel_format():
    """2 groups, top 3 go through: group winners straight to the semis, 2nd v 3rd quarter-finals, 3rd and 5th place."""
    fmt = {"type": "groups_knockout", "groups": 2, "advance": 3, "third_place": True, "fifth_place": True}
    assert engine.match_count(fmt, 6) == 6 + 2 + 2 + 1 + 1 + 1
    rng = random.Random(3)
    for trial in range(20):
        conn = db.connect(":memory:")
        _teams(conn, 6)
        engine.generate(conn, fmt, rng=rng)
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 13
        play_out(conn, rng)
        m = _by_label(conn)
        sid = conn.execute("SELECT id FROM stages WHERE kind='groups'").fetchone()["id"]
        table = {g: engine.standings(conn, sid, g) for g in "AB"}
        pos = lambda g, p: table[g][p - 1]["team_id"]
        assert {m["SF1"]["home_id"], m["SF2"]["home_id"]} == {pos("A", 1), pos("B", 1)}  # winners skip the QFs
        assert {m["QF1"]["home_id"], m["QF1"]["away_id"]} == {pos("B", 2), pos("A", 3)}
        assert {m["QF2"]["home_id"], m["QF2"]["away_id"]} == {pos("A", 2), pos("B", 3)}
        loser = lambda x: x["away_id"] if engine.winner_side(x) == "home" else x["home_id"]
        assert {m["3P"]["home_id"], m["3P"]["away_id"]} == {loser(m["SF1"]), loser(m["SF2"])}
        assert {m["5P"]["home_id"], m["5P"]["away_id"]} == {loser(m["QF1"]), loser(m["QF2"])}
        champ = engine.champion_id(conn)
        assert champ == engine.winner_id(conn, m["F"]["id"])
        seqs = {k: v["seq"] for k, v in m.items()}
        assert seqs["F"] == max(seqs.values())  # the final is the last match of the night
        assert seqs["5P"] < seqs["3P"] < seqs["F"]


def test_everyone_to_the_quarter_finals():
    """8 pairs, 2 groups of 4, top 4 through: 1st v 4th and 2nd v 3rd across the groups, then 3rd place and
    5th-8th place, so every pair plays 6 matches and every place from 1 to 8 is decided."""
    fmt = {"type": "groups_knockout", "groups": 2, "advance": 4, "third_place": True, "fifth_place": True}
    assert engine.match_count(fmt, 8) == 12 + 4 + 2 + 1 + 1 + 4
    rng = random.Random(11)
    for trial in range(20):
        conn = db.connect(":memory:")
        _teams(conn, 8)
        engine.generate(conn, fmt, rng=rng)
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 24
        play_out(conn, rng)
        m = _by_label(conn)
        sid = conn.execute("SELECT id FROM stages WHERE kind='groups'").fetchone()["id"]
        table = {g: engine.standings(conn, sid, g) for g in "AB"}
        pos = lambda g, p: table[g][p - 1]["team_id"]
        both = lambda x: {x["home_id"], x["away_id"]}
        assert both(m["QF1"]) == {pos("A", 1), pos("B", 4)} and both(m["QF2"]) == {pos("B", 2), pos("A", 3)}
        assert both(m["QF3"]) == {pos("B", 1), pos("A", 4)} and both(m["QF4"]) == {pos("A", 2), pos("B", 3)}
        loser = lambda x: x["away_id"] if engine.winner_side(x) == "home" else x["home_id"]
        winner = lambda x: x["home_id"] if engine.winner_side(x) == "home" else x["away_id"]
        assert both(m["P1"]) == {loser(m["QF1"]), loser(m["QF2"])} and both(m["P2"]) == {loser(m["QF3"]), loser(m["QF4"])}
        assert both(m["5P"]) == {winner(m["P1"]), winner(m["P2"])} and both(m["7P"]) == {loser(m["P1"]), loser(m["P2"])}
        played = {}
        for x in conn.execute("SELECT * FROM matches"):
            for t in (x["home_id"], x["away_id"]):
                played[t] = played.get(t, 0) + 1
        assert sorted(played.values()) == [6] * 8, played
        seqs = {k: v["seq"] for k, v in m.items()}
        assert seqs["F"] == max(seqs.values()) and seqs["3P"] < seqs["5P"] < seqs["7P"] < seqs["F"]
        assert max(seqs["SF1"], seqs["SF2"]) < min(seqs["P1"], seqs["P2"])
        st = [dict(r) for r in conn.execute("SELECT * FROM stages ORDER BY idx")]
        names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM teams")}
        from app import archive
        places = sorted(archive._live_placings(conn, st, names), key=lambda p: p["pos"])
        assert [p["pos"] for p in places] == list(range(1, 9)) and len({p["team"] for p in places}) == 8


def test_third_place_on_other_brackets():
    rng = random.Random(5)
    for fmt, n, extra in (({"type": "league_playoff", "legs": 1, "playoff": 4, "third_place": True}, 5, 1),
                          ({"type": "knockout", "third_place": True}, 8, 1),
                          ({"type": "groups_knockout", "groups": 2, "advance": 2, "third_place": True}, 8, 1)):
        base = {k: v for k, v in fmt.items() if k != "third_place"}
        assert engine.match_count(fmt, n) == engine.match_count(base, n) + extra
        conn = db.connect(":memory:")
        _teams(conn, n)
        engine.generate(conn, fmt, rng=rng)
        play_out(conn, rng)
        m = _by_label(conn)
        assert "3P" in m and engine.champion_id(conn) == engine.winner_id(conn, m["F"]["id"])


def test_placing_matches_need_the_right_rounds():
    for fmt, n in (({"type": "league_playoff", "legs": 1, "playoff": 2, "third_place": True}, 4),
                   ({"type": "knockout", "fifth_place": True}, 7),            # three quarter-finals
                   ({"type": "groups_knockout", "groups": 2, "advance": 4}, 6),  # groups of 3
                   ({"type": "groups_knockout", "groups": 4, "advance": 4}, 16)):
        try:
            engine.validate(fmt, n)
            raise AssertionError(f"expected an error for {fmt}")
        except engine.TournamentError:
            pass
    engine.validate({"type": "knockout", "fifth_place": True}, 6)  # 6 teams: two quarter-finals, two byes
    engine.validate({"type": "knockout", "fifth_place": True}, 8)  # 8 teams: four quarter-finals, 5th-8th place


def main():
    test_andel_format()
    test_everyone_to_the_quarter_finals()
    test_third_place_on_other_brackets()
    test_placing_matches_need_the_right_rounds()
    test_et_points()
    test_et_decided_play_out()
    rng = random.Random(7)
    checked = 0
    for n in range(2, 21):
        for opt in engine.options(n, 15):
            fmt = opt["format"]
            for trial in range(3):
                conn = db.connect(":memory:")
                for i in range(n):
                    conn.execute("INSERT INTO teams(name, short) VALUES (?, ?)", (f"Team {i + 1}", f"T{i + 1:02d}"))
                engine.generate(conn, fmt, shuffle=True, rng=rng)
                playable = conn.execute("SELECT COUNT(*) FROM matches WHERE status<>'bye'").fetchone()[0]
                assert playable == opt["matches"], (n, fmt, playable, opt["matches"])
                play_out(conn, rng)
                left = conn.execute("SELECT COUNT(*) FROM matches WHERE status NOT IN ('confirmed','bye')").fetchone()[0]
                assert left == 0, (n, fmt, "unplayed matches", left)
                champ = engine.champion_id(conn)
                assert champ, (n, fmt, "no champion")
                # every team appears exactly once per league/group table
                for s in conn.execute("SELECT * FROM stages WHERE kind<>'knockout'"):
                    for g in conn.execute("SELECT DISTINCT grp FROM stage_teams WHERE stage_id=?", (s["id"],)):
                        table = engine.standings(conn, s["id"], g["grp"])
                        assert sum(r["p"] for r in table) % 2 == 0
                        assert [r["pos"] for r in table] == list(range(1, len(table) + 1))
                checked += 1
        rec = engine.recommend(n)
        print(f"{n:2d} teams  recommended: {engine.describe(rec, n):<75} "
              f"{engine.match_count(rec, n):3d} matches")

    # back-to-back check for the recommended formats
    for n in (4, 6, 8, 12, 16):
        conn = db.connect(":memory:")
        for i in range(n):
            conn.execute("INSERT INTO teams(name, short) VALUES (?, ?)", (f"Team {i + 1}", f"T{i + 1:02d}"))
        engine.generate(conn, engine.recommend(n), rng=rng)
        print(f"{n} teams: {back_to_back(conn)} back-to-back pairings in the group/league schedule")
    print(f"\nOK - {checked} simulated tournaments played to a champion.")


if __name__ == "__main__":
    main()
