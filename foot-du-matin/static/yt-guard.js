/* Repère les vidéos dont la chaîne interdit la lecture hors de YouTube.
 *
 * Certaines chaînes (beIN SPORTS, par exemple) bloquent leurs résumés sur les autres
 * sites pour des questions de droits. Le lecteur YouTube intégré le signale par un
 * événement onError (codes 101, 150, 152). On le capte pour :
 *  - basculer sur une autre version du même match quand il y en a une ;
 *  - sinon afficher un bouton « Ouvrir dans YouTube » au lieu du message d'erreur ;
 *  - mémoriser la vidéo (navigateur + serveur) pour ne plus la proposer en premier.
 */
window.YTGuard = (() => {
  const KEY = "fdm.blocked";
  const BLOCK_CODES = new Set([100, 101, 150, 152]);
  const validId = (id) => typeof id === "string" && /^[\w-]{6,20}$/.test(id);
  let blocked;
  try { blocked = new Set(JSON.parse(localStorage.getItem(KEY)) || []); } catch { blocked = new Set(); }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify([...blocked].slice(-2000))); } catch {} };

  // Ce que le serveur a déjà appris (depuis n'importe quel appareil)
  fetch("/api/blocked", { cache: "no-store" }).then((r) => r.ok ? r.json() : []).then((ids) => {
    if (Array.isArray(ids)) { ids.filter(validId).forEach((id) => blocked.add(id)); save(); }
  }).catch(() => {});

  const watchers = new Map(); // iframe -> { id, onBlocked }

  addEventListener("message", (e) => {
    let host = "";
    try { host = new URL(e.origin).hostname; } catch { return; }
    if (!/(^|\.)youtube(-nocookie)?\.com$/.test(host)) return;
    let d;
    try { d = typeof e.data === "string" ? JSON.parse(e.data) : e.data; } catch { return; }
    if (!d || d.event !== "onError") return;
    for (const [frame, w] of watchers) {
      if (!frame.isConnected) { watchers.delete(frame); continue; }
      if (frame.contentWindow !== e.source) continue;
      const code = Number(d.info);
      if (BLOCK_CODES.has(code)) { mark(w.id); watchers.delete(frame); w.onBlocked(code); }
    }
  });

  function mark(id) {
    if (!validId(id) || blocked.has(id)) return;
    blocked.add(id); save();
    fetch("/api/blocked", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }) }).catch(() => {});
  }

  /** Surveille un iframe YouTube (créé avec enablejsapi=1) et appelle onBlocked(code) s'il est bloqué. */
  function watch(frame, id, onBlocked) {
    watchers.set(frame, { id, onBlocked });
    const hello = () => {
      try { frame.contentWindow.postMessage(JSON.stringify({ event: "listening", id: 1, channel: "widget" }), "*"); } catch {}
    };
    frame.addEventListener("load", () => { hello(); setTimeout(hello, 500); setTimeout(hello, 1500); });
  }

  return { watch, mark, isBlocked: (id) => blocked.has(id) };
})();
