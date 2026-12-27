"""Archive storage, archiving the live tournament and all-time stats. Run: python -m tests.test_archive"""
import os
import random
import shutil
import sqlite3
import tempfile
import time

from app import archive, db, engine, players
from app.players import canonical, canonical_club
from tests.test_engine import play_out


def raises(fn, text):
    try:
        fn()
    except engine.TournamentError as e:
        assert text in str(e), str(e)
        return
    raise AssertionError("expected an error")


def live_tournament(conn, seed=3):
    for p1, p2 in (("Kuba", "Petr"), ("Ota", "Eva"), ("Jan", "Ida"), ("Max", "Lea")):
        conn.execute("INSERT INTO teams(name, short, player1, player2) VALUES (?,?,?,?)",
                     (f"{p1}&{p2}", f"{p1[0]}&{p2[0]}", p1, p2))
    rng = random.Random(seed)
    engine.generate(conn, {"type": "league_playoff", "legs": 1, "playoff": 2}, rng=rng)
    play_out(conn, rng)
    m = conn.execute("SELECT * FROM matches WHERE status='confirmed' AND home_goals>0 ORDER BY seq LIMIT 1").fetchone()
    home = conn.execute("SELECT * FROM teams WHERE id=?", (m["home_id"],)).fetchone()
    for i in range(m["home_goals"]):
        conn.execute("INSERT INTO events(match_id, type, side, player, minute, status, created_at) "
                     "VALUES (?, 'goal', 'home', ?, ?, 'confirmed', ?)", (m["id"], home["player1"], i, i))
    return m, home


def test_canonical():
    assert canonical("Jakub 2") == "Jakub2"
    assert canonical(" marco1 ") == "Marco"
    assert canonical("Martin2") == "Martin"
    assert canonical("Jakub 1") == "Jakub1"
    assert canonical("Marco2") == "Marco2"
    assert canonical("Marcos") == "Marcos"
    assert canonical("Jakub", {"jakub": "Jakub2"}) == "Jakub2"
    assert canonical("own goal") == "own goal"
    assert canonical("Own goal") == "own goal"


def test_archive_current_needs_champion():
    conn = db.connect(":memory:")
    for n in ("A", "B"):
        conn.execute("INSERT INTO teams(name, short) VALUES (?, ?)", (n, n))
    engine.generate(conn, {"type": "league", "legs": 1})
    raises(lambda: archive.archive_current(conn), "Finish the tournament first: there's no champion yet.")


def test_snapshot_round_trip():
    conn = db.connect(":memory:")
    m, home = live_tournament(conn)
    key = archive.archive_current(conn)
    assert key == time.strftime("%Y%m")
    got = archive.get(conn, key)
    data = got["data"]
    kinds = [s["kind"] for s in data["stages"]]
    assert kinds == ["table", "bracket"], kinds
    assert len(data["stages"][0]["groups"][0]["table"]) == 4
    assert [r["name"] for r in data["stages"][1]["rounds"]] == ["Final"]
    champ = conn.execute("SELECT name FROM teams WHERE id=?", (engine.champion_id(conn),)).fetchone()["name"]
    assert data["placings"][0] == {"pos": 1, "team": champ}
    assert data["scorers"][home["player1"]] >= m["home_goals"]
    assert data["scorers_recorded"] is True and data["reds_recorded"] is True  # the tally covers both
    rows = archive.list_all(conn)
    assert len(rows) == 1 and rows[0]["champion"] == champ and rows[0]["source"] == "live" and "data" not in rows[0]
    assert db.get_setting(conn, "archive_key") == key
    pl = {r["player"]: r for r in conn.execute("SELECT * FROM archive_players")}
    assert len(pl) == 8
    assert sum(r["played"] for r in pl.values()) == 2 * 2 * 7  # 7 matches, 2 teams, 2 players each
    assert pl[home["player2"]]["goals"] == 0 and pl[home["player2"]]["reds"] == 0
    assert pl[home["player1"]]["goals"] >= m["home_goals"]


def test_rearchive_updates():
    conn = db.connect(":memory:")
    live_tournament(conn)
    k1 = archive.archive_current(conn)
    n1 = conn.execute("SELECT COUNT(*) FROM archive_players").fetchone()[0]
    k2 = archive.archive_current(conn)
    assert k1 == k2
    assert conn.execute("SELECT COUNT(*) FROM archive_tournaments").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM archive_players").fetchone()[0] == n1


def test_clear_then_new_key():
    conn = db.connect(":memory:")
    live_tournament(conn)
    k1 = archive.archive_current(conn)
    engine.clear_tournament(conn)
    rng = random.Random(9)
    engine.generate(conn, {"type": "league_playoff", "legs": 1, "playoff": 2}, rng=rng)
    play_out(conn, rng)
    k2 = archive.archive_current(conn)
    assert k2 == f"{k1}-2", k2
    assert conn.execute("SELECT COUNT(*) FROM archive_tournaments").fetchone()[0] == 2


