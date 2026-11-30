// Highlights: match timelines, goal clips with download, goal of the tournament vote.
(() => {
  const { esc, sideName, sideColor, minute, icon, store } = HQ;
  let st = null, lastSig = "", pending = false;
  let voter = store.get("hq_voter");
  if (!voter) { voter = Math.random().toString(36).slice(2) + Date.now().toString(36); store.set("hq_voter", voter); }
  let myVote = parseInt(store.get("hq_vote") || "0", 10);
  const reel = HQ.Reel(document.getElementById("reel"));
  document.getElementById("site-nav").innerHTML = HQ.siteNav("/highlights");

  const kit = (side) => `<span class="kit" style="--c:${esc(sideColor(side))}"></span>`;

  function clipCard(m, e, withVote) {
    const side = m[e.side];
    const votes = st.votes[e.id] || 0;
    return `<div class="clip${withVote && myVote === e.id ? " mine" : ""}" data-ev="${e.id}">
      <video src="${esc(e.clip_url)}" controls playsinline preload="metadata"></video>
      <div class="cap">${kit(side)}<span>${esc(HQ.scorerLine(e) || "Goal")} ${minute(e)}</span></div>
      <div class="sub">${esc(sideName(m.home))} ${m.home_goals}–${m.away_goals} ${esc(sideName(m.away))}, ${esc(m.label)}</div>
      <div class="acts">
        <a class="btn" href="${esc(e.clip_url)}" download>Download</a>
        ${withVote ? `<button class="btn ${myVote === e.id ? "btn-primary" : ""}" data-vote="${e.id}">${myVote === e.id ? "Your vote" : "Vote"}</button>
        <span class="votes" data-votes="${e.id}">${votes} vote${votes === 1 ? "" : "s"}</span>` : ""}
      </div></div>`;
  }

  function matchHtml(m) {
    const side = (s, cls) => `<div class="s ${cls}">${kit(s)}<div><div class="n">${esc(sideName(s))}</div>${s.club ? `<div class="c">${esc(s.club)}</div>` : ""}</div></div>`;
    const status = m.status === "live" ? `<span class="chip chip-live">Live</span>` : m.status === "finished" ? `<span class="chip">To confirm</span>` : "";
    const tl = m.events.map((e) => {
      const what = `${icon(e.type)}<span>${esc(HQ.scorerLine(e) || (e.type === "goal" ? "Goal" : "Card"))}</span>`;
      return `<li><span class="h">${e.side === "home" ? what : ""}</span><span class="min">${minute(e) || "–"}</span><span class="a">${e.side === "away" ? what : ""}</span></li>`;
    }).join("");
    const clips = m.events.filter((e) => e.clip_url);
    return `<article class="match">
      <div class="mlabel">${esc(m.label)} ${status}</div>
      <div class="mrow">${side(m.home, "home")}<div class="sc">${m.home_goals}–${m.away_goals}${m.pen_home !== null ? `<span class="pens">${m.pen_home}–${m.pen_away} on penalties</span>` : m.decided === "et" ? `<span class="pens">after extra time</span>` : ""}</div>${side(m.away, "away")}</div>
      ${m.note ? `<p class="muted" style="text-align:center;margin:.4rem 0 0">${esc(m.note)}</p>` : ""}
      ${tl ? `<ol class="timeline">${tl}</ol>` : `<p class="muted">No goals or cards recorded.</p>`}
      ${clips.length ? `<div class="clips mclips">${clips.map((e) => clipCard(m, e, false)).join("")}</div>` : ""}
    </article>`;
  }

  function render(force = false) {
    const played = st.matches.filter((m) => ["live", "finished", "confirmed"].includes(m.status));
    const sig = JSON.stringify(played.map((m) => [m.id, m.status, m.home_goals, m.away_goals, m.pen_home, m.events.map((e) => [e.id, e.player, e.color, e.footballer, e.minute, e.clip])]));
    document.getElementById("t-name").textContent = `${st.tournament.name} highlights`;
    document.title = `${st.tournament.name}: Highlights`;
    // vote counts update in place so playing videos are not interrupted
    document.querySelectorAll("[data-votes]").forEach((el) => {
      const n = st.votes[el.dataset.votes] || 0;
      el.textContent = `${n} vote${n === 1 ? "" : "s"}`;
    });
    if (sig === lastSig && !force) return;
    // don't re-render under someone watching a clip (the reel keeps playing on its own)
    if ([...document.querySelectorAll("video:not(.reel-video)")].some((v) => !v.paused && !v.ended)) { pending = true; return; }
    lastSig = sig;
    pending = false;

    const goals = [];
    played.forEach((m) => m.events.forEach((e) => { if (e.type === "goal" && e.clip_url) goals.push([m, e]); }));
    document.getElementById("gott").classList.toggle("hidden", !goals.length);
    document.getElementById("gott-clips").innerHTML = goals.map(([m, e]) => clipCard(m, e, true)).join("");

    const ordered = [...played].sort((a, b) => (b.started_at || 0) - (a.started_at || 0));
    document.getElementById("matches").innerHTML = ordered.length
      ? ordered.map(matchHtml).join("")
      : `<p class="empty">Highlights appear here once matches are played. Goal clips are added automatically while video capture is running.</p>`;
  }

  async function refresh() {
    try {
      st = await HQ.api("/api/state");
      reel.update(st);
      document.getElementById("reel-sec").classList.toggle("hidden", !reel.count());
      render();
    } catch (e) { HQ.toast(e.message, true); }
  }

  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-vote]");
    if (!b) return;
    const id = parseInt(b.dataset.vote, 10);
    try {
      await HQ.api("/api/votes", { method: "POST", body: { voter, event_id: id } });
      myVote = id;
      store.set("hq_vote", String(id));
      HQ.toast("Vote saved");
      lastSig = "";
    } catch (err) { HQ.toast(err.message, true); }
  });
  const notReel = (e) => !(e.target.classList && e.target.classList.contains("reel-video"));
  document.addEventListener("pause", (e) => notReel(e) && pending && render(true), true);
  document.addEventListener("ended", (e) => notReel(e) && pending && render(true), true);

  HQ.live((msg) => { if (msg.type === "state") refresh(); }, (on) => document.getElementById("conn").classList.toggle("on", on));
})();
