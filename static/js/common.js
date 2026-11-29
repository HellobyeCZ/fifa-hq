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

  function toast(msg, isError = false) {
    let t = document.getElementById("toast");
    if (!t) { t = document.createElement("div"); t.id = "toast"; t.setAttribute("role", "status"); document.body.appendChild(t); }
    t.textContent = msg;
    t.className = "show" + (isError ? " error" : "");
    clearTimeout(t._h);
    t._h = setTimeout(() => (t.className = ""), isError ? 4500 : 2200);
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

  return {
    api, live, esc, toast, index, store, sideName, playersLine, sideColor, minute, icon, scoreText, formatDuration,
    getPin: () => pin,
    setPin: (p) => { pin = p; p ? store.set("hq_pin", p) : store.del("hq_pin"); },
  };
})();
