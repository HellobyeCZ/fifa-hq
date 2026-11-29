"""Result rules and the scorer tally. Run: python -m tests.test_scoring"""
from app import db, engine, scoring
from app.engine import TournamentError, check_result

ET_TEXT = "Drawn group matches go to extra time: pick extra time or penalties."


def raises(fn, text=None, exc=TournamentError):
    try:
        fn()
    except exc as e:
        if text is not None:
            assert text in str(e), str(e)
        return e
    raise AssertionError("expected an error")


def test_check_result_rules():
    # league / group, extra-time rule on
    raises(lambda: check_result(False, "extra_time", 1, 1, None, None, None), ET_TEXT)
    raises(lambda: check_result(False, "extra_time", 1, 1, "et", None, None), ET_TEXT)
    raises(lambda: check_result(False, "extra_time", 2, 2, "pens", 3, 3), ET_TEXT)
    raises(lambda: check_result(False, "extra_time", 2, 2, "pens", None, None), ET_TEXT)
    raises(lambda: check_result(False, "extra_time", 2, 1, "pens", 4, 3), "Penalties need a level score.")
    assert check_result(False, "extra_time", 2, 2, "pens", 4, 3) == ("pens", 4, 3)
    assert check_result(False, "extra_time", 3, 2, "et", None, None) == ("et", None, None)
    assert check_result(False, "extra_time", 3, 2, None, 5, 4) == (None, None, None)
    # league / group, rule off: plain draws, nothing decided
    assert check_result(False, "draw", 1, 1, None, None, None) == (None, None, None)
    assert check_result(False, "draw", 1, 1, "pens", 4, 3) == (None, None, None)
    assert check_result(False, "draw", 2, 1, "et", None, None) == (None, None, None)
    # knockout
    raises(lambda: check_result(True, "extra_time", 1, 1, None, None, None),
           "Knockout draw: enter the penalty shoot-out score.")
    raises(lambda: check_result(True, "draw", 1, 1, "pens", 2, 2),
           "Knockout draw: enter the penalty shoot-out score.")
    assert check_result(True, "extra_time", 1, 1, None, 5, 4) == ("pens", 5, 4)
    assert check_result(True, "draw", 2, 1, "et", None, None) == ("et", None, None)
    assert check_result(True, "extra_time", 2, 1, "pens", 5, 4) == (None, None, None)


# ---------------------------------------------------------------- tally

def finished_match(hg=2, ag=1):
    conn = db.connect(":memory:")
    conn.execute("INSERT INTO teams(name, short, player1, player2) VALUES ('Kuba&Petr', 'K&P', 'Kuba', 'Petr')")
    conn.execute("INSERT INTO teams(name, short, player1, player2) VALUES ('Ota&Eva', 'O&E', 'Ota', 'Eva')")
    engine.generate(conn, {"type": "league", "legs": 1}, shuffle=False)
    m = conn.execute("SELECT * FROM matches").fetchone()
    if m["home_id"] != 1:  # keep Kuba&Petr at home for readable tests
        conn.execute("UPDATE matches SET home_id=1, away_id=2 WHERE id=?", (m["id"],))
    conn.execute("UPDATE matches SET status='finished', home_goals=?, away_goals=? WHERE id=?", (hg, ag, m["id"]))
    return conn, m["id"]


def add_ev(conn, mid, side, player="", minute=None, type_="goal", clip=None, t=0.0):
    return conn.execute("INSERT INTO events(match_id, type, side, player, minute, clip, created_at) VALUES (?,?,?,?,?,?,?)",
                        (mid, type_, side, player, minute, clip, t)).lastrowid


def goals(conn, mid):
    return conn.execute("SELECT * FROM events WHERE match_id=? AND type='goal' ORDER BY id", (mid,)).fetchall()


def score(conn, mid):
    m = conn.execute("SELECT home_goals, away_goals FROM matches WHERE id=?", (mid,)).fetchone()
    return m["home_goals"], m["away_goals"]


TALLY = {"home": {"Kuba": 1, "Petr": 1}, "away": {"Ota": 1}}


def test_tally_fills_unnamed_goals():
    conn, mid = finished_match()
    add_ev(conn, mid, "home", minute=10, t=1)
    add_ev(conn, mid, "home", minute=20, t=2)
    add_ev(conn, mid, "away", minute=30, t=3)
    scoring.apply_tally(conn, mid, TALLY, {})
    evs = goals(conn, mid)
    assert len(evs) == 3
    assert sorted(e["minute"] for e in evs) == [10, 20, 30]
    assert {e["player"] for e in evs} == {"Kuba", "Petr", "Ota"}
    assert score(conn, mid) == (2, 1)


