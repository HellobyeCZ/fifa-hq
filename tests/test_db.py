"""Schema, migration and archive safety. Run: python -m tests.test_db"""
import os
import sqlite3
import tempfile

from app import db, engine

OLD_MATCHES = """
CREATE TABLE matches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, stage_id INTEGER NOT NULL, seq INTEGER NOT NULL,
  grp TEXT NOT NULL DEFAULT '', round INTEGER NOT NULL DEFAULT 1, slot INTEGER NOT NULL DEFAULT 0,
  label TEXT NOT NULL DEFAULT '', short_label TEXT NOT NULL DEFAULT '', home_id INTEGER, away_id INTEGER,
  home_src TEXT, away_src TEXT, home_club TEXT NOT NULL DEFAULT '', away_club TEXT NOT NULL DEFAULT '',
  home_goals INTEGER NOT NULL DEFAULT 0, away_goals INTEGER NOT NULL DEFAULT 0, pen_home INTEGER, pen_away INTEGER,
  status TEXT NOT NULL DEFAULT 'scheduled', clock TEXT NOT NULL DEFAULT '', started_at REAL, ended_at REAL
);
"""


def cols(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_new_tables():
    conn = db.connect(":memory:")
    assert {"key", "held", "source", "data"} <= cols(conn, "archive_tournaments")
    assert {"tournament_id", "player", "goals", "reds", "finish"} <= cols(conn, "archive_players")
    assert {"note", "decided"} <= cols(conn, "matches")


def test_migration_keeps_rows():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        old = sqlite3.connect(path)
        old.executescript(OLD_MATCHES)
        old.execute("INSERT INTO matches(stage_id, seq, home_goals) VALUES (1, 1, 3)")
        old.commit()
        old.close()
        conn = db.connect(path)
        assert {"note", "decided"} <= cols(conn, "matches")
        row = conn.execute("SELECT * FROM matches").fetchone()
        assert row["home_goals"] == 3 and row["note"] == "" and row["decided"] is None
        conn.close()
        db.connect(path).close()  # second open is a no-op
    finally:
        for p in (path, path + "-wal", path + "-shm"):
            if os.path.exists(p):
                os.remove(p)


def test_clear_keeps_archive():
    conn = db.connect(":memory:")
    conn.execute("INSERT INTO archive_tournaments(key, name, held, source, data, created_at) "
                 "VALUES ('202306', 'x', '2023-06', 'import', '{}', 0)")
    conn.execute("INSERT INTO archive_players(tournament_id, player, team) VALUES (1, 'Kuba', 'Kuba&Petr')")
    db.set_setting(conn, "archive_key", "202306")
    engine.clear_tournament(conn)
    assert conn.execute("SELECT COUNT(*) FROM archive_tournaments").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM archive_players").fetchone()[0] == 1
    assert db.get_setting(conn, "archive_key") == ""


def test_settings_defaults():
    conn = db.connect(":memory:")
    assert db.get_setting(conn, "group_draws") == "extra_time"
    assert db.get_setting(conn, "archive_key") == ""


def test_results_by_defaults():
    """Entered by hand in a fresh data folder; with the capture card for a database that already had a tournament
    before the setting existed (its night keeps working as before)."""
    assert db.get_setting(db.connect(":memory:"), "results_by") == "hand"
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "old.db")
        conn = db.connect(path)
        conn.execute("DELETE FROM settings WHERE key='results_by'")      # as before the setting existed
        conn.execute("INSERT INTO teams(name, short) VALUES ('Kuba & Petr', 'K&P')")
        conn.close()
        assert db.get_setting(db.connect(path), "results_by") == "card"


if __name__ == "__main__":
    test_new_tables()
    test_migration_keeps_rows()
    test_clear_keeps_archive()
    test_settings_defaults()
    test_results_by_defaults()
    print("OK - db")
