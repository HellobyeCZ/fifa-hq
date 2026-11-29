"""Spreadsheet importer, checked against the nine Andel files. Run: python -m tests.test_importer"""
from pathlib import Path

from app import archive, db, importer

FILES = sorted(Path.home().glob("Downloads/2*_ANDEL_TOURNAMENT.xlsx"))
KEYS = ["202306", "202308", "202312", "202404", "202408", "202412", "202505", "202508", "202604"]
_cache = {}


def parsed(key):
    if key not in _cache:
        _cache[key] = importer.parse(next(f for f in FILES if f.name.startswith(key)))
    return _cache[key]


def match(p, a, b):
    return next(m for m in p.data["matches"] if {m["home"], m["away"]} == {a, b})


def test_all_nine_pass_hard_checks():
    assert [f.name[:6] for f in FILES] == KEYS
    for key in KEYS:
        p = parsed(key)
        assert p.errors == [], (key, p.errors)
        assert p.key == key
        assert p.data["placings"][0]["team"] == importer.EXPECTED_FINALS[key][0], key


def test_202604_et():
    p = parsed("202604")
    ben = [m for m in p.data["matches"] if "Ben&Kristian" in (m["home"], m["away"]) and m["decided"]]
    assert sorted(m["decided"] for m in ben) == ["et", "et", "pens"]
    assert next(t for t in p.data["teams"] if t["name"] == "Ben&Kristian")["adjust"] == -1
    rounds = [r["name"] for s in p.data["stages"] if s["kind"] == "bracket" for r in s["rounds"]]
    assert "5th place" not in rounds and rounds[-2:] == ["Final", "3rd place"], rounds


def test_202308_byes():
    p = parsed("202308")
    br = next(s for s in p.data["stages"] if s["kind"] == "bracket")
    by = {r["name"]: [p.data["matches"][i] for i in r["matches"]] for r in br["rounds"]}
    semis = {t for m in by["Semi-finals"] for t in (m["home"], m["away"])}
    assert {"Sebastian&Jakub2", "Jakub1&Julian"} <= semis
    qf = {t for m in by["Quarter-finals"] for t in (m["home"], m["away"])}
    assert not {"Sebastian&Jakub2", "Jakub1&Julian"} & qf
    fifth = by["5th place"][0]
    assert {fifth["home"]: fifth["hg"], fifth["away"]: fifth["ag"]} == {"Salih&Alex": 3, "Marco&Akshay": 4}
    assert [x["team"] for x in p.data["placings"] if x["pos"] == 5] == ["Marco&Akshay"]


def test_names():
    assert "Jakub2" in parsed("202508").data["scorers"] and "Jakub 2" not in parsed("202508").data["scorers"]
    marco = next(t for t in parsed("202508").data["teams"] if t["name"] == "Marco1&Ben")
    assert marco["players"] == ["Marco", "Ben"]
    assert "Jakub" not in parsed("202505").data["scorers"] and "Jakub2" in parsed("202505").data["scorers"]
    jj = next(t for t in parsed("202312").data["teams"] if t["name"] == "Jakub&Jakub")
    assert jj["players"] == ["Jakub1", "Jakub2"]
    assert parsed("202412").data["scorers"].get("own goal") == 1
    assert all(r["player"] != "own goal" for r in parsed("202412").players)


def test_unrecorded():
    for key in ("202306", "202408"):
        p = parsed(key)
        assert p.data["scorers_recorded"] is False and all(r["goals"] is None for r in p.players), key
    assert parsed("202308").data["reds_recorded"] is False
    assert parsed("202312").data["reds_recorded"] is True


def test_tables_and_et():
    p = parsed("202306")
    m = match(p, "Marcos&Jakub2", "Tadeas&Sebastian")
    assert m["decided"] == "et" and m["note"] == "draw"
    table = p.data["stages"][0]["groups"][0]["table"]
    assert [r["team"] for r in table] == ["Marco&Richard", "Marcos&Jakub2", "Tadeas&Sebastian", "Akshay&Kristian"]
    assert [r["pts"] for r in table] == [9, 5, 4, 0]
    assert table[1]["adjust"] == -1 and table[2]["adjust"] == 1


def test_import_is_idempotent():
    conn = db.connect(":memory:")
    counts = []
    for _ in range(2):
        for key in KEYS:
            importer.save(conn, parsed(key))
        counts.append(conn.execute("SELECT COUNT(*) FROM archive_players").fetchone()[0])
    assert conn.execute("SELECT COUNT(*) FROM archive_tournaments").fetchone()[0] == 9
    assert counts[0] == counts[1] > 0
    rows = {r["key"]: r for r in archive.list_all(conn)}
    for key, (champ, runner, cg, rg) in importer.EXPECTED_FINALS.items():
        assert (rows[key]["champion"], rows[key]["runner_up"], rows[key]["final_score"]) == (champ, runner, f"{cg}–{rg}")


def test_structure_checks():
    names = {"A", "B", "C", "D"}
    g = lambda *rows: [{"team": t, "pts": pts, "gd": gd, "gf": gf} for t, pts, gd, gf in rows]
    ok = [g(("A", 6, 3, 5), ("B", 3, 0, 4)), g(("C", 4, 1, 3), ("D", 1, -1, 2))]
    fx = [{"home": "A", "away": "B"}, {"home": "C", "away": "D"}]
    assert importer.check_tables(names, ok, fx) == []
    assert any("missing" in e for e in importer.check_tables(names, [ok[0]], fx))                  # dropped group
    assert any("twice" in e for e in importer.check_tables(names, [ok[0], ok[0] + ok[1]], fx))
    assert any("order" in e for e in importer.check_tables(names, [list(reversed(ok[0])), ok[1]], fx))
    assert any("different groups" in e for e in importer.check_tables(names, ok, fx + [{"home": "A", "away": "C"}]))
    # bracket: a later-round team that didn't win the previous round must be a group winner with no earlier tie
    t = lambda h, a, hg, ag: {"home": h, "away": a, "hg": hg, "ag": ag}
    rounds = [[t("B", "C", 2, 1)], [t("A", "B", 3, 0)]]          # A: bye as group winner
    assert importer.check_entrants(rounds, ok) == []
    assert any("D" in e for e in importer.check_entrants([[t("B", "C", 2, 1)], [t("D", "B", 3, 0)]], ok))
    assert any("C" in e for e in importer.check_entrants([[t("B", "C", 2, 1)], [t("C", "A", 3, 0)]], ok))


TESTS = [test_structure_checks, test_all_nine_pass_hard_checks, test_202604_et, test_202308_byes, test_names, test_unrecorded,
         test_tables_and_et, test_import_is_idempotent]

if __name__ == "__main__":
    if len(FILES) != 9:
        print(f"SKIP - importer: expected the nine spreadsheets in ~/Downloads, found {len(FILES)}")
    else:
        for t in TESTS:
            t()
        print("OK - importer")
