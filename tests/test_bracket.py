"""Knockout slots filled from the tables as they stand. Run: python -m tests.test_bracket"""
import asyncio
import os
import tempfile

os.environ["FIFA_HQ_DATA"] = tempfile.mkdtemp()

from app import main  # noqa: E402


def run(c):
    return asyncio.run(c)


def test_projected_slots():
    for p in "ABCDEFGH":
        run(main.api_add_team(main.TeamIn(name=f"Pair {p}", player1=f"{p}1", player2=f"{p}2")))
    run(main.api_generate(main.GenerateIn(format={"type": "groups_knockout", "groups": 2, "advance": 2}, shuffle=False)))
    st = main.build_state()
    ko = [m for m in st["matches"] if m["knockout"]]
    semis = [m for m in ko if m["home"]["src"].startswith("S")]
    assert semis and all(m["home"]["projected"] is None for m in semis)   # no results yet: nothing guessed

    first = next(m for m in st["matches"] if not m["knockout"])
    grp = first["grp"]
    run(main.api_result(first["id"], main.ResultIn(home_goals=3, away_goals=0)))
    st = main.build_state()
    slot = next(s for m in st["matches"] if m["knockout"] for s in (m["home"], m["away"])
                if s["src"] and s["src"].endswith(f":{grp}:1"))
    assert slot["team"] is None and slot["projected"]["id"] == first["home"]["team"]["id"]
    other = next(s for m in st["matches"] if m["knockout"] for s in (m["home"], m["away"])
                 if s["src"] and s["src"].startswith("S") and f":{grp}:" not in s["src"])
    assert other["projected"] is None                                     # the other group hasn't played
    final = next(m for m in st["matches"] if m["short_label"] == "F")
    assert final["home"]["src"].startswith("W") and final["home"]["projected"] is None


def test_placement_rounds_in_state():
    """Everyone to the quarter-finals with 3rd and 5th-8th place: the state lists the placement rounds apart from
    the bracket, and the knockout ends in the final."""
    run(main.api_reset())
    run(main.api_generate(main.GenerateIn(format={"type": "groups_knockout", "groups": 2, "advance": 4,
                                                  "third_place": True, "fifth_place": True}, shuffle=False)))
    st = main.build_state()
    ko = next(s for s in st["stages"] if s["kind"] == "knockout")
    names = [r["name"] for r in ko["rounds"]]
    assert names == ["Quarter-final", "Semi-final", "5th-8th place", "7th place", "5th place", "3rd place", "Final"], names
    assert len(ko["rounds"][2]["matches"]) == 2 and len(st["matches"]) == 24


# ---------------------------------------------------------------- 7 pairs, everyone through
def seven(fifth=False):
    run(main.api_reset())
    for t in main.build_state()["teams"]:
        run(main.api_delete_team(t["id"]))
    for i in range(7):
        run(main.api_add_team(main.TeamIn(name=f"Pair {i}", player1=f"P{i}a", player2=f"P{i}b")))
    fmt = {"type": "groups_knockout", "groups": 2, "advance": 4, "third_place": fifth, "fifth_place": fifth}
    run(main.api_generate(main.GenerateIn(format=fmt, shuffle=False)))
    return main.build_state()


def strength(team):
    return -int(team["name"].split()[-1])          # Pair 0 is the strongest


def play(m, upset=False):
    """The stronger pair wins 2-0 (the weaker one with upset)."""
    h, a = m["home"]["team"], m["away"]["team"]
    home_wins = (strength(h) > strength(a)) != upset
    run(main.api_result(m["id"], main.ResultIn(home_goals=2 if home_wins else 0, away_goals=0 if home_wins else 2)))


def play_groups():
    for m in main.build_state()["matches"]:
        if not m["knockout"] and m["status"] != "confirmed":
            play(m)


def by_label(prefix):
    return [m for m in main.build_state()["matches"] if m["label"].startswith(prefix) and m["status"] != "bye"]


def table(grp):
    st = main.build_state()
    stage = next(s for s in st["stages"] if s["kind"] == "groups")
    return [r["team_id"] for r in next(g for g in stage["groups"] if g["grp"] == grp)["table"]]


def test_seven_everyone_through():
    """7 pairs in groups of 4 and 3, everyone through: the group of 4's winner goes straight to the semi-finals,
    the other six play three quarter-finals."""
    from app import engine
    fmt = {"type": "groups_knockout", "groups": 2, "advance": 4}
    assert "bye" in engine.describe(fmt, 7), engine.describe(fmt, 7)
    st = seven()
    sizes = {g["grp"]: len(g["table"]) for g in next(s for s in st["stages"] if s["kind"] == "groups")["groups"]}
    big = max(sizes, key=sizes.get)
    assert sorted(sizes.values()) == [3, 4]
    assert len(by_label("Quarter-final")) == 3
    play_groups()
    winner = table(big)[0]
    ids = lambda m: {(m[side]["team"] or {}).get("id") for side in ("home", "away")}
    semi = [m for m in by_label("Semi-final") if winner in ids(m)]
    assert semi, "the group of 4's winner is in a semi-final as soon as the groups are done"
    assert not any(winner in ids(m) for m in by_label("Quarter-final"))


