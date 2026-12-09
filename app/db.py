"""SQLite storage. One file (data/fifa.db) - copy it to back up the tournament."""
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS teams (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  short TEXT NOT NULL,
  player1 TEXT NOT NULL DEFAULT '',
  player2 TEXT NOT NULL DEFAULT '',
  color TEXT NOT NULL DEFAULT '#2f80ed'
);
CREATE TABLE IF NOT EXISTS stages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  idx INTEGER NOT NULL,
  kind TEXT NOT NULL,            -- league | groups | knockout
  name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stage_teams (
  stage_id INTEGER NOT NULL,
  team_id INTEGER NOT NULL,
  grp TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (stage_id, team_id)
);
CREATE TABLE IF NOT EXISTS matches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  stage_id INTEGER NOT NULL,
  seq INTEGER NOT NULL,          -- play order
  grp TEXT NOT NULL DEFAULT '',
  round INTEGER NOT NULL DEFAULT 1,
  slot INTEGER NOT NULL DEFAULT 0,
  label TEXT NOT NULL DEFAULT '',
  short_label TEXT NOT NULL DEFAULT '',
  home_id INTEGER,
  away_id INTEGER,
  home_src TEXT,                 -- where the team comes from: S<stage>:<grp>:<pos>, W<match>, BYE
  away_src TEXT,
  home_club TEXT NOT NULL DEFAULT '',
  away_club TEXT NOT NULL DEFAULT '',
  home_goals INTEGER NOT NULL DEFAULT 0,
  away_goals INTEGER NOT NULL DEFAULT 0,
  pen_home INTEGER,
  pen_away INTEGER,
  status TEXT NOT NULL DEFAULT 'scheduled',  -- scheduled | live | finished | confirmed | bye
  clock TEXT NOT NULL DEFAULT '',
  started_at REAL,
  ended_at REAL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  match_id INTEGER NOT NULL,
  type TEXT NOT NULL,            -- goal | yellow | red
  side TEXT NOT NULL,            -- home | away
  player TEXT NOT NULL DEFAULT '',
  minute INTEGER,
  status TEXT NOT NULL DEFAULT 'provisional',  -- provisional | confirmed
  source TEXT NOT NULL DEFAULT 'manual',       -- manual | auto
  clip TEXT,                     -- file name in data/clips, filled in by the capture agent
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS votes (
  voter TEXT PRIMARY KEY,
  event_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS archive_tournaments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT NOT NULL UNIQUE,        -- "202306" for imports; "YYYYMM" (+"-2", "-3" if taken) for live
  name TEXT NOT NULL,
  held TEXT NOT NULL,              -- "2023-06"
  source TEXT NOT NULL,            -- import | live
  champion TEXT NOT NULL DEFAULT '',
  runner_up TEXT NOT NULL DEFAULT '',
  final_score TEXT NOT NULL DEFAULT '',
  pairs INTEGER NOT NULL DEFAULT 0,
  data TEXT NOT NULL,              -- JSON snapshot
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS archive_players (
  tournament_id INTEGER NOT NULL,
  player TEXT NOT NULL,            -- canonical name
  team TEXT NOT NULL,
  partner TEXT NOT NULL DEFAULT '',
  finish INTEGER,                  -- 1 champion, 2 runner-up, 3 third ...; NULL if not placed
  played INTEGER NOT NULL DEFAULT 0,
  won INTEGER NOT NULL DEFAULT 0,
  drawn INTEGER NOT NULL DEFAULT 0,
  lost INTEGER NOT NULL DEFAULT 0,
  goals INTEGER,                   -- NULL = not recorded that night
  reds INTEGER,                    -- NULL = not recorded that night
  PRIMARY KEY (tournament_id, player)
);
"""

# Columns added after the first release: (table, column, definition). Applied in place on old databases.
MIGRATIONS = [
    ("matches", "note", "TEXT NOT NULL DEFAULT ''"),
    ("matches", "decided", "TEXT"),          # NULL | 'et' (extra time / golden goal) | 'pens'
    ("teams", "club", "TEXT NOT NULL DEFAULT ''"),  # the EA FC club the pair plays as all tournament
    ("teams", "code", "TEXT NOT NULL DEFAULT ''"),  # the club's 3-letter code in the game's score display (MCI)
    ("matches", "console", "INTEGER"),              # PS4 1 or 2, planned when fixtures are created
    ("events", "color", "TEXT NOT NULL DEFAULT ''"),          # controller colour of the scorer (app/colours.py)
    ("events", "footballer", "TEXT NOT NULL DEFAULT ''"),     # the in-game player who scored ("MBAPPE")
    ("events", "player_source", "TEXT NOT NULL DEFAULT ''"),  # '' typed or picked, 'color' filled from a link
    ("events", "color_source", "TEXT NOT NULL DEFAULT ''"),   # '' tapped by hand, 'auto' the capture agent's guess
    ("matches", "colours", "TEXT NOT NULL DEFAULT ''"),       # JSON {"blue": "Kuba"}: colour links for the match
]

SETTING_DEFAULTS = {
    "tournament_name": "FIFA HQ",
    "minutes_per_match": "15",
    "format": "",
    "group_draws": "extra_time",   # extra_time | draw
    "minutes_per_playoff": "20",   # knockout matches are usually played longer
    "break_minutes": "10",         # pause between the group stage and the playoffs
    "start_time": "",              # "17:30": when the first match is planned; empty = now
    "consoles": "1",               # PS4s playing at the same time (1 or 2)
    "archive_key": "",             # archive row the live tournament was saved to
    "results_by": "hand",          # hand | card: entered by hand, or with the capture card (its parts shown)
}


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.executescript(SCHEMA)
    _migrate(conn)
    if not conn.execute("SELECT 1 FROM settings WHERE key='results_by'").fetchone():
        # a database that already had a tournament keeps the capture card's screens; a fresh one starts by hand
        had = conn.execute("SELECT 1 FROM teams LIMIT 1").fetchone() or conn.execute("SELECT 1 FROM matches LIMIT 1").fetchone()
        conn.execute("INSERT INTO settings(key, value) VALUES ('results_by', ?)", ("card" if had else "hand",))
    for k, v in SETTING_DEFAULTS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    return conn


def _migrate(conn) -> None:
    for table, column, ddl in MIGRATIONS:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def get_setting(conn, key: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else SETTING_DEFAULTS.get(key, "")


def set_setting(conn, key: str, value) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
