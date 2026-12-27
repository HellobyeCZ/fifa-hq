"""FIFA HQ - local tournament server.

Run:  python -m app.main
Pages: /hq (control, PIN), /screen (big display), /highlights (clips + timeline)
"""
import asyncio
import json
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path

import qrcode
import qrcode.image.svg
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import archive, colours, config, db, engine, players, scoring, stats, videos

CFG = config.load()
conn = db.connect(config.DB_PATH)

TEAM_COLORS = archive.TEAM_COLORS


def fill_missing_codes() -> None:
    """Pairs created before club codes existed: guess the code from the club (codes already set are kept)."""
    for t in conn.execute("SELECT id, club FROM teams WHERE code='' AND club<>''").fetchall():
        conn.execute("UPDATE teams SET code=? WHERE id=?", (players.guess_code(t["club"]), t["id"]))


fill_missing_codes()


# ---------------------------------------------------------------- helpers

def lan_ips() -> list[str]:
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is sent; just picks the LAN interface
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    ips = sorted(ip for ip in ips if not ip.startswith("127."))
    return ips or ["127.0.0.1"]


class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()

    async def broadcast(self, msg: dict):
        data = json.dumps(msg)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


hub = Hub()


async def changed(extra: dict | None = None):
    if extra:
        await hub.broadcast(extra)
    await hub.broadcast({"type": "state"})


def require_pin(x_pin: str | None = Header(default=None)):
    if x_pin != CFG["pin"]:
        raise HTTPException(401, "Wrong PIN")


def tournament_exists() -> bool:
    return conn.execute("SELECT COUNT(*) FROM stages").fetchone()[0] > 0


def get_match(match_id: int):
    m = conn.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Match not found")
    return m


def is_knockout(m) -> bool:
    s = conn.execute("SELECT kind FROM stages WHERE id=?", (m["stage_id"],)).fetchone()
    return bool(s) and s["kind"] == "knockout"


def team_info(teams: dict, tid):
    t = teams.get(tid)
    if not t:
        return None
    return {"id": t["id"], "name": t["name"], "short": t["short"], "color": t["color"], "club": t["club"], "code": t["code"],
            "players": [p for p in (t["player1"], t["player2"]) if p]}


def event_json(e) -> dict:
    d = dict(e)
    d["clip_url"] = f"/clips/{e['clip']}" if e["clip"] else None
    return d


def _club(teams: dict, tid) -> str:
    t = teams.get(tid)
    return t["club"] if t else ""


def _projected(m, side, teams, proj):
    """A knockout slot still waiting for its group: the pair holding that position in the table right now."""
    if m[f"{side}_id"] or proj is None or m["status"] != "scheduled":
        return None
    return team_info(teams, engine.project_src(conn, m[f"{side}_src"], proj))


def _colour_links(m) -> dict:
    """The match's colour links; a match not played yet shows the ones pre-filled from the pairs' last match."""
    if colours.is_set(m):
        return {"colours": colours.stored(m), "colours_set": True}
    if m["home_id"] and m["away_id"] and m["status"] in ("scheduled", "live", "finished"):
        return {"colours": colours.suggest(conn, m), "colours_set": False}
    return {"colours": {}, "colours_set": False}


def match_json(m, teams, events_by_match, kinds, proj=None) -> dict:
    return {
        "id": m["id"], "stage_id": m["stage_id"], "knockout": kinds.get(m["stage_id"]) == "knockout",
        "seq": m["seq"], "grp": m["grp"], "round": m["round"], "slot": m["slot"],
        "label": m["label"], "short_label": m["short_label"], "status": m["status"], "clock": m["clock"],
        "home": {"team": team_info(teams, m["home_id"]), "club": m["home_club"] or _club(teams, m["home_id"]),
                 "label": engine.describe_src(conn, m["home_src"]), "src": m["home_src"], "projected": _projected(m, "home", teams, proj)},
        "away": {"team": team_info(teams, m["away_id"]), "club": m["away_club"] or _club(teams, m["away_id"]),
                 "label": engine.describe_src(conn, m["away_src"]), "src": m["away_src"], "projected": _projected(m, "away", teams, proj)},
        "home_goals": m["home_goals"], "away_goals": m["away_goals"],
        "pen_home": m["pen_home"], "pen_away": m["pen_away"], "decided": m["decided"], "note": m["note"],
        "winner": engine.winner_side(m), "started_at": m["started_at"], "ended_at": m["ended_at"],
        "console": m["console"],
        **_colour_links(m),
        "events": events_by_match.get(m["id"], []),
    }


PLACING_NAMES = {"P1": "5th-8th place", "P2": "5th-8th place", "7P": "7th place", "5P": "5th place", "3P": "3rd place"}