def test_seven_fifth_place_best_losers():
    """The three quarter-final losers: the two with the best group places play for 5th, the third is 7th, whichever
    quarter-finals they lost (here the group of 3's winner loses to the 4th of the other group)."""
    from app import archive
    st = seven(fifth=True)
    sizes = {g["grp"]: len(g["table"]) for g in next(s for s in st["stages"] if s["kind"] == "groups")["groups"]}
    small = min(sizes, key=sizes.get)
    play_groups()
    small_winner = table(small)[0]
    for m in by_label("Quarter-final"):
        ids = (m["home"]["team"]["id"], m["away"]["team"]["id"])
        play(m, upset=small_winner in ids)       # the group of 3's winner goes out
    losers = []
    for m in main.build_state()["matches"]:
        if m["label"].startswith("Quarter-final") and m["status"] == "confirmed":
            losers.append(m["away"]["team"]["id"] if m["home_goals"] > m["away_goals"] else m["home"]["team"]["id"])
    fifth = next(m for m in main.build_state()["matches"] if m["short_label"] == "5P")
    in_fifth = {fifth["home"]["team"]["id"], fifth["away"]["team"]["id"]}
    # the other two losers are both 3rd: the 4-group's 3rd won a match, the 3-group's 3rd none (points per match)
    big = max(sizes, key=sizes.get)
    assert in_fifth == {small_winner, table(big)[2]}, (in_fifth, small_winner, table(big))
    seventh = next(t for t in losers if t not in in_fifth)
    for label in ("Semi-final", "5th place", "3rd place", "Final"):
        for m in by_label(label):
            if m["status"] != "confirmed":
                play(m)
    conn = main.conn
    stages = conn.execute("SELECT * FROM stages ORDER BY idx").fetchall()
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM teams")}
    placings = {p["pos"]: p["team"] for p in archive._live_placings(conn, stages, names)}
    assert placings.get(7) == names[seventh], placings


# ---------------------------------------------------------------- warnings after corrections
def eight():
    run(main.api_reset())
    for t in main.build_state()["teams"]:
        run(main.api_delete_team(t["id"]))
    for i in range(8):
        run(main.api_add_team(main.TeamIn(name=f"Pair {i}", player1=f"P{i}a", player2=f"P{i}b")))
    run(main.api_generate(main.GenerateIn(format={"type": "groups_knockout", "groups": 2, "advance": 4}, shuffle=False)))


def test_warning_after_group_correction():
    """A group result corrected after its quarter-final was played: the quarter-final keeps its pairs and /hq is
    warned; correcting it back clears the warning."""
    eight()
    play_groups()
    qf = next(m for m in by_label("Quarter-final") if m["home"]["src"].endswith(":A:1"))
    played_as_first = qf["home"]["team"]["name"]
    play(qf)
    assert main.build_state()["warnings"] == []
    a1, a2 = table("A")[:2]
    duel = next(m for m in main.build_state()["matches"] if not m["knockout"]
                and {m["home"]["team"]["id"], m["away"]["team"]["id"]} == {a1, a2})
    was = (duel["home_goals"], duel["away_goals"])
    flipped = main.ResultIn(home_goals=was[1], away_goals=was[0])
    run(main.api_result(duel["id"], flipped))
    # a single win flipped may not be enough to change 1st and 2nd: flip more of A1's results until it does
    for m in main.build_state()["matches"]:
        if table("A")[0] != a1:
            break
        if not m["knockout"] and a1 in (m["home"]["team"]["id"], m["away"]["team"]["id"]) and m["id"] != duel["id"]:
            run(main.api_result(m["id"], main.ResultIn(home_goals=m["away_goals"], away_goals=m["home_goals"])))
    assert table("A")[0] != a1
    after = main.build_state()
    assert qf["id"] in {m["id"] for m in after["matches"] if m["home"]["team"] and m["home"]["team"]["name"] == played_as_first}
    w = after["warnings"]
    assert len(w) >= 1 and "Group A has changed" in w[0] and played_as_first in w[0] and "A1" in w[0], w


