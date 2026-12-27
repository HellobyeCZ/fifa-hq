// HQ control: run the live match, enter and correct results, manage teams and fixtures.
// Two layouts share this script: /hq on the laptop ("desk": matchday in three columns) and /remote on a phone (tabs).
(() => {
  const { api, esc, toast, sideName, sideColor, minute, icon, store } = HQ;
  const view = document.getElementById("view");
  const DESK = document.body.dataset.layout === "desk";
  const TABS = ["match", "fixtures", "standings", "teams", "share"];
  const TAB_KEY = DESK ? "hq_tab_desk" : "hq_tab";
  let st = null, byId = {}, net = null, formats = null;
  let tab = TABS.includes(store.get(TAB_KEY)) ? store.get(TAB_KEY) : "match";
  const drafts = {};                 // values typed into inputs, kept across re-renders
  const open = new Set();            // expanded fixtures
  let editingTeam = null, pendingRender = false, chosenFormat = null, chosenIp = null;
  const skipTally = new Set();
  let phoneConsole = 1;       // matches whose "Who scored?" prompt was skipped

  const dv = (k, d = "") => (k in drafts ? drafts[k] : d);
  const clearDrafts = (prefix) => Object.keys(drafts).forEach((k) => k.startsWith(prefix) && delete drafts[k]);
  const inp = (key, attrs = "", d = "") => `<input data-draft="${key}" value="${esc(dv(key, d))}" ${attrs}>`;

  // ------------------------------------------------------------------ undo
  // The last quick action can be taken back from the toast (or with U / Cmd+Z on the laptop).
  let undoLast = null;
  function done(msg, undo) {
    undoLast = undo || null;
    toast(msg, false, undo ? () => runUndo() : null);
  }
  async function runUndo() {
    const u = undoLast;
    undoLast = null;
    if (!u) return toast("Nothing to undo.");
    if (await act(u.fn)) toast(u.msg);
  }

  const kit = (side) => `<span class="kit" style="--c:${esc(sideColor(side))}"></span>`;

  async function act(fn, okMsg) {
    try {
      const r = await fn();
      if (okMsg) toast(okMsg);
      return r ?? true;
    } catch (e) {
      if (e.status === 401) { HQ.setPin(""); showGate(); }
      toast(e.message, true);
      return false;
    }
  }

  // ------------------------------------------------------------------ shared pieces
  function matchHead(m, withScore) {
    const side = (s, cls) => `<div class="s ${cls}">${kit(s)}<div><div class="n">${esc(sideName(s))}</div>
      ${s.club ? `<div class="c">${esc(s.club)}</div>` : HQ.playersLine(s.team) ? `<div class="c">${esc(HQ.playersLine(s.team))}</div>` : ""}</div></div>`;
    const mid = withScore ? `<div class="sc">${m.home_goals}–${m.away_goals}</div>` : `<div class="v">v</div>`;
    return `<div class="mh">${side(m.home, "home")}${mid}${side(m.away, "away")}</div>`;
  }

  function eventsList(m) {
    if (!m.events.length) return `<p class="muted">No events yet.</p>`;
    return `<ul class="events">${m.events.map((e) => `<li>
        <span class="m">${minute(e)}</span>${icon(e.type)}
        <span class="who">${esc(HQ.scorerLine(e) || (e.type === "goal" ? "Goal" : "Card"))}<small>${esc(sideName(m[e.side], true))}${!HAND() && e.source === "auto" ? ", auto" : ""}${!HAND() && e.color_source === "auto" ? ", colour from the video" : ""}</small></span>
        <span class="acts"><button class="btn btn-quiet" data-act="edit-ev" data-id="${e.id}" data-match="${m.id}">Edit</button>
        <button class="btn btn-quiet" data-act="del-ev" data-id="${e.id}" aria-label="Delete">Delete</button></span></li>`).join("")}</ul>`;
  }

  const etRule = () => st.tournament.group_draws === "extra_time";
  // How a result was decided: "" normal time, "et" extra time / golden goal, "pens" penalties.
  function decidedDefault(m, key) {
    if (`${key}d` in drafts) return drafts[`${key}d`];
    const h = dv(`${key}h`, String(m.home_goals)), a = dv(`${key}a`, String(m.away_goals));
    if (h !== "" && h === a && (m.knockout || etRule())) return "pens";
    return m.decided && !(m.decided === "pens" && h !== a) ? m.decided : "";
  }

  function resultForm(m, key, cta) {
    const dec = decidedDefault(m, key);
    const showPens = dec === "pens";
    const opt = (v, label) => `<label><input type="radio" name="dec-${key}" value="${v}" ${dec === v ? "checked" : ""}>${label}</label>`;
    return `<div class="stack" data-result="${key}" data-ko="${m.knockout ? 1 : 0}">
      <div class="seg" role="radiogroup" aria-label="How the match was decided">${opt("", "Normal time")}${opt("et", "Extra time")}${opt("pens", "Penalties")}</div>
      <div class="score-in">
        <label class="field">${esc(sideName(m.home))}${inp(`${key}h`, 'type="number" inputmode="numeric" min="0" max="99" class="num-in"', String(m.home_goals))}</label>
        <span class="dash">–</span>
        <label class="field" style="text-align:right">${esc(sideName(m.away))}${inp(`${key}a`, 'type="number" inputmode="numeric" min="0" max="99" class="num-in"', String(m.away_goals))}</label>
      </div>
      <div class="score-in pens ${showPens ? "" : "hidden"}">
        <label class="field">Penalties${inp(`${key}ph`, 'type="number" inputmode="numeric" min="0" max="99" class="num-in"', m.pen_home ?? "")}</label>
        <span class="dash">–</span>
        <label class="field" style="text-align:right">Penalties${inp(`${key}pa`, 'type="number" inputmode="numeric" min="0" max="99" class="num-in"', m.pen_away ?? "")}</label>
      </div>
      <label class="field">Note (optional)${inp(`${key}n`, 'maxlength="80" placeholder="e.g. golden goal"', m.note || "")}</label>
      <button class="btn btn-primary btn-block" data-act="result" data-id="${m.id}" data-key="${key}">${cta}</button>
    </div>`;
  }

  // ------------------------------------------------------------------ scorers (one per goal) and red cards
  const OWN = "own goal";
  const same = (a, b) => (a || "").trim().toLowerCase() === (b || "").trim().toLowerCase();
  const goalEvents = (m) => m.events.filter((e) => e.type === "goal")
    .sort((a, b) => (a.minute ?? 999) - (b.minute ?? 999) || a.created_at - b.created_at || a.id - b.id);

  // Who could have scored a goal for this side: the pair's players, anyone already named for that side, an own goal.
  function scorerOptions(m, side) {
    const names = [...((m[side].team && m[side].team.players) || [])];
    m.events.filter((e) => e.side === side && e.type === "goal" && e.player && !same(e.player, OWN))
      .forEach((e) => { if (!names.some((n) => same(n, e.player))) names.push(e.player); });
    return [...names, OWN];
  }

  function scorersForm(m) {
    const goals = goalEvents(m);
    const missing = m.home_goals + m.away_goals - goals.length;
    const rows = goals.map((e) => {
      const s = m[e.side];
      const opts = scorerOptions(m, e.side).map((p) => {
        const on = same(e.player, p);
        return `<button class="btn sg-opt${on ? " on" : ""}" data-act="pick" data-id="${e.id}" data-player="${esc(on ? "" : p)}"
          aria-pressed="${on}">${esc(p === OWN ? "Own goal" : p)}</button>`;
      }).join("");
      return `<div class="sg-row"><span class="sg-min num">${minute(e) || "–"}</span>${kit(s)}
        <span class="sg-who"><span class="sg-team">${esc(sideName(s, true))}</span>
          <span class="sg-meta">${HAND() ? "" : colourDots(`data-act="ev-colour" data-id="${e.id}"`, (c) => e.color === c, true)}${e.footballer ? `<span>as ${esc(HQ.titleCase(e.footballer))}</span>` : ""}</span></span>
        <div class="sg-opts">${opts}</div>
        ${e.clip_url && !HAND() ? `<a class="btn btn-quiet sg-clip" href="${esc(e.clip_url)}" target="_blank" rel="noopener">Clip</a>` : ""}</div>`;
    }).join("");
    const named = goals.filter((e) => e.player).length;
    return `<div class="stack scorers">
      ${goals.length ? `<p class="muted">${named} of ${goals.length} goal${goals.length === 1 ? "" : "s"} named. Tap the scorer of each goal.</p>${rows}` : `<p class="muted">No goals.</p>`}
      ${missing > 0 ? `<p class="muted">${missing} goal${missing === 1 ? " isn't" : "s aren't"} logged yet; ${missing === 1 ? "it appears" : "they appear"} here once the result is confirmed.</p>` : ""}
      ${redsForm(m)}</div>`;
  }

  // Four colour dots (one per controller colour); `attrs` go on every dot, `on(c)` says which is picked.
  function colourDots(attrs, on, small = false) {
    return `<span class="cdots${small ? " small" : ""}">${HQ.PALETTE.map((c) => `<button type="button" class="cdot ${c}" ${attrs} data-colour="${c}"
      aria-pressed="${on(c)}" aria-label="${HQ.colourName(c)}" title="${HQ.colourName(c)}"></button>`).join("")}</span>`;
  }

  // Who holds which controller colour in this match: a line per person, four dots each.
  function coloursRow(m) {
    if (HAND() || !m.home.team || !m.away.team) return "";
    const holder = (c) => (m.colours || {})[c] || "";
    const people = ["home", "away"].flatMap((side) => (m[side].team.players || []).map((p) => ({ side, p })));
    if (!people.length) return "";
    const suggested = !m.colours_set && Object.keys(m.colours || {}).length;
    return `<section class="colours"><h3>Colours</h3>
      ${suggested ? `<p class="note">From their last match. Tap to change.</p>` : ""}
      ${people.map(({ side, p }) => `<div class="cl-row"><span class="cl-name">${kit(m[side])}<span>${esc(p)}</span></span>
        ${colourDots(`data-act="link-colour" data-id="${m.id}" data-player="${esc(p)}"`, (c) => same(holder(c), p))}</div>`).join("")}
    </section>`;
  }

  // Red cards are counted per player, like the old "biggest sinner" sheet.
  const redNames = (m, side) => {
    const names = [...((m[side].team && m[side].team.players) || [])];
    m.events.filter((e) => e.side === side && e.type === "red" && e.player)
      .forEach((e) => { if (!names.some((n) => same(n, e.player))) names.push(e.player); });
    return names;
  };
  const redKey = (m, side, name) => `rd${m.id}:${side}:${name.toLowerCase()}`;
  function redCount(m, side, name) {
    const k = redKey(m, side, name);
    if (k in drafts) return parseInt(drafts[k], 10) || 0;
    return m.events.filter((e) => e.side === side && e.type === "red" && same(e.player, name)).length;
  }
  function redsForm(m) {
    const rows = ["home", "away"].flatMap((side) => redNames(m, side).map((p) => {
      const n = redCount(m, side, p);
      return `<div class="tl-row"><span>${esc(p)} <small class="muted">${esc(sideName(m[side], true))}</small></span>
        <button class="btn btn-quiet tl-b" data-act="red" data-id="${m.id}" data-side="${side}" data-name="${esc(p)}" data-d="-1" aria-label="One less red card for ${esc(p)}" ${n ? "" : "disabled"}>−</button>
        <span class="tl-n num">${n}</span>
        <button class="btn btn-quiet tl-b" data-act="red" data-id="${m.id}" data-side="${side}" data-name="${esc(p)}" data-d="1" aria-label="One more red card for ${esc(p)}">+</button></div>`;
    })).join("");
    if (!rows) return "";
    const changed = Object.keys(drafts).some((k) => k.startsWith(`rd${m.id}:`));
    return `<details class="reds"${changed ? " open" : ""}><summary>Red cards</summary>${rows}
      ${changed ? `<button class="btn btn-block" data-act="save-reds" data-id="${m.id}">Save red cards</button>` : ""}</details>`;
  }
  // ------------------------------------------------------------------ match sheet (results entered by hand)
  // One form for a whole match: the score, a line per goal, cards, extra time or penalties, a note. It edits a draft
  // (kept across re-renders until saved or discarded) and saves it in one go.
  const HAND = () => st.tournament.results_by === "hand";
  const sheets = {};                  // match id -> draft
  const sheetOpen = new Set();        // live matches whose sheet is shown

  // the match as a sheet was opened on, the same string as the server's sheet_base: a save from a sheet opened
  // before a goal was tapped elsewhere is refused
  const sheetBase = (m) => `${m.home_goals}-${m.away_goals}:${m.events.filter((e) => ["goal", "yellow", "red"].includes(e.type))
    .map((e) => e.id).sort((a, b) => a - b).join(",")}`;

  function freshDraft(m) {
    const ev = [...m.events].sort((a, b) => a.id - b.id);
    const goals = ev.filter((e) => e.type === "goal").map((e) => ({ id: e.id, side: e.side, player: e.player || "", minute: e.minute ?? "", footballer: e.footballer || "" }));
    for (const side of ["home", "away"]) {    // older results may have fewer goal rows than goals: one unnamed line each
      for (let n = goals.filter((g) => g.side === side).length; n < m[`${side}_goals`]; n++) goals.push({ id: null, side, player: "", minute: "", footballer: "" });
    }
    return {
      base: sheetBase(m), home_goals: m.home_goals, away_goals: m.away_goals, decided: m.decided || "", note: m.note || "",
      pen_home: m.pen_home ?? "", pen_away: m.pen_away ?? "", goals,
      cards: ev.filter((e) => e.type !== "goal").map((e) => ({ id: e.id, side: e.side, type: e.type, player: e.player || "", minute: e.minute ?? "" })),
    };
  }
  // what the sheet shows: the draft once something was changed, else the match as it is now
  const sheetDraft = (m) => sheets[m.id] || freshDraft(m);
  // the draft to change: kept from the first change until saved or discarded
  const editDraft = (m) => (sheets[m.id] = sheets[m.id] || freshDraft(m));
  const sheetDirty = (m) => !!sheets[m.id];
  const sheetCta = (m) => ({ live: "Save", finished: "Confirm result", scheduled: "Save result", confirmed: "Save corrected result" })[m.status] || "Save";

  function sheetForm(m) {
    const d = sheetDraft(m);
    const players = (side) => (m[side].team && m[side].team.players) || [];
    const sel = (key, value, options) => `<select data-sheet="${m.id}:${key}">${options.map(([v, label]) =>
      `<option value="${esc(v)}" ${same(v, value) ? "selected" : ""}>${esc(label)}</option>`).join("")}</select>`;
    const num = (key, value, attrs = "") => `<input type="number" inputmode="numeric" min="0" max="130" data-sheet="${m.id}:${key}" value="${esc(String(value))}" ${attrs}>`;
    const stepper = (side) => `<div class="ms-score-side">${kit(m[side])}<span class="ms-name">${esc(sideName(m[side], true))}</span>
      <button type="button" class="btn btn-quiet ms-step" data-act="ms-goal" data-id="${m.id}" data-side="${side}" data-d="-1" aria-label="One goal less for ${esc(sideName(m[side], true))}" ${d[`${side}_goals`] ? "" : "disabled"}>−</button>
      <span class="ms-n num">${d[`${side}_goals`]}</span>
      <button type="button" class="btn btn-quiet ms-step" data-act="ms-goal" data-id="${m.id}" data-side="${side}" data-d="1" aria-label="One goal more for ${esc(sideName(m[side], true))}">+</button></div>`;
    const goalLines = d.goals.map((g, i) => `<div class="ms-line">${kit(m[g.side])}
      <label class="field">Scorer${sel(`goals.${i}.player`, g.player, [["", "Not named"], ...players(g.side).map((p) => [p, p]), [OWN, "Own goal"]])}</label>
      <label class="field ms-min">Minute${num(`goals.${i}.minute`, g.minute, 'placeholder="–"')}</label>
      <label class="field">In-game player (optional)<input data-sheet="${m.id}:goals.${i}.footballer" value="${esc(g.footballer)}" maxlength="40" placeholder="e.g. Mbappe"></label></div>`).join("");
    const cardLines = d.cards.map((c, i) => `<div class="ms-line">
      <label class="field">Pair${sel(`cards.${i}.side`, c.side, ["home", "away"].map((s) => [s, sideName(m[s], true)]))}</label>
      ${c.type === "yellow" ? `<label class="field">Card${sel(`cards.${i}.type`, c.type, [["yellow", "Yellow"], ["red", "Red"]])}</label>` : ""}
      <label class="field">Player${sel(`cards.${i}.player`, c.player, [["", "Not named"], ...players(c.side).map((p) => [p, p])])}</label>
      <label class="field ms-min">Minute${num(`cards.${i}.minute`, c.minute, 'placeholder="–"')}</label>
      <button type="button" class="btn btn-quiet" data-act="ms-del-card" data-id="${m.id}" data-i="${i}">Remove</button></div>`).join("");
    const level = Number(d.home_goals) === Number(d.away_goals);
    const decOpt = (v, label) => `<label><input type="radio" name="ms-dec-${m.id}" value="${v}" ${d.decided === v ? "checked" : ""}>${label}</label>`;
    return `<div class="ms stack" data-ms="${m.id}">
      <div class="ms-score">${stepper("home")}${stepper("away")}</div>
      ${d.goals.length ? `<h4>Goals</h4>${goalLines}` : ""}
      <h4>Red cards</h4>${cardLines || `<p class="muted">No red cards.</p>`}
      <div class="row">${["home", "away"].map((s) => `<button type="button" class="btn btn-quiet" data-act="ms-add-card" data-id="${m.id}" data-side="${s}">Add a red card for ${esc(sideName(m[s], true))}</button>`).join("")}</div>
      ${m.status !== "live" ? `<div class="seg" role="radiogroup" aria-label="How the match was decided">${decOpt("", "Normal time")}${decOpt("et", "Extra time")}${decOpt("pens", "Penalties")}</div>
      ${d.decided === "pens" ? `<div class="score-in pens">
        <label class="field">Penalties${num("pen_home", d.pen_home, 'class="num-in"')}</label><span class="dash">–</span>
        <label class="field" style="text-align:right">Penalties${num("pen_away", d.pen_away, 'class="num-in"')}</label></div>` : ""}
      ${level && d.decided !== "pens" && (m.knockout || etRule()) ? `<p class="muted">A draw here goes to penalties: pick Penalties and enter the shoot-out.</p>` : ""}` : ""}
      <label class="field">Note (optional)<input data-sheet="${m.id}:note" value="${esc(d.note)}" maxlength="80" placeholder="e.g. golden goal"></label>
      <div class="row"><button class="btn btn-primary" data-act="ms-save" data-id="${m.id}">${sheetCta(m)}</button>
        ${sheetDirty(m) ? `<button type="button" class="btn btn-quiet" data-act="ms-discard" data-id="${m.id}">Discard changes</button>` : ""}</div>
    </div>`;
  }

  function sheetBody(m) {
    const d = sheetDraft(m);
    const n = (v) => (v === "" || v === null || v === undefined ? null : parseInt(v, 10));
    return {
      base: d.base, home_goals: d.home_goals, away_goals: d.away_goals, note: d.note.trim(),
      decided: d.decided || null, pen_home: d.decided === "pens" ? n(d.pen_home) : null, pen_away: d.decided === "pens" ? n(d.pen_away) : null,
      goals: d.goals.map((g) => ({ id: g.id || null, side: g.side, player: g.player, minute: n(g.minute), footballer: g.footballer.trim() })),
      cards: d.cards.map((c) => ({ id: c.id || null, side: c.side, type: c.type, player: c.player, minute: n(c.minute) })),
    };
  }

  // Warnings: a correction that no longer matches the bracket already played.
  function warnBox() {
    const w = st.warnings || [];
    if (!w.length) return "";
    return `<section class="panel warn" role="status"><h3 style="margin-top:0">The bracket no longer matches the results</h3>
      <ul>${w.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <p class="muted">The matches already played stay as they were.</p></section>`;
  }

  const needsScorers = (m) => m.events.filter((e) => e.type === "goal" && e.player).length < m.home_goals + m.away_goals;

  // ------------------------------------------------------------------ match recording (instead of the capture card)
  function videoBlock(m) {
    if (HAND()) return "";
    const j = (st.video_jobs || {})[m.id];
    if (j && j.state === "running") {
      return `<p class="video-job"><span class="chip">Reading the recording</span> ${j.goals} goal${j.goals === 1 ? "" : "s"} so far. ${esc(j.line)}</p>`;
    }
    const done = j ? (j.state === "done" ? `<p class="muted">Recording read: ${j.goals} goal${j.goals === 1 ? "" : "s"} found${j.goals ? ", each with a clip" : ""}.</p>`
      : `<p class="muted">Couldn't read the recording: ${esc(j.line)}</p>`) : "";
    if (!st.can_read_videos) return done;
    const hint = m.status === "scheduled" ? "Played without the capture card? Upload the recording: goals and clips are added, then you confirm the result."
      : m.status === "confirmed" ? "Upload the recording to add a clip to each goal (the score stays as confirmed)."
      : "Upload the recording to add the goals and clips it shows.";
    return `${done}<div class="row video-up"><label class="btn">Upload the match video<input type="file" accept="video/*" data-video="${m.id}" hidden></label>
      <span class="muted">${hint}</span></div>`;
  }

  function uploadVideo(id, file) {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/matches/${id}/video`);
    xhr.setRequestHeader("X-PIN", HQ.getPin());
    xhr.setRequestHeader("X-Filename", file.name);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) toast(`Uploading ${Math.round((100 * e.loaded) / e.total)}%`); };
    xhr.onload = () => {
      let msg = "Recording uploaded. Reading it now.";
      if (xhr.status >= 300) { try { msg = JSON.parse(xhr.responseText).detail; } catch (e) { msg = `Upload failed (${xhr.status})`; } }
      toast(msg, xhr.status >= 300);
    };
    xhr.onerror = () => toast("Upload failed: is FIFA HQ still running?", true);
    xhr.send(file);
  }

  // ------------------------------------------------------------------ Match tab
  function renderMatch() {
    const top = matchTop();
    if (!st.tournament.exists) return top;
    if (!two()) return top + consoleView(st.console_state[0]);
    // phone with two PS4s: a switch, one console at a time (the laptop shows both side by side)
    const pick = st.console_state.find((c) => c.console === phoneConsole) || st.console_state[0];
    const sw = `<div class="seg" role="tablist">${st.console_state.map((c) => `<label><input type="radio" name="ps-pick" value="${c.console}"
      ${c.console === pick.console ? "checked" : ""}>${psLabel(c.console)}${c.live_id ? ", live" : c.finished_id ? ", to confirm" : ""}</label>`).join("")}</div>`;
    return top + sw + consoleView(pick);
  }

  // Above the consoles: "no fixtures yet", or the champions and archiving.
  function matchTop() {
    const t = st.tournament;
    if (!t.exists) {
      return `<section class="panel stack"><h2>No fixtures yet</h2>
        <p>Add the teams, pick a format and create the fixtures.</p>
        <button class="btn btn-primary" data-act="tab" data-tab="teams">Set up teams</button></section>`;
    }
    let html = warnBox();
    if (t.champion) {
      html += `<section class="panel"><span class="chip chip-yellow">Champions</span>
        <h2 style="margin-top:.6rem;font-size:2.4rem">${esc(t.champion.name)}</h2>
        <p class="muted">Results can still be corrected under Fixtures.</p>
        ${t.archive_key
          ? `<p style="margin-top:.6rem">Archived. <a href="/archive?t=${encodeURIComponent(t.archive_key)}">Open in the archive</a></p>
             <button class="btn" data-act="archive">Update the archive</button>`
          : `<button class="btn btn-primary" style="margin-top:.6rem" data-act="archive">Archive this tournament</button>`}</section>`;
    }
    return html;
  }

  const two = () => st.tournament.consoles > 1;
  const psLabel = (c) => `PS4 ${c || 1}`;
  const hhmm = (ts) => { if (!ts) return ""; const d = new Date(ts * 1000); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };

  // One console: its live match, the match waiting for confirmation, or what's next on it.
  // The console the keyboard acts on (1 or 2); the laptop marks it.
  let activeConsole = 1;
  const isActive = (m) => !two() || (m.console || 1) === activeConsole;

  function consoleView(cs) {
    const live = byId[cs.live_id], fin = byId[cs.finished_id], nxt = byId[cs.next_id];
    let html = "";
    const last = st.recent_ids.map((id) => byId[id]).find((m) => (m.console || 1) === cs.console);
    if (last && !live && !fin && !skipTally.has(last.id) && needsScorers(last)) {
      html += `<section class="panel"><div class="row"><span class="chip">Last result</span><span class="label">${esc(last.label)}</span>
        <button class="btn btn-quiet" style="margin-left:auto" data-act="skip-tally" data-id="${last.id}">Skip</button></div>
        ${matchHead(last, true)}<h3>Who scored?</h3>${scorersForm(last)}</section>`;
    }
    if (live) html += liveView(live) + afterThis(cs.console, nxt ? [nxt] : [], "Next");
    else if (fin) html += confirmView(fin) + afterThis(cs.console, nxt ? [nxt] : [], "Next");
    else if (nxt) html += nextView(nxt);
    else if (!st.tournament.champion) html += `<section class="panel"><h2>Waiting</h2><p class="muted">The next match on ${psLabel(cs.console)} is decided when the current round is complete.</p></section>`;
    return `<div class="console-panel${two() && DESK && cs.console === activeConsole ? " active" : ""}">${html}</div>`;
  }

  const keyHint = (m, key) => (DESK && isActive(m) ? ` <kbd>${key}</kbd>` : "");

  function liveView(m) {
    const btn = (side, type) => {
      const s = m[side];
      return type === "goal"
        ? `<button class="goal-btn ${side}" style="--c:${esc(sideColor(s))}" data-act="add-ev" data-side="${side}" data-type="goal" data-match="${m.id}">Goal ${esc(sideName(s, true))}${keyHint(m, side === "home" ? "G" : "H")}</button>`
        : `<button class="btn" data-act="add-ev" data-side="${side}" data-type="red" data-match="${m.id}"><span class="ico ico-red"></span>Red card ${esc(sideName(s, true))}</button>`;
    };
    return `<section class="pitch live-match">
      <div class="row"><span class="chip chip-live">Live</span><span class="label">${esc(m.label)}</span>${m.clock ? `<span class="label num">${esc(m.clock)}</span>` : ""}</div>
      ${matchHead(m, true)}
      <div class="goal-btns">${btn("home", "goal")}${btn("away", "goal")}</div>
      <div class="card-btns">${btn("home", "card")}${btn("away", "card")}</div>
      <button class="btn btn-block end-btn" data-act="end" data-id="${m.id}">End match${keyHint(m, "E")}</button>
    </section>
    <section>
      <h3>Events</h3>${eventsList(m)}
      ${coloursRow(m)}
      ${HAND() ? (sheetOpen.has(m.id) || sheetDirty(m) ? `<h3>Match sheet</h3>${sheetForm(m)}`
        : `<button class="btn" data-act="ms-open" data-id="${m.id}">Match sheet: all goals and cards at once</button>`) : ""}
      ${HAND() ? "" : `<details><summary>Fix the score without adding an event</summary>
        <div class="stack"><div class="score-in">
          <label class="field">${esc(sideName(m.home))}${inp(`fix${m.id}h`, 'type="number" inputmode="numeric" min="0" max="99" class="num-in"', String(m.home_goals))}</label>
          <span class="dash">–</span>
          <label class="field" style="text-align:right">${esc(sideName(m.away))}${inp(`fix${m.id}a`, 'type="number" inputmode="numeric" min="0" max="99" class="num-in"', String(m.away_goals))}</label>
        </div><button class="btn" data-act="set-score" data-id="${m.id}">Save score</button></div>
      </details>`}
    </section>`;
  }

  function confirmView(m) {
    if (HAND()) {
      return `<section>
      <div class="row"><span class="chip">Full time</span><span class="label">${esc(m.label)}</span></div>
      ${matchHead(m, true)}
      <h3>Check and confirm</h3>${sheetForm(m)}
      <button class="btn btn-quiet" style="margin-top:.6rem" data-act="resume" data-id="${m.id}">Back to live</button>
    </section>`;
    }
    return `<section>
      <div class="row"><span class="chip">Full time</span><span class="label">${esc(m.label)}</span></div>
      ${matchHead(m, true)}
      <h3>Confirm the result</h3>
      ${resultForm(m, `cf${m.id}`, "Confirm result")}
      <h3>Scorers</h3>${scorersForm(m)}
      ${coloursRow(m)}
      <h3>Events</h3>${eventsList(m)}
      ${videoBlock(m)}
      <button class="btn btn-quiet" style="margin-top:.6rem" data-act="resume" data-id="${m.id}">Back to live</button>
    </section>`;
  }

  function nextView(m) {
    return `<section class="next-panel">
      <div class="row"><span class="chip chip-yellow">Next up</span><span class="label">${esc(m.label)}</span>
        ${m.planned_start ? `<span class="label num">planned for ${hhmm(m.planned_start)}</span>` : ""}</div>
      ${matchHead(m, false)}
      <div class="stack" style="margin-top:1.1rem">
        ${!m.home.club || !m.away.club ? `<p class="muted">Set each pair's club on the Teams tab; it stays the same all tournament.</p>` : ""}
        <button class="btn btn-primary btn-block" data-act="kickoff" data-id="${m.id}" data-console="${m.console || 1}" style="min-height:58px;font-size:1.15rem">Kick off${two() ? ` on ${psLabel(m.console)}` : ""}${keyHint(m, "K")}</button>
      </div>
      <details style="margin-top:.6rem" ${sheetDirty(m) ? "open" : ""}><summary>${HAND() ? "Enter the result" : "Enter the result without live tracking"}</summary>${HAND() ? sheetForm(m) : resultForm(m, `q${m.id}`, "Save result")}</details>
      ${videoBlock(m)}
    </section>
    ${coloursRow(m)}
    ${afterThis(m.console, [m], "After this")}`;
  }

  // The next few matches on one console (the timetable already has them in order).
  function afterThis(consoleNo, first, title) {
    const skip = new Set(first.map((x) => x.id));
    const later = [...first.filter((x) => title === "Next"), ...st.timetable_ids.map((id) => byId[id])
      .filter((x) => !skip.has(x.id) && (x.console || 1) === (consoleNo || 1))].slice(0, 3);
    if (!later.length) return "";
    return `<section><h3>${title}${two() ? ` on ${psLabel(consoleNo)}` : ""}</h3><ul class="after-this">${later.map((x) => `<li>
        <span class="num">${hhmm(x.planned_start)}</span>${kit(x.home)}<span>${esc(sideName(x.home))}</span><span class="muted">v</span><span>${esc(sideName(x.away))}</span>${kit(x.away)}</li>`).join("")}</ul></section>`;
  }

  // ------------------------------------------------------------------ Fixtures tab
  function renderFixtures() {
    if (!st.tournament.exists) return `<section class="panel"><h2>No fixtures yet</h2><p class="muted">Create them on the Teams tab.</p></section>`;
    const when = (m) => m.started_at || m.planned_start || 0;
    const played = st.matches.filter((m) => m.status !== "bye" && m.status !== "scheduled").sort((a, b) => when(a) - when(b));
    const upcoming = st.timetable_ids.map((id) => byId[id]);
    const t = st.tournament;
    const info = `<p class="muted">${two() ? "2 PS4s. " : ""}Group matches ${t.minutes_per_match} min, playoffs ${t.minutes_per_playoff} min${t.break_minutes ? `, ${t.break_minutes} min break before the playoffs` : ""}. Times move as matches finish.</p>`;
    const list = (ms) => (two() ? slotList(ms) : `<ul class="fx">${ms.map((m) => fixtureRow(m)).join("")}</ul>`);
    return `${warnBox()}${info}${played.length ? `<section><h3>Live and played</h3>${list(played)}</section>` : ""}
      ${upcoming.length ? `<section><h3>Coming up</h3>${list(upcoming)}</section>` : ""}`;
  }

  // Two PS4s: matches that start together share a row, one column per console.
  function slotList(ms) {
    const rows = [];
    for (const m of ms) {
      const t = m.started_at || m.planned_start || 0, c = m.console || 1;
      let r = rows.slice(-3).find((x) => !x.cells[c] && Math.abs(t - x.t) <= 300);
      if (!r) { r = { t, cells: {} }; rows.push(r); }
      r.cells[c] = m;
    }
    const cons = Array.from({ length: st.tournament.consoles }, (_, i) => i + 1);
    return `<div class="slots" style="--n:${cons.length}">
      <div class="slot slot-head"><span></span>${cons.map((c) => `<span>${psLabel(c)}</span>`).join("")}</div>
      ${rows.map((r) => `<div class="slot"><span class="slot-t num">${hhmm(r.t)}</span>
        ${cons.map((c) => r.cells[c] ? `<ul class="fx">${fixtureRow(r.cells[c], true)}</ul>` : `<span class="slot-free">${psLabel(c)} free</span>`).join("")}</div>`).join("")}
    </div>`;
  }

  function fixtureRow(m, inSlot = false) {
    const name = (s) => `<span class="${s.team ? "" : "tbd"}">${esc(sideName(s))}</span>`;
    const mid = m.status === "scheduled" ? `<span class="muted">v</span>` : `${m.home_goals}–${m.away_goals}`;
    const chip = { live: `<span class="chip chip-live">Live</span>`, finished: `<span class="chip">To confirm</span>`, confirmed: "", scheduled: "" }[m.status] || "";
    const pens = m.pen_home !== null ? `${m.pen_home}–${m.pen_away} on penalties` : m.decided === "et" ? "after extra time" : "";
    const isOpen = open.has(m.id);
    return `<li><button class="fx-row${inSlot ? " in-slot" : ""}" data-act="toggle-fx" data-id="${m.id}" aria-expanded="${isOpen}">
        ${inSlot ? "" : `<span class="seq num">${hhmm(m.started_at || m.planned_start) || m.seq}</span>`}
        <span class="t">${m.home.team ? `<span class="dot" style="--c:${esc(m.home.team.color)}"></span>` : ""}${name(m.home)}</span>
        <span class="mid">${mid}</span>
        <span class="t a">${name(m.away)}${m.away.team ? `<span class="dot" style="--c:${esc(m.away.team.color)}"></span>` : ""}</span>
        <span class="sub">${two() ? `<span class="chip ps">${psLabel(m.console)}</span>` : ""}${esc(m.label)}${pens ? `, ${pens}` : ""}${m.note ? `. ${esc(m.note)}` : ""} ${chip}</span>
      </button>${isOpen ? `<div class="fx-open">${fixtureActions(m)}</div>` : ""}</li>`;
  }

  function fixtureActions(m) {
    if (!m.home.team || !m.away.team) return `<p class="muted">Teams are decided by ${esc(m.home.label)} and ${esc(m.away.label)}.</p>`;
    if (m.status === "live" || m.status === "finished") return `<button class="btn" data-act="tab" data-tab="match">Open in Match</button>`;
    if (m.status === "scheduled") {
      const cs = st.console_state.find((c) => c.console === (m.console || 1));
      return `${cs && (cs.live_id || cs.finished_id) ? `<p class="muted">${psLabel(m.console)} is busy: finish and confirm its match before starting this one.</p>`
        : `<button class="btn btn-primary" data-act="kickoff" data-id="${m.id}" data-console="${m.console || 1}">Kick off${two() ? ` on ${psLabel(m.console)}` : ""}</button>`}
        <details ${sheetDirty(m) ? "open" : ""}><summary>${HAND() ? "Enter the result" : "Enter the result without live tracking"}</summary>${HAND() ? sheetForm(m) : resultForm(m, `fx${m.id}`, "Save result")}</details>
        ${videoBlock(m)}`;
    }
    if (HAND()) {
      return `${sheetForm(m)}
      <button class="btn btn-danger" data-act="reset-match" data-id="${m.id}">Reset match to not played</button>`;
    }
    return `${resultForm(m, `fx${m.id}`, "Save corrected result")}
      <h3>Scorers</h3>${scorersForm(m)}
      ${m.events.length ? `<details><summary>Events (${m.events.length})</summary>${eventsList(m)}</details>` : ""}
      ${videoBlock(m)}
      <button class="btn btn-danger" data-act="reset-match" data-id="${m.id}">Reset match to not played</button>`;
  }

  // ------------------------------------------------------------------ Standings (laptop only)
  function qualifyCount() {
    const f = st.tournament.format;
    if (!f) return 0;
    if (f.type === "league_playoff") return f.playoff;
    if (f.type === "groups_knockout") return f.advance;
    return 0;
  }

  function renderStandings() {
    if (!st.tournament.exists) return `<p class="muted">Tables appear once the fixtures are created.</p>`;
    const playing = playingIds();
    const q = qualifyCount();
    const active = st.stages.find((s) => !s.complete) || st.stages[st.stages.length - 1];
    const ordered = [active, ...st.stages.filter((s) => s !== active)];
    return ordered.map((s) => {
      if (s.kind !== "knockout") {
        return `<section><h3 style="margin-top:0">${esc(s.name)}</h3>${groupTables(s, q, playing)}</section>`;
      }
      return `<section><h3 style="margin-top:0">${esc(s.name)}</h3>${s.rounds.map((r) => `<div class="ko-round"><h3>${esc(r.name)}</h3>${r.matches.map((id) => koTie(byId[id])).join("")}</div>`).join("")}</section>`;
    }).join("");
  }

  function playingIds() {
    return new Set((st.console_state || []).flatMap((c) => [byId[c.live_id], byId[c.finished_id]]).filter(Boolean).flatMap((m) => [m.home.team?.id, m.away.team?.id]));
  }

  function groupTables(s, q, playing) {
        const tables = s.groups.map((g) => `<div class="grp">${s.groups.length > 1 ? `<h3>Group ${esc(g.grp)}</h3>` : ""}<table class="mini">
          <thead><tr><th></th><th class="t">Team</th><th title="Played">P</th><th title="Won">W</th><th title="Drawn">D</th><th title="Lost">L</th><th title="Goal difference">GD</th><th title="Points">Pts</th></tr></thead>
          <tbody>${g.table.map((r) => `<tr class="${r.pos <= q ? "q" : ""} ${playing.has(r.team_id) ? "playing" : ""}"><td class="muted">${r.pos}</td>
            <td class="t"><span class="tc"><span class="kit" style="--c:${esc(r.color)}"></span><span>${esc(r.name)}</span></span></td>
            <td>${r.p}</td><td>${r.w}</td><td>${r.d}</td><td>${r.l}</td><td>${r.gd > 0 ? "+" : ""}${r.gd}</td><td class="pts">${r.pts}</td></tr>`).join("")}</tbody></table></div>`).join("");
        const notes = [q ? (s.kind === "groups" ? (q === 1 ? "Group winners go through." : `Top ${q} go through.`) : `Top ${q} reach the ${q === 2 ? "final" : "playoffs"}.`) : "",
          st.tournament.group_draws === "extra_time" ? "Extra-time win 2 pts, loss 1 pt." : ""].filter(Boolean).join(" ");
        return `${tables}${notes ? `<p class="legend">${notes}</p>` : ""}`;
  }

  // Standings tab: every table, and the knockout pyramid filled from the tables as they stand.
  function renderStandingsTab() {
    if (!st.tournament.exists) return `<section class="panel"><h2>No fixtures yet</h2><p class="muted">Tables and the bracket appear once the fixtures are created.</p></section>`;
    const q = qualifyCount(), playing = playingIds();
    const ko = st.stages.find((s) => s.kind === "knockout");
    const koFirst = ko && ko.started;
    const parts = st.stages.filter((s) => s.kind !== "knockout").map((s) => `<section class="tables-sec"><h2>${esc(s.name)}</h2>
      <div class="table-grid">${groupTables(s, q, playing)}</div></section>`);
    if (ko) {
      const b = HQ.bracket(st, byId, ko);
      const note = b.projected ? `<p class="muted">Places still open are filled from the tables as they stand now.</p>` : "";
      parts[koFirst ? "unshift" : "push"](`<section class="ko-sec"><h2>${esc(ko.name)}</h2>${note}${b.html}</section>`);
    }
    return warnBox() + parts.join("");
  }

  function koTie(m) {
    if (m.status === "bye") return "";
    const done = m.status === "confirmed" || m.status === "live" || m.status === "finished";
    const line = (side) => {
      const s = m[side], cls = !s.team ? (s.projected ? "proj" : "tbd") : m.winner ? (m.winner === side ? "win" : "lose") : "";
      const name = !s.team && s.projected ? `${esc(s.projected.name)} <small>${esc(s.label)}</small>` : esc(sideName(s));
      return `<span class="tm ${cls}">${s.team ? kit(s) : kit({ team: s.projected })}<span>${name}</span></span><span class="g num">${done ? (side === "home" ? m.home_goals : m.away_goals) : ""}</span>`;
    };
    const extra = m.pen_home !== null ? `${m.pen_home}–${m.pen_away} on penalties` : m.decided === "et" ? "after extra time" : m.status === "live" ? "Live" : "";
    return `<div class="ko-tie">${line("home")}${line("away")}${extra ? `<small>${esc(extra)}</small>` : ""}</div>`;
  }

  // ------------------------------------------------------------------ Teams tab
  function renderTeams() {
    const t = st.tournament;
    const locked = t.exists;
    const list = st.teams.map((tm) => editingTeam === tm.id ? `<li>${teamForm(tm)}</li>` : `<li><div class="line">
        <span class="kit" style="--c:${esc(tm.color)}"></span>
        <div class="who"><b>${esc(tm.name)}</b><span class="muted">${esc([HQ.playersLine(tm) || (tm.players.length ? "" : "No players named"), tm.club ? `plays as ${tm.club}${tm.code ? ` (${tm.code})` : ""}` : "No club yet"].filter(Boolean).join(", "))}</span></div>
        <button class="btn btn-quiet" data-act="edit-team" data-id="${tm.id}">Edit</button>
        ${locked ? "" : `<button class="btn btn-quiet" data-act="del-team" data-id="${tm.id}">Remove</button>`}</div></li>`).join("");
    return `
      <section><h2>Teams (${st.teams.length})</h2>
        ${st.teams.length ? `<ul class="teams">${list}</ul>` : `<p class="muted">No teams yet. Each team is a fixed pair of players.</p>`}
        ${locked ? `<p class="muted" style="margin-top:.6rem">Names, players and colours can still be edited. To add or remove teams, start over below.</p>` : `
        <div class="panel stack" style="margin-top:1rem"><h3 style="margin:0">Add a team</h3>
          <div class="grid2"><label class="field">Player 1${inp("nt-p1", 'maxlength="30"')}</label><label class="field">Player 2${inp("nt-p2", 'maxlength="30"')}</label></div>
          <label class="field">Team name (optional)${inp("nt-name", 'maxlength="40" placeholder="Leave empty to use the players\' names"')}</label>
          <label class="field">Club in EA FC, the same all tournament (optional)${inp("nt-club", 'maxlength="40" placeholder="e.g. Real Madrid"')}</label>
          <button class="btn btn-primary" data-act="add-team">Add team</button>
        </div>`}
      </section>
      <section><h2>Format</h2>${locked ? `
        <p>${esc(t.format_text)}</p>
        <p class="muted">${t.played} of ${t.total} matches played.</p>
        <button class="btn btn-danger" style="margin-top:.6rem" data-act="start-over">Start over</button>
        <p class="muted">Deletes the fixtures and results but keeps the teams.</p>` : formatPicker()}
      </section>
      <section><h2>Settings</h2><div class="stack">
        <label class="field">Tournament name${inp("set-name", 'maxlength="60"', t.name)}</label>
        <div class="field"><span>Results</span>
          <div class="seg">${[["hand", "Entered by hand"], ["card", "With the capture card"]].map(([v, label]) => `<label><input type="radio" name="set-results" value="${v}" ${dv("set-results", t.results_by) === v ? "checked" : ""}>${label}</label>`).join("")}</div>
          <span class="muted">${dv("set-results", t.results_by) === "hand" ? "Every goal, scorer and card is typed in on the match sheet; clips and the capture card's parts are hidden." : "The capture agent logs goals and clips; the match sheet is replaced by the live tools."}</span></div>
        <div class="field"><span>PS4s playing at the same time</span>
          <div class="seg">${[1, 2].map((n) => `<label><input type="radio" name="set-consoles" value="${n}" ${String(dv("set-consoles", String(t.consoles))) === String(n) ? "checked" : ""}>${n === 1 ? "1 PS4" : "2 PS4s"}</label>`).join("")}</div></div>
        <div class="grid2">
          <label class="field">Start time${inp("set-start", 'type="time"', t.start_time || "")}</label>
          <label class="field">Break before the playoffs (min)${inp("set-break", 'type="number" inputmode="numeric" min="0" max="120"', String(t.break_minutes))}</label>
          <label class="field">Group match, with setup (min)${inp("set-min", 'type="number" inputmode="numeric" min="5" max="60"', String(t.minutes_per_match))}</label>
          <label class="field">Playoff match, with setup (min)${inp("set-po", 'type="number" inputmode="numeric" min="5" max="90"', String(t.minutes_per_playoff))}</label>
        </div>
        <label class="check"><input type="checkbox" id="set-et" ${dv("set-et", t.group_draws === "extra_time" ? "1" : "0") === "1" ? "checked" : ""}>Drawn group matches go to extra time (2 points for the winner, 1 for the loser)</label>
        <button class="btn" data-act="save-settings">Save settings</button></div>
      </section>`;
  }

  function teamForm(tm) {
    const k = `et${tm.id}`;
    return `<div class="stack">
      <label class="field">Team name${inp(`${k}name`, 'maxlength="40"', tm.name)}</label>
      <div class="grid2"><label class="field">Player 1${inp(`${k}p1`, 'maxlength="30"', tm.player1)}</label><label class="field">Player 2${inp(`${k}p2`, 'maxlength="30"', tm.player2)}</label></div>
      <div class="grid2"><label class="field">Club in EA FC${inp(`${k}club`, 'maxlength="40" placeholder="e.g. Real Madrid"', tm.club || "")}</label>
        <label class="field">Code on the score display${inp(`${k}code`, 'maxlength="12" placeholder="e.g. RMA or PARIS SG"', tm.code || "")}</label></div>
      <div class="row"><label class="field" style="flex:1">Short code${inp(`${k}short`, 'maxlength="4"', tm.short)}</label>
        <label class="field">Colour<input type="color" data-draft="${k}color" value="${esc(dv(`${k}color`, tm.color))}"></label></div>
      <div class="grid2"><button class="btn" data-act="cancel-team">Cancel</button><button class="btn btn-primary" data-act="save-team" data-id="${tm.id}">Save team</button></div>
    </div>`;
  }

  function formatPicker() {
    if (st.teams.length < 2) return `<p class="muted">Add at least two teams to see the formats.</p>`;
    if (!formats || formats.teams !== st.teams.length) { loadFormats(); return `<p class="muted">Loading formats…</p>`; }
    const opts = formats.options;
    if (!chosenFormat || !opts.some((o) => JSON.stringify(o.format) === chosenFormat)) chosenFormat = JSON.stringify(opts[0].format);
    // 7 or 8 pairs: two plain questions (who goes to the playoffs; with 2 PS4s, where the groups play), the rest folded
    const n = st.teams.length;
    const twoGroups = opts.filter((o) => o.format.type === "groups_knockout" && o.format.groups === 2);
    const asked = (n === 7 || n === 8) && twoGroups.length;
    const ADV = { 4: n === 7 ? "Everyone (the winner of the group of 4 goes straight to the semi-finals)" : "Everyone",
      3: "The best 3 of each group", 2: "The best 2 of each group", 1: "Group winners only" };
    const card = (o) => {
      const key = JSON.stringify(o.format);
      const title = asked && o.format.type === "groups_knockout" && o.format.groups === 2 ? ADV[o.format.advance] : o.description;
      return `<label class="opt"><input type="radio" name="fmt" value="${esc(key)}" ${key === chosenFormat ? "checked" : ""}>
        <span><b>${esc(title)}</b>${o.recommended ? ` <span class="chip chip-yellow">Recommended</span>` : ""}
        ${asked && title !== o.description ? `<span class="meta" style="display:block">${esc(o.description)}</span>` : ""}
        <span class="meta" style="display:block">${o.matches} matches, about ${HQ.formatDuration(o.minutes)}</span></span></label>`;
    };
    const chosenIsGroups = twoGroups.some((o) => JSON.stringify(o.format) === chosenFormat);
    const own = dv("fx-own", "own");
    const where = two() && chosenIsGroups ? `<div class="field"><span>Groups on the PS4s</span><div class="seg">
        <label><input type="radio" name="fx-own" value="own" ${own === "own" ? "checked" : ""}>Each group on its own PS4</label>
        <label><input type="radio" name="fx-own" value="share" ${own === "share" ? "checked" : ""}>Both groups share both PS4s</label></div>
        <span class="muted">${own === "own" ? "Group A plays on PS4 1 and group B on PS4 2; the playoffs use both." : "Every match goes to whichever PS4 is free first."}</span></div>` : "";
    const list = asked
      ? `<h3 style="margin:0">Who goes to the playoffs?</h3><div class="opts">${[4, 3, 2, 1].map((a) => twoGroups.find((o) => o.format.advance === a)).filter(Boolean).map(card).join("")}</div>
        ${where}
        <details ${chosenIsGroups ? "" : "open"}><summary>Other formats</summary><div class="opts">${opts.filter((o) => !twoGroups.includes(o)).map(card).join("")}</div></details>`
      : `<div class="opts">${opts.map(card).join("")}</div>`;
    return `${list}
    ${(() => {
      const o = opts.find((x) => JSON.stringify(x.format) === chosenFormat) || {};
      return `${o.third_place_ok ? `<label class="check"><input type="checkbox" id="fx-3p" ${dv("fx-3p", "1") === "1" ? "checked" : ""}>3rd-place match (the semi-final losers)</label>` : ""}
        ${o.fifth_place_ok ? `<label class="check"><input type="checkbox" id="fx-5p" ${dv("fx-5p", "1") === "1" ? "checked" : ""}>${o.placement_matches
          ? "Matches for 5th to 8th place (the quarter-final losers play two more)" : "5th-place match (the quarter-final losers)"}</label>` : ""}`;
    })()}
    <label class="check"><input type="checkbox" id="shuffle" ${dv("shuffle", "1") === "1" ? "checked" : ""}>Random draw (unticked keeps the order the teams were added)</label>
    <p class="muted">Set the start time, match lengths and number of PS4s under Settings first: consoles are planned when the fixtures are created.</p>
    <button class="btn btn-primary btn-block" data-act="generate">Create fixtures</button>`;
  }

  async function loadFormats() {
    const r = await act(() => api("/api/formats"));
    if (r) { formats = r; render(); }
  }

  // ------------------------------------------------------------------ Share tab
  function renderShare() {
    if (!net) { loadNet(); return `<p class="muted">Finding the laptop's address…</p>`; }
    const ip = chosenIp && net.ips.includes(chosenIp) ? chosenIp : net.ips[0];
    const base = `http://${ip}:${net.port}`;
    const item = (path, title, text) => {
      const url = base + path;
      return `<div class="share"><img alt="QR code for ${esc(title)}" src="/api/qr?url=${encodeURIComponent(url)}">
        <div><h3 style="margin-top:0">${esc(title)}</h3><p class="muted">${esc(text)}</p><span class="url">${esc(url)}</span><br>
        <button class="btn btn-quiet" data-act="copy" data-url="${esc(url)}">Copy link</button></div></div>`;
    };
    return `<section><h2>Open on other screens</h2>
      <p class="muted">Every device must be on the same Wi-Fi as the laptop.</p>
      ${net.ips.length > 1 ? `<label class="field">Network address<select id="ip-pick">${net.ips.map((i) => `<option ${i === ip ? "selected" : ""}>${esc(i)}</option>`).join("")}</select></label>` : ""}
      <div class="shares">
      ${two() ? `${item("/screen", "Big screen, both PS4s", "One TV for the night: both live matches side by side, every goal and replay.")}
        ${item("/screen?console=1", "Big screen, PS4 1", "Live score, standings and replays for the TV of PS4 1.")}
        ${item("/screen?console=2", "Big screen, PS4 2", "The same for the TV of PS4 2.")}`
        : item("/screen", "Big screen", "Standings, live score and replays. Open it on the second screen.")}
      ${item("/highlights", "Highlights", "Clips, match timelines and the goal of the tournament vote. For everyone.")}
      ${HAND() ? "" : item("/reel", "Highlights reel", "Every goal clip back to back, on a loop. For a TV or any spare screen.")}
      ${item("/stats", "Stats and awards", "Golden boot, the other awards, every player and pair. For everyone.")}
      ${item("/archive", "Archive", "Past tournaments and all-time stats.")}
      ${item("/hq", "Control", "Run the tournament from a laptop or computer. Needs the PIN.")}
      ${item("/remote", "Phone control", "The same controls laid out for a phone, if you ever want them. Needs the PIN.")}
      </div></section>
      <section><button class="btn btn-quiet" data-act="logout">${DESK ? "Lock this computer" : "Lock this phone"}</button></section>`;
  }

  async function loadNet() {
    const r = await act(() => api("/api/network"));
    if (r) { net = r; render(); }
  }

  // ------------------------------------------------------------------ render
  function render() {
    if (!st) return;
    const a = document.activeElement;
    if (a && view.contains(a) && ["INPUT", "SELECT", "TEXTAREA"].includes(a.tagName)) { pendingRender = true; return; }
    pendingRender = false;
    document.getElementById("t-name").textContent = st.tournament.name;
    document.title = `${st.tournament.name}: HQ`;
    document.querySelectorAll("#tabs button").forEach((b) => b.setAttribute("aria-current", b.dataset.tab === tab ? "page" : "false"));
    view.className = DESK && tab === "match" ? "matchday" : `view-${tab}`;
    if (DESK && tab === "match") {
      view.classList.toggle("two", st.tournament.exists && two());
      const standings = `<div class="col side-col standings"><h2 class="col-title">Standings</h2>${renderStandings()}</div>`;
      // two PS4s: the consoles side by side and the tables; the full schedule has its own tab
      view.innerHTML = st.tournament.exists && two()
        ? st.console_state.map((cs, i) => `<div class="col"><h2 class="col-title">${psLabel(cs.console)}<small>${cs.console === activeConsole ? "keys act here" : `press ${cs.console} for keys`}</small></h2>${i === 0 ? matchTop() : ""}${consoleView(cs)}</div>`).join("") + standings
        : `<div class="col"><h2 class="col-title">Match</h2>${renderMatch()}</div>
          <div class="col side-col"><h2 class="col-title">Schedule</h2>${renderFixtures()}</div>${standings}`;
      return;
    }
    view.innerHTML = { match: renderMatch, fixtures: renderFixtures, standings: renderStandingsTab, teams: renderTeams, share: renderShare }[tab]();
  }

  async function refresh() {
    const r = await act(() => api("/api/state"));
    if (!r) return;
    st = r;
    byId = HQ.index(st);
    const names = new Set();
    st.teams.forEach((t) => t.players.forEach((p) => names.add(p)));
    document.getElementById("players").innerHTML = [...names].sort().map((n) => `<option value="${esc(n)}">`).join("");
    render();
  }

  view.addEventListener("focusout", () => setTimeout(() => {
    const a = document.activeElement;
    if (pendingRender && !(a && view.contains(a) && ["INPUT", "SELECT", "TEXTAREA"].includes(a.tagName))) render();
  }, 0));

  // A match sheet field: "matchId:path", path like "note" or "goals.2.minute"
  function sheetInput(el) {
    const [mid, path] = el.dataset.sheet.split(":");
    const m = byId[parseInt(mid, 10)];
    if (!m) return;
    const parts = path.split(".");
    let obj = editDraft(m);
    while (parts.length > 1) obj = obj[parts.shift()];
    obj[parts[0]] = el.value;
    if (path.endsWith(".side")) { obj.player = ""; el.blur(); render(); }    // a card moved to the other pair: its player list changes
  }

  view.addEventListener("input", (e) => {
    if (e.target.dataset.sheet) { sheetInput(e.target); return; }
    const k = e.target.dataset.draft;
    if (k) drafts[k] = e.target.value;
    const box = e.target.closest("[data-result]");
    // Only the two score fields move the default; a tap on the radios themselves is handled on "change".
    const scoreField = box && [`${box.dataset.result}h`, `${box.dataset.result}a`].includes(k);
    if (scoreField && !(`${box.dataset.result}d` in drafts)) syncDecided(box);
  });

  // Keep the Normal time / Extra time / Penalties choice and the shoot-out fields in step with the score typed.
  function syncDecided(box) {
    const key = box.dataset.result, m = byId[parseInt(box.querySelector("[data-act=result]").dataset.id, 10)];
    const dec = decidedDefault(m, key);
    box.querySelectorAll(`input[name="dec-${key}"]`).forEach((r) => { r.checked = r.value === dec; });
    box.querySelector(".pens").classList.toggle("hidden", dec !== "pens");
  }

  view.addEventListener("change", (e) => {
    if (e.target.dataset && e.target.dataset.sheet && e.target.tagName === "SELECT") { sheetInput(e.target); return; }
    if (e.target.name && e.target.name.startsWith("ms-dec-")) {
      const m = byId[parseInt(e.target.name.slice(7), 10)];
      if (m) { editDraft(m).decided = e.target.value; e.target.blur(); render(); }
      return;
    }
    if (e.target.dataset && e.target.dataset.video && e.target.files.length) {
      uploadVideo(parseInt(e.target.dataset.video, 10), e.target.files[0]);
      e.target.value = "";
    }
    if (e.target.name === "fmt") { chosenFormat = e.target.value; e.target.blur(); render(); }
    if (e.target.id === "shuffle") drafts.shuffle = e.target.checked ? "1" : "0";
    if (e.target.id === "set-et") drafts["set-et"] = e.target.checked ? "1" : "0";
    if (e.target.name === "ps-pick") { phoneConsole = parseInt(e.target.value, 10); render(); }
    if (["fx-3p", "fx-5p"].includes(e.target.id)) drafts[e.target.id] = e.target.checked ? "1" : "0";
    if (e.target.name === "set-consoles") drafts["set-consoles"] = e.target.value;
    if (e.target.name === "set-results") { drafts["set-results"] = e.target.value; render(); }
    if (e.target.name === "fx-own") { drafts["fx-own"] = e.target.value; }
    if (e.target.name && e.target.name.startsWith("dec-")) {
      const box = e.target.closest("[data-result]");
      drafts[`${box.dataset.result}d`] = e.target.value;
      box.querySelector(".pens").classList.toggle("hidden", e.target.value !== "pens");
    }
    if (e.target.id === "ip-pick") { chosenIp = e.target.value; render(); }
  });

  // ------------------------------------------------------------------ actions
  const intOrNull = (v) => (v === "" || v === undefined || v === null ? null : parseInt(v, 10));

  function resultBody(key, m) {
    const box = view.querySelector(`[data-result="${key}"]`);
    const val = (suffix, d) => {
      const el = box && box.querySelector(`[data-draft="${key}${suffix}"]`);
      return dv(`${key}${suffix}`, el ? el.value : d);
    };
    const body = { home_goals: intOrNull(val("h", m.home_goals)), away_goals: intOrNull(val("a", m.away_goals)) };
    if (body.home_goals === null || body.away_goals === null) return null;
    const checked = box && box.querySelector(`input[name="dec-${key}"]:checked`);
    const dec = `${key}d` in drafts ? drafts[`${key}d`] : checked ? checked.value : "";
    body.decided = dec || null;
    if (dec === "pens") {
      body.pen_home = intOrNull(val("ph", ""));
      body.pen_away = intOrNull(val("pa", ""));
    }
    body.note = val("n", m.note || "");
    return body;
  }

  view.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const id = b.dataset.id ? parseInt(b.dataset.id, 10) : null;
    const m = id ? byId[id] : null;
    switch (b.dataset.act) {
      case "tab": setTab(b.dataset.tab); break;
      case "kickoff":
        if (await act(() => api(`/api/matches/${id}/start`, { method: "POST", body: b.dataset.console ? { console: parseInt(b.dataset.console, 10) } : {} }))) {
          done(`Kicked off: ${sideName(m.home)} v ${sideName(m.away)}`, { msg: "Kick-off undone", fn: () => api(`/api/matches/${id}/reset`, { method: "POST" }) });
          setTab("match");
        }
        break;
      case "add-ev": openSheet({ matchId: parseInt(b.dataset.match, 10), side: b.dataset.side, type: b.dataset.type }); break;
      case "edit-ev": {
        const mm = byId[parseInt(b.dataset.match, 10)];
        const ev = mm.events.find((x) => x.id === id);
        openSheet({ matchId: mm.id, side: ev.side, type: ev.type, event: ev });
        break;
      }
      case "del-ev": {
        const mm = byId[parseInt(b.dataset.match, 10)];
        const ev = mm && mm.events.find((x) => x.id === id);
        const what = ev && ev.type === "goal" ? "Goal" : "Card";
        // a goal with a clip, or one in a confirmed match, can't come back: ask first
        if (!ev || ev.clip_url || mm.status === "confirmed") {
          const ok = await HQ.ask({ title: `Delete this ${what.toLowerCase()}?`, danger: true, ok: `Delete ${what.toLowerCase()}`,
            body: `${ev && ev.type === "goal" ? "It comes off the score. " : ""}${ev && ev.clip_url ? "Its clip is deleted too. " : ""}This can't be undone.` });
          if (ok) await act(() => api(`/api/events/${id}`, { method: "DELETE" }), `${what} deleted`);
          break;
        }
        if (await act(() => api(`/api/events/${id}`, { method: "DELETE" }))) {
          done(`${what} deleted`, { msg: `${what} restored`, fn: () => api(`/api/matches/${mm.id}/events`, { method: "POST",
            body: { type: ev.type, side: ev.side, player: ev.player_source === "color" ? "" : ev.player || "", minute: ev.minute,
              source: ev.source, color: ev.color || "", footballer: ev.footballer || "" } }) });
        }
        break;
      }
      case "set-score": {
        const h = intOrNull(dv(`fix${id}h`, m.home_goals)), a = intOrNull(dv(`fix${id}a`, m.away_goals));
        if (h === null || a === null) return toast("Enter both scores.", true);
        if (await act(() => api(`/api/matches/${id}/score`, { method: "POST", body: { home_goals: h, away_goals: a } }), "Score saved")) clearDrafts(`fix${id}`);
        break;
      }
      case "end":
        if (await act(() => api(`/api/matches/${id}/end`, { method: "POST" }))) {
          done(`Full time: ${sideName(m.home)} ${m.home_goals}–${m.away_goals} ${sideName(m.away)}`, { msg: "Back to live", fn: () => api(`/api/matches/${id}/resume`, { method: "POST" }) });
        }
        break;
      case "resume": await act(() => api(`/api/matches/${id}/resume`, { method: "POST" })); break;
      case "result": {
        const body = resultBody(b.dataset.key, m);
        if (!body) return toast("Enter both scores.", true);
        const before = m.status;
        if (await act(() => api(`/api/matches/${id}/result`, { method: "POST", body }))) {
          clearDrafts(b.dataset.key);
          skipTally.delete(id);
          const text = `Result confirmed: ${sideName(m.home)} ${body.home_goals}–${body.away_goals} ${sideName(m.away)}`;
          if (before === "finished") done(text, { msg: "Result back to unconfirmed", fn: () => api(`/api/matches/${id}/unconfirm`, { method: "POST" }) });
          else if (before === "scheduled") done(text, { msg: "Result removed", fn: () => api(`/api/matches/${id}/reset`, { method: "POST" }) });
          else done("Result corrected");
        }
        break;
      }
      case "pick": {
        const player = b.dataset.player;
        const ev = st.matches.flatMap((x) => x.events).find((x) => x.id === id);
        const back = ev && ev.player_source === "color" ? { player: "", color: ev.color } : { player: ev ? ev.player || "" : "" };
        if (await act(() => api(`/api/events/${id}`, { method: "PATCH", body: { player } }))) {
          done(player ? `Scorer: ${player === OWN ? "own goal" : player}` : "Scorer cleared",
            { msg: "Scorer changed back", fn: () => api(`/api/events/${id}`, { method: "PATCH", body: back }) });
        }
        break;
      }
      case "ev-colour": {
        const ev = st.matches.flatMap((x) => x.events).find((x) => x.id === id);
        const prev = ev ? ev.color || "" : "";
        const color = prev === b.dataset.colour ? "" : b.dataset.colour;
        if (await act(() => api(`/api/events/${id}`, { method: "PATCH", body: { color } }))) {
          done(color ? `Goal by ${HQ.colourName(color)}` : "Colour cleared",
            { msg: "Colour changed back", fn: () => api(`/api/events/${id}`, { method: "PATCH", body: { color: prev } }) });
        }
        break;
      }
      case "link-colour": {
        const prev = { ...(m.colours || {}) };
        const next = { ...prev }, c = b.dataset.colour, p = b.dataset.player;
        if (same(next[c], p)) delete next[c];            // tapping a person's own colour unlinks it
        else {
          for (const k of Object.keys(next)) if (same(next[k], p)) delete next[k];  // one colour per person
          next[c] = p;                                      // whoever had this colour loses it
        }
        if (await act(() => api(`/api/matches/${id}/colours`, { method: "PUT", body: { colours: next } }))) {
          done(same(next[c], p) ? `${HQ.colourName(c)} is ${p}` : `${HQ.colourName(c)} unlinked`,
            { msg: "Colours changed back", fn: () => api(`/api/matches/${id}/colours`, { method: "PUT", body: { colours: prev } }) });
        }
        break;
      }
      case "red": {
        const k = redKey(m, b.dataset.side, b.dataset.name);
        drafts[k] = String(Math.max(0, Math.min(9, redCount(m, b.dataset.side, b.dataset.name) + parseInt(b.dataset.d, 10))));
        render();
        break;
      }
      case "save-reds": {
        const reds = { home: {}, away: {} };
        for (const side of ["home", "away"]) redNames(m, side).forEach((p) => { reds[side][p] = redCount(m, side, p); });
        if (await act(() => api(`/api/matches/${id}/tally`, { method: "PUT", body: { goals: null, reds } }), "Red cards saved")) clearDrafts(`rd${id}:`);
        break;
      }
      case "skip-tally": skipTally.add(id); render(); break;
      case "ms-open": sheetOpen.add(id); render(); break;
      case "ms-goal": {
        const d = editDraft(m), side = b.dataset.side;
        if (b.dataset.d === "1") { d[`${side}_goals`] += 1; d.goals.push({ id: null, side, player: "", minute: "", footballer: "" }); }
        else if (d[`${side}_goals`] > 0) {
          d[`${side}_goals`] -= 1;
          const last = d.goals.map((g) => g.side).lastIndexOf(side);
          if (last >= 0) d.goals.splice(last, 1);
        }
        render();
        break;
      }
      case "ms-add-card": editDraft(m).cards.push({ id: null, side: b.dataset.side, type: "red", player: "", minute: "" }); render(); break;
      case "ms-del-card": editDraft(m).cards.splice(parseInt(b.dataset.i, 10), 1); render(); break;
      case "ms-discard": delete sheets[id]; sheetOpen.delete(id); render(); break;
      case "ms-save": {
        const body = sheetBody(m);
        const r = await act(() => api(`/api/matches/${id}/sheet`, { method: "PUT", body }));
        if (r) {
          delete sheets[id];
          sheetOpen.delete(id);
          const before = r.before;
          const text = m.status === "live" ? "Match sheet saved"
            : `${m.status === "confirmed" ? "Result corrected" : "Result confirmed"}: ${sideName(m.home)} ${body.home_goals}–${body.away_goals} ${sideName(m.away)}`;
          done(text, { msg: before.status === "scheduled" ? "Result removed" : "Match sheet changed back",
            fn: () => api(`/api/matches/${id}/sheet`, { method: "PUT", body: { ...before, status: undefined, base: r.after.base, restore_status: before.status } }) });
        } else if (sheets[id] && byId[id] && sheets[id].base !== sheetBase(byId[id])) {
          delete sheets[id];    // the match changed elsewhere: show it as it is now (the error says so)
          render();
        }
        break;
      }
      case "archive": {
        const r = await act(() => api("/api/archive/current", { method: "POST" }));
        if (r) toast(st.tournament.archive_key ? "Archive updated" : "Tournament archived");
        break;
      }
      case "reset-match":
        if (await HQ.ask({ title: "Reset this match?", danger: true, ok: "Reset match",
          body: "Its score, goals, cards and clips are deleted and it goes back to not played. This can't be undone." })) {
          await act(() => api(`/api/matches/${id}/reset`, { method: "POST" }), "Match reset");
        }
        break;
      case "toggle-fx": open.has(id) ? open.delete(id) : open.add(id); render(); break;
      case "add-team": {
        const p1 = dv("nt-p1").trim(), p2 = dv("nt-p2").trim();
        const name = dv("nt-name").trim() || [p1, p2].filter(Boolean).join(" & ");
        if (!name) return toast("Enter the players or a team name.", true);
        if (await act(() => api("/api/teams", { method: "POST", body: { name, player1: p1, player2: p2, club: dv("nt-club").trim() } }), `${name} added`)) { clearDrafts("nt-"); formats = null; }
        break;
      }
      case "edit-team": editingTeam = id; render(); break;
      case "cancel-team": clearDrafts(`et${editingTeam}`); editingTeam = null; render(); break;
      case "save-team": {
        const tm = st.teams.find((x) => x.id === id), k = `et${id}`;
        const body = { name: dv(`${k}name`, tm.name).trim(), player1: dv(`${k}p1`, tm.player1).trim(), player2: dv(`${k}p2`, tm.player2).trim(),
          short: dv(`${k}short`, tm.short).trim() || null, color: dv(`${k}color`, tm.color), club: dv(`${k}club`, tm.club || "").trim(),
          // a new club with an untouched code field: let the server suggest the new club's code
          code: `${k}code` in drafts || dv(`${k}club`, tm.club || "").trim() === (tm.club || "") ? dv(`${k}code`, tm.code || "").trim() : "" };
        if (await act(() => api(`/api/teams/${id}`, { method: "PUT", body }), "Team saved")) { clearDrafts(k); editingTeam = null; render(); }
        break;
      }
      case "del-team": {
        const tm = st.teams.find((x) => x.id === id);
        if (await HQ.ask({ title: `Remove ${tm ? tm.name : "this pair"}?`, danger: true, ok: "Remove pair", body: "You can add them again later." })) {
          if (await act(() => api(`/api/teams/${id}`, { method: "DELETE" }), "Pair removed")) formats = null;
        }
        break;
      }
      case "generate": {
        const fmt = JSON.parse(chosenFormat);
        const o = (formats.options || []).find((x) => JSON.stringify(x.format) === chosenFormat) || {};
        if (o.third_place_ok && dv("fx-3p", "1") === "1") fmt.third_place = true;
        if (o.fifth_place_ok && dv("fx-5p", "1") === "1") fmt.fifth_place = true;
        if (two() && fmt.type === "groups_knockout" && fmt.groups === 2 && dv("fx-own", "own") === "own") fmt.consoles_by_group = true;
        await act(() => api("/api/tournament/generate", { method: "POST", body: { format: fmt, shuffle: dv("shuffle", "1") === "1" } }), "Fixtures created");
        break;
      }
      case "start-over":
        if (await HQ.ask({ title: "Start over?", danger: true, ok: "Delete fixtures and results",
          body: `All fixtures, results and clips are deleted; the pairs stay.${st.tournament.champion && !st.tournament.archive_key ? " This tournament isn't in the archive yet: archive it first if you want to keep it." : ""} This can't be undone.` })) {
          if (await act(() => api("/api/tournament/reset", { method: "POST" }), "Fixtures deleted")) formats = null;
        }
        break;
      case "save-settings": {
        const t = st.tournament;
        const body = { tournament_name: dv("set-name", t.name), minutes_per_match: intOrNull(dv("set-min", t.minutes_per_match)),
          minutes_per_playoff: intOrNull(dv("set-po", t.minutes_per_playoff)), break_minutes: intOrNull(dv("set-break", t.break_minutes)),
          start_time: dv("set-start", t.start_time || ""), consoles: parseInt(dv("set-consoles", String(t.consoles)), 10),
          group_draws: dv("set-et", t.group_draws === "extra_time" ? "1" : "0") === "1" ? "extra_time" : "draw",
          results_by: dv("set-results", t.results_by) };
        if (await act(() => api("/api/settings", { method: "PUT", body }), "Settings saved")) { clearDrafts("set-"); formats = null; }
        break;
      }
      case "copy":
        try { await navigator.clipboard.writeText(b.dataset.url); toast("Link copied"); } catch (err) { toast(b.dataset.url); }
        break;
      case "logout": HQ.setPin(""); showGate(); break;
    }
  });

  // ------------------------------------------------------------------ event sheet
  const sheet = document.getElementById("sheet");
  const sform = document.getElementById("sheet-form");
  let sheetCtx = null;

  function openSheet(ctx) {
    sheetCtx = ctx;
    const m = byId[ctx.matchId];
    document.getElementById("sheet-title").textContent = ctx.event ? "Edit event" : ctx.type === "goal" ? "Goal" : "Red card";
    document.getElementById("sheet-side").innerHTML = ["home", "away"].map((s) =>
      `<label><input type="radio" name="side" value="${s}" ${s === ctx.side ? "checked" : ""}><span class="dot" style="--c:${esc(sideColor(m[s]))}"></span>${esc(sideName(m[s], true))}</label>`).join("");
    const type = ctx.event ? ctx.event.type : ctx.type;
    sform.querySelectorAll('input[name=type]').forEach((r) => {
      if (r.value === "yellow") r.parentNode.hidden = type !== "yellow";   // not tracked: only to edit one entered before
      r.checked = r.value === type; r.disabled = !!ctx.event && r.value !== type; });
    sform.player.value = ctx.event ? ctx.event.player : "";
    sform.minute.value = ctx.event && ctx.event.minute !== null ? ctx.event.minute : "";
    sform.footballer.value = ctx.event ? HQ.titleCase(ctx.event.footballer || "") : "";
    sform.color.value = ctx.event ? ctx.event.color || "" : "";
    sheetPlayers();
    sheet.showModal();
  }

  // The real people holding the controllers: the pair on the chosen side (and an own goal for goals).
  function sheetPlayers() {
    if (!sheetCtx) return;
    const m = byId[sheetCtx.matchId];
    const side = sform.querySelector("input[name=side]:checked").value;
    const type = sform.querySelector("input[name=type]:checked").value;
    const names = [...((m[side].team && m[side].team.players) || []), ...(type === "goal" ? [OWN] : [])];
    const box = document.getElementById("sheet-players");
    const who = document.getElementById("sheet-who");
    if (who) who.textContent = names.length ? `${type === "goal" ? "Who scored?" : "Who got the card?"} Pick to save straight away${DESK ? ", or press " + names.map((_, i) => i + 1).join(", ") : ""}` : "Who (optional)";
    box.innerHTML = names.map((p, i) => { const c = colourOf(m, p); return `<button type="button" class="btn sg-opt${same(sform.player.value, p) ? " on" : ""}" data-pick="${esc(p)}"
      aria-pressed="${same(sform.player.value, p)}">${c ? `<span class="dot" style="--c:var(--ctl-${c})"></span>` : ""}${esc(p === OWN ? "Own goal" : p)}${DESK ? ` <kbd>${i + 1}</kbd>` : ""}</button>`; }).join("")
      || `<span class="muted">Name the players on the Teams tab to pick them here.</span>`;
    // goals can also be logged by the scorer's controller colour: the match's links name them
    document.getElementById("sheet-colour-field").hidden = type !== "goal" || HAND();
    document.getElementById("sheet-colours").innerHTML = HQ.PALETTE.map((c) => {
      const who = (m.colours || {})[c];
      return `<button type="button" class="btn sg-opt${sform.color.value === c ? " on" : ""}" data-pick-colour="${c}" aria-pressed="${sform.color.value === c}">
        <span class="dot" style="--c:var(--ctl-${c})"></span>${esc(who || HQ.colourName(c))}</button>`;
    }).join("");
  }
  // the colour a person holds in this match ("" when not linked)
  const colourOf = (m, person) => Object.keys(m.colours || {}).find((c) => same(m.colours[c], person)) || "";
  function pickAndSave(name) {
    sform.player.value = name;
    const c = name === OWN ? "" : colourOf(byId[sheetCtx.matchId], name);
    if (c) sform.color.value = c;   // picking a person also tags the goal with their colour
    sheet.close("save");
  }
  function pickColourAndSave(c) {
    sform.color.value = c;
    sform.player.value = "";        // the link names the scorer (and follows if the link changes)
    sheet.close("save");
  }
  document.getElementById("sheet-colours").addEventListener("click", (e) => {
    const b = e.target.closest("[data-pick-colour]");
    if (b) pickColourAndSave(b.dataset.pickColour);
  });
  document.getElementById("sheet-players").addEventListener("click", (e) => {
    const b = e.target.closest("[data-pick]");
    if (b) pickAndSave(b.dataset.pick);
  });
  sheet.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" && e.target.type !== "radio") return;
    const picks = [...document.querySelectorAll("#sheet-players [data-pick]")];
    const n = parseInt(e.key, 10);
    if (n >= 1 && n <= picks.length) { e.preventDefault(); pickAndSave(picks[n - 1].dataset.pick); }
  });
  sform.addEventListener("change", (e) => { if (["side", "type"].includes(e.target.name)) sheetPlayers(); });
  sform.player.addEventListener("input", sheetPlayers);

  sheet.addEventListener("close", async () => {
    if (sheet.returnValue !== "save" || !sheetCtx) return;
    const side = sform.querySelector("input[name=side]:checked").value;
    const type = sform.querySelector("input[name=type]:checked").value;
    const minuteVal = intOrNull(sform.minute.value);
    if (sheetCtx.event) {
      await act(() => api(`/api/events/${sheetCtx.event.id}`, { method: "PATCH", body: { player: sform.player.value, minute: minuteVal, side, footballer: sform.footballer.value, ...(type === "goal" ? { color: sform.color.value } : {}) } }), "Event updated");
    } else {
      const m = byId[sheetCtx.matchId];
      const r = await act(() => api(`/api/matches/${sheetCtx.matchId}/events`, { method: "POST", body: { type, side, player: sform.player.value, minute: minuteVal, footballer: sform.footballer.value, ...(type === "goal" && sform.color.value ? { color: sform.color.value } : {}) } }));
      if (r && r.id) {
        const what = type === "goal" ? "Goal" : type === "red" ? "Red card" : "Yellow card";
        const who = sform.player.value === OWN ? "own goal" : sform.player.value
          || (type === "goal" && sform.color.value ? (m.colours || {})[sform.color.value] || HQ.colourName(sform.color.value) : "");
        done(`${what} for ${sideName(m[side], true)}${who ? `: ${who}` : ""}`,
          { msg: `${what} removed`, fn: () => api(`/api/events/${r.id}`, { method: "DELETE" }) });
      }
    }
    sheetCtx = null;
  });

  // ------------------------------------------------------------------ keyboard (laptop)
  const KEYS = [["G", "Goal for the home pair (left)"], ["H", "Goal for the away pair (right)"], ["1, 2, 3", "In the goal window: pick the scorer"],
    ["K", "Kick off the next match"], ["E", "End the live match"], ["U", "Undo the last action (also Cmd+Z)"], ["1, 2", "With two PS4s: which console the keys act on"], ["?", "This list"]];

  function showKeys() {
    const d = document.createElement("dialog");
    d.className = "ask";
    d.innerHTML = `<h2>Keyboard shortcuts</h2><div class="keys">${KEYS.map(([k, t]) => `<kbd>${k}</kbd><span>${t}</span>`).join("")}</div>
      <div class="acts"><button class="btn btn-primary" value="ok">Done</button></div>`;
    d.addEventListener("click", (e) => { if (e.target.closest("button") || e.target === d) d.close(); });
    d.addEventListener("close", () => d.remove());
    document.body.appendChild(d);
    d.showModal();
  }

  function onKey(e) {
    if (!DESK || !st || document.querySelector("dialog[open]")) return;
    const t = e.target;
    if (t && (["INPUT", "SELECT", "TEXTAREA"].includes(t.tagName) || t.isContentEditable)) return;
    const k = e.key.toLowerCase();
    if ((e.metaKey || e.ctrlKey) && k === "z") { e.preventDefault(); runUndo(); return; }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "?") { e.preventDefault(); showKeys(); return; }
    if (k === "u") { e.preventDefault(); runUndo(); return; }
    if (two() && (k === "1" || k === "2")) { activeConsole = parseInt(k, 10); render(); return; }
    const cs = (st.console_state || []).find((c) => c.console === activeConsole) || st.console_state[0];
    if (!cs) return;
    const live = byId[cs.live_id];
    const press = (sel) => { if (tab !== "match") setTab("match"); const b = view.querySelector(sel); if (b) b.click(); };
    if ((k === "g" || k === "h") && live) {
      e.preventDefault();
      openSheet({ matchId: live.id, side: k === "g" ? "home" : "away", type: "goal" });
    } else if (k === "e" && live) {
      e.preventDefault();
      press(`[data-act="end"][data-id="${live.id}"]`);
    } else if (k === "k" && !live && !cs.finished_id && cs.next_id) {
      e.preventDefault();
      press(`[data-act="kickoff"][data-id="${cs.next_id}"]`);
    }
  }
  document.addEventListener("keydown", onKey);
  const keysBtn = document.getElementById("keys-btn");
  if (keysBtn) keysBtn.addEventListener("click", showKeys);
  const siteNavEl = document.getElementById("site-nav");
  if (siteNavEl) {
    siteNavEl.innerHTML = HQ.siteNav("/hq");
    siteNavEl.querySelectorAll('a:not([href="/hq"])').forEach((a) => { a.target = "_blank"; a.rel = "noopener"; });
  }

  // ------------------------------------------------------------------ tabs, PIN, start
  function setTab(t) {
    tab = TABS.includes(t) ? t : "match";
    store.set(TAB_KEY, tab); window.scrollTo(0, 0); render();
  }
  document.getElementById("tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) setTab(b.dataset.tab); });

  const gate = document.getElementById("gate");
  function showGate() { gate.classList.remove("hidden"); setTimeout(() => document.getElementById("gate-pin").focus(), 50); }
  document.getElementById("gate-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    HQ.setPin(document.getElementById("gate-pin").value.trim());
    try {
      await api("/api/auth/check", { method: "POST" });
      gate.classList.add("hidden");
      document.getElementById("gate-pin").value = "";
      refresh();
    } catch (err) {
      HQ.setPin("");
      toast(err.status === 401 ? "Wrong PIN" : err.message, true);
    }
  });

  (async () => {
    try { await api("/api/auth/check", { method: "POST" }); } catch (err) { showGate(); }
    HQ.live((msg) => { if (msg.type === "state") refresh(); }, (on) => document.getElementById("conn").classList.toggle("on", on));
  })();
})();