def build_state() -> dict:
    teams = {t["id"]: dict(t) for t in conn.execute("SELECT * FROM teams ORDER BY id")}
    stage_rows = conn.execute("SELECT * FROM stages ORDER BY idx").fetchall()
    kinds = {s["id"]: s["kind"] for s in stage_rows}
    events_by_match: dict[int, list] = {}
    for e in conn.execute("SELECT * FROM events ORDER BY match_id, COALESCE(minute, 999), created_at"):
        events_by_match.setdefault(e["match_id"], []).append(event_json(e))
    rows = conn.execute("SELECT * FROM matches ORDER BY seq").fetchall()
    proj = {}
    matches = [match_json(m, teams, events_by_match, kinds, proj) for m in rows]

    stages = []
    for s in stage_rows:
        entry = {"id": s["id"], "kind": s["kind"], "name": s["name"], "idx": s["idx"]}
        sm = [m for m in matches if m["stage_id"] == s["id"] and m["status"] != "bye"]
        entry["complete"] = bool(sm) and all(m["status"] == "confirmed" for m in sm)
        entry["started"] = any(m["status"] != "scheduled" for m in sm)
        if s["kind"] in ("league", "groups"):
            grps = [r["grp"] for r in conn.execute(
                "SELECT DISTINCT grp FROM stage_teams WHERE stage_id=? ORDER BY grp", (s["id"],))]
            entry["groups"] = [{"grp": g, "table": engine.standings(conn, s["id"], g),
                                "complete": engine.group_complete(conn, s["id"], g)} for g in grps]
        else:
            rounds, placing = {}, {}
            for m in matches:
                if m["stage_id"] == s["id"]:
                    if m["short_label"] in PLACING_NAMES:  # placement matches are kept apart from the bracket
                        placing.setdefault(PLACING_NAMES[m["short_label"]], []).append(m["id"])
                    else:
                        rounds.setdefault(m["round"], []).append(m["id"])
            entry["rounds"] = []
            last = max(rounds) if rounds else 0
            for back, r in enumerate(sorted(rounds, reverse=True)):  # named back from the final
                n = len(rounds[r])
                name = ("Final", "Semi-final", "Quarter-final")[back] if back < 3 else f"Round of {n * 2}"
                entry["rounds"].insert(0, {"round": r, "name": name, "matches": rounds[r]})
            for name in dict.fromkeys(PLACING_NAMES.values()):
                if name in placing:
                    entry["rounds"].insert(len(entry["rounds"]) - 1, {"round": last, "name": name, "matches": placing[name]})
        stages.append(entry)

    playable = [m for m in matches if m["status"] != "bye"]
    consoles = int(db.get_setting(conn, "consoles") or 1)
    plan = {p["id"]: p for p in engine.timetable(conn)}
    for m in matches:
        p = plan.get(m["id"])
        m["planned_start"], m["planned_end"] = (p["start"], p["end"]) if p else (None, None)
        if p and m["status"] == "scheduled":
            m["console"] = p["console"]
    scheduled = sorted((m for m in matches if m["status"] == "scheduled"),
                       key=lambda m: (m["planned_start"] or 0, m["console"] or 1, m["seq"]))
    console_state = []
    for c in range(1, consoles + 1):
        on = lambda m, c=c: (m["console"] or 1) == c
        lv = next((m for m in matches if m["status"] == "live" and on(m)), None)
        fn = next((m for m in matches if m["status"] == "finished" and on(m)), None)
        nx = next((m for m in scheduled if on(m) and m["home"]["team"] and m["away"]["team"]), None)
        console_state.append({"console": c, "live_id": lv["id"] if lv else None, "finished_id": fn["id"] if fn else None,
                              "next_id": nx["id"] if nx else None})
    live = next((m for m in matches if m["status"] == "live"), None)
    finished = next((m for m in matches if m["status"] == "finished"), None)
    nxt = next((m for m in scheduled if m["home"]["team"] and m["away"]["team"]), None)
    recent = sorted((m for m in matches if m["status"] == "confirmed"),
                    key=lambda m: m["ended_at"] or 0, reverse=True)[:6]
    champ = engine.champion_id(conn)
    votes = {r["event_id"]: r["n"] for r in conn.execute("SELECT event_id, COUNT(*) AS n FROM votes GROUP BY event_id")}
    fmt = db.get_setting(conn, "format")
    return {
        "warnings": engine.bracket_warnings(conn),
        "tournament": {
            "name": db.get_setting(conn, "tournament_name"),
            "minutes_per_match": int(db.get_setting(conn, "minutes_per_match") or 15),
            "minutes_per_playoff": int(db.get_setting(conn, "minutes_per_playoff") or 20),
            "break_minutes": int(db.get_setting(conn, "break_minutes") or 0),
            "start_time": db.get_setting(conn, "start_time"),
            "consoles": consoles,
            "results_by": db.get_setting(conn, "results_by") or "hand",
            "group_draws": db.get_setting(conn, "group_draws") or "extra_time",
            "format": json.loads(fmt) if fmt else None,
            "format_text": engine.describe(json.loads(fmt), len(teams)) if fmt else "",
            "exists": bool(stage_rows),
            "archive_key": db.get_setting(conn, "archive_key"),
            "champion": team_info(teams, champ),
            "played": sum(m["status"] == "confirmed" for m in playable),
            "total": len(playable),
        },
        "teams": [team_info(teams, tid) | {"player1": t["player1"], "player2": t["player2"]} for tid, t in teams.items()],
        "stages": stages,
        "matches": matches,
        "console_state": console_state,
        "live_id": live["id"] if live else None,
        "finished_id": finished["id"] if finished else None,
        "next_id": nxt["id"] if nxt else None,
        "upcoming_ids": [m["id"] for m in scheduled][:8],
        "timetable_ids": [m["id"] for m in scheduled],
        "recent_ids": [m["id"] for m in recent],
        "votes": votes,
        "video_jobs": {str(k): v for k, v in videos.status().items()},
        "can_read_videos": videos.supported(),
        "server_time": time.time(),
    }


# ---------------------------------------------------------------- app

@asynccontextmanager
async def lifespan(_app):
    port = CFG["port"]
    print("\n  FIFA HQ is running\n")
    print(f"    Control (this laptop):  http://localhost:{port}/hq\n")
    for ip in lan_ips():
        print(f"    Big screen:        http://{ip}:{port}/screen")
        print(f"    Highlights:        http://{ip}:{port}/highlights")
        print(f"    Stats and awards:  http://{ip}:{port}/stats")
        print(f"    Highlights reel:   http://{ip}:{port}/reel")
        print(f"    Archive:           http://{ip}:{port}/archive")
        print(f"    Phone control:     http://{ip}:{port}/remote\n")
    print(f"    HQ PIN: {CFG['pin']}   (change it in data/config.json)\n")
    watcher = asyncio.create_task(watch_videos())
    yield
    watcher.cancel()


async def watch_videos():
    """Tell the pages when an uploaded recording has been read (or failed)."""
    seen = {}
    while True:
        await asyncio.sleep(2)
        now = {k: v["state"] for k, v in videos.status().items()}
        if now != seen:
            seen = now
            await changed()


app = FastAPI(title="FIFA HQ", lifespan=lifespan)


@app.middleware("http")
async def revalidate_static(request, call_next):
    """Phones keep pages open for hours; make them re-check scripts and styles so an update reaches them."""
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
app.mount("/clips", StaticFiles(directory=config.CLIPS_DIR), name="clips")


