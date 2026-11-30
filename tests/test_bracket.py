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


if __name__ == "__main__":
    test_projected_slots()
    test_placement_rounds_in_state()
    print("OK - bracket")
