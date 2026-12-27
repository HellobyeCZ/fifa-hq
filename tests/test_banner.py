"""The game's scorer banner ("20' MBAPPE") read from recorded text boxes. Run: python -m tests.test_banner"""
import json
from pathlib import Path

from capture import banner

DATA = json.loads((Path(__file__).parent / "data" / "banner_boxes.json").read_text())
GOALS = {g["at"]: g for g in DATA["goals"]}
SPONSORS = ("LIGUE", "UBER", "EATS", "PARIS SG", "SPORTS", "AIRWAYS", "QATAR", ".COM")


def read(at, minute=None):
    g = GOALS[at]
    return banner.scorer(g["frames"], g["minute"] if minute is None else minute)


def test_reads_mbappe():
    for at in (165.3, 682.5, 920.5, 1084.2):
        assert read(at) == "MBAPPE", (at, read(at))


def test_reads_premier_league_layout():
    assert read(9206) == "ALVAREZ", read(9206)   # "Goal 8'" with the name stacked below it


def test_reads_the_agents_buffer():
    assert read(9207) == "ALVAREZ", read(9207)   # "Goal 8" / "Gool 8°": the apostrophe lost in the re-encode


def test_a_bare_number_is_not_a_minute():
    frame = [[0.2, 0.77, 0.03, 0.03, "19"], [0.24, 0.77, 0.08, 0.03, "ALVAREZ"]]
    assert banner.scorer([frame, frame, frame], 19) is None   # a shirt number beside a name


def test_never_a_sponsor():
    for at in GOALS:
        name = read(at)
        assert name is None or not any(s in name for s in SPONSORS), (at, name)


def test_minute_must_match():
    assert read(0, minute=50) is None
    assert read(0, minute=20) == "MBAPPE"  # Cyrillic lookalikes ("МВAPРЕ") read as Latin


def test_one_frame_is_not_enough():
    frame = [[0.54, 0.80, 0.03, 0.03, "20'"], [0.575, 0.80, 0.07, 0.03, "MBAPPE"]]
    assert banner.scorer([frame], 20) is None
    assert banner.scorer([frame, frame], 20) == "MBAPPE"


def box(x, y, text, w=0.08, h=0.03):
    return [x, y, w, h, text]


def test_closest_minute_wins():
    frame = [box(0.2, 0.85, "ALVAREZ 8'"), box(0.2, 0.89, "HAALAND 9'")]
    assert banner.scorer([frame] * 3, 9) == "HAALAND"


def test_old_scorer_line_is_not_this_goal():
    frame = [box(0.2, 0.85, "SAKA 7'")]   # the previous goal's line under the score, still showing
    assert banner.scorer([frame] * 3, 9) is None


def test_apostrophe_less_needs_a_stacked_name():
    beside = [box(0.2, 0.5, "Gol 8"), box(0.29, 0.5, "PRIME VIDEO", w=0.12)]
    assert banner.scorer([beside] * 3, 8) is None
    stacked = [box(0.2, 0.77, "Goal 8", w=0.04, h=0.023), box(0.18, 0.806, "Julián", w=0.04, h=0.025),
               box(0.18, 0.827, "Alvarez", w=0.1, h=0.043)]
    assert banner.scorer([stacked] * 3, 8) == "ALVAREZ"


def test_stops_reading_once_sure():
    good = [box(0.54, 0.80, "20'", w=0.03), box(0.575, 0.80, "MBAPPE", w=0.07)]

    def frames():
        for _ in range(3):
            yield good
        raise AssertionError("read past three agreeing frames")

    assert banner.scorer(frames(), 20) == "MBAPPE"


FC26 = json.loads((Path(__file__).parent / "data" / "fc26_goal_card.json").read_text())["goals"]


def test_fc26_goal_card():
    """FC 26 shows a card after a goal: shots and goals in numbers, the name under the photo, no minute."""
    for g in FC26:
        assert banner.scorer(g["frames"], g["minute"]) == g["scorer"], (g["goal"], banner.scorer(g["frames"], g["minute"]))


def test_a_red_card_is_not_a_scorer():
    """The red-card card has a minute ("67'") with "RED" and "CARD" below it: never a goal's scorer."""
    red = next(g for g in FC26 if g["goal"] == 12)
    assert banner.scorer(red["frames"], 67) is None


if __name__ == "__main__":
    test_reads_mbappe()
    test_reads_premier_league_layout()
    test_reads_the_agents_buffer()
    test_a_bare_number_is_not_a_minute()
    test_never_a_sponsor()
    test_minute_must_match()
    test_one_frame_is_not_enough()
    test_closest_minute_wins()
    test_old_scorer_line_is_not_this_goal()
    test_apostrophe_less_needs_a_stacked_name()
    test_stops_reading_once_sure()
    test_fc26_goal_card()
    test_a_red_card_is_not_a_scorer()
    print("  not asserted: 25' ->", read(209.4), "| 87' ->", read(753.8))
    print("OK - banner")
