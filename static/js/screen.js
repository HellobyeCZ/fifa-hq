// Big screen: live scoreboard, standings or bracket, goal takeovers and replays.
(() => {
  const { esc, sideName, sideColor, minute, icon } = HQ;
  const params = new URLSearchParams(location.search);
  const replaysOn = params.get("replays") !== "off";
  const myConsole = parseInt(params.get("console") || "1", 10);  // /screen?console=2 is the second TV
  // this screen's console: its live / unconfirmed / next match
  const mine = () => (st.console_state || []).find((c) => c.console === myConsole) || { live_id: st.live_id, finished_id: st.finished_id, next_id: st.next_id };
  const two = () => st.tournament.consoles > 1;
  const onMyConsole = (m) => !two() || (m.console || 1) === myConsole;
  const hhmm = (ts) => { if (!ts) return ""; const d = new Date(ts * 1000); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
  let st = null, byId = {}, unlocked = false;
  const queue = [];
  let showing = false;

  const $ = (id) => document.getElementById(id);

  // ---------------------------------------------------------- helpers
  function readableOn(hex) {
    const n = parseInt((hex || "#000000").slice(1), 16);
    const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    const lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
    return lum > 0.6 ? "#0a2d21" : "#f2f4ec";
  }
  const kit = (side) => `<span class="kit" style="--c:${esc(sideColor(side))}"></span>`;
  const players = (side) => esc(HQ.playersLine(side.team));

  function qualifyCount() {
    const f = st.tournament.format;
    if (!f) return 0;
    if (f.type === "league_playoff") return f.playoff;
    if (f.type === "groups_knockout") return f.advance;
    return 0;
  }

  // ---------------------------------------------------------- board
  function renderBoard() {
    const el = $("board");
    const t = st.tournament;
    el.className = "board";
    if (!t.exists) {
      el.innerHTML = `<div class="board-empty">Waiting for the draw</div><div class="muted">Add the teams and create the fixtures on the HQ page.</div>`;
      return;
    }
    if (t.champion) {
      el.classList.add("champion", "pitch");
      el.innerHTML = `<div class="board-state"><span class="chip chip-yellow">Champions</span></div>
        <div class="board-row" style="grid-template-columns:1fr">
          <div class="side"><span class="kit" style="--c:${esc(t.champion.color)}"></span>
          <div><div class="team">${esc(t.champion.name)}</div><div class="sub">${esc(HQ.playersLine(t.champion))}</div></div></div>
        </div>`;
      return;
    }
    const cs = mine();
    const m = byId[cs.live_id] || byId[cs.finished_id] || byId[cs.next_id];
    if (!m) {
      el.innerHTML = `<div class="board-empty">Waiting for the next round</div>`;
      return;
    }
    if (m.status !== "scheduled") el.classList.add("pitch");  // the match being played is the floodlit one
    let state;
    if (m.status === "live") state = `<span class="chip chip-live">Live</span>${m.clock ? `<span class="clock num">${esc(m.clock)}</span>` : ""}`;
    else if (m.status === "finished") state = `<span class="chip">Full time</span>`;
    else state = `<span class="chip chip-yellow">Next up</span>${m.planned_start ? `<span>planned for ${hhmm(m.planned_start)}</span>` : ""}`;
    const played = m.status !== "scheduled";
    const center = played
      ? `<div><div class="score"><span>${m.home_goals}</span><span class="sep">–</span><span>${m.away_goals}</span></div>${m.pen_home !== null ? `<div class="pens">${m.pen_home}–${m.pen_away} on penalties</div>` : m.decided === "et" ? `<div class="pens">after extra time</div>` : ""}</div>`
      : `<div class="score"><span class="vs">v</span></div>`;
    const sideHtml = (s, cls) => `<div class="side ${cls}">${kit(s)}<div>
        <div class="team">${esc(sideName(s))}</div>
        <div class="sub">${players(s)}${s.club ? `${players(s) ? ", " : ""}<span class="club">${esc(s.club)}</span>` : ""}</div></div></div>`;
    const evs = (side) => m.events.filter((e) => e.side === side)
      .map((e) => `<li>${icon(e.type)}<span>${esc(e.player || (e.type === "goal" ? "Goal" : "Card"))}</span><span class="muted num">${minute(e)}</span></li>`).join("");
    el.innerHTML = `<div class="board-state">${state}<span class="muted">${esc(m.label)}</span></div>
      <div class="board-row">${sideHtml(m.home, "home")}${center}${sideHtml(m.away, "away")}</div>
      ${played ? `<div class="board-events"><ul>${evs("home")}</ul><ul class="away-ev">${evs("away")}</ul></div>` : ""}`;
  }

  // ---------------------------------------------------------- tables
  function tableHtml(group, q, compact, playing) {
    const rows = group.table.map((r) => {
      const cls = [r.pos <= q ? "q" : "", r.pos === q ? "cut" : "", playing.has(r.team_id) ? "playing" : ""].join(" ");
      const team = st.teams.find((t) => t.id === r.team_id);
      return `<tr class="${cls}">
        <td class="pos">${r.pos}</td>
        <td class="t"><div class="team-cell"><span class="kit" style="--c:${esc(r.color)}"></span>
          <div style="min-width:0"><div class="name">${esc(r.name)}</div>${HQ.playersLine(team) ? `<div class="players">${esc(HQ.playersLine(team))}</div>` : ""}</div></div></td>
        <td>${r.p}</td>
        <td class="col-wdl">${r.w}</td><td class="col-wdl">${r.d}</td><td class="col-wdl">${r.l}</td>
        <td>${r.gd > 0 ? "+" : ""}${r.gd}</td>
        <td class="pts">${r.pts}</td>
        <td class="col-form"><span class="form">${r.form.map((f) => `<i class="${f}" title="${f}"></i>`).join("")}</span></td>
      </tr>`;
    }).join("");
    return `<table class="standings${compact ? " compact" : ""}">
      <thead><tr><th></th><th class="t">Team</th><th title="Played">P</th>
      <th class="col-wdl" title="Won">W</th><th class="col-wdl" title="Drawn">D</th><th class="col-wdl" title="Lost">L</th>
      <th title="Goal difference">GD</th><th title="Points">Pts</th><th class="col-form t">Form</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  function renderTables(stage) {
    const live = byId[mine().live_id];
    const playing = new Set(live ? [live.home.team?.id, live.away.team?.id] : []);
    const q = qualifyCount();
    const n = stage.groups.length;
    const cls = n === 1 ? "" : n === 2 ? "g2" : n <= 4 ? "g4" : "g8";
    const compact = n >= 4;
    const blocks = stage.groups.map((g) => `<section>${n > 1 ? `<h2>Group ${esc(g.grp)}</h2>` : `<h2>${esc(stage.name)}</h2>`}${tableHtml(g, q, compact, playing)}</section>`).join("");
    const et = st.tournament.group_draws === "extra_time" ? `<span class="muted" style="margin-left:auto">Extra-time win 2 pts, loss 1 pt</span>` : "";
    const legend = q || et ? `<div class="legend">${q ? `<i></i>${stage.kind === "groups" ? (q === 1 ? "Group winners go through" : `Top ${q} go through`) : `Top ${q} reach the ${q === 2 ? "final" : "playoffs"}`}` : ""}${et}</div>` : "";
    $("main-panel").innerHTML = `<div class="tables ${cls}">${blocks}</div>${legend}`;
  }

  // ---------------------------------------------------------- bracket
  function tieHtml(m) {
    if (m.status === "bye") {
      const s = m.home.team ? m.home : m.away;
      return `<div class="tie bye"><div class="row">${kit(s)}<span>${esc(sideName(s))}</span><span class="muted">bye</span></div></div>`;
    }
    const done = m.status !== "scheduled";
    const row = (s, side) => {
      const g = side === "home" ? m.home_goals : m.away_goals;
      const p = side === "home" ? m.pen_home : m.pen_away;
      const cls = !s.team ? "tbd" : m.winner ? (m.winner === side ? "win" : "lose") : "";
      return `<div class="row">${kit(s)}<span class="${cls}">${esc(sideName(s))}</span>
        <span>${done ? `<span class="g">${g}</span>${p !== null ? `<span class="p">(${p})</span>` : ""}` : ""}</span></div>`;
    };
    const aet = m.decided === "et" ? `<div class="muted" style="font-size:.8em;text-align:right">aet</div>` : "";
    return `<div class="tie${m.status === "live" ? " live" : ""}">${row(m.home, "home")}${row(m.away, "away")}${aet}</div>`;
  }

  function renderBracket(stage) {
    const cols = stage.rounds.map((r) => `<div class="col"><h3>${esc(r.name)}</h3><div class="stack">${r.matches.map((id) => tieHtml(byId[id])).join("")}</div></div>`).join("");
    $("main-panel").innerHTML = `<h2>${esc(stage.name)}</h2><div class="bracket" style="height:calc(100% - 3rem)">${cols}</div>`;
  }

  // ---------------------------------------------------------- side lists
  function fixtureLi(m, withScore) {
    const mid = withScore
      ? `<span class="mid">${m.home_goals}–${m.away_goals}</span>`
      : `<span class="mid v">v</span>`;
    const pens = withScore && m.pen_home !== null ? `, ${m.pen_home}–${m.pen_away} pens` : withScore && m.decided === "et" ? ", aet" : "";
    return `<li><span class="h">${kit(m.home)}<span class="n">${esc(sideName(m.home))}</span></span>${mid}
      <span class="a"><span class="n">${esc(sideName(m.away))}</span>${kit(m.away)}</span>
      <span class="meta">${!withScore && m.planned_start ? `<b>${hhmm(m.planned_start)}</b> ` : ""}${esc(m.label)}${two() ? `, PS4 ${m.console || 1}` : ""}${pens}</span></li>`;
  }

  function renderSide() {
    const cs = mine();
    const shown = cs.live_id || cs.finished_id || cs.next_id;
    const up = (st.timetable_ids || st.upcoming_ids).map((id) => byId[id]).filter((m) => m && m.id !== shown && onMyConsole(m)).slice(0, 4);
    $("upnext").innerHTML = up.length ? up.map((m) => fixtureLi(m, false)).join("") : `<li class="empty" style="display:block;border:0">Nothing scheduled yet.</li>`;
    const res = st.recent_ids.map((id) => byId[id]).slice(0, 5);
    $("results").innerHTML = res.length ? res.map((m) => fixtureLi(m, true)).join("") : `<li class="empty" style="display:block;border:0">No results yet.</li>`;
  }

  function render() {
    const t = st.tournament;
    $("t-name").textContent = t.name;
    document.title = `${t.name}: Big Screen`;
    const busyNow = (st.console_state || []).filter((c) => c.live_id || c.finished_id).length;
    $("t-progress").textContent = t.exists ? `${two() ? `PS4 ${myConsole}, ` : ""}match ${Math.min(t.played + busyNow, t.total) || 0} of ${t.total}` : "";
    renderBoard();
    renderSide();
    if (!st.stages.length) { $("main-panel").innerHTML = ""; return; }
    const active = st.stages.find((s) => !s.complete) || st.stages[st.stages.length - 1];
    if (active.kind === "knockout") renderBracket(active);
    else renderTables(active);
  }

  async function refresh() {
    st = await HQ.api("/api/state");
    byId = HQ.index(st);
    render();
  }

  // ---------------------------------------------------------- takeovers
  function enqueue(item) { queue.push(item); if (!showing) next(); }

  function next() {
    const item = queue.shift();
    if (!item) { showing = false; return; }
    showing = true;
    const node = document.createElement("div");
    let ms = item.ms || 6000;
    if (item.kind === "replay") {
      node.className = "replay";
      node.innerHTML = `<video playsinline autoplay ${unlocked ? "" : "muted"} src="${esc(item.url)}"></video>
        <div class="caption"><span class="big">Replay</span><span class="txt"><span class="kit" style="--c:${esc(item.color)}"></span>${esc(item.text)}</span></div>`;
      const v = node.querySelector("video");
      let done = false;
      const finish = () => { if (done) return; done = true; node.remove(); next(); };
      v.addEventListener("ended", finish);
      v.addEventListener("error", finish);
      setTimeout(finish, 60000);
      document.body.appendChild(node);
      v.play().catch(() => { v.muted = true; v.play().catch(finish); });
      return;
    }
    if (item.kind === "goal") {
      node.className = "takeover goal";
      node.style.setProperty("--c", item.color);
      node.style.setProperty("--fg", readableOn(item.color));
      node.innerHTML = `<div class="inner"><div class="tk-word">Goal</div><div class="tk-team">${esc(item.team)}</div>
        ${item.line ? `<div class="tk-line">${esc(item.line)}</div>` : ""}<div class="tk-score">${esc(item.score)}</div></div>`;
      ms = 7000;
    } else {
      node.className = "banner";
      node.innerHTML = `<div class="inner"><span class="big">${esc(item.title)}</span>${item.card ? `<span class="card" style="background:${item.card}"></span>` : ""}
        <span class="txt">${esc(item.text || "")}</span></div>`;
    }
    document.body.appendChild(node);
    setTimeout(() => { node.remove(); next(); }, ms);
  }

  function onEvent(msg) {
    const m = byId[msg.match_id];
    const e = msg.event;
    if (!m) return;
    const side = m[e.side];
    if (e.type === "goal") {
      enqueue({ kind: "goal", color: sideColor(side) === "transparent" ? "#0f3d2e" : sideColor(side), team: sideName(side),
        line: [e.player, minute(e)].filter(Boolean).join(" "), score: `${m.home_goals}–${m.away_goals}` });
    } else if (e.type === "red") {
      enqueue({ kind: "banner", card: "var(--red)", title: "Red card", text: [e.player, sideName(side), minute(e)].filter(Boolean).join(", ") });
    }
  }

  async function onMessage(msg) {
    if (msg.type === "state") { await refresh(); return; }
    await refresh();
    const m = byId[msg.match_id];
    if (m && !onMyConsole(m)) return;  // the other TV shows its own match's takeovers
    if (msg.type === "event") onEvent(msg);
    else if (msg.type === "kickoff" && m) enqueue({ kind: "banner", title: "Kick-off", text: `${sideName(m.home)} v ${sideName(m.away)}`, ms: 4500 });
    else if (msg.type === "fulltime" && m) enqueue({ kind: "banner", title: "Full time", text: `${sideName(m.home)} ${m.home_goals}–${m.away_goals} ${sideName(m.away)}` });
    else if (msg.type === "clip" && replaysOn && m) {
      const e = m.events.find((x) => x.id === msg.event_id);
      if (e && e.type === "goal") enqueue({ kind: "replay", url: msg.url, color: sideColor(m[e.side]), text: [e.player, minute(e), sideName(m[e.side])].filter(Boolean).join("  ") });
    }
  }

  $("start-btn").addEventListener("click", () => {
    unlocked = true;
    $("start").remove();
    const el = document.documentElement;
    if (el.requestFullscreen) el.requestFullscreen().catch(() => {});
  });

  HQ.live(onMessage, (on) => $("conn").classList.toggle("on", on));
  setInterval(() => refresh().catch(() => {}), 30000);
})();