def page(name: str):
    return FileResponse(config.STATIC_DIR / name, headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
def index():
    return page("index.html")


@app.get("/hq", include_in_schema=False)
def hq_page():
    return page("hq.html")


@app.get("/remote", include_in_schema=False)
def remote_page():
    return page("remote.html")


@app.get("/screen", include_in_schema=False)
def screen_page():
    return page("screen.html")


@app.get("/highlights", include_in_schema=False)
def highlights_page():
    return page("highlights.html")


@app.get("/reel", include_in_schema=False)
def reel_page():
    return page("reel.html")


@app.get("/stats", include_in_schema=False)
def stats_page():
    return page("stats.html")


@app.get("/archive", include_in_schema=False)
def archive_page():
    return page("archive.html")


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    hub.clients.add(ws)
    try:
        while True:
            await ws.receive_text()  # pings from the page; content ignored
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


# ---- read-only

@app.get("/api/state")
async def api_state():
    return build_state()


@app.get("/api/stats")
async def api_stats():
    """Statistics and awards of the running tournament (confirmed matches only)."""
    return stats.compute(build_state())


@app.get("/api/network")
def api_network():
    return {"ips": lan_ips(), "port": CFG["port"], "hostname": socket.gethostname()}


@app.get("/api/qr")
def api_qr(url: str = Query(..., max_length=300)):
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=2)
    return Response(img.to_string(encoding="unicode"), media_type="image/svg+xml")


@app.get("/api/formats")
async def api_formats():
    n = conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
    g = int(db.get_setting(conn, "minutes_per_match") or 15)
    return {"teams": n, "options": engine.options(n, g, int(db.get_setting(conn, "minutes_per_playoff") or g),
                                                  int(db.get_setting(conn, "break_minutes") or 0),
                                                  int(db.get_setting(conn, "consoles") or 1))}


@app.get("/api/live")
async def api_live(console: int = Query(1, ge=1, le=2)):
    """For the capture agent: the match being played on that PS4 (or null)."""
    m = conn.execute("SELECT * FROM matches WHERE status='live' AND COALESCE(console, 1)=? LIMIT 1", (console,)).fetchone()
    if not m:
        return None
    st = build_state()
    return next(x for x in st["matches"] if x["id"] == m["id"])


@app.post("/api/auth/check", dependencies=[Depends(require_pin)])
async def api_auth_check():
    return {"ok": True}


# ---- settings & teams

class SettingsIn(BaseModel):
    tournament_name: str | None = Field(default=None, max_length=60)
    minutes_per_match: int | None = Field(default=None, ge=5, le=60)
    group_draws: str | None = Field(default=None, pattern=r"^(extra_time|draw)$")
    minutes_per_playoff: int | None = Field(default=None, ge=5, le=90)
    break_minutes: int | None = Field(default=None, ge=0, le=120)
    start_time: str | None = Field(default=None, pattern=r"^$|^([01]?\d|2[0-3]):[0-5]\d$")
    consoles: int | None = Field(default=None, ge=1, le=2)
    results_by: str | None = Field(default=None, pattern=r"^(hand|card)$")


@app.put("/api/settings", dependencies=[Depends(require_pin)])
async def api_settings(body: SettingsIn):
    if body.tournament_name is not None:
        db.set_setting(conn, "tournament_name", body.tournament_name.strip() or "FIFA HQ")
    if body.minutes_per_match is not None:
        db.set_setting(conn, "minutes_per_match", body.minutes_per_match)
    if body.group_draws is not None:
        db.set_setting(conn, "group_draws", body.group_draws)
    for key in ("minutes_per_playoff", "break_minutes", "start_time", "results_by"):
        if getattr(body, key) is not None:
            db.set_setting(conn, key, getattr(body, key))
    if body.consoles is not None and str(body.consoles) != db.get_setting(conn, "consoles"):
        db.set_setting(conn, "consoles", body.consoles)
        engine.assign_consoles(conn)  # spread the matches that haven't started over the PS4s again
    await changed()
    return {"ok": True}


class TeamIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    short: str | None = Field(default=None, max_length=4)
    player1: str = Field(default="", max_length=30)
    player2: str = Field(default="", max_length=30)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    club: str | None = Field(default=None, max_length=40)
    code: str | None = Field(default=None, max_length=12)  # the club as the score display shows it: "MCI", or "PARIS SG"


def short_code(name: str, p1: str = "", p2: str = "", taken: set | None = None) -> str:
    """Initials of the pair ("K&P"); falls back to the first letters of the name if taken."""
    taken = taken or set()
    if p1.strip() and p2.strip():
        code = f"{p1.strip()[0]}&{p2.strip()[0]}".upper()
        if code not in taken:
            return code
    letters = "".join(ch for ch in name.upper() if ch.isalnum())
    base = (letters[:3] or "TEA").ljust(3, "X")
    if base not in taken:
        return base
    return next(f"{base}{i}" for i in range(2, 10) if f"{base}{i}" not in taken)


@app.post("/api/teams", dependencies=[Depends(require_pin)])
async def api_add_team(body: TeamIn):
    if tournament_exists():
        raise HTTPException(409, "Reset the tournament before adding teams.")
    n = conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
    color = body.color or TEAM_COLORS[n % len(TEAM_COLORS)]
    taken = {r["short"] for r in conn.execute("SELECT short FROM teams")}
    short = (body.short or short_code(body.name, body.player1, body.player2, taken)).upper()
    club = (body.club or "").strip()
    code = (body.code or "").strip().upper() or players.guess_code(club)
    tid = conn.execute("INSERT INTO teams(name, short, player1, player2, color, club, code) VALUES (?,?,?,?,?,?,?)",
                       (body.name.strip(), short, body.player1.strip(), body.player2.strip(), color, club, code)).lastrowid
    await changed()
    return {"id": tid}


@app.put("/api/teams/{team_id}", dependencies=[Depends(require_pin)])
async def api_edit_team(team_id: int, body: TeamIn):
    t = conn.execute("SELECT * FROM teams WHERE id=?", (team_id,)).fetchone()
    if not t:
        raise HTTPException(404, "Team not found")
    club = body.club.strip() if body.club is not None else t["club"]
    if body.code is not None and body.code.strip():
        code = body.code.strip().upper()
    elif club != t["club"] or not t["code"]:
        code = players.guess_code(club)
    else:
        code = t["code"]
    conn.execute("UPDATE teams SET name=?, short=?, player1=?, player2=?, color=?, club=?, code=? WHERE id=?",
                 (body.name.strip(), (body.short or t["short"]).upper(), body.player1.strip(),
                  body.player2.strip(), body.color or t["color"], club, code, team_id))
    await changed()
    return {"ok": True}


