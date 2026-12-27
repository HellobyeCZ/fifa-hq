// Big screen: live scoreboard, standings or bracket, goal takeovers and replays.
(() => {
  const { esc, sideName, sideColor, minute, icon } = HQ;
  const params = new URLSearchParams(location.search);
  const replaysOn = params.get("replays") !== "off";
  // /screen?console=1 or 2: the TV of that PS4. Plain /screen with two PS4s: the overview of both, for one TV.
  const pinned = params.get("console");
  const myConsole = parseInt(pinned || "1", 10);
  // this screen's console: its live / unconfirmed / next match
  const mine = () => (st.console_state || []).find((c) => c.console === myConsole) || { live_id: st.live_id, finished_id: st.finished_id, next_id: st.next_id };
  const two = () => st.tournament.consoles > 1;
  const overview = () => two() && !pinned;
  const onMyConsole = (m) => !two() || overview() || (m.console || 1) === myConsole;
  const psTag = (m) => (overview() && m ? `PS4 ${m.console || 1}` : "");
  const hhmm = (ts) => { if (!ts) return ""; const d = new Date(ts * 1000); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
  let st = null, stats = null, byId = {}, unlocked = false;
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
    if (overview()) {  // one scoreboard per PS4, side by side
      el.className = "boards";
      el.innerHTML = st.console_state.map((cs) => {
        const m = byId[cs.live_id] || byId[cs.finished_id] || byId[cs.next_id];
        if (!m) return `<div class="board"><div class="board-state"><span class="ps">PS4 ${cs.console}</span></div><div class="board-empty">Free</div></div>`;
        return `<div class="board${m.status !== "scheduled" ? " pitch" : ""}">${boardHtml(m, `PS4 ${cs.console}`)}</div>`;
      }).join("");
      return;
    }
    const cs = mine();
    const m = byId[cs.live_id] || byId[cs.finished_id] || byId[cs.next_id];
    if (!m) {
      el.innerHTML = `<div class="board-empty">Waiting for the next round</div>`;
      return;
    }
    if (m.status !== "scheduled") el.classList.add("pitch");  // the match being played is the floodlit one
    el.innerHTML = boardHtml(m, "");
  }

  // One match on the scoreboard: state, the two pairs and the score, the goals and cards.
  function boardHtml(m, ps) {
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
      .map((e) => `<li>${icon(e.type)}<span>${esc(HQ.scorerName(e) || (e.type === "goal" ? "Goal" : "Card"))}</span><span class="muted num">${minute(e)}</span></li>`).join("");
    return `<div class="board-state">${ps ? `<span class="ps">${ps}</span>` : ""}${state}<span class="muted">${esc(m.label)}</span></div>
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
    const lives = (overview() ? st.console_state : [mine()]).map((cs) => byId[cs.live_id]).filter(Boolean);
    const playing = new Set(lives.flatMap((m) => [m.home.team?.id, m.away.team?.id]));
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
  // Tables or bracket: fixed by the switch in the top bar (keys T, B), the awards (W), or Auto (A), which goes through them all night:
  // the view of the current stage for 20 s (tables in the groups, the bracket in the knockout), the others for 12 s.
  const VIEW_KEY = `screen_view_${pinned || "all"}`;
  let viewMode = ["tables", "bracket", "awards", "auto"].includes(params.get("view")) ? params.get("view") : (HQ.store.get(VIEW_KEY) || "auto");
  let autoView = null;   // what Auto shows now; null = the current stage's own view
  let rotateTimer = null;
  const stagesNow = () => {
    const active = st.stages.find((s) => !s.complete) || st.stages[st.stages.length - 1];
    return { active, ko: st.stages.find((s) => s.kind === "knockout"), groups: st.stages.find((s) => s.kind !== "knockout") };
  };
  const hasAwards = () => Boolean(stats && stats.awards.length);
  const homeView = () => (stagesNow().active.kind === "knockout" ? "bracket" : "tables");
  function rotate() {
    clearTimeout(rotateTimer);
    if (st && st.stages.length) {
      const order = [homeView(), homeView() === "tables" ? "bracket" : "tables", ...(hasAwards() ? ["awards"] : [])];
      autoView = order[(order.indexOf(autoView || homeView()) + 1) % order.length];
      if (viewMode === "auto") renderMain();
    }
    rotateTimer = setTimeout(rotate, st && st.stages.length && autoView === homeView() ? 20000 : 12000);
  }
  rotateTimer = setTimeout(rotate, 20000);

  function setView(mode) {
    viewMode = mode;
    HQ.store.set(VIEW_KEY, mode);
    if (mode === "auto") { autoView = null; clearTimeout(rotateTimer); rotateTimer = setTimeout(rotate, 20000); }
    if (st) renderMain();
  }
  const views = document.createElement("div");
  views.className = "views";
  views.setAttribute("role", "group");
  views.setAttribute("aria-label", "What the screen shows");
  views.innerHTML = [["tables", "Tables", "T"], ["bracket", "Bracket", "B"], ["awards", "Awards", "W"], ["auto", "Auto", "A"]]
    .map(([v, label, k]) => `<button data-view="${v}" title="Key ${k}">${label}</button>`).join("");
  views.addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) setView(b.dataset.view); });
  document.addEventListener("keydown", (e) => {
    if (showing || e.metaKey || e.ctrlKey || e.altKey) return;
    const v = { t: "tables", b: "bracket", w: "awards", a: "auto" }[e.key.toLowerCase()];
    if (v) setView(v);
  });

  function renderBracket(stage) {
    const b = HQ.bracket(st, byId, stage);
    $("main-panel").innerHTML = `<h2>${esc(stage.name)}${b.projected ? `<small>If the groups ended now</small>` : ""}</h2>${b.html}`;
    fitBracket();
  }

  // A big bracket (four quarter-finals, five placement matches) gets smaller text until every column fits.
  function fitBracket() {
    const p = $("main-panel").querySelector(".pyr");
    if (!p) return;
    const over = () => p.scrollHeight > p.clientHeight + 1;
    const fit = (wide) => {  // the largest text that fits, with the placement matches in one column or two by two
      p.style.fontSize = "";
      p.classList.toggle("wide-extra", wide);
      let size = parseFloat(getComputedStyle(p).fontSize);
      while (over() && size > 9) { size -= 0.5; p.style.fontSize = `${size}px`; }
      return size;
    };
    const narrow = fit(false);
    if (p.querySelector(".pyr-col.extra") && fit(true) <= narrow) fit(false);
  }
  window.addEventListener("resize", () => { if (st) renderMain(); });
  if (document.fonts) document.fonts.ready.then(() => fitBracket());

  // The golden boot race beside the other awards; those that don't fit are left out rather than shrunk.
  function renderAwards() {
    const boot = stats.awards.find((a) => a.key === "boot"), rest = stats.awards.filter((a) => a !== boot);
    $("main-panel").innerHTML = `<div class="tv-awards"><section><h2>Golden boot</h2>${boot ? HQ.bootHtml(boot) : `<p class="muted">No scorers named yet</p>`}</section>
      <section><h2>${st.tournament.champion ? "Awards" : "Awards so far"}</h2>${HQ.awardsHtml(rest)}</section></div>`;
    const list = $("main-panel").querySelector(".awards"), panel = $("main-panel");
    while (list && list.children.length > 2 && list.getBoundingClientRect().bottom > panel.getBoundingClientRect().bottom - 6) list.lastElementChild.remove();
  }

  function renderMain() {
    if (!st.stages.length) { $("main-panel").innerHTML = ""; views.hidden = true; return; }
    const { ko, groups } = stagesNow();
    const has = { tables: Boolean(groups), bracket: Boolean(ko), awards: hasAwards(), auto: true };
    views.hidden = Object.values(has).filter(Boolean).length < 3;  // Auto and one view: nothing to switch between
    if (!views.parentNode) $("t-progress").parentNode.prepend(views);
    views.querySelectorAll("button").forEach((b) => { b.hidden = !has[b.dataset.view]; b.setAttribute("aria-pressed", String(b.dataset.view === viewMode)); });
    let show = viewMode === "auto" ? (autoView || homeView()) : viewMode;
    if (!has[show]) show = groups && !ko ? "tables" : ko && !groups ? "bracket" : homeView();
    if (show === "awards") renderAwards();
    else if (show === "bracket") renderBracket(ko);
    else renderTables(groups);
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
    const boards = overview() ? st.console_state : [mine()];
    const shown = new Set(boards.map((cs) => cs.live_id || cs.finished_id || cs.next_id));
    const up = (st.timetable_ids || st.upcoming_ids).map((id) => byId[id]).filter((m) => m && !shown.has(m.id) && onMyConsole(m)).slice(0, 4);
    $("upnext").innerHTML = up.length ? up.map((m) => fixtureLi(m, false)).join("") : `<li class="empty" style="display:block;border:0">Nothing scheduled yet.</li>`;
    const res = st.recent_ids.map((id) => byId[id]).slice(0, 5);
    $("results").innerHTML = res.length ? res.map((m) => fixtureLi(m, true)).join("") : `<li class="empty" style="display:block;border:0">No results yet.</li>`;
  }

  function render() {
    const t = st.tournament;
    $("t-name").textContent = t.name;
    document.title = `${t.name}: Big Screen`;
    const busyNow = (st.console_state || []).filter((c) => c.live_id || c.finished_id).length;
    $("t-progress").textContent = t.exists ? `${two() && !overview() ? `PS4 ${myConsole}, ` : ""}match ${Math.min(t.played + busyNow, t.total) || 0} of ${t.total}` : "";
    renderBoard();
    renderSide();
    renderMain();
  }

  async function refresh() {
    st = await HQ.api("/api/state");
    stats = await HQ.api("/api/stats").catch(() => stats);
    byId = HQ.index(st);
    render();
  }

  // ---------------------------------------------------------- takeovers
  // Takeovers play one after another. Stale ones are dropped (a goal 45 s old is news no more, a replay keeps
  // for 3 min), a backlog drops the kick-off and full-time banners first, and Skip / Skip all clear them by hand.
  const MAX_AGE = { goal: 45000, banner: 45000, replay: 180000 };
  let current = null;  // { node, finish }

  const stale = (item) => Date.now() - item.at > (MAX_AGE[item.kind] || 45000);
  // Keep the queue honest: drop what has gone stale; past 4 waiting drop the kick-off and full-time banners,
  // past 10 the oldest goals too (replays stay: they are the best bit).
  function prune() {
    for (let i = queue.length - 1; i >= 0; i--) if (stale(queue[i])) queue.splice(i, 1);
    for (let i = queue.length - 1; i >= 0 && queue.length > 4; i--) if (queue[i].kind === "banner") queue.splice(i, 1);
    while (queue.length > 10) {
      const i = queue.findIndex((q) => q.kind !== "replay");
      queue.splice(i === -1 ? 0 : i, 1);
    }
  }

  function enqueue(item) {
    item.at = Date.now();
    queue.push(item);
    prune();
    updateSkip();
    if (!showing) next();
  }

  function skip(all = false) {
    if (all) queue.length = 0;
    if (current) current.finish(); else updateSkip();
  }

  const skipBar = document.createElement("div");
  skipBar.className = "skip-bar hidden";
  skipBar.innerHTML = `<button class="btn" data-skip="one">Skip <kbd>Space</kbd></button><button class="btn" data-skip="all">Skip all <span></span> <kbd>Esc</kbd></button>`;
  skipBar.addEventListener("click", (e) => { const b = e.target.closest("[data-skip]"); if (b) skip(b.dataset.skip === "all"); });
  document.body.appendChild(skipBar);
  document.addEventListener("keydown", (e) => {
    if (!showing) return;
    if (e.key === " " || e.key === "ArrowRight") { e.preventDefault(); skip(false); }
    else if (e.key === "Escape") skip(true);
  });
  function updateSkip() {
    skipBar.classList.toggle("hidden", !showing);
    skipBar.querySelector("[data-skip=all]").hidden = queue.length === 0;
    skipBar.querySelector("[data-skip=all] span").textContent = queue.length ? `(${queue.length} more)` : "";
  }

  function next() {
    prune();
    const item = queue.shift();
    current = null;
    if (!item) { showing = false; updateSkip(); return; }
    showing = true;
    updateSkip();
    const node = document.createElement("div");
    let ms = item.ms || 6000;
    if (item.kind === "replay") {
      node.className = "replay";
      node.innerHTML = `<video playsinline autoplay ${unlocked ? "" : "muted"} src="${esc(item.url)}"></video>
        <div class="caption"><span class="big">Replay</span><span class="txt"><span class="kit" style="--c:${esc(item.color)}"></span>${esc(item.text)}</span></div>`;
      const v = node.querySelector("video");
      let done = false;
      const finish = () => { if (done) return; done = true; v.pause(); node.remove(); next(); };
      current = { node, finish };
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
    let done = false;
    const finish = () => { if (done) return; done = true; clearTimeout(timer); node.remove(); next(); };
    const timer = setTimeout(finish, ms);
    current = { node, finish };
  }

  function onEvent(msg) {
    const m = byId[msg.match_id];
    const e = msg.event;
    if (!m) return;
    const side = m[e.side];
    if (e.type === "goal") {
      enqueue({ kind: "goal", color: sideColor(side) === "transparent" ? "#0f3d2e" : sideColor(side), team: sideName(side),
        line: [[HQ.scorerLine(e), minute(e)].filter(Boolean).join(" "), psTag(m)].filter(Boolean).join(", "), score: `${m.home_goals}–${m.away_goals}` });
    } else if (e.type === "red") {
      enqueue({ kind: "banner", card: "var(--red)", title: "Red card", text: [HQ.scorerName(e), sideName(side), minute(e), psTag(m)].filter(Boolean).join(", ") });
    }
  }

  async function onMessage(msg) {
    if (msg.type === "state") { await refresh(); return; }
    await refresh();
    const m = byId[msg.match_id];
    if (m && !onMyConsole(m)) return;  // the other TV shows its own match's takeovers
    if (msg.type === "event") onEvent(msg);
    else if (msg.type === "kickoff" && m) enqueue({ kind: "banner", title: "Kick-off", text: `${sideName(m.home)} v ${sideName(m.away)}${psTag(m) ? `, ${psTag(m)}` : ""}`, ms: 4500 });
    else if (msg.type === "fulltime" && m) enqueue({ kind: "banner", title: "Full time", text: `${sideName(m.home)} ${m.home_goals}–${m.away_goals} ${sideName(m.away)}${psTag(m) ? `, ${psTag(m)}` : ""}` });
    else if (msg.type === "clip" && replaysOn && m) {
      const e = m.events.find((x) => x.id === msg.event_id);
      if (e && e.type === "goal") enqueue({ kind: "replay", url: msg.url, color: sideColor(m[e.side]), text: [HQ.scorerLine(e), minute(e), sideName(m[e.side]), psTag(m)].filter(Boolean).join("  ") });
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
  setInterval(() => { if (showing) { prune(); updateSkip(); } }, 5000);  // the "more" count drops as items go stale
})();