def _row(player, **kw):
    base = {"player": player, "team": f"{player}&X", "partner": "X", "finish": None, "played": 4,
            "won": 2, "drawn": 0, "lost": 2, "goals": None, "reds": None}
    base.update(kw)
    return base


def _data(champ, runner, kind="bracket", hg=2, ag=1, pens=None):
    return {"teams": [], "stages": [{"name": "Playoffs", "kind": kind}],
            "matches": [{"stage": 0, "home": champ, "away": runner, "hg": hg, "ag": ag,
                         "pen_home": pens[0] if pens else None, "pen_away": pens[1] if pens else None}],
            "placings": [{"pos": 1, "team": champ}, {"pos": 2, "team": runner}]}


def test_final_score_only_for_a_final():
    conn = db.connect(":memory:")
    archive.save(conn, key="a", name="T", held="2023-06", source="live", data=_data("A", "B", kind="table", hg=1, ag=1),
                 players=[])
    archive.save(conn, key="b", name="T", held="2023-07", source="live", data=_data("A", "B", hg=2, ag=2, pens=(5, 4)),
                 players=[])
    scores = {r["key"]: r["final_score"] for r in archive.list_all(conn)}
    assert scores == {"a": "", "b": "2–2 (5–4 pens)"}, scores


def test_all_time_null_vs_zero():
    conn = db.connect(":memory:")
    archive.save(conn, key="202306", name="T", held="2023-06", source="import", data=_data("Kuba&X", "Ota&Y"),
                 players=[_row("Kuba", finish=1), _row("Ota", finish=2)])
    archive.save(conn, key="202308", name="T", held="2023-08", source="import", data=_data("Ota&Y", "Kuba&X"),
                 players=[_row("Kuba", finish=2, goals=3, reds=0), _row("Ota", finish=1, goals=0)])
    rows = {r["player"]: r for r in archive.all_time(conn)}
    k = rows["Kuba"]
    assert k["nights"] == 2 and k["titles"] == 1 and k["finals"] == 2 and k["podiums"] == 2
    assert k["goals"] == 3 and k["goal_nights"] == 1 and k["goals_per_match"] == 0.75
    assert k["reds"] == 0 and k["red_nights"] == 1
    assert rows["Ota"]["reds"] is None and rows["Ota"]["red_nights"] == 0
    assert k["played"] == 8 and k["won"] == 4
    assert sorted(k["pairs"]) == ["Kuba&X"]
    t = archive.list_all(conn)
    assert [r["key"] for r in t] == ["202308", "202306"]
    assert t[0]["champion"] == "Ota&Y" and t[0]["runner_up"] == "Kuba&X" and t[0]["final_score"] == "2–1"


def test_save_replaces_players():
    conn = db.connect(":memory:")
    for _ in range(2):
        archive.save(conn, key="202306", name="T", held="2023-06", source="import", data=_data("A", "B"),
                     players=[_row("Kuba"), _row("Ota")])
    assert conn.execute("SELECT COUNT(*) FROM archive_tournaments").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM archive_players").fetchone()[0] == 2
    assert archive.get(conn, "nope") is None


def test_duplicate_player_names_refused():
    conn = db.connect(":memory:")
    for p1, p2 in (("Jakub", "Petr"), ("Jakub", "Eva")):
        conn.execute("INSERT INTO teams(name, short, player1, player2) VALUES (?,?,?,?)", (f"{p1}&{p2}", p2[:3], p1, p2))
    rng = random.Random(1)
    engine.generate(conn, {"type": "league", "legs": 1}, rng=rng)
    play_out(conn, rng)
    raises(lambda: archive.archive_current(conn), "Two players are called Jakub")
    assert conn.execute("SELECT COUNT(*) FROM archive_tournaments").fetchone()[0] == 0


def test_archive_lands_in_main_file():
    """After archiving, a copy of fifa.db alone (no -wal file) has the archive: one file to back up."""
    d = tempfile.mkdtemp()
    try:
        path = os.path.join(d, "fifa.db")
        conn = db.connect(path)
        reader = db.connect(path)  # another open connection, like the running server
        reader.execute("SELECT 1").fetchone()
        archive.save(conn, key="202306", name="T", held="2023-06", source="import", data=_data("A", "B"),
                     players=[_row("Kuba")])
        copy = os.path.join(d, "copy.db")
        shutil.copy(path, copy)
        assert sqlite3.connect(copy).execute("SELECT COUNT(*) FROM archive_tournaments").fetchone()[0] == 1
    finally:
        shutil.rmtree(d)