@app.delete("/api/teams/{team_id}", dependencies=[Depends(require_pin)])
async def api_delete_team(team_id: int):
    if tournament_exists():
        raise HTTPException(409, "Reset the tournament before removing teams.")
    conn.execute("DELETE FROM teams WHERE id=?", (team_id,))
    await changed()
    return {"ok": True}


# ---- tournament

class GenerateIn(BaseModel):
    format: dict
    shuffle: bool = True
    force: bool = False


@app.post("/api/tournament/generate", dependencies=[Depends(require_pin)])
async def api_generate(body: GenerateIn):
    started = conn.execute("SELECT COUNT(*) FROM matches WHERE status NOT IN ('scheduled','bye')").fetchone()[0]
    if started and not body.force:
        raise HTTPException(409, "Matches have already been played. Confirm to throw them away.")
    try:
        engine.generate(conn, body.format, shuffle=body.shuffle)
    except engine.TournamentError as e:
        raise HTTPException(400, str(e))
    await changed()
    return {"ok": True}


@app.post("/api/tournament/reset", dependencies=[Depends(require_pin)])
async def api_reset():
    with engine.tx(conn):
        engine.clear_tournament(conn)
        db.set_setting(conn, "results_by", "hand")   # the next night starts entered by hand
    await changed()
    return {"ok": True}


# ---- matches

class StartIn(BaseModel):
    home_club: str = Field(default="", max_length=40)
    away_club: str = Field(default="", max_length=40)
    console: int | None = Field(default=None, ge=1, le=2)   # default: the console the match is planned on


def busy(match_id: int, console: int | None, team_ids) -> str | None:
    """Why a match can't start now: its console or one of its pairs is still in a live or unconfirmed match."""
    for o in conn.execute("SELECT * FROM matches WHERE status IN ('live','finished') AND id<>?", (match_id,)):
        if console is not None and (o["console"] or 1) == console:
            return f"Finish and confirm the match on PS4 {console} first."
        if {o["home_id"], o["away_id"]} & set(team_ids):
            return "One of these pairs is still playing. Finish and confirm that match first."
    return None


@app.post("/api/matches/{match_id}/start", dependencies=[Depends(require_pin)])
async def api_start(match_id: int, body: StartIn):
    m = get_match(match_id)
    if m["status"] != "scheduled":
        raise HTTPException(409, "This match is not waiting to be played.")
    if not m["home_id"] or not m["away_id"]:
        raise HTTPException(409, "Both teams must be known first.")
    console = body.console or m["console"] or 1
    reason = busy(match_id, console, (m["home_id"], m["away_id"]))
    if reason:
        raise HTTPException(409, reason)
    conn.execute("UPDATE matches SET console=? WHERE id=?", (console, match_id))
    # Each pair plays as one club all tournament (set on the Teams tab); a club sent here overrides it for this match.
    club = {r["id"]: r["club"] for r in conn.execute("SELECT id, club FROM teams WHERE id IN (?, ?)",
                                                      (m["home_id"], m["away_id"]))}
    conn.execute("UPDATE matches SET status='live', started_at=?, home_club=?, away_club=?, "
                 "home_goals=0, away_goals=0, clock='' WHERE id=?",
                 (time.time(), body.home_club.strip() or club.get(m["home_id"], ""),
                  body.away_club.strip() or club.get(m["away_id"], ""), match_id))
    if not colours.is_set(m):  # the colour links pre-filled from the pairs' last match become this match's
        conn.execute("UPDATE matches SET colours=? WHERE id=?", (json.dumps(colours.suggest(conn, m)), match_id))
    await changed({"type": "kickoff", "match_id": match_id})
    return {"ok": True}


class ColoursIn(BaseModel):
    colours: dict[str, str] = Field(default_factory=dict)


@app.put("/api/matches/{match_id}/colours", dependencies=[Depends(require_pin)])
async def api_set_colours(match_id: int, body: ColoursIn):
    """Link controller colours to people for one match ({"blue": "Kuba"}); goals with a colour follow."""
    get_match(match_id)
    try:
        links = colours.check_links(body.colours)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with engine.tx(conn):
        conn.execute("UPDATE matches SET colours=? WHERE id=?", (json.dumps(links), match_id))
        colours.fill_scorers(conn, match_id)
    await changed()
    return {"ok": True}


COLOUR_PATTERN = r"^(|yellow|blue|red|violet)$"


class EventIn(BaseModel):
    type: str = Field(pattern=r"^(goal|yellow|red)$")
    side: str = Field(pattern=r"^(home|away)$")
    player: str = Field(default="", max_length=40)
    minute: int | None = Field(default=None, ge=0, le=130)
    source: str = Field(default="manual", pattern=r"^(manual|auto)$")
    color: str | None = Field(default=None, pattern=COLOUR_PATTERN)
    footballer: str | None = Field(default=None, max_length=40)


async def add_event(m, body: EventIn) -> dict:
    if m["status"] not in ("live", "finished"):
        raise HTTPException(409, "Events can only be added to a live or finished match.")
    eid = conn.execute("INSERT INTO events(match_id, type, side, player, minute, source, created_at, color, footballer) "
                       "VALUES (?,?,?,?,?,?,?,?,?)",
                       (m["id"], body.type, body.side, body.player.strip(), body.minute, body.source, time.time(),
                        body.color or "", (body.footballer or "").strip())).lastrowid
    if body.type == "goal":
        conn.execute(f"UPDATE matches SET {body.side}_goals = {body.side}_goals + 1 WHERE id=?", (m["id"],))
    if body.color:
        colours.fill_scorers(conn, m["id"])
    e = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
    await changed({"type": "event", "event": event_json(e), "match_id": m["id"]})
    return {"id": eid}


@app.post("/api/matches/{match_id}/events", dependencies=[Depends(require_pin)])
async def api_add_event(match_id: int, body: EventIn):
    return await add_event(get_match(match_id), body)