def test_warning_after_quarter_final_correction():
    """A quarter-final corrected after its semi-final was played: the semi-final keeps its pair, a warning names
    both matches."""
    eight()
    play_groups()
    for m in by_label("Quarter-final"):
        play(m)
    sf = next(m for m in by_label("Semi-final") if m["home"]["src"].startswith("W"))
    play(sf)
    feeder = int(sf["home"]["src"][1:])
    qf = next(m for m in main.build_state()["matches"] if m["id"] == feeder)
    run(main.api_result(qf["id"], main.ResultIn(home_goals=qf["away_goals"], away_goals=qf["home_goals"])))
    st = main.build_state()
    assert next(m for m in st["matches"] if m["id"] == sf["id"])["home"]["team"]["id"] == sf["home"]["team"]["id"]
    w = st["warnings"]
    assert any(qf["label"] in x and sf["label"] in x for x in w), w


def flip_group(a, b, decided=None):
    """Swap the score of the group match between pair ids a and b (decided='et': same score, after extra time)."""
    m = next(m for m in main.build_state()["matches"] if not m["knockout"] and m["status"] == "confirmed"
             and {m["home"]["team"]["id"], m["away"]["team"]["id"]} == {a, b})
    if decided:
        run(main.api_result(m["id"], main.ResultIn(home_goals=m["home_goals"], away_goals=m["away_goals"], decided=decided)))
    else:
        run(main.api_result(m["id"], main.ResultIn(home_goals=m["away_goals"], away_goals=m["home_goals"])))


def big_and_small(st):
    sizes = {g["grp"]: len(g["table"]) for g in next(s for s in st["stages"] if s["kind"] == "groups")["groups"]}
    return max(sizes, key=sizes.get), min(sizes, key=sizes.get)


def test_seven_bye_kept_after_correction():
    """7 pairs: once the quarter-finals are played, a correction that changes the group of 4's winner leaves the bye
    with the pair that had it (no pair twice in the semi-finals) and /hq is warned about the bye too."""
    st = seven()
    big, _ = big_and_small(st)
    play_groups()
    first, second = table(big)[:2]
    for m in by_label("Quarter-final"):
        play(m)
    flip_group(first, second)
    assert table(big)[0] == second
    st = main.build_state()
    semis = [m for m in st["matches"] if m["label"].startswith("Semi-final")]
    ids = [m[s]["team"]["id"] for m in semis for s in ("home", "away") if m[s]["team"]]
    assert len(ids) == len(set(ids)), [(m["home"]["team"], m["away"]["team"]) for m in semis]
    assert first in ids, "the bye's pair stays in its semi-final"
    assert any("had the bye" in w for w in st["warnings"]), st["warnings"]


def test_seven_places_unique_after_late_correction():
    """7 pairs with 5th place, the whole bracket played, then a group correction: every pair still has exactly one
    place (7th is the quarter-final loser who didn't play for 5th)."""
    from app import archive
    st = seven(fifth=True)
    big, _ = big_and_small(st)
    play_groups()
    for label in ("Quarter-final", "Semi-final", "5th place", "3rd place", "Final"):
        for m in by_label(label):
            if m["status"] != "confirmed":
                play(m)
    third, fourth = table(big)[2:4]
    flip_group(third, fourth)
    conn = main.conn
    stages = conn.execute("SELECT * FROM stages ORDER BY idx").fetchall()
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM teams")}
    placings = [p["team"] for p in archive._live_placings(conn, stages, names)]
    assert len(placings) == 7 and len(set(placings)) == 7, placings


def test_fifth_place_swap_is_no_warning():
    """The two pairs who played for 5th swap best and 2nd best after a correction: both still belong there, so no
    warning."""
    st = seven(fifth=True)
    big, small = big_and_small(st)
    play_groups()
    for m in by_label("Quarter-final"):
        play(m)
    five = next(m for m in main.build_state()["matches"] if m["short_label"] == "5P")
    play(five)
    assert main.build_state()["warnings"] == []
    from app import engine
    before = engine.best_losers(main.conn, five["home"]["src"])
    # the 4-group's 3rd and 4th: the 3rd won only after extra time; the 3-group's 3rd lost both after extra time
    b3, b4 = table(big)[2:4]
    flip_group(b3, b4, decided="et")
    a3 = table(small)[2]
    for other in table(small)[:2]:
        flip_group(a3, other, decided="et")
    after = engine.best_losers(main.conn, five["home"]["src"])
    assert set(before[:2]) == set(after[:2]) and before[:2] != after[:2], (before, after)
    assert main.build_state()["warnings"] == [], main.build_state()["warnings"]


if __name__ == "__main__":
    test_projected_slots()
    test_placement_rounds_in_state()
    test_seven_everyone_through()
    test_seven_fifth_place_best_losers()
    test_warning_after_group_correction()
    test_warning_after_quarter_final_correction()
    test_seven_bye_kept_after_correction()
    test_seven_places_unique_after_late_correction()
    test_fifth_place_swap_is_no_warning()
    print("OK - bracket")
