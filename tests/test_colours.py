"""Controller colours on goals and colour links per match. Run: python -m tests.test_colours"""
import asyncio
import os
import tempfile

os.environ["FIFA_HQ_DATA"] = tempfile.mkdtemp()

from fastapi import HTTPException  # noqa: E402

from app import colours, main  # noqa: E402


def run(c):
    return asyncio.run(c)


def setup_night():
    """Kuba & Petr v Ota & Eva, home and away: two matches between the same pairs; the first one is live."""
    run(main.api_reset())
    for t in main.build_state()["teams"]:
        run(main.api_delete_team(t["id"]))
    run(main.api_add_team(main.TeamIn(name="Kuba & Petr", player1="Kuba", player2="Petr")))
    run(main.api_add_team(main.TeamIn(name="Ota & Eva", player1="Ota", player2="Eva")))
    run(main.api_generate(main.GenerateIn(format={"type": "league", "legs": 2}, shuffle=False)))
    first = main.build_state()["matches"][0]
    run(main.api_start(first["id"], main.StartIn()))
    return first["id"]


def goal(mid, side="home", **kw):
    return run(main.api_add_event(mid, main.EventIn(type="goal", side=side, **kw)))["id"]


def event(eid):
    return main.conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()


def links(mid, mapping):
    return run(main.api_set_colours(mid, main.ColoursIn(colours=mapping)))


def test_check_links():
    assert colours.PALETTE == ("red", "blue", "violet", "yellow")
    assert colours.check_links({"blue": " Kuba ", "red": ""}) == {"blue": "Kuba"}
    for bad in ({"blue": "Kuba", "red": "kuba"}, {"green": "Kuba"}):
        try:
            colours.check_links(bad)
            raise AssertionError(f"expected a ValueError for {bad}")
        except ValueError:
            pass


def test_colour_names_the_scorer():
    mid = setup_night()
    eid = goal(mid, color="blue")
    links(mid, {"blue": "Kuba"})
    assert (event(eid)["player"], event(eid)["player_source"]) == ("Kuba", "color")
    links(mid, {"blue": "Petr"})
    assert event(eid)["player"] == "Petr"
    links(mid, {})
    assert (event(eid)["player"], event(eid)["player_source"]) == ("", "")


def test_hand_pick_wins():
    mid = setup_night()
    eid = goal(mid, color="red")
    run(main.api_edit_event(eid, main.EventPatch(player="Petr")))
    links(mid, {"red": "Kuba"})
    assert (event(eid)["player"], event(eid)["player_source"]) == ("Petr", "")


def test_colour_set_after_the_link():
    mid = setup_night()
    links(mid, {"yellow": "Petr"})
    eid = goal(mid)
    run(main.api_edit_event(eid, main.EventPatch(color="yellow")))
    assert (event(eid)["player"], event(eid)["player_source"]) == ("Petr", "color")


def test_other_pair_is_own_goal():
    mid = setup_night()
    eid = goal(mid, color="violet")
    links(mid, {"violet": "Ota"})
    assert event(eid)["player"] == "own goal"


def test_put_rejects_duplicates():
    mid = setup_night()
    try:
        links(mid, {"blue": "Kuba", "red": "Kuba"})
        raise AssertionError("expected a 400")
    except HTTPException as e:
        assert e.status_code == 400 and "one colour" in e.detail


def test_suggest_from_last_match():
    mid = setup_night()
    four = {"blue": "Kuba", "red": "Petr", "yellow": "Ota", "violet": "Eva"}
    links(mid, four)
    run(main.api_end(mid))
    run(main.api_result(mid, main.ResultIn(home_goals=0, away_goals=1)))
    nxt = next(m for m in main.build_state()["matches"] if m["status"] == "scheduled")
    assert nxt["colours_set"] is False and nxt["colours"] == four, nxt["colours"]
    run(main.api_start(nxt["id"], main.StartIn()))
    nxt = next(m for m in main.build_state()["matches"] if m["id"] == nxt["id"])
    assert nxt["colours_set"] is True and nxt["colours"] == four


def test_undo_readd_keeps_colour():
    mid = setup_night()
    eid = goal(mid, color="yellow", footballer="MBAPPE")
    e = event(eid)
    assert (e["color"], e["footballer"]) == ("yellow", "MBAPPE")
    st = next(m for m in main.build_state()["matches"] if m["id"] == mid)
    ev = next(x for x in st["events"] if x["id"] == eid)
    assert (ev["color"], ev["footballer"], ev["player_source"]) == ("yellow", "MBAPPE", "")


def test_editing_a_filled_goal_keeps_the_link():
    """I-1: the edit sheet sends the shown player back with a new minute or side; that's no hand pick."""
    mid = setup_night()
    eid = goal(mid, color="blue")
    links(mid, {"blue": "Kuba"})
    run(main.api_edit_event(eid, main.EventPatch(player="Kuba", minute=33, side="away")))
    assert (event(eid)["player"], event(eid)["player_source"]) == ("own goal", "color")  # Kuba's pair is home
    links(mid, {"blue": "Ota"})
    assert event(eid)["player"] == "Ota"


def test_clearing_the_colour_clears_its_name():
    """I-2: a name that came from the colour goes when the colour goes."""
    mid = setup_night()
    eid = goal(mid, color="blue")
    links(mid, {"blue": "Kuba"})
    run(main.api_edit_event(eid, main.EventPatch(color="")))
    assert (event(eid)["player"], event(eid)["player_source"], event(eid)["color"]) == ("", "", "")