class EventPatch(BaseModel):
    player: str | None = Field(default=None, max_length=40)
    minute: int | None = Field(default=None, ge=0, le=130)
    side: str | None = Field(default=None, pattern=r"^(home|away)$")
    color: str | None = Field(default=None, pattern=COLOUR_PATTERN)
    footballer: str | None = Field(default=None, max_length=40)
    footballer_if_empty: str | None = Field(default=None, max_length=40)   # the agent's read: a typed name wins
    color_if_empty: str | None = Field(default=None, pattern=COLOUR_PATTERN)  # the agent's guess: a tapped colour wins


@app.patch("/api/events/{event_id}", dependencies=[Depends(require_pin)])
async def api_edit_event(event_id: int, body: EventPatch):
    e = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not e:
        raise HTTPException(404, "Event not found")
    with engine.tx(conn):
        if body.side and body.side != e["side"] and e["type"] == "goal":
            conn.execute(f"UPDATE matches SET {e['side']}_goals = MAX(0, {e['side']}_goals - 1), "
                         f"{body.side}_goals = {body.side}_goals + 1 WHERE id=?", (e["match_id"],))
        conn.execute("UPDATE events SET player=COALESCE(?, player), minute=?, side=COALESCE(?, side), "
                     "color=COALESCE(?, color), footballer=COALESCE(?, footballer) WHERE id=?",
                     (body.player.strip() if body.player is not None else None,
                      body.minute if body.minute is not None else e["minute"], body.side, body.color,
                      body.footballer.strip() if body.footballer is not None else None, event_id))
        if body.player is not None and body.player.strip() != e["player"]:
            # picked or typed by hand (not just sent back unchanged with a new minute): a link no longer touches it
            conn.execute("UPDATE events SET player_source='' WHERE id=?", (event_id,))
        if body.footballer_if_empty:
            conn.execute("UPDATE events SET footballer=? WHERE id=? AND footballer=''", (body.footballer_if_empty.strip(), event_id))
        if body.color is not None:
            conn.execute("UPDATE events SET color_source='' WHERE id=?", (event_id,))
        guessed = False
        if body.color_if_empty and body.color is None and not e["color"]:
            m = conn.execute("SELECT * FROM matches WHERE id=?", (e["match_id"],)).fetchone()
            # only one of the scoring pair's own colours: anything else would turn into a false own goal
            if body.color_if_empty in colours.side_colours(conn, m, body.side or e["side"]):
                conn.execute("UPDATE events SET color=?, color_source='auto' WHERE id=? AND color=''",
                             (body.color_if_empty, event_id))
                guessed = True
        if body.color is not None or guessed or (body.side and body.side != e["side"]):
            colours.fill_scorers(conn, e["match_id"])
        if body.side and body.side != e["side"]:
            engine.resolve(conn)
    await changed()
    return {"ok": True}


@app.delete("/api/events/{event_id}", dependencies=[Depends(require_pin)])
async def api_delete_event(event_id: int):
    e = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not e:
        raise HTTPException(404, "Event not found")
    with engine.tx(conn):
        conn.execute("DELETE FROM events WHERE id=?", (event_id,))
        conn.execute("DELETE FROM votes WHERE event_id=?", (event_id,))
        if e["type"] == "goal":
            conn.execute(f"UPDATE matches SET {e['side']}_goals = MAX(0, {e['side']}_goals - 1) WHERE id=?", (e["match_id"],))
        engine.resolve(conn)
    if e["clip"]:
        (config.CLIPS_DIR / e["clip"]).unlink(missing_ok=True)
    await changed()
    return {"ok": True}


class ScoreIn(BaseModel):
    home_goals: int = Field(ge=0, le=99)
    away_goals: int = Field(ge=0, le=99)
    clock: str | None = Field(default=None, max_length=12)


def set_score(m, body: ScoreIn):
    if m["status"] not in ("live", "finished"):
        raise HTTPException(409, "Only a live or finished match can be updated.")
    conn.execute("UPDATE matches SET home_goals=?, away_goals=?, clock=COALESCE(?, clock) WHERE id=?",
                 (body.home_goals, body.away_goals, body.clock, m["id"]))


@app.post("/api/matches/{match_id}/score", dependencies=[Depends(require_pin)])
async def api_score(match_id: int, body: ScoreIn):
    set_score(get_match(match_id), body)
    await changed()
    return {"ok": True}


@app.post("/api/matches/{match_id}/end", dependencies=[Depends(require_pin)])
async def api_end(match_id: int):
    m = get_match(match_id)
    if m["status"] != "live":
        raise HTTPException(409, "Match is not live.")
    conn.execute("UPDATE matches SET status='finished', ended_at=? WHERE id=?", (time.time(), match_id))
    await changed({"type": "fulltime", "match_id": match_id})
    return {"ok": True}


@app.post("/api/matches/{match_id}/resume", dependencies=[Depends(require_pin)])
async def api_resume(match_id: int):
    m = get_match(match_id)
    if m["status"] != "finished":
        raise HTTPException(409, "Only a finished, unconfirmed match can be resumed.")
    conn.execute("UPDATE matches SET status='live', ended_at=NULL WHERE id=?", (match_id,))
    await changed()
    return {"ok": True}


class ResultIn(BaseModel):
    home_goals: int = Field(ge=0, le=99)
    away_goals: int = Field(ge=0, le=99)
    pen_home: int | None = Field(default=None, ge=0, le=99)
    pen_away: int | None = Field(default=None, ge=0, le=99)
    decided: str | None = Field(default=None, pattern=r"^(et|pens)$")
    note: str | None = Field(default=None, max_length=80)