def _night(key, teams, matches, placings):
    """teams: [(name, club, [players])]; matches: [(home, away, hg, ag, decided)]."""
    return {"teams": [{"name": n, "club": c, "players": ps, "color": "#fff", "adjust": 0} for n, c, ps in teams],
            "stages": [{"name": "Playoffs", "kind": "bracket"}],
            "matches": [{"stage": 0, "home": h, "away": a, "hg": hg, "ag": ag, "decided": d, "pen_home": None,
                         "pen_away": None, "winner": "home" if hg > ag else "away" if ag > hg else None}
                        for h, a, hg, ag, d in matches],
            "placings": [{"pos": i + 1, "team": t} for i, t in enumerate(placings)]}


def test_club_names():
    assert canonical_club("Aston vila") == "Aston Villa"
    assert canonical_club("LOSC Lille") == "Lille"
    assert canonical_club("Olympique Mars") == "Marseille"
    assert canonical_club(" porto ") == "FC Porto"
    assert canonical_club("Wrexham AFC") == "Wrexham AFC"
    assert canonical_club("") == ""


def test_club_stats():
    conn = db.connect(":memory:")
    d1 = _night("202306", [("K&T", "Lille", ["Kristian", "Tadeas"]), ("A&B", "Wolves", ["Akshay", "Ben"])],
                [("K&T", "A&B", 2, 1, None)], ["K&T", "A&B"])
    d2 = _night("202308", [("K&A", "LOSC Lille", ["Kristian", "Alex"]), ("T&B", "Aston vila", ["Tadeas", "Ben"])],
                [("K&A", "T&B", 1, 1, None), ("T&B", "K&A", 3, 2, "et")], ["T&B", "K&A"])
    for key, d in (("202306", d1), ("202308", d2)):
        archive.save(conn, key=key, name="T", held=f"{key[:4]}-{key[4:]}", source="import", data=d,
                     players=archive.players_rows(d | {"scorers": {}, "reds": {}}))
    clubs = {c["club"]: c for c in archive.club_stats(conn)}
    lille = clubs["Lille"]
    assert lille["nights"] == 2 and lille["titles"] == 1 and lille["finals"] == 2
    assert (lille["played"], lille["won"], lille["drawn"], lille["lost"], lille["gf"], lille["ga"]) == (3, 1, 1, 1, 5, 5)
    assert lille["players"] == [{"player": "Kristian", "nights": 2}, {"player": "Alex", "nights": 1},
                                {"player": "Tadeas", "nights": 1}]
    assert [(n["key"], n["team"], n["finish"], n["won"], n["gf"], n["ga"]) for n in lille["history"]] == \
        [("202308", "K&A", 2, 0, 3, 4), ("202306", "K&T", 1, 1, 2, 1)]
    assert clubs["Aston Villa"]["titles"] == 1
    assert list(clubs)[0] == "Lille"  # most nights first
    players = {r["player"]: r for r in archive.all_time(conn)}
    assert players["Kristian"]["clubs"] == [{"club": "Lille", "nights": 2}]
    assert players["Tadeas"]["clubs"] == [{"club": "Aston Villa", "nights": 1}, {"club": "Lille", "nights": 1}]


def test_club_history_knows_the_round_lost_in():
    conn = db.connect(":memory:")
    d = _night("202412", [("K&T", "Lille", ["Kristian", "Tadeas"]), ("A&B", "Wolves", ["Akshay", "Ben"]),
                          ("C&D", "Monaco", ["Cyril", "Dan"])],
               [("K&T", "A&B", 0, 2, None), ("A&B", "C&D", 2, 1, None)], ["A&B", "C&D"])
    d["stages"][0]["rounds"] = [{"name": "Quarter-finals", "matches": [0]}, {"name": "Final", "matches": [1]}]
    archive.save(conn, key="202412", name="T", held="2024-12", source="import", data=d, players=[])
    hist = {c["club"]: c["history"][0] for c in archive.club_stats(conn)}
    assert hist["Lille"]["finish"] is None and hist["Lille"]["out_in"] == "Quarter-finals"
    assert hist["Wolves"]["out_in"] is None


def test_golden_boots():
    """The award of a night with statistics; for older nights the most goals, shared when level, never own goals."""
    old = {"scorers": {"Kuba": 5, "Ota": 5, "own goal": 9, "Eva": 2}, "scorers_recorded": True}
    assert archive.golden_boot(old) == (["Kuba", "Ota"], 5)
    assert archive.golden_boot({**old, "scorers_recorded": False}) == ([], 0)
    night = {**old, "stats": {"awards": [{"key": "boot", "winners": [{"name": "Ota"}]}]}}
    assert archive.golden_boot(night) == (["Ota"], 5)


TESTS = [test_golden_boots, test_club_history_knows_the_round_lost_in, test_club_names, test_club_stats, test_duplicate_player_names_refused, test_archive_lands_in_main_file, test_final_score_only_for_a_final, test_canonical, test_archive_current_needs_champion, test_snapshot_round_trip, test_rearchive_updates,
         test_clear_then_new_key, test_all_time_null_vs_zero, test_save_replaces_players]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print("OK - archive")
