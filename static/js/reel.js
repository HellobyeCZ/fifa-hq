// Highlights reel: plays every goal clip back to back and loops. New clips play next as soon as they arrive.
// Starts muted (browsers only autoplay without sound); the sound button turns it on.
HQ.Reel = (root, { fullscreen = false } = {}) => {
  const { esc, sideName, sideColor, minute } = HQ;
  root.classList.add("reel");
  root.innerHTML = `
    <video class="reel-video" playsinline muted autoplay preload="auto"></video>
    <div class="reel-cap" aria-live="polite"><span class="kit"></span><div><b class="who"></b><span class="what"></span></div></div>
    <div class="reel-bar">
      <button class="reel-b" data-r="prev" aria-label="Previous goal">◀◀</button>
      <button class="reel-b" data-r="play" aria-label="Pause">❚❚</button>
      <button class="reel-b" data-r="next" aria-label="Next goal">▶▶</button>
      <span class="reel-n num"></span>
      <button class="reel-b" data-r="sound" aria-label="Turn sound on">Sound off</button>
      ${fullscreen ? `<button class="reel-b" data-r="full" aria-label="Full screen">Full screen</button>` : ""}
    </div>
    <p class="reel-empty hidden">No goal clips yet. They appear here as soon as goals are recorded.</p>`;
  const video = root.querySelector("video");
  let items = [], idx = 0, queued = [], started = false;

  function build(st) {
    const played = st.matches.filter((m) => ["live", "finished", "confirmed"].includes(m.status))
      .sort((a, b) => (a.started_at || 0) - (b.started_at || 0) || a.seq - b.seq);
    const out = [];
    played.forEach((m) => {
      const score = { home: 0, away: 0 };  // the score right after each goal
      m.events.filter((e) => e.type === "goal")
        .sort((a, b) => (a.minute ?? 999) - (b.minute ?? 999) || a.id - b.id)
        .forEach((e) => {
        score[e.side] += 1;
        if (!e.clip_url) return;
        const side = m[e.side];
        const who = !e.player ? "Goal" : e.player.toLowerCase() === "own goal" ? "Own goal" : e.player;
        out.push({ url: e.clip_url, color: sideColor(side), who,
          what: [sideName(side), minute(e), `${sideName(m.home, true)} ${score.home}–${score.away} ${sideName(m.away, true)}`, m.label].filter(Boolean).join(" · ") });
      });
    });
    return out;
  }

  function show() {
    const it = items[idx];
    root.querySelector(".reel-empty").classList.toggle("hidden", !!it);
    root.querySelector(".reel-cap").classList.toggle("hidden", !it);
    root.querySelector(".reel-n").textContent = it ? `${idx + 1} / ${items.length}` : "";
    if (!it) { video.removeAttribute("src"); video.load(); return; }
    root.querySelector(".reel-cap .kit").style.setProperty("--c", it.color);
    root.querySelector(".reel-cap .who").textContent = it.who;
    root.querySelector(".reel-cap .what").textContent = it.what;
    if (!video.src.endsWith(it.url)) { video.src = it.url; video.play().catch(() => {}); }
  }

  function go(step) {
    if (!items.length) return;
    if (step > 0 && queued.length) {
      const url = queued.shift();
      const j = items.findIndex((x) => x.url === url);
      idx = j >= 0 ? j : (idx + 1) % items.length;
    } else {
      idx = (idx + step + items.length) % items.length;
    }
    show();
  }

  video.addEventListener("ended", () => go(1));
  video.addEventListener("error", () => setTimeout(() => go(1), 800));
  video.addEventListener("play", () => { root.querySelector('[data-r="play"]').textContent = "❚❚"; });
  video.addEventListener("pause", () => { root.querySelector('[data-r="play"]').textContent = "▶"; });
  root.addEventListener("click", (e) => {
    const b = e.target.closest("[data-r]");
    if (!b) return;
    const r = b.dataset.r;
    if (r === "prev") go(-1);
    else if (r === "next") go(1);
    else if (r === "play") video.paused ? video.play().catch(() => {}) : video.pause();
    else if (r === "sound") {
      video.muted = !video.muted;
      b.textContent = video.muted ? "Sound off" : "Sound on";
      b.setAttribute("aria-label", video.muted ? "Turn sound on" : "Turn sound off");
      if (!video.muted) video.play().catch(() => {});
    } else if (r === "full") {
      document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {});
    }
  });

  return {
    update(st) {
      const next = build(st);
      const current = items[idx] && items[idx].url;
      const known = new Set(items.map((x) => x.url));
      if (started) next.forEach((x) => { if (!known.has(x.url) && !queued.includes(x.url)) queued.push(x.url); });
      items = next;
      const j = current ? items.findIndex((x) => x.url === current) : -1;
      idx = j >= 0 ? j : Math.min(idx, Math.max(items.length - 1, 0));
      if (!started && items.length) started = true;
      if (j >= 0) {  // same clip still playing: refresh the caption only (a scorer may have been named)
        const it = items[idx];
        root.querySelector(".reel-cap .who").textContent = it.who;
        root.querySelector(".reel-cap .what").textContent = it.what;
        root.querySelector(".reel-n").textContent = `${idx + 1} / ${items.length}`;
      } else show();
    },
    count: () => items.length,
  };
};