@app.post("/api/matches/{match_id}/result", dependencies=[Depends(require_pin)])
async def api_result(match_id: int, body: ResultIn):
    """Confirm the final result (after a live match), enter it directly, or correct it later."""
    m = get_match(match_id)
    if m["status"] == "bye":
        raise HTTPException(409, "This is a bye.")
    if not m["home_id"] or not m["away_id"]:
        raise HTTPException(409, "Both teams must be known first.")
    if m["status"] == "scheduled":
        reason = busy(match_id, None, (m["home_id"], m["away_id"]))
        if reason:
            raise HTTPException(409, reason)
    try:
        decided, pen_h, pen_a = engine.check_result(
            is_knockout(m), db.get_setting(conn, "group_draws"), body.home_goals, body.away_goals,
            body.decided, body.pen_home, body.pen_away)
    except engine.TournamentError as e:
        raise HTTPException(400, str(e))
    note = body.note.strip() if body.note is not None else m["note"]
    now = time.time()
    with engine.tx(conn):
        conn.execute("UPDATE matches SET home_goals=?, away_goals=?, pen_home=?, pen_away=?, decided=?, note=?, "
                     "status='confirmed', started_at=COALESCE(started_at, ?), ended_at=COALESCE(ended_at, ?) WHERE id=?",
                     (body.home_goals, body.away_goals, pen_h, pen_a, decided, note, now, now, match_id))
        conn.execute("UPDATE events SET status='confirmed' WHERE match_id=?", (match_id,))
        scoring.ensure_goal_events(conn, match_id)  # one event per goal, so each can be given a scorer
        engine.resolve(conn)
    await changed({"type": "result", "match_id": match_id})
    return {"ok": True}



# ---- the match sheet: a whole match entered or corrected at once

class SheetGoal(BaseModel):
    id: int | None = None                                # the stored goal this line is; none: a new goal
    side: str = Field(pattern=r"^(home|away)$")
    player: str = Field(default="", max_length=40)      # one of the side's two players, "own goal", or empty
    minute: int | None = Field(default=None, ge=0, le=130)
    footballer: str = Field(default="", max_length=40)


class SheetCard(BaseModel):
    id: int | None = None
    side: str = Field(pattern=r"^(home|away)$")
    type: str = Field(pattern=r"^(yellow|red)$")
    player: str = Field(default="", max_length=40)
    minute: int | None = Field(default=None, ge=0, le=130)


class SheetIn(BaseModel):
    home_goals: int = Field(ge=0, le=99)
    away_goals: int = Field(ge=0, le=99)
    goals: list[SheetGoal] = Field(default_factory=list, max_length=198)
    cards: list[SheetCard] = Field(default_factory=list, max_length=60)
    decided: str | None = Field(default=None, pattern=r"^(et|pens)$")
    pen_home: int | None = Field(default=None, ge=0, le=99)
    pen_away: int | None = Field(default=None, ge=0, le=99)
    note: str = Field(default="", max_length=80)
    restore_status: str | None = Field(default=None, pattern=r"^(scheduled|live|finished|confirmed)$")   # undo only
    base: str | None = Field(default=None, max_length=4000)   # the match as the sheet was opened (sheet_base)


def sheet_base(m) -> str:
    """What a sheet was opened on: the score and the goal and card ids ("2-1:4,7,9"). /hq builds the same string
    from the state, so a save from a sheet opened before a goal was tapped elsewhere is refused."""
    ids = [r["id"] for r in conn.execute("SELECT id FROM events WHERE match_id=? AND type IN ('goal','yellow','red') "
                                         "ORDER BY id", (m["id"],))]
    return f"{m['home_goals']}-{m['away_goals']}:{','.join(map(str, ids))}"


def sheet_of(m) -> dict:
    ev = conn.execute("SELECT * FROM events WHERE match_id=? ORDER BY id", (m["id"],)).fetchall()
    return {"status": m["status"], "home_goals": m["home_goals"], "away_goals": m["away_goals"],
            "decided": m["decided"], "pen_home": m["pen_home"], "pen_away": m["pen_away"], "note": m["note"] or "",
            "base": sheet_base(m),
            "goals": [{"id": e["id"], "side": e["side"], "player": e["player"], "minute": e["minute"],
                       "footballer": e["footballer"] or ""} for e in ev if e["type"] == "goal"],
            "cards": [{"id": e["id"], "side": e["side"], "type": e["type"], "player": e["player"], "minute": e["minute"]}
                      for e in ev if e["type"] in ("yellow", "red")]}


def feeds_started(match_id: int) -> bool:
    """A match whose winner or loser already plays (or played) on: its result can't be taken back."""
    return any(match_id in engine.src_matches(o["home_src"]) + engine.src_matches(o["away_src"])
               for o in conn.execute("SELECT home_src, away_src FROM matches WHERE status NOT IN ('scheduled','bye')"))


@app.get("/api/matches/{match_id}/sheet")
async def api_get_sheet(match_id: int):
    return sheet_of(get_match(match_id))


def _sheet_players(m, side: str) -> set[str]:
    t = conn.execute("SELECT player1, player2 FROM teams WHERE id=?", (m[f"{side}_id"],)).fetchone()
    return {p.strip().lower() for p in (t["player1"], t["player2"]) if p and p.strip()} if t else set()


def _sync_events(match_id: int, body: SheetIn, status: str) -> list[int]:
    """The match's goal and card lines become the sheet's: a line with the id of one of this match's goals (or cards)
    updates that row (keeping its id, clip and goal-of-the-tournament votes), a line without one is added, and rows
    no line names are deleted. Returns the new goal ids."""
    ev = conn.execute("SELECT * FROM events WHERE match_id=? ORDER BY id", (match_id,)).fetchall()
    added = []
    for old, new, kind in ((
            [e for e in ev if e["type"] == "goal"], body.goals, "goal"),
            ([e for e in ev if e["type"] in ("yellow", "red")], body.cards, "card")):
        mine, kept = {e["id"]: e for e in old}, set()
        for line in new:
            typ = "goal" if kind == "goal" else line.type
            footballer = line.footballer.strip() if kind == "goal" else ""
            e = mine.get(line.id) if line.id not in kept else None
            if e:
                kept.add(e["id"])
                conn.execute("UPDATE events SET type=?, side=?, player=?, minute=?, footballer=?, status=?, "
                             "player_source=CASE WHEN player=? THEN player_source ELSE '' END WHERE id=?",
                             (typ, line.side, line.player.strip(), line.minute, footballer, status, line.player.strip(), e["id"]))
            else:
                eid = conn.execute("INSERT INTO events(match_id, type, side, player, minute, source, created_at, footballer, status) "
                                   "VALUES (?,?,?,?,?,'manual',?,?,?)",
                                   (match_id, typ, line.side, line.player.strip(), line.minute, time.time(), footballer,
                                    status)).lastrowid
                if typ == "goal":
                    added.append(eid)
        for e in (e for e in old if e["id"] not in kept):
            conn.execute("DELETE FROM votes WHERE event_id=?", (e["id"],))
            conn.execute("DELETE FROM events WHERE id=?", (e["id"],))
            if e["clip"]:
                (config.CLIPS_DIR / e["clip"]).unlink(missing_ok=True)
    return added


