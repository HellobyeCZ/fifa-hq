"""The general score reader: any league's display, two stacked rows or one row. Run: python -m tests.test_scorebug

Fixtures are real macOS Vision output from _testFootage (crop 0.30 x 0.18 of the picture, 760 x 256 px):
FIRST is the normal read, SECOND the read of the inverted picture (with the league logo blanked for one-row styles).
"""
from capture.scorebug import ScoreReader

FIRST = {"laliga@125": [[0.155, 0.593, 0.119, 0.149, "02:04"], [0.289, 0.344, 0.076, 0.133, "BAR"], [0.287, 0.609, 0.082, 0.117, "RMA"], [0.403, 0.32, 0.039, 0.164, "0"], [0.403, 0.578, 0.039, 0.164, "0"]], "laliga@405": [[0.158, 0.601, 0.113, 0.142, "31:01"], [0.411, 0.336, 0.026, 0.125, "1"]], "laliga@690": [[0.155, 0.598, 0.119, 0.147, "61:36"], [0.405, 0.32, 0.037, 0.172, "2"], [0.405, 0.531, 0.037, 0.203, "2"]], "pl@150": [[0.0, 0.422, 0.184, 0.102, "OPLD'S OF"], [0.208, 0.469, 0.129, 0.156, "MCI"], [0.353, 0.336, 0.274, 0.336, "=030."], [0.434, 0.664, 0.121, 0.134, "03:48"], [0.639, 0.334, 0.339, 0.13, "THE WORLO'S GAME"], [0.671, 0.469, 0.134, 0.156, "ARS"]], "pl@400": [[0.211, 0.469, 0.129, 0.156, "MCI"], [0.453, 0.422, 0.187, 0.227, "KEOF"], [0.437, 0.664, 0.116, 0.133, "20:30"], [0.634, 0.176, 0.143, 0.156, "риmя"], [0.671, 0.469, 0.134, 0.156, "ARS"]], "pl@780": [[0.211, 0.477, 0.142, 0.141, "MCI"], [0.358, 0.406, 0.282, 0.234, ":2615"], [0.437, 0.664, 0.118, 0.125, "46:35"], [0.671, 0.469, 0.132, 0.156, "ARS"]], "pl@1300": [[0.132, 0.0, 0.839, 0.164, "MANCITY.COM/MEMBERSHIPS"], [0.211, 0.469, 0.124, 0.156, "MCI"], [0.671, 0.465, 0.135, 0.163, "ARS"], [0.434, 0.663, 0.121, 0.136, "78:18"]], "pl@1430": [], "friendly@300": [[0.192, 0.056, 0.148, 0.115, "FRENDLY"], [0.192, 0.266, 0.121, 0.125, "18:00"], [0.439, 0.266, 0.092, 0.125, "MCI"], [0.439, 0.477, 0.079, 0.117, "MIL"]], "friendly@700": [[0.192, 0.058, 0.148, 0.103, "FRENDLY"], [0.195, 0.266, 0.118, 0.125, "53:37"], [0.439, 0.266, 0.089, 0.125, "MCI"], [0.439, 0.477, 0.079, 0.117, "MIL"], [0.568, 0.281, 0.026, 0.102, "1"], [0.566, 0.469, 0.034, 0.117, "2"]], "friendly@120": [[0.0, 0.37, 0.18, 0.14, "FYTHEN"], [0.192, 0.266, 0.121, 0.13, "00:54"], [0.439, 0.266, 0.092, 0.12, "MCI"], [0.439, 0.477, 0.079, 0.12, "MIL"], [0.67, 0.3, 0.3, 0.13, "NISSAN"]]}
SECOND = {"pl@400": [[0.211, 0.461, 0.126, 0.164, "MCI"], [0.411, 0.445, 0.045, 0.18, "1"], [0.537, 0.422, 0.103, 0.219, "0F"], [0.634, 0.185, 0.182, 0.145, "pumAs"], [0.663, 0.477, 0.139, 0.148, "ARS"]], "pl@780": [[0.213, 0.469, 0.121, 0.156, "MCI"], [0.408, 0.43, 0.053, 0.203, "2"], [0.471, 0.812, 0.068, 0.117, "+4*"], [0.671, 0.477, 0.132, 0.148, "ARS"]], "pl@1300": [[0.132, 0.016, 0.839, 0.148, "MANCITY.COM/MEMBERSHIPS"], [0.211, 0.469, 0.124, 0.156, "MCI"], [0.408, 0.422, 0.053, 0.211, "3"], [0.537, 0.422, 0.1, 0.227, "3="], [0.666, 0.469, 0.139, 0.156, "ARS"]], "friendly@300": [[0.192, 0.059, 0.148, 0.1, "FRENDY"], [0.192, 0.261, 0.122, 0.135, "18:00"], [0.437, 0.258, 0.095, 0.133, "MCI"], [0.437, 0.477, 0.082, 0.117, "MIL"], [0.571, 0.484, 0.021, 0.102, "1"]], "friendly@120": [[-0.0, 0.367, 0.174, 0.134, "FYTHEI"], [0.192, 0.062, 0.147, 0.102, "FRENDLY"], [0.192, 0.266, 0.132, 0.125, "00:54"], [0.426, 0.258, 0.103, 0.125, "MCI"], [0.434, 0.477, 0.084, 0.117, "MIL"], [0.566, 0.477, 0.032, 0.109, "0"], [0.674, 0.32, 0.324, 0.141, "NISSAN"]]}


