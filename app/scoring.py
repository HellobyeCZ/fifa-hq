"""Scorer and red-card tally: name who scored and who was sent off after a match, the way the old
spreadsheets counted it. Never changes the score."""
import time

from . import engine

OWN_GOAL = "own goal"


class Conflict(engine.TournamentError):
    """The match's events disagree with its score in a way the tally won't fix on its own."""


def _name(player: str) -> str:
    p = player.strip()
    return OWN_GOAL if p.lower() == OWN_GOAL else p


def _slots(counts: dict[str, int]) -> list[str]:
    out = []
    for player, n in counts.items():
        if n > 0 and _name(player):
            out += [_name(player)] * n
    return out


def ensure_goal_events(conn, match_id: int) -> int:
    """Add unnamed goal events (no minute) until each side has one per goal, so every goal can get a scorer.
    Never removes events and never changes the score. Returns how many were added."""
    m = conn.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if not m:
        return 0
    status = "confirmed" if m["status"] == "confirmed" else "provisional"
    added = 0
    for side in ("home", "away"):
        have = conn.execute("SELECT COUNT(*) FROM events WHERE match_id=? AND side=? AND type='goal'",
                            (match_id, side)).fetchone()[0]
        for _ in range(m[f"{side}_goals"] - have):
            conn.execute("INSERT INTO events(match_id, type, side, player, minute, status, source, created_at) "
                         "VALUES (?, 'goal', ?, '', NULL, ?, 'manual', ?)", (match_id, side, status, time.time()))
            added += 1
    return added


def apply_tally(conn, match_id: int, goals: dict[str, dict[str, int]] | None, reds: dict[str, dict[str, int]]) -> None:
    """Set scorers (goals, optional) and red cards per player. goals=None leaves goal events alone."""
    m = conn.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if not m:
        raise engine.TournamentError("Match not found")
    if m["status"] not in ("live", "finished", "confirmed"):
        raise engine.TournamentError("Scorers can only be set for a match that has started.")
    status = "confirmed" if m["status"] == "confirmed" else "provisional"
    now = time.time()

    plans = {}
    for side in (("home", "away") if goals is not None else ()):
        want = _slots(goals.get(side, {}))
        n = m[f"{side}_goals"]
        events = conn.execute("SELECT * FROM events WHERE match_id=? AND side=? AND type='goal' "
                              "ORDER BY created_at, id", (match_id, side)).fetchall()
        if len(events) > n:
            raise Conflict("This match has more goal events than goals. Delete the extra goals first.")
        if len(want) != n:
            team = conn.execute("SELECT name FROM teams WHERE id=?", (m[f"{side}_id"],)).fetchone()
            raise engine.TournamentError(f"{team['name'] if team else side} scored {n}. The scorers add up to {len(want)}.")
        plans[side] = (want, events)

    with engine.tx(conn):
        for side, (want, events) in plans.items():
            left = list(want)
            todo = []
            for e in events:  # 1. keep goals already credited to a player in the tally
                if e["player"] and e["player"] in left:
                    left.remove(e["player"])
                else:
                    todo.append(e)
            todo.sort(key=lambda e: (e["player"] != "", e["created_at"], e["id"]))  # 2. unnamed first, then the rest
            for e in todo:
                conn.execute("UPDATE events SET player=?, player_source='' WHERE id=?", (left.pop(0), e["id"]))
            for player in left:  # 3. goals the events don't cover (result typed in afterwards)
                conn.execute("INSERT INTO events(match_id, type, side, player, minute, status, source, created_at) "
                             "VALUES (?, 'goal', ?, ?, NULL, ?, 'manual', ?)", (match_id, side, player, status, now))

        for side, counts in reds.items():
            if side not in ("home", "away"):
                continue
            for player, n in counts.items():
                player = player.strip()
                if not player:
                    continue
                have = conn.execute("SELECT id FROM events WHERE match_id=? AND side=? AND type='red' AND player=? "
                                    "ORDER BY created_at DESC, id DESC", (match_id, side, player)).fetchall()
                for e in have[:max(len(have) - n, 0)]:
                    conn.execute("DELETE FROM events WHERE id=?", (e["id"],))
                for _ in range(n - len(have)):
                    conn.execute("INSERT INTO events(match_id, type, side, player, minute, status, source, created_at) "
                                 "VALUES (?, 'red', ?, ?, NULL, ?, 'manual', ?)", (match_id, side, player, status, now))