def test_tally_creates_missing_goals():
    conn, mid = finished_match()
    scoring.apply_tally(conn, mid, TALLY, {})
    evs = goals(conn, mid)
    assert len(evs) == 3 and all(e["minute"] is None for e in evs)
    assert sorted(e["player"] for e in evs) == ["Kuba", "Ota", "Petr"]
    assert all(e["status"] == "provisional" for e in evs)
    assert score(conn, mid) == (2, 1)


def test_tally_keeps_named_clip():
    conn, mid = finished_match()
    add_ev(conn, mid, "home", minute=5, t=1)
    petr = add_ev(conn, mid, "home", player="Petr", minute=40, clip="a.mp4", t=2)
    scoring.apply_tally(conn, mid, TALLY, {})
    e = conn.execute("SELECT * FROM events WHERE id=?", (petr,)).fetchone()
    assert e["player"] == "Petr" and e["clip"] == "a.mp4" and e["minute"] == 40


def test_tally_own_goal():
    conn, mid = finished_match()
    scoring.apply_tally(conn, mid, {"home": {"Kuba": 2}, "away": {"own goal": 1}}, {})
    away = [e for e in goals(conn, mid) if e["side"] == "away"]
    assert [e["player"] for e in away] == [scoring.OWN_GOAL]


def test_tally_wrong_sum():
    conn, mid = finished_match()
    add_ev(conn, mid, "home", minute=10, t=1)
    raises(lambda: scoring.apply_tally(conn, mid, {"home": {"Kuba": 1}, "away": {"Ota": 1}}, {}),
           "Kuba&Petr scored 2. The scorers add up to 1.")
    assert [e["player"] for e in goals(conn, mid)] == [""]


def test_tally_refuses_extra_events():
    conn, mid = finished_match()
    for i in range(3):
        add_ev(conn, mid, "home", minute=i, clip=f"c{i}.mp4", t=i)
    add_ev(conn, mid, "away", minute=50, t=9)
    raises(lambda: scoring.apply_tally(conn, mid, TALLY, {}),
           "This match has more goal events than goals. Delete the extra goals first.", scoring.Conflict)
    evs = goals(conn, mid)
    assert len([e for e in evs if e["side"] == "home"]) == 3
    assert all(e["player"] == "" for e in evs)


def test_tally_reds():
    conn, mid = finished_match()
    add_ev(conn, mid, "home", player="Kuba", type_="red", t=1)
    add_ev(conn, mid, "home", player="Kuba", type_="yellow", t=2)
    scoring.apply_tally(conn, mid, {"home": {"Kuba": 1, "Petr": 1}, "away": {"Ota": 1}},
                        {"home": {"Kuba": 0, "Petr": 2}})
    reds = conn.execute("SELECT player FROM events WHERE match_id=? AND type='red'", (mid,)).fetchall()
    assert sorted(r["player"] for r in reds) == ["Petr", "Petr"]
    assert conn.execute("SELECT COUNT(*) FROM events WHERE type='yellow'").fetchone()[0] == 1


def test_tally_not_started():
    conn, mid = finished_match()
    conn.execute("UPDATE matches SET status='scheduled' WHERE id=?", (mid,))
    raises(lambda: scoring.apply_tally(conn, mid, TALLY, {}), "Scorers can only be set for a match that has started.")


def test_tally_confirmed_status():
    conn, mid = finished_match()
    conn.execute("UPDATE matches SET status='confirmed' WHERE id=?", (mid,))
    scoring.apply_tally(conn, mid, TALLY, {"away": {"Eva": 1}})
    assert {e["status"] for e in conn.execute("SELECT status FROM events")} == {"confirmed"}


def test_ensure_goal_events():
    conn, mid = finished_match(2, 1)
    add_ev(conn, mid, "home", player="Kuba", minute=10, t=1)
    added = scoring.ensure_goal_events(conn, mid)
    assert added == 2
    evs = goals(conn, mid)
    assert sorted((e["side"], e["player"]) for e in evs) == [("away", ""), ("home", ""), ("home", "Kuba")]
    assert score(conn, mid) == (2, 1)
    assert scoring.ensure_goal_events(conn, mid) == 0  # nothing more to add


def test_tally_reds_only():
    conn, mid = finished_match(2, 1)  # no goal events, so a goals tally would be refused
    scoring.apply_tally(conn, mid, None, {"home": {"Kuba": 1}})
    assert conn.execute("SELECT COUNT(*) FROM events WHERE type='red' AND player='Kuba'").fetchone()[0] == 1
    assert goals(conn, mid) == []


TESTS = [test_ensure_goal_events, test_tally_reds_only, test_check_result_rules, test_tally_fills_unnamed_goals, test_tally_creates_missing_goals,
         test_tally_keeps_named_clip, test_tally_own_goal, test_tally_wrong_sum, test_tally_refuses_extra_events,
         test_tally_reds, test_tally_not_started, test_tally_confirmed_status]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print("OK - scoring")
