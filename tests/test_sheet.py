"""The match sheet: a whole match entered or corrected at once (score, goal lines, cards, extra time or penalties,
note). Run: python -m tests.test_sheet"""
import asyncio
import os
import tempfile

os.environ["FIFA_HQ_DATA"] = tempfile.mkdtemp()

from fastapi import HTTPException  # noqa: E402

from app import main  # noqa: E402


def run(c):
    return asyncio.run(c)


def refused(coro, code, text=""):
    try:
        run(coro)
    except HTTPException as e:
        assert e.status_code == code and text in str(e.detail), (e.status_code, e.detail)
        return
    raise AssertionError("expected a refusal")


def night():
    """Kuba & Petr, Ota & Eva, Leo & Mia: a league, every match waiting to be played."""
    run(main.api_reset())
    for t in main.build_state()["teams"]:
        run(main.api_delete_team(t["id"]))
    for name, a, b in (("Kuba & Petr", "Kuba", "Petr"), ("Ota & Eva", "Ota", "Eva"), ("Leo & Mia", "Leo", "Mia")):
        run(main.api_add_team(main.TeamIn(name=name, player1=a, player2=b)))
    run(main.api_generate(main.GenerateIn(format={"type": "league", "legs": 1}, shuffle=False)))


def match(players):
    """The first match between the pairs of these players."""
    st = main.build_state()
    return next(m for m in st["matches"] if {m["home"]["team"]["players"][0], m["away"]["team"]["players"][0]} == set(players))


def sheet(home_goals, away_goals, goals=(), cards=(), **kw):
    return main.SheetIn(home_goals=home_goals, away_goals=away_goals,
                        goals=[main.SheetGoal(side=s, player=p, minute=mi, footballer=f) for s, p, mi, f in goals],
                        cards=[main.SheetCard(side=s, type=t, player=p, minute=mi) for s, t, p, mi in cards], **kw)


def events(mid):
    return [dict(e) for e in main.conn.execute("SELECT * FROM events WHERE match_id=? ORDER BY id", (mid,))]


def players_of(m):
    """The home and away pair's first player (the sheet is written from the fixture's own sides)."""
    return m["home"]["team"]["players"][0], m["away"]["team"]["players"][0]


def undo(before, base=None):
    """The body /hq sends to undo a save: the sheet as it was, back to its status."""
    return main.SheetIn(**{k: v for k, v in before.items() if k not in ("status", "base")},
                        restore_status=before["status"], base=base)


def test_sheet_confirms_a_typed_in_match():
    night()
    m = match(["Kuba", "Ota"])
    h, a = players_of(m)
    res = run(main.api_put_sheet(m["id"], sheet(2, 1, goals=[("home", h, 12, "Haaland"), ("home", "own goal", 40, ""),
                                                              ("away", a, 77, "")],
                                                 cards=[("away", "yellow", a, 30)], note="Typed in afterwards")))
    assert res["ok"] and res["before"]["status"] == "scheduled"
    row = main.conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert (row["status"], row["home_goals"], row["away_goals"], row["note"]) == ("confirmed", 2, 1, "Typed in afterwards")
    ev = events(m["id"])
    assert [(e["type"], e["side"], e["player"], e["minute"]) for e in ev] == [
        ("goal", "home", h, 12), ("goal", "home", "own goal", 40), ("goal", "away", a, 77), ("yellow", "away", a, 30)]
    assert ev[0]["footballer"] == "Haaland" and all(e["status"] == "confirmed" for e in ev)
    got = run(main.api_get_sheet(m["id"]))
    assert got["status"] == "confirmed" and len(got["goals"]) == 3 and got["cards"][0]["type"] == "yellow"


def test_goals_must_add_up():
    night()
    m = match(["Kuba", "Ota"])
    h, _ = players_of(m)
    refused(main.api_put_sheet(m["id"], sheet(2, 1, goals=[("home", h, None, ""), ("home", h, None, "")])), 400, "add up")
    row = main.conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert row["status"] == "scheduled" and not events(m["id"])
    refused(main.api_put_sheet(m["id"], sheet(1, 0, goals=[("home", "Leo", None, "")])), 400, "isn't a player")


