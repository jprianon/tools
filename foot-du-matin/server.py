"""Serveur de Foot du matin : sert le fil vidéo, ses données, et met à jour les résumés en tâche de fond.

Une vidéo par match : quand plusieurs chaînes publient le même match, la meilleure version est
proposée et les autres servent de secours (si la chaîne bloque la lecture hors de son site).
"""
import http.server
import json
import os
import re
import threading
import time
import unicodedata
import urllib.parse
from datetime import datetime

import fetch_highlights

PORT = int(os.environ.get("PORT", "8089"))
DATA = os.environ.get("DATA_FILE", "/data/data.json")
REFRESH_MINUTES = int(os.environ.get("REFRESH_MINUTES", "60"))
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
BLOCKED_FILE = os.path.join(os.path.dirname(os.path.abspath(DATA)), "blocked.json")
VIDEO_ID = re.compile(r"[\w-]{6,20}")
_blocked_lock = threading.Lock()


# ---------------------------------------------------------------- vidéos bloquées hors YouTube

def load_blocked():
    """Vidéos que leur chaîne interdit de lire hors de YouTube (repérées par le lecteur)."""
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


def is_blocked(v, blocked):
    return v.get("id") in blocked or v.get("channel") in fetch_highlights.YOUTUBE_ONLY


# ---------------------------------------------------------------- une vidéo par match

ALIASES = {"psg": "paris", "om": "marseille", "ol": "lyon", "losc": "lille", "barca": "barcelona",
           "barcelone": "barcelona", "juve": "juventus", "man": "manchester", "tefece": "toulouse",
           "spurs": "tottenham", "wolves": "wolverhampton", "atletico": "atletico", "inter": "inter",
           "bayern": "bayern", "estac": "troyes", "asse": "saint", "rennais": "rennes"}
FILLER = {"fc", "ac", "as", "sc", "rc", "ogc", "cf", "afc", "ssc", "the", "de", "la", "le", "du", "sg",
          "stade", "olympique", "real", "sporting", "united", "city", "club"}


def team_key(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    words = [w for w in re.split(r"[^a-z0-9]+", s) if w]
    for w in words:
        if w in ALIASES:
            return ALIASES[w]
    keep = [w for w in words if w not in FILLER]
    return (keep or words or [""])[0]


def rank(v, blocked):
    return (is_blocked(v, blocked), v.get("lang") != "fr", -(v.get("views") or 0))


def feed(blocked):
    """Les soirées du fichier, réduites à une vidéo par match (avec ses versions de secours)."""
    try:
        with open(DATA) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {"days": {}}
    days = {}
    for day, vids in data.get("days", {}).items():
        groups = {}
        for v in vids:
            if not v.get("home") or not v.get("away"):  # anciennes données : on relit le titre
                m = fetch_highlights.match_of(v.get("title", ""))
                if not m or not fetch_highlights.wanted(v.get("title", ""), v.get("channel", "")):
                    continue
                v["home"], v["away"] = m
            v["blocked"] = is_blocked(v, blocked)
            key = frozenset((team_key(v["home"]), team_key(v["away"])))
            groups.setdefault(key, []).append(v)
        out = []
        for vs in groups.values():
            vs.sort(key=lambda v: rank(v, blocked))
            best = dict(vs[0])
            best["score"] = best.get("score") or next((x["score"] for x in vs if x.get("score")), "")
            best["views"] = sum(x.get("views") or 0 for x in vs)
            best["alts"] = [{"id": x["id"], "channel": x["channel"], "blocked": x["blocked"]} for x in vs[1:4]]
            out.append(best)
        if out:
            days[day] = sorted(out, key=lambda v: (v["blocked"], -v["views"]))
    return {"days": days, "updatedAt": data.get("updatedAt"), "errors": data.get("errors", [])}


def known_video(vid):
    try:
        with open(DATA) as f:
            data = json.load(f)
    except Exception:
        return False
    return any(v.get("id") == vid for day in data.get("days", {}).values() for v in day)


# ---------------------------------------------------------------- serveur

def refresher():
    while True:
        try:
            added, errors = fetch_highlights.update(DATA)
            print(f"[{datetime.now():%Y-%m-%d %H:%M}] {added} nouveaux résumés"
                  + (f", erreurs : {errors}" if errors else ""), flush=True)
        except Exception as e:
            print(f"[{datetime.now():%Y-%m-%d %H:%M}] échec de la mise à jour : {e}", flush=True)
        time.sleep(REFRESH_MINUTES * 60)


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
        path = urllib.parse.urlparse(self.path).path
        if path == "/data.json":
            try:
                return self.send_json(feed(load_blocked()))
            except Exception as e:
                print(f"[{datetime.now():%H:%M}] /data.json : {e}", flush=True)
                return self.send_json({"error": "données illisibles"}, 500)
        if path == "/api/blocked":
            return self.send_json(sorted(load_blocked()))
        if path == "/fil.html":  # ancienne adresse du fil (raccourci déjà installé sur le téléphone)
            self.send_response(301)
            self.send_header("Location", "/")
            self.end_headers()
            return
        if path.startswith("/api/"):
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
            if not VIDEO_ID.fullmatch(vid) or not known_video(vid):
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
    print(f"Foot du matin : http://localhost:{PORT}", flush=True)
    http.server.ThreadingHTTPServer(("", PORT), Handler).serve_forever()
