"""Serveur de Foot du matin : sert l'app web, l'API foot (scores, classements, fiches match)
et met à jour les résumés YouTube en tâche de fond."""
import http.server
import json
import os
import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import fetch_highlights
import football

PORT = int(os.environ.get("PORT", "8089"))
DATA = os.environ.get("DATA_FILE", "/data/data.json")
REFRESH_MINUTES = int(os.environ.get("REFRESH_MINUTES", "60"))
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
BLOCKED_FILE = os.path.join(os.path.dirname(os.path.abspath(DATA)), "blocked.json")
VIDEO_ID = re.compile(r"[\w-]{6,20}")
_blocked_lock = threading.Lock()


def load_blocked():
    """Vidéos que leur chaîne interdit de lire hors de YouTube (signalées par le lecteur)."""
    try:
        with open(BLOCKED_FILE) as f:
            return set(json.load(f))
    except Exception:
        return set()


def add_blocked(vid):
    with _blocked_lock:
        ids = load_blocked()
        if vid in ids:
            return
        ids.add(vid)
        tmp = BLOCKED_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(sorted(ids)[-5000:], f)
        os.replace(tmp, BLOCKED_FILE)


def refresher():
    while True:
        try:
            added, errors = fetch_highlights.update(DATA)
            print(f"[{datetime.now():%Y-%m-%d %H:%M}] {added} nouveaux résumés"
                  + (f", erreurs : {errors}" if errors else ""), flush=True)
        except Exception as e:
            print(f"[{datetime.now():%Y-%m-%d %H:%M}] échec de la mise à jour : {e}", flush=True)
        time.sleep(REFRESH_MINUTES * 60)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=STATIC, **kw)

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if url.path == "/data.json":
                try:
                    with open(DATA, "rb") as f:
                        data = json.load(f)
                except FileNotFoundError:
                    return self.send_json({"days": {}})
                blocked = load_blocked()
                for vids in data.get("days", {}).values():
                    for v in vids:
                        v["blocked"] = football.is_blocked(v, blocked)
                return self.send_json(data)

            if url.path == "/api/blocked":
                return self.send_json(sorted(load_blocked()))

            if url.path == "/api/leagues":
                return self.send_json([{"code": c, "name": n, "short": s, "table": t}
                                       for c, n, s, t in football.LEAGUES])

            if url.path == "/api/matches":
                day = q.get("date") or (datetime.now(football.PARIS) - timedelta(days=1)).strftime("%Y-%m-%d")
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                    return self.send_json({"error": "date invalide"}, 400)
                leagues, errors = football.matches_for(day)
                videos = football.load_videos(DATA)
                blocked = load_blocked()
                for lg in leagues:
                    for m in lg["matches"]:
                        football.attach_highlights(m, videos, blocked)
                if errors and not leagues and len(errors) >= len(football.LEAGUES):
                    return self.send_json({"error": "Source des scores injoignable", "details": errors[:3]}, 502)
                return self.send_json({"date": day, "leagues": leagues, "updatedAt": now_iso()})

            if url.path == "/api/standings":
                lg = q.get("league", "fra.1")
                if lg not in football.LEAGUE_NAME:
                    return self.send_json({"error": "ligue inconnue"}, 400)
                return self.send_json(football.standings(lg))

            if url.path == "/api/match":
                lg, eid = q.get("league", ""), q.get("id", "")
                if lg not in football.LEAGUE_NAME or not re.fullmatch(r"\d+", eid):
                    return self.send_json({"error": "paramètres invalides"}, 400)
                m = football.match_detail(lg, eid)
                return self.send_json(football.attach_highlights(m, football.load_videos(DATA), load_blocked()))
        except Exception as e:
            print(f"[{datetime.now():%H:%M}] {url.path} : {e}", flush=True)
            return self.send_json({"error": "Source des scores injoignable", "details": [str(e)]}, 502)

        if url.path.startswith("/api/"):
            return self.send_json({"error": "introuvable"}, 404)
        super().do_GET()

    def do_POST(self):
        if urllib.parse.urlparse(self.path).path != "/api/blocked":
            return self.send_json({"error": "introuvable"}, 404)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 200:
                raise ValueError
            vid = json.loads(self.rfile.read(n)).get("id", "")
            if not VIDEO_ID.fullmatch(vid) or not football.known_video(DATA, vid):
                raise ValueError
        except Exception:
            return self.send_json({"error": "requête invalide"}, 400)
        add_blocked(vid)
        return self.send_json({"ok": True})

    def end_headers(self):
        # Pages et scripts : le navigateur revérifie à chaque ouverture, pour voir tout de suite les mises à jour
        if not self.path.startswith("/api/") and not self.path.startswith("/data.json"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    os.makedirs(os.path.dirname(os.path.abspath(DATA)), exist_ok=True)
    threading.Thread(target=refresher, daemon=True).start()
    print(f"Foot du matin : http://localhost:{PORT} (scores : {football.SOURCE})", flush=True)
    http.server.ThreadingHTTPServer(("", PORT), Handler).serve_forever()