def test_live_stays_live():
    night()
    m = match(["Kuba", "Ota"])
    h, _ = players_of(m)
    run(main.api_start(m["id"], main.StartIn()))
    run(main.api_put_sheet(m["id"], sheet(1, 0, goals=[("home", h, 5, "")])))
    row = main.conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert (row["status"], row["home_goals"]) == ("live", 1) and events(m["id"])[0]["status"] == "provisional"


def test_correction_replaces_goals_and_cards():
    """A played match corrected: goal lines kept in place keep their ids (so goal-of-the-tournament votes stay),
    extra ones go, cards follow the sheet."""
    night()
    m = match(["Kuba", "Ota"])
    h, a = players_of(m)
    run(main.api_put_sheet(m["id"], sheet(2, 0, goals=[("home", h, 10, ""), ("home", h, 20, "")],
                                          cards=[("away", "red", a, 50)])))
    first = events(m["id"])[0]["id"]
    body = sheet(1, 1, goals=[("home", "own goal", 10, ""), ("away", a, 60, "")],
                 decided="pens", pen_home=5, pen_away=4)   # a draw goes to penalties (house rule)
    body.goals[0].id = first                               # the line kept from before carries its event's id
    run(main.api_put_sheet(m["id"], body))
    ev = events(m["id"])
    assert [(e["type"], e["side"], e["player"]) for e in ev] == [("goal", "home", "own goal"), ("goal", "away", a)]
    assert ev[0]["id"] == first
    row = main.conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert (row["status"], row["home_goals"], row["away_goals"]) == ("confirmed", 1, 1)


def test_undo_restores_not_played():
    night()
    m = match(["Kuba", "Ota"])
    h, _ = players_of(m)
    before = run(main.api_put_sheet(m["id"], sheet(1, 0, goals=[("home", h, None, "")])))["before"]
    run(main.api_put_sheet(m["id"], undo(before)))
    row = main.conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert row["status"] == "scheduled" and not events(m["id"])


def test_busy_pair_refused():
    """A pair still in a live match can't have another match typed in."""
    night()
    live = match(["Kuba", "Ota"])
    run(main.api_start(live["id"], main.StartIn()))
    other = match(["Kuba", "Leo"])
    refused(main.api_put_sheet(other["id"], sheet(0, 0)), 409)


def test_knockout_needs_a_winner():
    """Draws follow today's rules (a drawn knockout needs penalties)."""
    run(main.api_reset())
    run(main.api_generate(main.GenerateIn(format={"type": "knockout"}, shuffle=False)))
    m = next(x for x in main.build_state()["matches"] if x["home"]["team"] and x["away"]["team"] and x["status"] == "scheduled")
    refused(main.api_put_sheet(m["id"], sheet(1, 1, goals=[("home", "own goal", None, ""), ("away", "own goal", None, "")])), 400)
    run(main.api_put_sheet(m["id"], sheet(1, 1, goals=[("home", "own goal", None, ""), ("away", "own goal", None, "")],
                                          decided="pens", pen_home=4, pen_away=3)))
    row = main.conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert (row["status"], row["pen_home"], row["pen_away"]) == ("confirmed", 4, 3)


def test_lines_matched_by_id():
    """Removing the middle goal of three removes that goal's row (and its clip), not the last one: lines are matched
    to the stored goals by id."""
    night()
    m = match(["Kuba", "Ota"])
    h, a = players_of(m)
    run(main.api_put_sheet(m["id"], sheet(2, 1, goals=[("home", h, 10, ""), ("away", a, 20, ""), ("home", h, 30, "")])))
    away_id = events(m["id"])[1]["id"]
    main.conn.execute("UPDATE events SET clip='m_away.mp4', color='blue' WHERE id=?", (away_id,))
    got = run(main.api_get_sheet(m["id"]))
    lines = [g for g in got["goals"] if g["id"] != away_id]
    body = main.SheetIn(home_goals=2, away_goals=0, goals=[main.SheetGoal(**g) for g in lines], base=got["base"])
    run(main.api_put_sheet(m["id"], body))
    ev = events(m["id"])
    assert [(e["side"], e["minute"]) for e in ev] == [("home", 10), ("home", 30)], ev
    assert away_id not in [e["id"] for e in ev] and not any(e["clip"] for e in ev)


