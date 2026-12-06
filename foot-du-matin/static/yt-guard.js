/* Repère les vidéos que leur chaîne interdit de lire hors de YouTube.
 *
 * Certaines chaînes (beIN SPORTS, LaLiga…) bloquent leurs résumés sur les autres sites
 * pour des questions de droits, ou dans certains pays. Le lecteur YouTube intégré le
 * signale par un événement onError (codes 100, 101, 150, 152).
 *
 * Deux usages :
 *  - watch()    : surveille le lecteur en cours et réagit s'il est bloqué ;
 *  - precheck() : charge chaque vidéo à l'avance dans un lecteur invisible (sans la lancer)
 *                 pour savoir avant que tu arrives dessus si elle passe dans l'appli.
 * Les vidéos bloquées sont mémorisées (navigateur + serveur) pour ne plus les proposer en premier.
 *
 * Gère aussi les deux plateformes : un identifiant YouTube fait toujours 11 caractères,
 * les autres viennent de Dailymotion (déjà filtrées côté serveur : lecture autorisée en France).
 * Sur iPhone, les liens YouTube ouvrent directement l'app YouTube.
 */
window.YTGuard = (() => {
  const KEY = "fdm.blocked", OK_KEY = "fdm.playable", OK_TTL = 12 * 3600e3;
  const BLOCK_CODES = new Set([100, 101, 150, 152]);
  const validId = (id) => typeof id === "string" && /^[\w-]{6,20}$/.test(id);
  const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) || d; } catch { return d; } };
  const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };

  const blocked = new Set(read(KEY, []));
  const playable = read(OK_KEY, {}); // id -> date de la dernière vérification réussie
  const saveBlocked = () => write(KEY, [...blocked].slice(-2000));

  // Ce que le serveur a déjà appris (depuis n'importe quel appareil)
  const synced = fetch("/api/blocked", { cache: "no-store" }).then((r) => r.ok ? r.json() : []).then((ids) => {
    if (Array.isArray(ids)) { ids.filter(validId).forEach((id) => blocked.add(id)); saveBlocked(); }
  }).catch(() => {});

  function mark(id) {
    if (!validId(id) || blocked.has(id)) return;
    blocked.add(id); saveBlocked();
    delete playable[id]; write(OK_KEY, playable);
    fetch("/api/blocked", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }) }).catch(() => {});
  }

  const isDM = (id) => !/^[\w-]{11}$/.test(id);
  const platform = (id) => isDM(id) ? "Dailymotion" : "YouTube";
  const watchUrl = (id) => isDM(id) ? `https://www.dailymotion.com/video/${encodeURIComponent(id)}`
    : `https://www.youtube.com/watch?v=${encodeURIComponent(id)}`;
  /** Miniature : size = "hq" (480 px) ou "mq" (320 px). */
  const thumb = (id, size = "hq") => isDM(id) ? `https://www.dailymotion.com/thumbnail/video/${encodeURIComponent(id)}`
    : `https://i.ytimg.com/vi/${encodeURIComponent(id)}/${size}default.jpg`;

  /** Adresse du lecteur intégré (YouTube ou Dailymotion). */
  function embedUrl(id, opts = {}) {
    if (isDM(id)) {
      const p = new URLSearchParams({ autoplay: opts.autoplay ?? "1", mute: opts.mute ?? "0", "queue-enable": "false", "sharing-enable": "false" });
      return `https://www.dailymotion.com/embed/video/${encodeURIComponent(id)}?${p}`;
    }
    const p = new URLSearchParams({ playsinline: "1", rel: "0", modestbranding: "1", enablejsapi: "1", origin: location.origin, ...opts });
    return `https://www.youtube.com/embed/${encodeURIComponent(id)}?${p}`;
  }

  // ---- Sur iPhone / iPad : les liens YouTube ouvrent l'app YouTube plutôt qu'une page web ----
  const iOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  document.addEventListener("click", (e) => {
    const a = e.target.closest?.("a[href]");
    if (!iOS || !a || e.defaultPrevented) return;
    let u;
    try { u = new URL(a.href); } catch { return; }
    if (!/(^|\.)youtube\.com$/.test(u.hostname) || !/^\/(watch|results)$/.test(u.pathname)) return;
    e.preventDefault();
    location.href = "youtube://www.youtube.com" + u.pathname + u.search;
    // App absente : on propose la version web (il faut un nouveau tap pour l'ouvrir)
    setTimeout(() => {
      if (document.hidden) return;
      let t = document.getElementById("yt-open-web");
      if (!t) {
        t = document.createElement("a"); t.id = "yt-open-web"; t.target = "_blank"; t.rel = "noopener";
        t.style.cssText = "position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:9999;background:#111;color:#fff;" +
          "padding:12px 18px;border-radius:999px;font:600 14px system-ui;text-decoration:none;box-shadow:0 6px 24px rgba(0,0,0,.4)";
        document.body.append(t);
      }
      t.href = u.href; t.textContent = "Ouvrir YouTube dans le navigateur ↗"; t.hidden = false;
      t.onclick = () => { t.hidden = true; };
      setTimeout(() => { t.hidden = true; }, 6000);
    }, 1500);
  }, true);

  // Messages du lecteur YouTube -> le bon iframe
  const listeners = new Map(); // contentWindow -> fn(event)
  addEventListener("message", (e) => {
    let host = "";
    try { host = new URL(e.origin).hostname; } catch { return; }
    if (!/(^|\.)youtube(-nocookie)?\.com$/.test(host)) return;
    const fn = listeners.get(e.source);
    if (!fn) return;
    let d;
    try { d = typeof e.data === "string" ? JSON.parse(e.data) : e.data; } catch { return; }
    if (d && d.event) fn(d);
  });
  function listen(frame, fn) {
    const hello = () => {
      if (!frame.contentWindow) return;
      listeners.set(frame.contentWindow, fn);
      try { frame.contentWindow.postMessage(JSON.stringify({ event: "listening", id: 1, channel: "widget" }), "*"); } catch {}
    };
    frame.addEventListener("load", () => { hello(); setTimeout(hello, 400); setTimeout(hello, 1200); setTimeout(hello, 2500); });
    return () => { if (frame.contentWindow) listeners.delete(frame.contentWindow); };
  }

  /** Surveille un iframe YouTube (créé avec enablejsapi=1) et appelle onBlocked(code) s'il est bloqué. */
  function watch(frame, id, onBlocked) {
    const stop = listen(frame, (d) => {
      if (d.event === "onError" && BLOCK_CODES.has(Number(d.info))) {
        stop(); mark(id); onBlocked(Number(d.info));
      }
    });
  }

  // ---- Vérification à l'avance, une vidéo à la fois, dans un lecteur invisible ----
  const queue = [];
  const subscribers = new Set();
  let running = false;
  function checkOne(id) {
    return new Promise((done) => {
      const f = document.createElement("iframe");
      f.setAttribute("aria-hidden", "true"); f.tabIndex = -1; f.title = "";
      f.style.cssText = "position:fixed;left:-9999px;top:0;width:320px;height:180px;border:0;opacity:0;pointer-events:none";
      f.src = embedUrl(id, { autoplay: "0", mute: "1", controls: "0" });
      let settled = false, readyTimer;
      const end = (res) => {
        if (settled) return; settled = true;
        clearTimeout(readyTimer); clearTimeout(maxTimer); stop(); f.remove(); done(res);
      };
      const stop = listen(f, (d) => {
        if (d.event === "onError") end(BLOCK_CODES.has(Number(d.info)) ? "blocked" : "unknown");
        // Prêt et pas d'erreur dans la foulée : la vidéo passe
        if (d.event === "onReady" && !readyTimer) readyTimer = setTimeout(() => end("ok"), 2500);
      });
      const maxTimer = setTimeout(() => end("unknown"), 12000);
      document.body.append(f);
    });
  }
  async function pump() {
    if (running) return;
    running = true;
    await synced;
    while (queue.length) {
      const id = queue.shift();
      if (blocked.has(id)) { subscribers.forEach((fn) => fn(id)); continue; }
      if (Date.now() - (playable[id] || 0) < OK_TTL) continue;
      const res = await checkOne(id);
      if (res === "ok") { playable[id] = Date.now(); write(OK_KEY, playable); }
      if (res === "blocked") { mark(id); subscribers.forEach((fn) => fn(id)); }
    }
    running = false;
  }
  /** Vérifie ces vidéos (dans l'ordre) et appelle onBlocked(id) pour chacune qui ne passe pas dans l'appli. */
  function precheck(ids, onBlocked) {
    if (onBlocked) subscribers.add(onBlocked);
    queue.length = 0;
    ids.filter((id) => validId(id) && !isDM(id)).forEach((id) => { if (!queue.includes(id)) queue.push(id); });
    pump();
  }

  return { watch, mark, precheck, embedUrl, watchUrl, thumb, platform, isDM, isBlocked: (id) => blocked.has(id) };
})();