def test_prefilled_links_name_goals_without_a_kickoff():
    """I-5: a match finished another way (typed result, uploaded recording) still uses the pre-filled links."""
    mid = setup_night()
    links(mid, {"blue": "Kuba", "red": "Petr", "yellow": "Ota", "violet": "Eva"})
    run(main.api_end(mid))
    run(main.api_result(mid, main.ResultIn(home_goals=0, away_goals=1)))
    nxt = next(m for m in main.build_state()["matches"] if m["status"] == "scheduled")
    run(main.api_result(nxt["id"], main.ResultIn(home_goals=1, away_goals=0)))   # typed in, never kicked off
    g = next(e for e in main.build_state()["matches"] if e["id"] == nxt["id"])["events"][0]
    run(main.api_edit_event(g["id"], main.EventPatch(color="yellow")))
    assert event(g["id"])["player"] in ("Ota", "own goal"), event(g["id"])["player"]


def test_typed_footballer_wins():
    """I-6: the agent's banner read never replaces a footballer typed by hand."""
    mid = setup_night()
    eid = goal(mid)
    run(main.api_edit_event(eid, main.EventPatch(footballer="Haaland")))
    run(main.api_edit_event(eid, main.EventPatch(footballer_if_empty="MBAPPE")))
    assert event(eid)["footballer"] == "Haaland"
    eid2 = goal(mid)
    run(main.api_edit_event(eid2, main.EventPatch(footballer_if_empty="MBAPPE")))
    assert event(eid2)["footballer"] == "MBAPPE"


def test_clearing_all_links_stays_cleared():
    """Unlinking every colour is a choice: the pre-filled links don't come back."""
    mid = setup_night()
    four = {"blue": "Kuba", "red": "Petr", "yellow": "Ota", "violet": "Eva"}
    links(mid, four)
    run(main.api_end(mid))
    run(main.api_result(mid, main.ResultIn(home_goals=0, away_goals=1)))
    nxt = next(m for m in main.build_state()["matches"] if m["status"] == "scheduled")
    run(main.api_start(nxt["id"], main.StartIn()))
    links(nxt["id"], {})
    eid = goal(nxt["id"], color="blue")
    m = next(x for x in main.build_state()["matches"] if x["id"] == nxt["id"])
    assert m["colours"] == {} and m["colours_set"] is True, (m["colours"], m["colours_set"])
    assert event(eid)["player"] == ""


FOUR = {"blue": "Kuba", "red": "Petr", "yellow": "Ota", "violet": "Eva"}   # Kuba & Petr at home, Ota & Eva away


def test_agent_colour_fills_only_an_empty_one():
    """The capture agent's colour (from the video) never replaces one tapped by hand, and is marked as its guess."""
    mid = setup_night()
    links(mid, FOUR)
    eid = goal(mid)
    run(main.api_edit_event(eid, main.EventPatch(color_if_empty="blue")))
    e = event(eid)
    assert (e["color"], e["color_source"], e["player"]) == ("blue", "auto", "Kuba")
    tapped = goal(mid, color="red")
    run(main.api_edit_event(tapped, main.EventPatch(color_if_empty="blue")))
    assert (event(tapped)["color"], event(tapped)["color_source"]) == ("red", "")
    # correcting the guess by hand makes it a hand-tapped colour
    run(main.api_edit_event(eid, main.EventPatch(color="red")))
    assert (event(eid)["color"], event(eid)["color_source"], event(eid)["player"]) == ("red", "", "Petr")
    ev = next(x for m in main.build_state()["matches"] if m["id"] == mid for x in m["events"] if x["id"] == eid)
    assert ev["color_source"] == ""


def test_agent_colour_must_belong_to_the_scoring_pair():
    """A guess pointing at the other pair (a deflection, a defender's touch) would make a false own goal: ignored.
    So is any guess while the match has no links: the agent can't know whose colour it is."""
    mid = setup_night()
    links(mid, FOUR)
    eid = goal(mid)
    run(main.api_edit_event(eid, main.EventPatch(color_if_empty="yellow")))
    assert (event(eid)["color"], event(eid)["player"]) == ("", "")
    away = goal(mid, side="away")
    run(main.api_edit_event(away, main.EventPatch(color_if_empty="yellow")))
    assert (event(away)["color"], event(away)["player"]) == ("yellow", "Ota")
    assert colours.side_colours(main.conn, main.conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone(),
                                "away") == {"yellow", "violet"}
    links(mid, {})
    bare = goal(mid)
    run(main.api_edit_event(bare, main.EventPatch(color_if_empty="blue")))
    assert event(bare)["color"] == ""


def test_colour_names_a_red_card():
    """A red card's colour gives its person; never an own goal, and never somebody of the other pair."""
    mid = setup_night()
    links(mid, {"blue": "Kuba", "yellow": "Ota"})
    red = run(main.api_add_event(mid, main.EventIn(type="red", side="home")))["id"]
    run(main.api_edit_event(red, main.EventPatch(color_if_empty="blue")))
    assert (event(red)["player"], event(red)["player_source"]) == ("Kuba", "color")
    other = run(main.api_add_event(mid, main.EventIn(type="red", side="home", color="yellow")))["id"]
    assert event(other)["player"] == ""


if __name__ == "__main__":
    test_colour_names_a_red_card()
    test_check_links()
    test_colour_names_the_scorer()
    test_hand_pick_wins()
    test_colour_set_after_the_link()
    test_other_pair_is_own_goal()
    test_put_rejects_duplicates()
    test_suggest_from_last_match()
    test_undo_readd_keeps_colour()
    test_editing_a_filled_goal_keeps_the_link()
    test_clearing_the_colour_clears_its_name()
    test_prefilled_links_name_goals_without_a_kickoff()
    test_typed_footballer_wins()
    test_clearing_all_links_stays_cleared()
    test_agent_colour_fills_only_an_empty_one()
    test_agent_colour_must_belong_to_the_scoring_pair()
    print("OK - colours")