@app.put("/api/matches/{match_id}/sheet", dependencies=[Depends(require_pin)])
async def api_put_sheet(match_id: int, body: SheetIn):
    """Enter or correct a whole match: score, goal lines, cards, extra time or penalties, note. A live match stays
    live; any other is confirmed (the same checks as a typed-in result). `restore_status` is for undo only."""
    m = get_match(match_id)
    if m["status"] == "bye":
        raise HTTPException(409, "This is a bye.")
    if not m["home_id"] or not m["away_id"]:
        raise HTTPException(409, "Both teams must be known first.")
    before = sheet_of(m)
    if body.base is not None and body.base != before["base"]:
        raise HTTPException(409, "This match has changed since the sheet was opened (a goal or card was added "
                                 "elsewhere). The sheet now shows it as it is: make your change again.")
    restoring = body.restore_status
    if restoring:
        # undo: only while the match is as the save left it (live stays live, anything else was confirmed)
        if m["status"] != ("live" if restoring == "live" else "confirmed"):
            raise HTTPException(409, "This match has changed since, so it can't be changed back.")
        if restoring in ("scheduled", "finished") and feeds_started(match_id):
            raise HTTPException(409, "The next match has already started, so this result can't be taken back. "
                                     "Correct it on the match sheet instead.")
        if restoring == "finished" and busy(match_id, m["console"] or 1, (m["home_id"], m["away_id"])):
            raise HTTPException(409, f"PS4 {m['console'] or 1} already has another match going, so this can't be "
                                     "changed back. Correct it on the match sheet instead.")
    elif any(sum(g.side == side for g in body.goals) != n for side, n in (("home", body.home_goals), ("away", body.away_goals))):
        raise HTTPException(400, "The goals listed don't add up to the score.")
    names = {s: _sheet_players(m, s) for s in ("home", "away")}
    for line in list(body.goals) + list(body.cards):
        p = line.player.strip().lower()
        if p and p not in names[line.side] and not (p == "own goal" and isinstance(line, SheetGoal)):
            raise HTTPException(400, f"{line.player.strip()} isn't a player of that pair.")
    target = body.restore_status or ("live" if m["status"] == "live" else "confirmed")
    if target == "scheduled":
        await api_reset_match(match_id)
        return {"ok": True, "before": before, "after": sheet_of(get_match(match_id))}
    decided, pen_h, pen_a = body.decided, body.pen_home, body.pen_away
    if target == "confirmed":
        if m["status"] == "scheduled":
            reason = busy(match_id, None, (m["home_id"], m["away_id"]))
            if reason:
                raise HTTPException(409, reason)
        try:
            decided, pen_h, pen_a = engine.check_result(
                is_knockout(m), db.get_setting(conn, "group_draws"), body.home_goals, body.away_goals,
                body.decided, body.pen_home, body.pen_away)
        except engine.TournamentError as e:
            raise HTTPException(400, str(e))
    now = time.time()
    with engine.tx(conn):
        conn.execute("UPDATE matches SET home_goals=?, away_goals=?, pen_home=?, pen_away=?, decided=?, note=?, status=?, "
                     "started_at=COALESCE(started_at, ?), ended_at=CASE WHEN ?='live' THEN NULL ELSE COALESCE(ended_at, ?) END "
                     "WHERE id=?",
                     (body.home_goals, body.away_goals, pen_h, pen_a, decided, body.note.strip(), target, now, target, now,
                      match_id))
        added = _sync_events(match_id, body, "confirmed" if target == "confirmed" else "provisional")
        engine.resolve(conn)
    if target == "live":
        for eid in added:   # the TV shows a goal added on the sheet like a tapped one
            e = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            await hub.broadcast({"type": "event", "event": event_json(e), "match_id": match_id})
        await changed()
    elif target == "confirmed":
        await changed({"type": "result", "match_id": match_id})
    else:
        await changed()
    return {"ok": True, "before": before, "after": sheet_of(get_match(match_id))}


class TallyIn(BaseModel):
    goals: dict[str, dict[str, int]] | None = None   # None: red cards only
    reds: dict[str, dict[str, int]] = Field(default_factory=dict)


def _check_tally(part: dict[str, dict[str, int]]):
    for side, counts in part.items():
        if side not in ("home", "away"):
            raise HTTPException(400, "Sides are home and away.")
        for player, n in counts.items():
            if len(player) > 40 or not 0 <= n <= 99:
                raise HTTPException(400, "Check the values you entered.")


@app.put("/api/matches/{match_id}/tally", dependencies=[Depends(require_pin)])
async def api_tally(match_id: int, body: TallyIn):
    get_match(match_id)
    _check_tally(body.goals or {})
    _check_tally(body.reds)
    try:
        scoring.apply_tally(conn, match_id, body.goals, body.reds)
    except scoring.Conflict as e:
        raise HTTPException(409, str(e))
    except engine.TournamentError as e:
        raise HTTPException(400, str(e))
    await changed()
    return {"ok": True}


@app.post("/api/matches/{match_id}/unconfirm", dependencies=[Depends(require_pin)])
async def api_unconfirm(match_id: int):
    """Undo "Confirm result": back to waiting for confirmation, unless a match it decides has already started."""
    m = get_match(match_id)
    if m["status"] != "confirmed":
        raise HTTPException(409, "This result isn't confirmed.")
    if feeds_started(match_id):
        raise HTTPException(409, "The next match has already started, so this result can't be taken back. Correct it under Fixtures instead.")
    if busy(match_id, m["console"] or 1, (m["home_id"], m["away_id"])):
        raise HTTPException(409, f"PS4 {m['console'] or 1} already has a match to confirm. Confirm that one first.")
    with engine.tx(conn):
        conn.execute("UPDATE matches SET status='finished' WHERE id=?", (match_id,))
        conn.execute("UPDATE events SET status='provisional' WHERE match_id=?", (match_id,))
        engine.resolve(conn)
    await changed()
    return {"ok": True}


class MatchPatch(BaseModel):
    note: str = Field(max_length=80)


