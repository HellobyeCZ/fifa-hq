"""Two PS4s: two matches live at once through the API. Run: python -m tests.test_consoles"""
import asyncio
import os
import tempfile

os.environ["FIFA_HQ_DATA"] = tempfile.mkdtemp()

from fastapi import HTTPException  # noqa: E402

from app import db, main  # noqa: E402


def run(c):
    return asyncio.run(c)


def refused(coro, code, text=""):
    try:
        run(coro)
    except HTTPException as e:
        assert e.status_code == code and text in str(e.detail), (e.status_code, e.detail)
        return
    raise AssertionError("expected a refusal")


def test_two_live_matches():
    for p in ("A", "B", "C", "D"):
        run(main.api_add_team(main.TeamIn(name=f"Pair {p}", player1=f"{p}1", player2=f"{p}2")))
    run(main.api_settings(main.SettingsIn(consoles=2, minutes_per_playoff=25, break_minutes=5, start_time="18:00")))
    run(main.api_generate(main.GenerateIn(format={"type": "league", "legs": 1}, shuffle=False)))
    st = main.build_state()
    assert st["tournament"]["consoles"] == 2
    cs = {c["console"]: c for c in st["console_state"]}
    n1, n2 = cs[1]["next_id"], cs[2]["next_id"]
    assert n1 and n2 and n1 != n2
    by = {m["id"]: m for m in st["matches"]}
    assert by[n1]["console"] == 1 and by[n2]["console"] == 2
    assert by[n1]["planned_start"] == by[n2]["planned_start"]  # both PS4s start together
    teams = lambda m: {m["home"]["team"]["id"], m["away"]["team"]["id"]}
    assert not teams(by[n1]) & teams(by[n2])

    run(main.api_start(n1, main.StartIn()))
    run(main.api_start(n2, main.StartIn()))
    st = main.build_state()
    cs = {c["console"]: c for c in st["console_state"]}
    assert cs[1]["live_id"] == n1 and cs[2]["live_id"] == n2
    assert run(main.api_live(console=2))["id"] == n2
    assert run(main.api_live(console=1))["id"] == n1

    # a third match can't start on a busy console, nor with a pair that is already playing
    other = next(m for m in st["matches"] if m["status"] == "scheduled")
    refused(main.api_start(other["id"], main.StartIn(console=1)), 409, "PS4 1")
    # goals through the live endpoints go to the right console's match
    run(main.api_live_event(main.EventIn(type="goal", side="home"), console=2))
    assert main.conn.execute("SELECT home_goals FROM matches WHERE id=?", (n2,)).fetchone()[0] == 1
    assert main.conn.execute("SELECT home_goals FROM matches WHERE id=?", (n1,)).fetchone()[0] == 0


def test_consoles_setting_replans():
    run(main.api_settings(main.SettingsIn(consoles=1)))
    st = main.build_state()
    assert {m["console"] for m in st["matches"] if m["status"] == "scheduled"} == {1}
    assert db.get_setting(main.conn, "minutes_per_playoff") == "25"


def test_results_by_setting():
    """Results entered by hand or with the capture card: set on the Teams tab, shown in the state; Start over makes
    the next night a hand-entered one."""
    run(main.api_settings(main.SettingsIn(results_by="card")))
    assert main.build_state()["tournament"]["results_by"] == "card"
    run(main.api_settings(main.SettingsIn(results_by="hand")))
    assert main.build_state()["tournament"]["results_by"] == "hand"
    try:
        main.SettingsIn(results_by="tablet")
        raise AssertionError("expected a validation error")
    except ValueError:
        pass
    run(main.api_settings(main.SettingsIn(results_by="card")))
    run(main.api_reset())
    assert db.get_setting(main.conn, "results_by") == "hand"


if __name__ == "__main__":
    test_two_live_matches()
    test_consoles_setting_replans()
    test_results_by_setting()
    print("OK - consoles")
