"""Player and pair statistics and the awards. Run: python -m tests.test_stats"""
from app import stats


def pair(i, a, b):
    return {"id": i, "name": f"{a} & {b}", "short": f"{a[0]}&{b[0]}", "color": "#123456", "club": f"Club {i}", "code": f"C{i}", "players": [a, b]}


KP, OE, LM = pair(1, "Kuba", "Petr"), pair(2, "Ota", "Eva"), pair(3, "Leo", "Mia")
N = [0]


def goal(side, player, minute=None, footballer="", at=None, **kw):
    N[0] += 1
    return {"id": N[0], "type": "goal", "side": side, "player": player, "minute": minute, "footballer": footballer, "color": "",
            "created_at": at if at is not None else 1000.0, "clip_url": None, **kw}


def card(side, player, kind="yellow", minute=None):
    N[0] += 1
    return {"id": N[0], "type": kind, "side": side, "player": player, "minute": minute, "footballer": "", "color": "",
            "created_at": 1000.0, "clip_url": None}


def match(i, home, away, events, knockout=False, status="confirmed", decided=None, winner="auto", label="", **kw):
    h = sum(e["type"] == "goal" and e["side"] == "home" for e in events)
    a = sum(e["type"] == "goal" and e["side"] == "away" for e in events)
    if winner == "auto":
        winner = "home" if h > a else "away" if a > h else None
    return {"id": i, "seq": i, "status": status, "knockout": knockout, "label": label or f"Match {i}", "short_label": "",
            "home": {"team": home}, "away": {"team": away}, "home_goals": h, "away_goals": a, "events": events,
            "decided": decided, "pen_home": None, "pen_away": None, "winner": winner, "started_at": i * 100.0, "ended_at": i * 100.0 + 50, **kw}


def state(*matches, votes=None, champion=None):
    return {"teams": [KP, OE, LM], "matches": list(matches), "votes": votes or {}, "tournament": {"champion": champion, "name": "T"}}


def by(rows, key, name):
    return next(r for r in rows if r[key] == name)


def award(s, key):
    return next((a for a in s["awards"] if a["key"] == key), None)


def winners(s, key):
    a = award(s, key)
    return [w["name"] for w in a["winners"]] if a else None


def test_player_numbers():
    s = stats.compute(state(
        match(1, KP, OE, [goal("home", "Kuba", 5), goal("home", "Kuba", 20), goal("away", "Ota", 30), goal("home", "Petr", 85)]),
        match(2, LM, KP, [goal("home", "Leo", 10), goal("away", "Kuba", 40), card("away", "Petr"), card("away", "Petr", "red")])))
    k, p = by(s["players"], "name", "Kuba"), by(s["players"], "name", "Petr")
    assert (k["goals"], k["played"], k["won"], k["drawn"], k["lost"], k["per_match"]) == (3, 2, 1, 1, 0, 1.5)
    assert (k["best_match"], k["scored_in"], k["streak"], k["pair_share"]) == (2, 2, 2, 75)
    assert (p["red"], p["late_goals"]) == (1, 1) and "yellow" not in p and "yellow" not in s["totals"]
    assert by(s["players"], "name", "Eva")["goals"] == 0                 # everybody is listed
    assert [r["name"] for r in s["players"]][:2] == ["Kuba", "Leo"] or s["players"][0]["name"] == "Kuba"


def test_unconfirmed_and_unnamed_goals():
    s = stats.compute(state(match(1, KP, OE, [goal("home", "Kuba"), goal("home", "")]),
                            match(2, KP, LM, [goal("home", "Kuba")], status="live")))
    assert by(s["players"], "name", "Kuba")["goals"] == 1                # a live match counts once it is confirmed
    assert (s["totals"]["goals"], s["totals"]["unnamed"]) == (2, 1)


def test_own_goals_belong_to_nobody():
    s = stats.compute(state(match(1, KP, OE, [goal("home", "own goal", 3), goal("home", "Kuba", 8)])))
    assert by(s["players"], "name", "Kuba")["goals"] == 1 and s["totals"]["own_goals"] == 1
    assert all(r["name"].lower() != "own goal" for r in s["players"]) and winners(s, "boot") == ["Kuba"]
    assert by(s["players"], "name", "Kuba")["pair_share"] == 100        # of the goals the pair scored itself


def test_golden_boot_ties():
    """Level on goals: more knockout goals, then fewer matches; still level, it is shared."""
    g = lambda side, who, n: [goal(side, who, 10 + i) for i in range(n)]
    s = stats.compute(state(match(1, KP, OE, g("home", "Kuba", 2) + g("away", "Ota", 1)),
                            match(2, OE, LM, g("home", "Ota", 1), knockout=True)))
    assert winners(s, "boot") == ["Ota"] and "knockout" in award(s, "boot")["why"]
    s = stats.compute(state(match(1, KP, OE, g("home", "Kuba", 2) + g("away", "Ota", 1)), match(2, OE, LM, g("home", "Ota", 1))))
    assert winners(s, "boot") == ["Kuba"] and "fewer matches" in award(s, "boot")["why"]
    s = stats.compute(state(match(1, KP, OE, g("home", "Kuba", 2) + g("away", "Ota", 2))))
    assert sorted(winners(s, "boot")) == ["Kuba", "Ota"]