def read(key, reader=None, second=True):
    reader = reader or ScoreReader()
    return reader.read(FIRST[key], SECOND.get(key) if second else None), reader


def test_stacked_league_style():
    r, rd = read("laliga@125")
    assert (r.clock, r.home, r.away, r.home_code, r.away_code) == ("02:04", 0, 0, "BAR", "RMA")
    assert rd.layout.kind == "stacked"
    r, _ = read("laliga@690")  # crests instead of codes: two stacked digits still say top = home
    assert (r.home, r.away) == (2, 2)


def test_one_row_premier_league_style():
    r, rd = read("pl@400")
    assert (r.clock, r.home_code, r.away_code) == ("20:30", "MCI", "ARS")
    assert rd.layout.kind == "row"
    assert (r.home, r.away) == (1, 0)          # from the second pass: "1" and "0F" either side of the logo
    r, _ = read("pl@1300")
    assert (r.home, r.away) == (3, 3)
    r, _ = read("pl@780")
    assert (r.home, r.away) == (2, None)       # away unread: the tracker fills it from the known score
    r, _ = read("pl@400", second=False)
    assert (r.home, r.away) == (None, None)    # the first pass alone reads the logo into the scores ("KEOF")


def test_where_to_blank_the_logo():
    _, rd = read("pl@400", second=False)
    x0, y0, x1, y1 = rd.logo_area()
    assert 0.44 < x0 < 0.48 and 0.52 < x1 < 0.56, (x0, x1)   # the middle of the gap between MCI and ARS
    _, rd = read("laliga@125", second=False)
    assert rd.logo_area() is None              # stacked styles have no logo between the scores


def test_friendly_zeros_from_the_inverted_read():
    r, _ = read("friendly@120")
    assert (r.home, r.away, r.home_code, r.away_code) == (None, 0, "MCI", "MIL")
    r, _ = read("friendly@700", second=False)
    assert (r.home, r.away) == (1, 2)


def test_layout_memory_places_a_lone_digit():
    rd = ScoreReader()
    rd.read(FIRST["laliga@125"])               # learns where the home and away scores sit
    r = rd.read(FIRST["laliga@405"])           # only one "1" read and no codes (crests on screen)
    assert (r.home, r.away) == (1, None)
    r = ScoreReader().read(FIRST["laliga@405"])
    assert (r.home, r.away) == (None, None)    # without memory a lone digit can't be placed


def test_nothing_on_screen():
    r, _ = read("pl@1430")
    assert not r.visible and (r.home, r.away) == (None, None)


def test_ads_are_not_codes():
    r, _ = read("pl@150", second=False)
    assert (r.home_code, r.away_code) == ("MCI", "ARS")    # not "THE WORLO'S GAME" or the ad behind


def test_memory_at_level_scores():
    """At 0-0 both scores are the same digit: the memory must still keep top = home, so a lone digit later
    (crests instead of codes) lands on the right side."""
    rd = ScoreReader()
    top, bottom = [0.403, 0.32, 0.039, 0.164, "0"], [0.403, 0.578, 0.039, 0.164, "0"]
    codes = [[0.289, 0.344, 0.076, 0.11, "BAR"], [0.287, 0.609, 0.082, 0.11, "RMA"]]
    for order in ((bottom, top), (top, bottom), (bottom, top)):  # the order Vision returns them varies
        rd.read([[0.155, 0.593, 0.119, 0.133, "19:13"]] + codes + list(order))
    r = rd.read([[0.155, 0.593, 0.119, 0.133, "20:40"], [0.405, 0.578, 0.037, 0.164, "1"]])
    assert (r.home, r.away) == (None, 1)


