"""Undo for a confirmed result. Run: python -m tests.test_undo"""
import asyncio
import os
import tempfile

os.environ["FIFA_HQ_DATA"] = tempfile.mkdtemp()

from fastapi import HTTPException  # noqa: E402

from app import main  # noqa: E402


def run(c):
    return asyncio.run(c)


def test_unconfirm_result():
    for p in "ABCD":
        run(main.api_add_team(main.TeamIn(name=f"Pair {p}", player1=f"{p}1", player2=f"{p}2")))
    run(main.api_generate(main.GenerateIn(format={"type": "knockout"}, shuffle=False)))
    st = main.build_state()
    sf = [m for m in st["matches"] if m["status"] == "scheduled" and m["home"]["team"]][:2]
    final = next(m for m in st["matches"] if m["label"] == "Final")
    run(main.api_result(sf[0]["id"], main.ResultIn(home_goals=2, away_goals=0)))
    assert main.conn.execute("SELECT home_id FROM matches WHERE id=?", (final["id"],)).fetchone()[0]

    run(main.api_unconfirm(sf[0]["id"]))
    m = main.conn.execute("SELECT * FROM matches WHERE id=?", (sf[0]["id"],)).fetchone()
    assert m["status"] == "finished" and (m["home_goals"], m["away_goals"]) == (2, 0)
    assert main.conn.execute("SELECT home_id FROM matches WHERE id=?", (final["id"],)).fetchone()[0] is None
    assert {e["status"] for e in main.conn.execute("SELECT status FROM events WHERE match_id=?", (sf[0]["id"],))} <= {"provisional"}

    # once the match it feeds has started, the result can't be taken back
    run(main.api_result(sf[0]["id"], main.ResultIn(home_goals=2, away_goals=0)))
    run(main.api_result(sf[1]["id"], main.ResultIn(home_goals=1, away_goals=0)))
    run(main.api_start(final["id"], main.StartIn()))
    try:
        run(main.api_unconfirm(sf[0]["id"]))
        raise AssertionError("expected a refusal")
    except HTTPException as e:
        assert e.status_code == 409 and "already started" in e.detail


if __name__ == "__main__":
    test_unconfirm_result()
    print("OK - undo")
