// Shared helpers for all pages: API calls, live connection, small DOM utilities.
const HQ = (() => {
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* storage unavailable */ } },
    del(k) { try { localStorage.removeItem(k); } catch (e) { /* storage unavailable */ } },
  };
  let pin = store.get("hq_pin") || "";

  async function api(path, { method = "GET", body } = {}) {
    const res = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json", "X-PIN": pin },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = null;
    try { data = await res.json(); } catch (e) { /* empty body */ }
    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      if (data && typeof data.detail === "string") msg = data.detail;
      else if (data && Array.isArray(data.detail)) msg = "Check the values you entered.";
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  // Live connection: calls onMessage(msg) for every server message and reconnects on its own.
  function live(onMessage, onStatus = () => {}) {
    let ws, ping, retry = 500;
    const open = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
      ws.onopen = () => { retry = 500; onStatus(true); onMessage({ type: "state" }); ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000); };
      ws.onmessage = (e) => { try { onMessage(JSON.parse(e.data)); } catch (err) { console.error(err); } };
      ws.onclose = () => { onStatus(false); clearInterval(ping); setTimeout(open, retry); retry = Math.min(retry * 2, 8000); };
      ws.onerror = () => ws.close();
    };
    open();
  }

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // A short message at the bottom. With `undo`, it carries an Undo button for a few seconds.
  function toast(msg, isError = false, undo = null) {
    let t = document.getElementById("toast");
    if (!t) { t = document.createElement("div"); t.id = "toast"; t.setAttribute("role", "status"); document.body.appendChild(t); }
    t.innerHTML = "";
    const text = document.createElement("span");
    text.textContent = msg;
    t.appendChild(text);
    if (undo) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "Undo";
      b.onclick = () => { t.className = ""; undo(); };
      t.appendChild(b);
    }
    t.className = "show" + (isError ? " error" : "");
    clearTimeout(t._h);
    t._h = setTimeout(() => (t.className = ""), isError ? 4500 : undo ? 6500 : 2200);
  }

  // A confirmation dialog for things that can't be undone. Resolves true when confirmed.
  function ask({ title, body = "", ok = "Confirm", danger = false }) {
    return new Promise((resolve) => {
      const d = document.createElement("dialog");
      d.className = "ask";
      d.innerHTML = `<h2></h2><p class="muted"></p><div class="acts"><button class="btn" value="no">Cancel</button>
        <button class="btn ${danger ? "btn-danger" : "btn-primary"}" value="yes"></button></div>`;
      d.querySelector("h2").textContent = title;
      d.querySelector("p").textContent = body;
      d.querySelector('[value="yes"]').textContent = ok;
      d.addEventListener("click", (e) => {
        const b = e.target.closest("button");
        if (b) d.close(b.value);
        else if (e.target === d) d.close("no");
      });
      d.addEventListener("close", () => { resolve(d.returnValue === "yes"); d.remove(); });
      document.body.appendChild(d);
      d.showModal();
      d.querySelector('[value="yes"]').focus();
    });
  }

  // The golden boot race: everybody in it, a bar per goal count, the leader in amber. `a` is the award from /api/stats.
  function bootHtml(a) {
    const goals = (x) => parseInt(x.value, 10) || 0;
    const top = goals(a);
    const row = (x, first) => `<li class="${first ? "first" : ""}"><span class="who"><b>${esc(x.name)}</b><span>${esc(x.pair)}</span></span>
      <span class="lane"><span class="bar" style="--c:${esc(x.color)};--share:${goals(x) / top}"></span><span class="n num">${goals(x)}</span></span></li>`;
    return `<ol class="race">${a.winners.map((w) => row({ ...w, value: a.value }, true)).join("")}${a.next.map((x) => row(x, false)).join("")}</ol>`;
  }

  // Every other award: its name, who has it, with what, and who is next.
  function awardsHtml(awards) {
    return `<ul class="awards">${awards.map((a) => `<li title="${esc(a.about)}"><div class="a-name">${esc(a.name)}</div>
      ${a.winners.map((w) => `<div class="a-win"><span class="kit" style="--c:${esc(w.color)}"></span>${esc(w.name)}</div>`).join("")}
      <div class="a-value">${esc(a.value)}${a.why ? `<span class="muted">, ${esc(a.why)}</span>` : ""}</div>
      ${a.detail ? `<div class="a-next">${esc(a.detail)}</div>` : ""}
      ${a.next.length ? `<div class="a-next">Next: ${a.next.map((x) => `${esc(x.name)} (${esc(x.value)})`).join(", ")}</div>` : ""}</li>`).join("")}</ul>`;
  }

  // The shared header: the pages people move between, the current one marked.
  const PAGES = [["/hq", "Control"], ["/screen", "Big screen"], ["/highlights", "Highlights"], ["/reel", "Reel"], ["/stats", "Stats"], ["/archive", "Archive"]];
  function siteNav(current) {
    return PAGES.map(([href, label]) => `<a href="${href}"${href === current ? ' aria-current="page"' : ""}>${label}</a>`).join("");
  }

  function index(state) {
    const byId = {};
    for (const m of state.matches) byId[m.id] = m;
    return byId;
  }

  // Team name for one side of a match, or where the team will come from ("Winner SF1").
  const sideName = (side, short = false) => side.team ? (short ? side.team.short : side.team.name) : (side.label || "TBD");
  const sideColor = (side) => (side.team ? side.team.color : "transparent");

  // "Kuba and Petr", but only when the team name doesn't already say it
  function playersLine(team) {
    if (!team || !team.players || !team.players.length) return "";
    const name = team.name.toLowerCase();
    return team.players.every((p) => name.includes(p.toLowerCase())) ? "" : team.players.join(" and ");
  }

  const minute = (e) => (e.minute === null || e.minute === undefined ? "" : `${e.minute}'`);
  const icon = (type) => `<span class="ico ico-${type}" aria-label="${type === "goal" ? "Goal" : type === "yellow" ? "Yellow card" : "Red card"}"></span>`;

  function scoreText(m) {
    if (m.status === "scheduled" || m.status === "bye") return "";
    let s = `${m.home_goals}–${m.away_goals}`;
    if (m.pen_home !== null && m.pen_away !== null) s += ` (${m.pen_home}–${m.pen_away} pens)`;
    return s;
  }

  function formatDuration(min) {
    const h = Math.floor(min / 60), m = min % 60;
    return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
  }

  // Controller colours (app/colours.py): a goal can carry the scorer's colour; a match links colours to people.
  const PALETTE = ["red", "blue", "violet", "yellow"];
  const colourName = (c) => (c ? c[0].toUpperCase() + c.slice(1) : "");
  const titleCase = (s) => s.toLowerCase().replace(/(^|[\s.\-'])([a-z])/g, (m, a, b) => a + b.toUpperCase());
  // Who scored: the person, else the controller colour ("Blue"), else "".
  const scorerName = (e) => (e.player ? (e.player.toLowerCase() === "own goal" ? "Own goal" : e.player) : colourName(e.color));
  // With the footballer the game named: "Kuba, as Mbappe".
  const scorerLine = (e) => [scorerName(e), e.footballer ? `as ${titleCase(e.footballer)}` : ""].filter(Boolean).join(", ");

  const clock = (ts) => { const d = new Date(ts * 1000); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };

  // The knockout as a pyramid: the first round on the left, the final on the right, each tie level with the
  // ties it comes from. A slot still waiting for its group shows who holds that place in the table now.
  // Placement matches (3rd, 5th) sit under it. Returns { html, projected } (projected: a slot was filled from
  // the current table).
  function bracket(st, byId, stage) {
    const ms = stage.rounds.flatMap((r) => r.matches).map((id) => byId[id]).filter(Boolean);
    if (!ms.length) return { html: "", projected: false };
    const roundOf = {};
    stage.rounds.forEach((r) => r.matches.forEach((id) => { roundOf[id] = r.name; }));
    const final = ms.find((m) => m.short_label === "F") || ms[ms.length - 1];
    const feeders = (m) => ["home", "away"].map((s) => m[s].src || "").filter((x) => x[0] === "W").map((x) => byId[+x.slice(1)]).filter(Boolean);
    // each column is a list of groups: the ties feeding one tie of the next column (empty keeps the spacing)
    const cols = [], inTree = new Set();
    for (let groups = [[final]]; groups.flat().length; groups = groups.flat().map(feeders)) {
      cols.unshift(groups);
      groups.flat().forEach((m) => inTree.add(m.id));
    }
    const order = { "3P": 0, "5P": 1, "7P": 2, P1: 3, P2: 4 };
    const extra = ms.filter((m) => !inTree.has(m.id) && m.status !== "bye")
      .sort((a, b) => (order[a.short_label] ?? 9) - (order[b.short_label] ?? 9));
    let projected = false;
    const two = st.tournament.consoles > 1;
    const side = (m, key) => {
      const s = m[key], t = s.team || s.projected, played = m.status !== "scheduled" && m.status !== "bye";
      if (!s.team && s.projected) projected = true;
      const cls = s.team ? (m.winner ? (m.winner === key ? "win" : "lose") : "") : s.projected ? "proj" : "tbd";
      const pen = m[`pen_${key}`];
      return `<div class="pt-side ${cls}"><span class="kit" style="--c:${esc(t ? t.color : "transparent")}"></span>
        <span class="pt-n">${esc(t ? t.name : s.label || "TBD")}${!s.team && s.projected ? `<small>${esc(s.label)}</small>` : ""}</span>
        ${played ? `<span class="pt-score"><b class="pt-g">${m[`${key}_goals`]}</b>${pen !== null
          ? `<span class="pt-pen${m.winner === key ? " won" : ""}" title="Penalties">${pen}</span>` : ""}</span>` : ""}</div>`;
    };
    const tie = (m) => {
      if (m.status === "bye") {
        const s = m.home.team ? m.home : m.away;
        return `<div class="pt bye"><div class="pt-meta">Bye</div><div class="pt-side"><span class="kit" style="--c:${esc(sideColor(s))}"></span><span class="pt-n">${esc(sideName(s))}</span></div></div>`;
      }
      const when = m.status === "live" ? `<span class="chip chip-live">Live</span>`
        : m.status === "finished" ? "Full time"
        : m.status === "confirmed" ? (m.pen_home !== null ? `${Math.max(m.pen_home, m.pen_away)}–${Math.min(m.pen_home, m.pen_away)} on penalties`
          : m.decided === "et" ? "After extra time" : "")
        : m.planned_start ? `${clock(m.planned_start)}${two ? `, PS4 ${m.console || 1}` : ""}` : "";
      return `<div class="pt${m.status === "live" ? " pitch" : ""}${m === final ? " final" : ""}">
        <div class="pt-meta"><span>${esc(m.label)}</span><span>${when}</span></div>${side(m, "home")}${side(m, "away")}</div>`;
    };
    const col = (groups, cls, title) => `<div class="pyr-col ${cls}"><h3>${esc(title)}</h3>
        <div class="pyr-ties">${groups.map((g) => `<div class="pyr-grp">${g.map(tie).join("")}</div>`).join("")}</div></div>`;
    const html = `<div class="pyr">${cols.map((groups, i) => col(groups, `${i === 0 ? "first" : ""} ${i === cols.length - 1 ? "last" : ""}`,
        roundOf[groups.flat()[0].id] || "")).join("")}${extra.length ? col([extra], "extra", "Placement") : ""}</div>`;
    return { html, projected };
  }

  return {
    bracket, clock, bootHtml, awardsHtml, PALETTE, colourName, scorerName, scorerLine, titleCase,
    api, live, esc, toast, ask, siteNav, index, store, sideName, playersLine, sideColor, minute, icon, scoreText, formatDuration,
    getPin: () => pin,
    setPin: (p) => { pin = p; p ? store.set("hq_pin", p) : store.del("hq_pin"); },
  };
})();
