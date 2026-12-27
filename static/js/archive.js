// Archive: past tournaments (imported spreadsheets and archived live nights) and all-time stats by player.
(() => {
  const { api, esc } = HQ;
  const view = document.getElementById("view");
  document.getElementById("site-nav").innerHTML = HQ.siteNav("/archive");
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const OWN = "own goal";
  let list = null;
  const cache = {};

  const month = (held) => { const [y, m] = (held || "").split("-"); return m ? `${MONTHS[parseInt(m, 10) - 1]} ${y}` : held; };
  const team = (name) => esc(String(name || "").replace(/\s*&\s*/g, " & "));
  const mark = (m) => m.decided === "et" ? "aet" : m.decided === "pens"
    ? (m.pen_home !== null && m.pen_home !== undefined ? `${m.pen_home}–${m.pen_away} pens` : "pens") : "";

  function route() {
    const q = new URLSearchParams(location.search);
    const which = q.get("t") ? "t" : q.get("club") ? "club" : ["players", "clubs"].includes(q.get("view")) ? q.get("view") : "list";
    const tab = which === "club" ? "clubs" : which === "t" ? "list" : which;
    document.querySelectorAll(".switch a").forEach((a) => a.setAttribute("aria-current", a.dataset.view === tab ? "page" : "false"));
    if (which === "t") return showTournament(q.get("t"));
    if (which === "club") return showClub(q.get("club"));
    if (which === "clubs") return showClubs();
    if (which === "players") return showPlayers();
    return showList();
  }

  async function load(path) {
    try { return await api(path); } catch (e) { view.innerHTML = `<p class="empty">${esc(e.message)}</p>`; return null; }
  }

  // ---------------------------------------------------------------- list
  async function showList() {
    document.title = "Archive";
    list = list || await load("/api/archive");
    if (!list) return;
    if (!list.length) { view.innerHTML = `<p class="empty">Nothing in the archive yet. Finish a tournament and archive it from the HQ page.</p>`; return; }
    view.innerHTML = `<section><h2>Tournaments</h2><ul class="nights">${list.map((t) => `<li><a href="/archive?t=${encodeURIComponent(t.key)}">
        <span class="when">${esc(month(t.held))}</span>
        <span class="who"><span class="champ">${team(t.champion) || "No champion"}</span>
          ${t.final_score ? `<span class="final"> beat ${team(t.runner_up)} ${esc(t.final_score)}</span>`
            : t.runner_up ? `<span class="final"> won the league ahead of ${team(t.runner_up)}</span>` : ""}</span>
        <span class="pairs">${t.pairs} pairs</span></a></li>`).join("")}</ul></section>`;
  }

  // ---------------------------------------------------------------- one tournament
  async function showTournament(key) {
    const t = cache[key] || (cache[key] = await load(`/api/archive/${encodeURIComponent(key)}`));
    if (!t) return;
    const d = t.data;
    document.title = `${month(t.held)}: Archive`;
    const byName = Object.fromEntries(d.teams.map((x) => [x.name, x]));
    const kit = (name) => `<span class="kit" style="--c:${esc((byName[name] || {}).color || "")}"></span>`;
    const champ = byName[t.champion];
    let html = `<section class="title"><a class="back" href="/archive">◂ All tournaments</a>
      <h2>${esc(month(t.held))}</h2><span class="muted">${esc(t.name)}, ${t.pairs} pairs</span></section>`;
    if (champ) {
      html += `<section class="champs"><span class="chip chip-yellow" style="justify-self:start">Champions</span>
        <b>${team(champ.name)}</b>
        <span class="muted">${esc(champ.players.join(" and "))}${champ.club ? `, playing as ${esc(champ.club)}` : ""}${t.final_score ? `. Beat ${team(t.runner_up)} ${esc(t.final_score)} in the final.` : ""}</span></section>`;
    }
    d.stages.forEach((s, si) => {
      if (s.kind === "table") {
        html += `<section><h2>${esc(s.name)}</h2>${s.groups.map((g) => tableHtml(g, s.groups.length > 1, kit)).join("")}
          <p class="note">Extra-time or penalties win 2 pts, loss 1 pt.</p></section>`;
      } else {
        html += `<section><h2>${esc(s.name)}</h2>${s.rounds.map((r) => `<h3>${esc(r.name)}</h3><ul class="ties">${r.matches.map((i) => tieHtml(d.matches[i], kit)).join("")}</ul>`).join("")}</section>`;
      }
      const fx = d.matches.filter((m) => m.stage === si && s.kind === "table");
      if (fx.length) html += `<section><h2>${esc(s.name === "League" ? "Fixtures" : `${s.name} fixtures`)}</h2><ul class="fx">${fx.map((m) => fixtureHtml(m, kit)).join("")}</ul></section>`;
    });
    if (d.stats && d.stats.awards.length) html += `<section><h2>Awards</h2>${HQ.awardsHtml(d.stats.awards)}</section>`;
    html += `<section class="grid2"><div><h2>Top scorers</h2>${rankHtml(d.scorers, d.scorers_recorded, "goal")}</div>
      <div><h2>Red cards</h2>${rankHtml(d.reds, d.reds_recorded, "red")}</div></section>`;
    view.innerHTML = html;
    window.scrollTo(0, 0);
  }

  function tableHtml(g, titled, kit) {
    const adj = g.table.some((r) => r.adjust);
    return `${titled ? `<h3>${esc(g.name)}</h3>` : ""}<div class="scroll"><table>
      <thead><tr><th></th><th class="t">Team</th><th title="Played">P</th><th title="Won">W</th><th title="Drawn">D</th><th title="Lost">L</th>
      <th title="Goals for">GF</th><th title="Goals against">GA</th><th title="Goal difference">GD</th>${adj ? `<th title="Extra-time correction">+/-</th>` : ""}<th title="Points">Pts</th></tr></thead>
      <tbody>${g.table.map((r, i) => `<tr><td class="muted">${i + 1}</td><td class="t">${kit(r.team)}${team(r.team)}</td>
        <td>${r.p}</td><td>${r.w}</td><td>${r.d}</td><td>${r.l}</td><td>${r.gf}</td><td>${r.ga}</td><td>${r.gd > 0 ? "+" : ""}${r.gd}</td>
        ${adj ? `<td>${r.adjust ? (r.adjust > 0 ? "+" : "") + r.adjust : ""}</td>` : ""}<td class="pts">${r.pts}</td></tr>`).join("")}</tbody></table></div>`;
  }

  function tieHtml(m, kit) {
    const cls = (side) => (m.winner === side ? "win" : m.winner ? "lose" : "");
    const extra = [mark(m), m.note].filter(Boolean).join(", ");
    return `<li class="tie"><span class="h ${cls("home")}">${team(m.home)}</span>
      <span class="sc num">${m.hg}–${m.ag}${extra ? `<small>${esc(extra)}</small>` : ""}</span>
      <span class="${cls("away")}">${team(m.away)}</span></li>`;
  }

  function fixtureHtml(m, kit) {
    const extra = [m.group, mark(m), m.note].filter(Boolean).join(", ");
    return `<li><span class="time num">${esc(m.time || "")}</span><span class="h">${team(m.home)}</span>
      <span class="sc num">${m.hg}–${m.ag}</span><span>${team(m.away)}</span>
      ${extra ? `<span class="meta">${esc(extra)}</span>` : ""}</li>`;
  }

  function rankHtml(counts, recorded, type) {
    if (!recorded) return `<p class="empty">Not recorded that night.</p>`;
    const rows = Object.entries(counts || {}).filter(([p, n]) => p !== OWN && n > 0).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const own = (counts || {})[OWN];
    if (!rows.length && !own) return `<p class="empty">${type === "red" ? "No red cards." : "No goals recorded."}</p>`;
    return `<ol class="rank">${rows.map(([p, n]) => `<li><span><span class="ico ico-${type}"></span>${esc(p)}</span><span class="n">${n}</span></li>`).join("")}</ol>
      ${own ? `<p class="note">Own goals: ${own}</p>` : ""}`;
  }

  // ---------------------------------------------------------------- all-time
  async function showPlayers() {
    document.title = "All-time: Archive";
    const rows = await load("/api/archive/players");
    if (!rows) return;
    if (!rows.length) { view.innerHTML = `<p class="empty">Nothing in the archive yet.</p>`; return; }
    const dash = (v) => (v === null || v === undefined ? "—" : v);
    view.innerHTML = `<section><h2>All-time</h2><div class="scroll"><table>
      <thead><tr><th class="l">Player</th><th title="Tournaments played">Nights</th><th>Titles</th><th title="Reached the final">Finals</th><th title="Top three">Podiums</th>
        <th title="Golden boots: top scorer of a night, shared when level">Boots</th><th title="Matches played">Played</th><th title="Won, drawn, lost">W-D-L</th><th>Goals</th><th title="Goals per match, on nights with scorers written down">Per match</th><th>Reds</th><th class="l">Clubs</th></tr></thead>
      <tbody>${rows.map((r) => `<tr title="${esc(r.pairs.join(", "))}"><td class="l">${esc(r.player)}</td><td>${r.nights}</td><td>${r.titles || ""}</td><td>${r.finals || ""}</td><td>${r.podiums || ""}</td>
        <td>${r.boots || ""}</td><td>${r.played}</td><td>${r.won}-${r.drawn}-${r.lost}</td><td>${r.goal_nights ? r.goals : "—"}</td><td>${dash(r.goals_per_match)}</td><td>${r.red_nights ? r.reds : "—"}</td>
        <td class="wrap">${r.clubs.map((c) => `<a href="${clubHref(c.club)}">${esc(c.club)}</a>${c.nights > 1 ? ` ×${c.nights}` : ""}`).join(", ")}</td></tr>`).join("")}</tbody>
      </table></div>
      <p class="note">Goals and red cards only count nights where they were written down. Old spreadsheets counted a shoot-out win as one goal.</p></section>`;
  }

  // ---------------------------------------------------------------- clubs
  let clubs = null;
  const clubHref = (name) => `/archive?club=${encodeURIComponent(name)}`;
  const place = (f) => f === null || f === undefined ? "Out in the groups" : f === 1 ? "Champions" : f === 2 ? "Runner-up"
    : `${f}${{ 3: "rd" }[f] || "th"}`;
  const wdl = (c) => `${c.won}-${c.drawn}-${c.lost}`;

  async function loadClubs() { clubs = clubs || await load("/api/archive/clubs"); return clubs; }

  async function showClubs() {
    document.title = "Clubs: Archive";
    if (!await loadClubs()) return;
    if (!clubs.length) { view.innerHTML = `<p class="empty">No clubs in the archive yet.</p>`; return; }
    view.innerHTML = `<section><h2>Clubs</h2><div class="scroll"><table>
      <thead><tr><th class="l">Club</th><th title="Tournaments it was picked at">Nights</th><th class="l">Played by</th><th title="Matches played">Played</th>
        <th title="Won, drawn, lost">W-D-L</th><th title="Goals for and against">Goals</th><th>Titles</th><th title="Best finish">Best</th></tr></thead>
      <tbody>${clubs.map((c) => `<tr><td class="l"><a href="${clubHref(c.club)}">${esc(c.club)}</a></td><td>${c.nights}</td>
        <td class="wrap">${c.players.map((p) => `${esc(p.player)}${p.nights > 1 ? ` ×${p.nights}` : ""}`).join(", ")}</td>
        <td>${c.played}</td><td>${wdl(c)}</td><td>${c.gf}–${c.ga}</td><td>${c.titles || ""}</td><td>${c.best_finish ? esc(place(c.best_finish)) : "—"}</td></tr>`).join("")}</tbody>
      </table></div>
      <p class="note">Extra-time and penalty results count as wins and losses. Old spreadsheets counted a shoot-out win as one goal.</p></section>`;
  }

  async function showClub(name) {
    if (!await loadClubs()) return;
    list = list || await load("/api/archive");
    const c = clubs.find((x) => x.club === name);
    if (!c) { view.innerHTML = `<p class="empty">No club called ${esc(name)} in the archive. <a href="/archive?view=clubs">All clubs</a></p>`; return; }
    document.title = `${c.club}: Archive`;
    const pct = c.played ? Math.round((100 * c.won) / c.played) : 0;
    view.innerHTML = `<section class="title"><a class="back" href="/archive?view=clubs">◂ All clubs</a><h2>${esc(c.club)}</h2>
        <span class="muted">Picked at ${c.nights} of ${list ? list.length : "the"} tournaments</span></section>
      <section class="facts">
        <div><b>${c.titles}</b><span>Titles</span></div><div><b>${c.finals}</b><span>Finals</span></div>
        <div><b>${wdl(c)}</b><span>Won, drawn, lost</span></div><div><b>${pct}%</b><span>Matches won</span></div>
        <div><b>${c.gf}–${c.ga}</b><span>Goals for and against</span></div></section>
      <section><h2>Played by</h2><div class="chips">${c.players.map((p) => `<span class="chip">${esc(p.player)}${p.nights > 1 ? ` ×${p.nights}` : ""}</span>`).join("")}</div></section>
      <section><h2>Over time</h2><div class="scroll"><table>
        <thead><tr><th class="l">Tournament</th><th class="l">Pair</th><th class="l">Finish</th><th>Played</th><th>W-D-L</th><th>Goals</th></tr></thead>
        <tbody>${c.history.map((h) => `<tr><td class="l"><a href="/archive?t=${encodeURIComponent(h.key)}">${esc(month(h.held))}</a></td>
          <td class="l">${team(h.team)}</td><td class="l">${esc(h.finish ? place(h.finish) : h.out_in ? `Out in the ${h.out_in.toLowerCase()}` : place(null))}</td><td>${h.played}</td><td>${wdl(h)}</td><td>${h.gf}–${h.ga}</td></tr>`).join("")}</tbody>
      </table></div></section>`;
    window.scrollTo(0, 0);
  }

  // ---------------------------------------------------------------- navigation without page loads
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[href^='/archive']");
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    history.pushState(null, "", a.getAttribute("href"));
    route();
  });
  window.addEventListener("popstate", route);
  route();
})();
