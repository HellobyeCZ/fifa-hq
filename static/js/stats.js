// Stats and awards of the running tournament. Everything is worked out on the server (app/stats.py); this page sorts and draws.
(() => {
  const { api, esc } = HQ;
  const view = document.getElementById("view");
  document.getElementById("site-nav").innerHTML = HQ.siteNav("/stats");
  let s = null, t = null;
  const sort = { players: ["goals", -1], pairs: ["win_rate", -1] };
  const kit = (c) => `<span class="kit" style="--c:${esc(c)}"></span>`;
  const num = (v, unit = "") => (v === null || v === undefined ? "–" : `${v}${unit}`);
  const dec = (v) => (v === null || v === undefined ? "–" : v.toFixed(2));

  // [key, heading, what it means, how it is shown]
  const PLAYER = [["name", "Player", "", null], ["goals", "Goals", "Goals"], ["per_match", "Per match", "Goals per match", (p) => dec(p.per_match)], ["played", "Played", "Matches played"],
    ["won", "W-D-L", "Won, drawn, lost", (p) => `${p.won}-${p.drawn}-${p.lost}`], ["winning_goals", "Winning goals", "Goals that decided a match"],
    ["opening_goals", "First goals", "First goals of a match"], ["knockout_goals", "Knockout", "Goals in the knockout"], ["best_match", "Best match", "Most goals in one match"],
    ["hat_tricks", "Hat-tricks", "Matches with three goals or more"], ["streak", "Streak", "Matches in a row with a goal"], ["late_goals", "Late", "Goals from the 80th minute on"],
    ["fastest", "Fastest", "Earliest goal", (p) => num(p.fastest, "'")], ["pair_share", "Of the pair's", "Share of the pair's goals", (p) => num(p.pair_share, "%")],
    ["red", "Red cards", "Red cards"],
    ["footballer", "Favourite footballer", "In-game player with most of their goals", (p) => (p.footballer ? `${esc(p.footballer.name)} (${p.footballer.goals})` : "–")], ["points", "Points", "Points for Player of the tournament"]];
  const PAIR = [["name", "Pair", "", null], ["win_rate", "Wins", "Matches won", (r) => num(r.win_rate, "%")], ["played", "Played", "Matches played"], ["won", "W-D-L", "Won, drawn, lost", (r) => `${r.won}-${r.drawn}-${r.lost}`],
    ["gf", "Scored", "Goals scored"], ["ga", "Conceded", "Goals conceded"], ["gd", "Difference", "Goal difference", (r) => `${r.gd > 0 ? "+" : ""}${r.gd}`], ["gf_per_match", "Scored a match", "Goals scored per match", (r) => dec(r.gf_per_match)],
    ["ga_per_match", "Conceded a match", "Goals conceded per match", (r) => dec(r.ga_per_match)], ["clean_sheets", "Clean sheets", "Matches without conceding"], ["comebacks", "Comebacks", "Won after being behind"],
    ["unbeaten", "Unbeaten", "Longest run without losing"], ["red", "Red cards", "Red cards"]];
  const LOW_FIRST = new Set(["name", "ga", "ga_per_match", "fastest"]);

  function table(which, cols, rows, sub) {
    const [key, dir] = sort[which];
    const val = (r) => (key === "footballer" ? (r.footballer ? r.footballer.goals : null) : r[key]);
    const sorted = [...rows].sort((a, b) => {
      const x = val(a), y = val(b);
      if (x === null || y === null) return (x === null) - (y === null);
      return typeof x === "string" ? dir * x.localeCompare(y) : dir * (x - y);
    });
    const used = cols.filter(([k, , , show]) => k === "name" || ["goals", "played", "won"].includes(k) || rows.some((r) => (show && k !== "gd" ? r[k] !== null && r[k] !== undefined && r[k] !== 0 : r[k])));
    return `<div class="scroll"><table><thead><tr>${used.map(([k, label, about]) => `<th${k === key ? ` aria-sort="${dir < 0 ? "descending" : "ascending"}"` : ""}><button data-sort="${which}:${k}" title="${esc(about || label)}">${esc(label)}</button></th>`).join("")}</tr></thead>
      <tbody>${sorted.map((r) => `<tr>${used.map(([k, , , show]) => k === "name"
        ? `<td><div class="cell">${kit(r.color)}<span>${esc(r.name)}<small>${esc(sub(r))}</small></span></div></td>`
        : `<td class="${!show && !r[k] ? "zero" : ""}${k === key ? " on" : ""}">${show ? show(r) : num(r[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  function render() {
    const left = view.querySelectorAll(".scroll"), kept = [...left].map((x) => x.scrollLeft);
    document.title = `Stats: ${t.name}`;
    const T = s.totals, done = Boolean(t.champion);
    const head = `<section><h1>${esc(t.name)}</h1>${T.matches ? `<div class="totals"><span><b>${T.matches}</b>${T.matches === 1 ? "match" : "matches"}</span><span><b>${T.goals}</b>goals</span><span><b>${T.per_match}</b>a match</span>
      ${T.own_goals ? `<span><b>${T.own_goals}</b>own goals</span>` : ""}${T.red ? `<span><b>${T.red}</b>${T.red === 1 ? "red card" : "red cards"}</span>` : ""}</div>` : ""}
      ${T.unnamed ? `<p class="sub">${T.unnamed} of ${T.goals} goals have no scorer yet. Name them on the control page and they count here.</p>` : ""}</section>`;
    if (!T.matches) { view.innerHTML = `${head}<p class="sub">Nothing to count yet. The first awards appear when a result is confirmed.</p>`; return; }
    const boot = s.awards.find((a) => a.key === "boot"), rest = s.awards.filter((a) => a !== boot);
    const most = s.quarters ? Math.max(...s.quarters) : 0;
    view.innerHTML = `${head}
      ${boot ? `<section class="boot"><h2>Golden boot</h2>${HQ.bootHtml(boot)}${boot.why ? `<p class="sub">${esc(boot.winners.map((w) => w.name).join(" and "))}: ${esc(boot.why)}.</p>` : ""}</section>` : ""}
      ${rest.length ? `<section><h2>${done ? "Awards" : "Awards so far"}</h2>${HQ.awardsHtml(rest)}</section>` : ""}
      <section><h2>Players</h2>${table("players", PLAYER, s.players, (p) => p.pair)}</section>
      <section><h2>Pairs</h2>${table("pairs", PAIR, s.pairs, (r) => r.club || r.players.join(" and "))}</section>
      <div class="two">
        ${s.quarters ? `<section><h2>When the goals fell</h2><div class="when">${s.quarters.map((n, i) => `<div class="${n === most && n ? "most" : ""}"><b>${n}</b><i style="height:${(100 * n) / most}%"></i><span>${["1–15", "16–30", "31–45", "46–60", "61–75", "76+"][i]}</span></div>`).join("")}</div>
          ${T.with_minute < T.goals ? `<p class="sub">From the ${T.with_minute} goals with a minute.</p>` : ""}</section>` : ""}
        ${s.records.length ? `<section><h2>Records</h2><dl>${s.records.map((r) => `<div><dt>${esc(r.name)}</dt><dd>${esc(r.value)} <small>${esc(r.about)}</small></dd></div>`).join("")}</dl></section>` : ""}
        ${s.footballers.length ? `<section><h2>Scorers in the game</h2><ol class="plain">${s.footballers.map((f) => `<li><span>${esc(f.name)} ${f.by ? `<span class="muted">mostly by ${esc(f.by)}</span>` : ""}</span><b>${f.goals}</b></li>`).join("")}</ol></section>` : ""}
      </div>`;
    view.querySelectorAll(".scroll").forEach((x, i) => { x.scrollLeft = kept[i] || 0; });
  }

  view.addEventListener("click", (e) => {
    const b = e.target.closest("[data-sort]");
    if (!b) return;
    const [which, key] = b.dataset.sort.split(":");
    sort[which] = [key, sort[which][0] === key ? -sort[which][1] : LOW_FIRST.has(key) ? 1 : -1];
    render();
    view.querySelector(`[data-sort="${which}:${key}"]`).focus();
  });

  async function refresh() {
    try {
      const [state, stats] = await Promise.all([api("/api/state"), api("/api/stats")]);
      t = state.tournament;
      s = stats;
      render();
    } catch (e) { if (!s) view.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
  }
  HQ.live((msg) => { if (msg.type === "state") refresh(); });
  refresh();
})();