def test_winning_opening_and_comeback():
    s = stats.compute(state(match(1, KP, OE, [goal("away", "Ota", 5), goal("away", "Eva", 10), goal("home", "Kuba", 20), goal("home", "Kuba", 60),
                                              goal("home", "Petr", 88), goal("home", "Kuba", 90)])))
    assert winners(s, "opener") == ["Ota"]
    assert winners(s, "clutch") == ["Petr"]                              # the third: one more than the other pair got
    assert winners(s, "comeback") == ["Kuba & Petr"] and "2" in award(s, "comeback")["value"]
    assert by(s["players"], "name", "Petr")["winning_goals"] == 1


def test_order_is_not_invented():
    """Goals typed in after the match without minutes have no order: no opening, winning or comeback goals."""
    s = stats.compute(state(match(1, KP, OE, [goal("away", "Ota"), goal("home", "Kuba"), goal("home", "Petr")])))
    assert winners(s, "opener") is None and winners(s, "clutch") is None and winners(s, "comeback") is None
    s = stats.compute(state(match(1, KP, OE, [goal("away", "Ota", at=1000), goal("home", "Kuba", at=1100), goal("home", "Petr", at=1200)])))
    assert winners(s, "clutch") == ["Petr"]                              # tapped live, one after another: that is an order


def test_only_goal_is_the_winner_without_a_minute():
    s = stats.compute(state(match(1, KP, OE, [goal("home", "Kuba")])))
    assert winners(s, "clutch") == ["Kuba"] and winners(s, "opener") == ["Kuba"]


def test_hat_trick_fastest_late_and_bad_boy():
    s = stats.compute(state(
        match(1, KP, OE, [goal("home", "Kuba", 2), goal("home", "Kuba", 81), goal("home", "Kuba", 89), card("away", "Eva", "red", 50)]),
        match(2, LM, OE, [goal("home", "Mia", 1), card("home", "Leo"), card("home", "Leo")])))
    assert winners(s, "hattrick") == ["Kuba"] and by(s["players"], "name", "Kuba")["hat_tricks"] == 1
    assert winners(s, "fastest") == ["Mia"] and award(s, "fastest")["value"] == "1'"
    assert winners(s, "late") == ["Kuba"] and winners(s, "cards") == ["Eva"]
    assert award(s, "cards")["next"] == []                                 # yellow cards aren't tracked: they count for nothing


def test_glove_and_attack_count_per_match():
    """The pair with fewer matches isn't favoured or punished; one lucky match isn't enough."""
    s = stats.compute(state(
        match(1, KP, OE, [goal("home", "Kuba")]), match(2, KP, LM, [goal("home", "Kuba"), goal("home", "Petr"), goal("away", "Leo")]),
        match(3, OE, LM, [goal("home", "Ota"), goal("home", "Ota"), goal("home", "Eva"), goal("home", "Eva"), goal("away", "Mia")])))
    kp = by(s["pairs"], "name", "Kuba & Petr")
    assert (kp["clean_sheets"], kp["ga"], kp["gf"], kp["unbeaten"]) == (1, 1, 3, 2)
    assert winners(s, "glove") == ["Kuba & Petr"] and winners(s, "attack") == ["Ota & Eva"]


def test_extra_time_and_penalties_count_as_wins():
    s = stats.compute(state(match(1, KP, OE, [goal("home", "Kuba", 5), goal("away", "Ota", 9)], decided="pens", winner="away", knockout=True)))
    assert by(s["players"], "name", "Ota")["won"] == 1 and by(s["players"], "name", "Kuba")["lost"] == 1
    assert winners(s, "clutch") is None                                  # a shoot-out has no winning goal


def test_mvp_adds_up():
    s = stats.compute(state(match(1, KP, OE, [goal("home", "Kuba", 5), goal("home", "Kuba", 9), goal("away", "Ota", 12)], knockout=True), champion=KP))
    k = by(s["players"], "name", "Kuba")
    assert k["points"] == sum(p for _, p in k["points_from"]) and winners(s, "mvp") == ["Kuba"]
    assert by(s["players"], "name", "Petr")["points"] < k["points"]
    assert award(s, "mvp")["detail"] == "Goals 4, winning goals 2, knockout goals 2, matches won 1, champion 3", award(s, "mvp")


def test_records_and_votes():
    big = match(1, KP, OE, [goal("home", "Kuba", i) for i in range(1, 6)])
    s = stats.compute(state(big, match(2, LM, OE, [goal("home", "Leo", 3, "MBAPPE"), goal("away", "Ota", 5), goal("away", "Ota", 6, "Mbappe")]),
                            votes={big["events"][0]["id"]: 3}))
    r = {x["key"]: x for x in s["records"]}
    assert "5–0" in r["biggest_win"]["value"] and r["most_goals"]["match_id"] == 1
    assert winners(s, "goal_of_night") == ["Kuba"]
    assert s["footballers"][0]["name"] == "Mbappe" and s["footballers"][0]["goals"] == 2


def test_nothing_played():
    s = stats.compute(state())
    assert s["awards"] == [] and s["records"] == [] and len(s["players"]) == 6 and s["totals"]["matches"] == 0


TESTS = [v for k, v in list(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - stats ({len(TESTS)} tests)")
