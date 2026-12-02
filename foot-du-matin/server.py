"""Serveur de Foot du matin : sert l'app web et met à jour les résumés en tâche de fond."""
import http.server
import os
import threading
import time
from datetime import datetime

import fetch_highlights

PORT = int(os.environ.get("PORT", "8080"))
DATA = os.environ.get("DATA_FILE", "/data/data.json")
REFRESH_MINUTES = int(os.environ.get("REFRESH_MINUTES", "60"))
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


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

    def do_GET(self):
        if self.path.split("?")[0] == "/data.json":
            try:
                with open(DATA, "rb") as f:
                    body = f.read()
            except FileNotFoundError:
                body = b'{"days": {}}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    threading.Thread(target=refresher, daemon=True).start()
    print(f"Foot du matin : http://localhost:{PORT}", flush=True)
    http.server.ThreadingHTTPServer(("", PORT), Handler).serve_forever()
