"""Controller colours: each friend's controller has a colour (a marker above the footballer they control).

A goal can carry the colour of whoever scored it; each match links colours to people (Blue = Kuba). A linked
colour names the scorer, unless someone picked the scorer by hand (`events.player_source` is "" for typed or
picked names, "color" for names filled in from a link).
"""
import json

PALETTE = ("red", "blue", "violet", "yellow")
OWN_GOAL = "own goal"


def check_links(links: dict[str, str]) -> dict[str, str]:
    """The links as stored: names stripped, empty ones dropped. ValueError for an unknown colour or one person
    with two colours."""
    out, seen = {}, set()
    for colour, person in (links or {}).items():
        if colour not in PALETTE:
            raise ValueError(f"Unknown colour: {colour}")
        name = (person or "").strip()
        if not name:
            continue
        if name.lower() in seen:
            raise ValueError("Each person gets one colour.")
        seen.add(name.lower())
        out[colour] = name
    return {c: out[c] for c in PALETTE if c in out}


def is_set(match) -> bool:
    """Links were set for this match (possibly to none); otherwise the pre-filled ones apply."""
    return bool(match["colours"])


def stored(match) -> dict[str, str]:
    """A match's links ({} when none were set)."""
    try:
        return json.loads(match["colours"] or "{}")
    except (ValueError, TypeError):
        return {}


def _players(conn, team_id) -> set[str]:
    t = conn.execute("SELECT player1, player2 FROM teams WHERE id=?", (team_id,)).fetchone()
    return {p.strip().lower() for p in (t["player1"], t["player2"]) if p and p.strip()} if t else set()


def fill_scorers(conn, match_id: int) -> int:
    """Name the goals and red cards of a match from its links: one with a colour and no hand-picked scorer gets the linked
    person (or "own goal" when that person plays for the other pair); an unlinked colour clears a name it had
    filled in. Returns how many goals changed."""
    m = conn.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if not m:
        return 0
    links = stored(m) if is_set(m) else suggest(conn, m)   # not set yet: pre-filled from the pairs' last match
    sides = {"home": _players(conn, m["home_id"]), "away": _players(conn, m["away_id"])}
    changed = 0
    rows = conn.execute("SELECT * FROM events WHERE match_id=? AND type IN ('goal', 'red') AND (color<>'' OR player_source='color')",
                        (match_id,)).fetchall()
    for e in rows:
        if e["player_source"] != "color" and e["player"]:
            continue  # picked by hand
        person = links.get(e["color"]) if e["color"] else None
        if not person:
            new = ("", "") if e["player_source"] == "color" else (e["player"], e["player_source"])
        else:
            other = "away" if e["side"] == "home" else "home"
            own = person.lower() in sides[other] and person.lower() not in sides[e["side"]]
            new = (OWN_GOAL if own else person, "color") if e["type"] == "goal" or not own else ("", "")
        if new != (e["player"], e["player_source"]):
            conn.execute("UPDATE events SET player=?, player_source=? WHERE id=?", (*new, e["id"]))
            changed += 1
    return changed


def side_colours(conn, match, side: str) -> set[str]:
    """The colours linked to the players of one side in a match (pre-filled links count): what a goal for that
    side can be credited to without becoming an own goal."""
    links = stored(match) if is_set(match) else suggest(conn, match)
    mine = _players(conn, match[f"{side}_id"])
    theirs = _players(conn, match[f"{'away' if side == 'home' else 'home'}_id"])
    return {c for c, person in links.items() if person.lower() in mine and person.lower() not in theirs}


def suggest(conn, match) -> dict[str, str]:
    """Links for a match that has none yet: each pair's colours from that pair's last match with links (only its
    own players). A colour the home pair already uses is left out for the away pair."""
    out = {}
    for side in ("home", "away"):
        tid = match[f"{side}_id"]
        if not tid:
            continue
        mine = _players(conn, tid)
        last = conn.execute(
            "SELECT colours FROM matches WHERE id<>? AND colours NOT IN ('', '{}') AND (home_id=? OR away_id=?) "
            "ORDER BY COALESCE(started_at, 0) DESC, id DESC LIMIT 1", (match["id"], tid, tid)).fetchone()
        if not last:
            continue
        for colour, person in stored(last).items():
            if person.lower() in mine and colour not in out:
                out[colour] = person
    return {c: out[c] for c in PALETTE if c in out}