def test_stale_sheet_refused():
    """A sheet opened before a goal was tapped elsewhere can't overwrite it: the save is refused, nothing changes."""
    night()
    m = match(["Kuba", "Ota"])
    run(main.api_start(m["id"], main.StartIn()))
    got = run(main.api_get_sheet(m["id"]))
    run(main.api_add_event(m["id"], main.EventIn(type="goal", side="home")))
    refused(main.api_put_sheet(m["id"], main.SheetIn(home_goals=0, away_goals=0, base=got["base"])), 409, "changed")
    row = main.conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert row["home_goals"] == 1 and len(events(m["id"])) == 1


def test_undo_refused_once_the_console_moved_on():
    """Undo of a sheet that confirmed a finished match, after the next match kicked off on that PS4: refused (two
    matches on one console otherwise)."""
    night()
    m = match(["Kuba", "Ota"])
    h, _ = players_of(m)
    run(main.api_start(m["id"], main.StartIn()))
    run(main.api_end(m["id"]))
    r = run(main.api_put_sheet(m["id"], sheet(1, 0, goals=[("home", h, None, "")])))
    nxt = match(["Kuba", "Leo"])
    run(main.api_start(nxt["id"], main.StartIn()))
    refused(main.api_put_sheet(m["id"], undo(r["before"], r["after"]["base"])), 409)
    assert main.conn.execute("SELECT status FROM matches WHERE id=?", (m["id"],)).fetchone()[0] == "confirmed"


def test_undo_refused_after_the_match_moved_on():
    """Undo of a save on a live match after that match was ended and confirmed elsewhere: refused, the result
    stays."""
    night()
    m = match(["Kuba", "Ota"])
    h, _ = players_of(m)
    run(main.api_start(m["id"], main.StartIn()))
    r = run(main.api_put_sheet(m["id"], sheet(1, 0, goals=[("home", h, None, "")])))
    run(main.api_end(m["id"]))
    run(main.api_result(m["id"], main.ResultIn(home_goals=1, away_goals=0)))
    refused(main.api_put_sheet(m["id"], undo(r["before"])), 409)
    assert main.conn.execute("SELECT status FROM matches WHERE id=?", (m["id"],)).fetchone()[0] == "confirmed"


def test_undo_refused_once_the_winner_played_on():
    """Undo of a semi-final typed in, after the final kicked off: refused, like taking back a confirmed result."""
    run(main.api_reset())
    for t in main.build_state()["teams"]:
        run(main.api_delete_team(t["id"]))
    for i in range(4):
        run(main.api_add_team(main.TeamIn(name=f"Pair {i}", player1=f"P{i}a", player2=f"P{i}b")))
    run(main.api_generate(main.GenerateIn(format={"type": "knockout"}, shuffle=False)))
    semis = [m for m in main.build_state()["matches"] if m["short_label"].startswith("SF")]
    saves = [run(main.api_put_sheet(sf["id"], sheet(1, 0, goals=[("home", "", None, "")]))) for sf in semis]
    final = next(m for m in main.build_state()["matches"] if m["short_label"] == "F")
    run(main.api_start(final["id"], main.StartIn()))
    refused(main.api_put_sheet(semis[0]["id"], undo(saves[0]["before"], saves[0]["after"]["base"])), 409)


TESTS = [test_sheet_confirms_a_typed_in_match, test_goals_must_add_up, test_live_stays_live,
         test_correction_replaces_goals_and_cards, test_undo_restores_not_played, test_busy_pair_refused,
         test_knockout_needs_a_winner, test_lines_matched_by_id, test_stale_sheet_refused,
         test_undo_refused_once_the_console_moved_on, test_undo_refused_after_the_match_moved_on,
         test_undo_refused_once_the_winner_played_on]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - sheet ({len(TESTS)} tests)")
