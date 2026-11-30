"""A pair keeps one club for the whole tournament. Run: python -m tests.test_teams"""
import asyncio
import os
import tempfile

os.environ["FIFA_HQ_DATA"] = tempfile.mkdtemp()  # before app.main opens its database

from app import archive, db, engine, main  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def test_club_is_a_team_setting():
    tid = run(main.api_add_team(main.TeamIn(name="Kuba & Petr", player1="Kuba", player2="Petr", club="Arsenal")))["id"]
    run(main.api_add_team(main.TeamIn(name="Ota & Eva", player1="Ota", player2="Eva", club="Lille")))
    assert main.conn.execute("SELECT club FROM teams WHERE id=?", (tid,)).fetchone()["club"] == "Arsenal"
    t = next(x for x in main.build_state()["teams"] if x["id"] == tid)
    assert t["club"] == "Arsenal"

    engine.generate(main.conn, {"type": "league", "legs": 2}, shuffle=False)
    st = main.build_state()
    m = st["matches"][0]
    clubs = {m["home"]["team"]["name"]: m["home"]["club"], m["away"]["team"]["name"]: m["away"]["club"]}
    assert clubs == {"Kuba & Petr": "Arsenal", "Ota & Eva": "Lille"}, clubs  # shown before kick-off too

    run(main.api_start(m["id"], main.StartIn()))  # kick-off without naming clubs
    row = main.conn.execute("SELECT home_club, away_club FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert {row["home_club"], row["away_club"]} == {"Arsenal", "Lille"}

    run(main.api_edit_team(tid, main.TeamIn(name="Kuba & Petr", player1="Kuba", player2="Petr", club="Ajax")))
    assert main.conn.execute("SELECT club FROM teams WHERE id=?", (tid,)).fetchone()["club"] == "Ajax"
    run(main.api_result(m["id"], main.ResultIn(home_goals=2, away_goals=0)))
    m2 = st["matches"][1]
    run(main.api_start(m2["id"], main.StartIn()))
    row = main.conn.execute("SELECT home_club, away_club FROM matches WHERE id=?", (m2["id"],)).fetchone()
    assert "Ajax" in (row["home_club"], row["away_club"])
    run(main.api_result(m2["id"], main.ResultIn(home_goals=3, away_goals=0)))
    data, _ = archive.snapshot_live(main.conn)
    assert {t["name"]: t["club"] for t in data["teams"]}["Kuba & Petr"] == "Ajax"


def test_confirm_creates_goal_events():
    """A result typed in without live tracking gets one goal event per goal, so each can be given a scorer."""
    m = main.build_state()["matches"][0]
    run(main.api_reset_match(m["id"]))  # back to not played, no events
    run(main.api_result(m["id"], main.ResultIn(home_goals=2, away_goals=1)))
    evs = main.conn.execute("SELECT side FROM events WHERE match_id=? AND type='goal'", (m["id"],)).fetchall()
    assert sorted(e["side"] for e in evs) == ["away", "home", "home"]
    row = main.conn.execute("SELECT home_goals, away_goals FROM matches WHERE id=?", (m["id"],)).fetchone()
    assert (row["home_goals"], row["away_goals"]) == (2, 1)


def test_missing_codes_filled_from_clubs():
    """Pairs created before codes existed get one from their club; codes already set are kept."""
    main.conn.execute("INSERT INTO teams(name, short, club, code) VALUES ('Old pair', 'OLD', 'Lille', '')")
    main.conn.execute("INSERT INTO teams(name, short, club, code) VALUES ('Own code', 'OWN', 'Milan', 'ACM')")
    main.fill_missing_codes()
    codes = {r["name"]: r["code"] for r in main.conn.execute("SELECT name, code FROM teams")}
    assert codes["Old pair"] == "LIL" and codes["Own code"] == "ACM"


def test_code_can_be_a_club_name():
    """Some score displays show the club's short name ("PARIS SG") instead of a code."""
    r = asyncio.run(main.api_add_team(main.TeamIn(name="Leo & Mia", player1="Leo", player2="Mia",
                                                  club="Paris Saint-Germain", code="PARIS SG")))
    t = main.conn.execute("SELECT code FROM teams WHERE id=?", (r["id"],)).fetchone()
    assert t["code"] == "PARIS SG"
    asyncio.run(main.api_delete_team(r["id"]))


if __name__ == "__main__":
    test_code_can_be_a_club_name()
    test_club_is_a_team_setting()
    test_confirm_creates_goal_events()
    test_missing_codes_filled_from_clubs()  # last: it adds pairs to the shared database
    print("OK - teams")