@app.patch("/api/matches/{match_id}", dependencies=[Depends(require_pin)])
async def api_patch_match(match_id: int, body: MatchPatch):
    get_match(match_id)
    conn.execute("UPDATE matches SET note=? WHERE id=?", (body.note.strip(), match_id))
    await changed()
    return {"ok": True}


@app.post("/api/matches/{match_id}/reset", dependencies=[Depends(require_pin)])
async def api_reset_match(match_id: int):
    m = get_match(match_id)
    if m["status"] == "bye":
        raise HTTPException(409, "This is a bye.")
    clips = [r["clip"] for r in conn.execute("SELECT clip FROM events WHERE match_id=? AND clip IS NOT NULL", (match_id,))]
    with engine.tx(conn):
        conn.execute("DELETE FROM votes WHERE event_id IN (SELECT id FROM events WHERE match_id=?)", (match_id,))
        conn.execute("DELETE FROM events WHERE match_id=?", (match_id,))
        conn.execute("UPDATE matches SET status='scheduled', home_goals=0, away_goals=0, pen_home=NULL, pen_away=NULL, "
                     "decided=NULL, note='', "
                     "clock='', started_at=NULL, ended_at=NULL, home_club='', away_club='' WHERE id=?", (match_id,))
        engine.resolve(conn)
    for c in clips:
        (config.CLIPS_DIR / c).unlink(missing_ok=True)
    await changed()
    return {"ok": True}


# ---- uploaded match recordings (read by the capture agent instead of the live capture card)

@app.post("/api/matches/{match_id}/video", dependencies=[Depends(require_pin)])
async def api_upload_video(match_id: int, request: Request):
    m = get_match(match_id)
    if not videos.supported():
        raise HTTPException(400, "Reading videos needs FIFA HQ running on the Mac.")
    if m["status"] == "bye" or not m["home_id"] or not m["away_id"]:
        raise HTTPException(409, "Both teams must be known first.")
    if m["status"] == "live":
        raise HTTPException(409, "This match is live. Upload its recording after you end it.")
    if videos.running(match_id):
        raise HTTPException(409, "A recording of this match is already being read.")
    if m["status"] == "scheduled":
        reason = busy(match_id, None, (m["home_id"], m["away_id"]))
        if reason:
            raise HTTPException(409, reason)
    path = videos.new_path(match_id, request.headers.get("X-Filename", ""))
    size = 0
    with open(path, "wb") as f:
        async for chunk in request.stream():
            f.write(chunk)
            size += len(chunk)
    if size < 1024:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "That file is empty.")
    if m["status"] == "scheduled":  # played without the capture card: goals from the recording, then confirm
        now = time.time()
        conn.execute("UPDATE matches SET status='finished', started_at=?, ended_at=?, home_goals=0, away_goals=0, "
                     "home_club=(SELECT club FROM teams WHERE id=home_id), away_club=(SELECT club FROM teams WHERE id=away_id) "
                     "WHERE id=?", (now, now, match_id))
    videos.start(match_id, path, int(CFG["port"]))
    await changed()
    return {"ok": True, "file": path.name}


# ---- capture agent hooks (used by the capture phase; handy for testing too)

def live_match(console: int = 1):
    m = conn.execute("SELECT * FROM matches WHERE status='live' AND COALESCE(console, 1)=? LIMIT 1", (console,)).fetchone()
    if not m:
        raise HTTPException(409, "No live match.")
    return m


@app.post("/api/live/score", dependencies=[Depends(require_pin)])
async def api_live_score(body: ScoreIn, console: int = Query(1, ge=1, le=2)):
    set_score(live_match(console), body)
    await changed()
    return {"ok": True}


@app.post("/api/live/events", dependencies=[Depends(require_pin)])
async def api_live_event(body: EventIn, console: int = Query(1, ge=1, le=2)):
    return await add_event(live_match(console), body)


class ClipIn(BaseModel):
    file: str = Field(pattern=r"^[A-Za-z0-9._-]+\.(mp4|webm)$")


@app.post("/api/events/{event_id}/clip", dependencies=[Depends(require_pin)])
async def api_attach_clip(event_id: int, body: ClipIn):
    e = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not e:
        raise HTTPException(404, "Event not found")
    if not (config.CLIPS_DIR / body.file).is_file():
        raise HTTPException(400, "Clip file not found in data/clips")
    conn.execute("UPDATE events SET clip=? WHERE id=?", (body.file, event_id))
    await changed({"type": "clip", "event_id": event_id, "match_id": e["match_id"], "url": f"/clips/{body.file}"})
    return {"ok": True}


# ---- archive (read-only, no PIN; archiving the current tournament needs the PIN)

@app.get("/api/archive")
async def api_archive_list():
    return archive.list_all(conn)


@app.get("/api/archive/players")
async def api_archive_players():
    return archive.all_time(conn)


@app.get("/api/archive/clubs")
async def api_archive_clubs():
    return archive.club_stats(conn)


@app.get("/api/archive/{key}")
async def api_archive_get(key: str):
    t = archive.get(conn, key)
    if not t:
        raise HTTPException(404, "Not in the archive.")
    return t


@app.post("/api/archive/current", dependencies=[Depends(require_pin)])
async def api_archive_current():
    try:
        key = archive.archive_current(conn, stats.compute(build_state()))
    except engine.TournamentError as e:
        raise HTTPException(409, str(e))
    await changed()
    return {"key": key}


# ---- goal of the tournament vote (no PIN; one vote per browser)

class VoteIn(BaseModel):
    voter: str = Field(min_length=8, max_length=64)
    event_id: int


@app.post("/api/votes")
async def api_vote(body: VoteIn):
    e = conn.execute("SELECT * FROM events WHERE id=? AND type='goal'", (body.event_id,)).fetchone()
    if not e:
        raise HTTPException(404, "Goal not found")
    conn.execute("INSERT INTO votes(voter, event_id) VALUES (?, ?) "
                 "ON CONFLICT(voter) DO UPDATE SET event_id=excluded.event_id", (body.voter, body.event_id))
    await changed()
    return {"ok": True}


def run():
    uvicorn.run(app, host="0.0.0.0", port=int(CFG["port"]), log_level="warning")


if __name__ == "__main__":
    run()