# Ligue 1 display with full names instead of codes ("PARIS SG 1 [logo] 1 PARIS SG"), from the 2v2 final
# (_testFootage, 1280x720), crop 0.44 x 0.18, 760 x 256 px: the normal read merges score + logo + score ("101"),
# the inverted read separates them.
LIGUE1 = {
    "first@160": [[0.131, 0.42, 0.119, 0.16, "18:39"], [0.331, 0.429, 0.129, 0.127, "PARIS SG"], [0.655, 0.422, 0.037, 0.141, "0"], [0.752, 0.423, 0.128, 0.139, "PARIS SG"]],
    "second@160": [[0.132, 0.421, 0.119, 0.165, "18:39"], [0.331, 0.429, 0.127, 0.127, "PARIS SG"], [0.521, 0.43, 0.032, 0.125, "0"], [0.658, 0.43, 0.034, 0.125, "0"], [0.752, 0.428, 0.127, 0.129, "PARIS SG"]],
    "first@212": [[0.132, 0.422, 0.119, 0.157, "24:17"], [0.331, 0.428, 0.127, 0.127, "PARIS SG"], [0.513, 0.352, 0.184, 0.281, "101"], [0.752, 0.427, 0.127, 0.13, "PARIS SG"]],
    "second@212": [[0.129, 0.42, 0.122, 0.16, "24:17"], [0.331, 0.428, 0.127, 0.128, "PARIS SG"], [0.521, 0.422, 0.037, 0.141, "1"], [0.658, 0.422, 0.034, 0.141, "1"], [0.75, 0.427, 0.13, 0.13, "PARIS SG"]],
    "first@1086": [[0.118, 0.421, 0.145, 0.158, "111:16"], [0.331, 0.428, 0.127, 0.128, "PARIS SG"], [0.511, 0.344, 0.187, 0.289, "2 0 5"], [0.752, 0.428, 0.127, 0.128, "PARIS SG"]],
    "second@1086": [[0.118, 0.421, 0.145, 0.166, "111:16"], [0.331, 0.429, 0.127, 0.127, "PARIS SG"], [0.511, 0.367, 0.139, 0.242, "2 0"], [0.658, 0.43, 0.034, 0.141, "5"], [0.75, 0.427, 0.13, 0.131, "PARIS SG"]],
    "ads@757": [[0.0, 0.398, 0.271, 0.125, "ATAR AIRWEYS"], [0.267, 0.383, 0.654, 0.185, "OATASSAIRWAYS OATAR AIRWAYS"]],
}


def test_full_names_one_row():
    """Ligue 1 shows "PARIS SG" instead of a code: the names say one row, left = home."""
    rd = ScoreReader()
    r = rd.read(LIGUE1["first@212"], LIGUE1["second@212"])
    assert (r.clock, r.home_code, r.away_code) == ("24:17", "PARIS SG", "PARIS SG"), r
    assert rd.layout.kind == "row" and (r.home, r.away) == (1, 1), (r.home, r.away)
    r = rd.read(LIGUE1["first@160"], LIGUE1["second@160"])
    assert (r.home, r.away) == (0, 0)
    r = rd.read(LIGUE1["first@1086"], LIGUE1["second@1086"])
    assert r.clock == "111:16" and r.away == 5          # "2 0" (score + logo) stays unread: the tracker knows it


def test_ad_boards_are_not_full_names():
    r = ScoreReader().read(LIGUE1["ads@757"])
    assert (r.home_code, r.away_code) == (None, None) and not r.visible


TESTS = [test_full_names_one_row, test_ad_boards_are_not_full_names, test_memory_at_level_scores, test_stacked_league_style, test_one_row_premier_league_style, test_where_to_blank_the_logo,
         test_friendly_zeros_from_the_inverted_read, test_layout_memory_places_a_lone_digit, test_nothing_on_screen,
         test_ads_are_not_codes]

if __name__ == "__main__":
    for t in TESTS:
        t()
    print(f"OK - scorebug ({len(TESTS)} tests)")
