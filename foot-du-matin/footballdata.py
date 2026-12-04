"""Source de scores et classements : football-data.org (API officielle, clé gratuite).

Utilisée à la place d'ESPN quand la variable FOOTBALL_DATA_TOKEN est définie : ESPN
refuse souvent les serveurs hébergés (VPS), football-data.org non.

L'offre gratuite couvre : Ligue 1, Premier League, LaLiga, Serie A, Bundesliga,
Ligue des champions (et d'autres championnats non affichés ici). Limite : 10 requêtes
par minute, d'où un cache et une seule requête pour tous les matchs d'un jour.

Les fonctions renvoient exactement le même format que football.py (ESPN), pour que
l'appli n'ait rien à changer.
"""
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta

API = "https://api.football-data.org/v4"
TOKEN = os.environ.get("FOOTBALL_DATA_TOKEN", "").strip()

# code de l'appli -> (code football-data.org, nom affiché, nom court)
LEAGUES_FD = {
    "fra.1": ("FL1", "Ligue 1", "L1"),
    "eng.1": ("PL", "Premier League", "PL"),
    "esp.1": ("PD", "LaLiga", "Liga"),
    "ita.1": ("SA", "Serie A", "Serie A"),
    "ger.1": ("BL1", "Bundesliga", "Bundesliga"),
    "uefa.champions": ("CL", "Ligue des champions", "LdC"),
}
FD_TO_APP = {fd: app for app, (fd, _, _) in LEAGUES_FD.items()}

# Zones de classement affichées en couleur : (de, à, libellé, couleur)
C1, QC1, C3, C4, BARR, RELEG = "#1E66D0", "#5B8FE0", "#E5841F", "#1E9E6A", "#C9A227", "#D64545"
ZONES = {
    "fra.1": [(1, 3, "Ligue des champions", C1), (4, 4, "Qualif. Ligue des champions", QC1),
              (5, 5, "Europa League", C3), (6, 6, "Conference League", C4),
              (16, 16, "Barrage", BARR), (17, 18, "Relégation", RELEG)],
    "eng.1": [(1, 4, "Ligue des champions", C1), (5, 5, "Europa League", C3), (18, 20, "Relégation", RELEG)],
    "esp.1": [(1, 4, "Ligue des champions", C1), (5, 5, "Europa League", C3), (6, 6, "Conference League", C4),
              (18, 20, "Relégation", RELEG)],
    "ita.1": [(1, 4, "Ligue des champions", C1), (5, 5, "Europa League", C3), (6, 6, "Conference League", C4),
              (18, 20, "Relégation", RELEG)],
    "ger.1": [(1, 4, "Ligue des champions", C1), (5, 5, "Europa League", C3), (6, 6, "Conference League", C4),
              (16, 16, "Barrage", BARR), (17, 18, "Relégation", RELEG)],
    "uefa.champions": [(1, 8, "Huitièmes de finale", C1), (9, 24, "Barrages", QC1), (25, 36, "Éliminé", RELEG)],
}

STATUS = {
    "SCHEDULED": ("pre", ""), "TIMED": ("pre", ""), "IN_PLAY": ("in", "En cours"), "PAUSED": ("in", "Mi-temps"),
    "LIVE": ("in", "En cours"), "FINISHED": ("post", "Terminé"), "AWARDED": ("post", "Terminé"),
    "POSTPONED": ("off", "Reporté"), "SUSPENDED": ("off", "Suspendu"), "CANCELLED": ("off", "Annulé"),
}
STAGES = {
    "LEAGUE_STAGE": "Phase de ligue", "PLAYOFFS": "Barrages", "LAST_16": "Huitièmes de finale",
    "QUARTER_FINALS": "Quarts de finale", "SEMI_FINALS": "Demi-finales", "FINAL": "Finale",
}


def get_json(path):
    if not TOKEN:
        raise RuntimeError("FOOTBALL_DATA_TOKEN manquant")
    req = urllib.request.Request(API + path, headers={"X-Auth-Token": TOKEN, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise RuntimeError("football-data.org : trop de requêtes, réessaie dans une minute") from e
        if e.code in (400, 403):
            raise RuntimeError(f"football-data.org a refusé la requête ({e.code}) : vérifie la clé") from e
        raise


def team_of(t, score=None, pens=None, winner=False):
    t = t or {}
    return {
        "id": str(t.get("id") or ""),
        "name": t.get("name") or t.get("shortName") or "",
        "short": t.get("shortName") or t.get("name") or "",
        "abbr": t.get("tla") or "",
        "logo": t.get("crest") or "",
        "score": None if score is None else str(score),
        "shootout": None if pens is None else str(pens),
        "winner": winner,
        "form": "",
    }


def minute_of(x):
    m, extra = x.get("minute"), x.get("injuryTime")
    if m is None:
        return ""
    return f"{m}'+{extra}" if extra else f"{m}'"


def normalize(m, app_code, league_name):
    state, label = STATUS.get(m.get("status", ""), ("pre", ""))
    sc = m.get("score") or {}
    full, pens = sc.get("fullTime") or {}, sc.get("penalties") or {}
    show = state in ("in", "post")
    winner = sc.get("winner")
    if state == "in" and m.get("minute"):
        label = f"{m['minute']}'"
    goals = [{"minute": minute_of(gl), "teamId": str((gl.get("team") or {}).get("id", "")),
              "player": (gl.get("scorer") or {}).get("name", ""), "pen": gl.get("type") == "PENALTY",
              "og": gl.get("type") == "OWN"} for gl in m.get("goals") or []]
    reds = [{"minute": minute_of(b), "teamId": str((b.get("team") or {}).get("id", "")),
             "player": (b.get("player") or {}).get("name", "")}
            for b in m.get("bookings") or [] if b.get("card") in ("RED", "YELLOW_RED")]
    stage = m.get("stage") or ""
    rnd = STAGES.get(stage, "")
    if not rnd and m.get("matchday") and stage in ("REGULAR_SEASON", ""):
        rnd = f"{m['matchday']}e journée"
    elif stage == "LEAGUE_STAGE" and m.get("matchday"):
        rnd = f"Phase de ligue, {m['matchday']}e journée"
    return {
        "id": str(m.get("id")),
        "league": app_code,
        "leagueName": league_name,
        "date": m.get("utcDate"),
        "state": state,
        "status": label,
        "venue": m.get("venue") or "",
        "round": rnd,
        "home": team_of(m.get("homeTeam"), full.get("home") if show else None,
                        pens.get("home"), winner == "HOME_TEAM"),
        "away": team_of(m.get("awayTeam"), full.get("away") if show else None,
                        pens.get("away"), winner == "AWAY_TEAM"),
        "goals": goals,
        "reds": reds,
    }


def make(cached, paris_day, PARIS):
    """Construit les trois fonctions (matches_for, standings, match_detail) avec le cache de football.py."""
    codes = ",".join(fd for fd, _, _ in LEAGUES_FD.values())

    def matches_for(day):
        d = datetime.strptime(day, "%Y-%m-%d").date()
        frm, to = (d - timedelta(days=1)).isoformat(), (d + timedelta(days=1)).isoformat()

        def ttl(val):
            if any(STATUS.get(x.get("status"), ("",))[0] == "in" for x in val.get("matches", [])):
                return 60
            if d < datetime.now(PARIS).date() - timedelta(days=2):
                return 6 * 3600
            return 5 * 60
        try:
            data = cached(("fd-day", day), ttl,
                          lambda: get_json(f"/matches?competitions={codes}&dateFrom={frm}&dateTo={to}"))
        except Exception as e:
            return [], [str(e)] * len(LEAGUES_FD)
        out = {}
        for m in data.get("matches", []):
            app = FD_TO_APP.get((m.get("competition") or {}).get("code"))
            if not app or not m.get("utcDate") or paris_day(m["utcDate"]) != day:
                continue
            out.setdefault(app, []).append(normalize(m, app, LEAGUES_FD[app][1]))
        leagues = []
        for app, (_, name, short) in LEAGUES_FD.items():
            if app in out:
                ms = sorted(out[app], key=lambda x: (x["date"], x["home"]["name"]))
                leagues.append({"code": app, "name": name, "short": short, "matches": ms})
        return leagues, []

    def standings(app):
        fd, name, _ = LEAGUES_FD[app]

        def load():
            data = get_json(f"/competitions/{fd}/standings")
            groups = []
            for s in data.get("standings", []):
                if s.get("type") != "TOTAL":
                    continue
                rows = []
                for r in s.get("table", []):
                    t = r.get("team") or {}
                    pos = r.get("position")
                    note = next(({"text": lab, "color": col} for a, b, lab, col in ZONES.get(app, [])
                                 if pos and a <= pos <= b), None)
                    rows.append({
                        "id": str(t.get("id", "")), "name": t.get("name", ""),
                        "short": t.get("shortName") or t.get("name", ""), "abbr": t.get("tla", ""),
                        "logo": t.get("crest", ""), "note": note,
                        "rank": pos, "played": r.get("playedGames"), "won": r.get("won"), "drawn": r.get("draw"),
                        "lost": r.get("lost"), "gf": r.get("goalsFor"), "ga": r.get("goalsAgainst"),
                        "gd": r.get("goalDifference"), "pts": r.get("points"),
                    })
                if rows:
                    grp = (s.get("group") or "").replace("GROUP_", "Groupe ").replace("_", " ")
                    groups.append({"name": grp, "rows": rows})
            season = data.get("season") or {}
            yrs = [x[:4] for x in (season.get("startDate"), season.get("endDate")) if x]
            return {"league": app, "name": name, "season": "-".join(yrs), "groups": groups}
        return cached(("fd-st", app), lambda v: 15 * 60, load)

    def match_detail(app, eid):
        def ttl(val):
            return 60 if STATUS.get(val.get("status"), ("",))[0] == "in" else 3600
        data = cached(("fd-m", str(eid)), ttl, lambda: get_json(f"/matches/{int(eid)}"))
        m = normalize(data, app, LEAGUES_FD.get(app, ("", app, ""))[1])
        m["attendance"] = data.get("attendance")
        timeline = [{"minute": x["minute"], "kind": "goal", "teamId": x["teamId"], "players": [x["player"]],
                     "text": "penalty" if x["pen"] else ("but contre son camp" if x["og"] else "")}
                    for x in m["goals"]]
        for b in data.get("bookings") or []:
            kind = "red" if b.get("card") in ("RED", "YELLOW_RED") else "yellow"
            timeline.append({"minute": minute_of(b), "kind": kind, "teamId": str((b.get("team") or {}).get("id", "")),
                             "players": [(b.get("player") or {}).get("name", "")], "text": ""})
        for s in data.get("substitutions") or []:
            timeline.append({"minute": minute_of(s), "kind": "sub", "teamId": str((s.get("team") or {}).get("id", "")),
                             "players": [(s.get("playerIn") or {}).get("name", ""), (s.get("playerOut") or {}).get("name", "")],
                             "text": ""})

        def key(e):
            n = re.findall(r"\d+", e.get("minute") or "")
            return (int(n[0]) if n else 999) + (int(n[1]) / 100 if len(n) > 1 else 0)
        m["timeline"] = sorted(timeline, key=key)
        m["stats"] = []  # pas de statistiques détaillées dans l'offre gratuite
        lineups = []
        for side in ("homeTeam", "awayTeam"):
            t = data.get(side) or {}
            def pl(p, starter):
                return {"n": str(p.get("shirtNumber") or ""), "name": p.get("name", ""),
                        "pos": (p.get("position") or "")[:3], "starter": starter, "subIn": False, "subOut": False}
            if t.get("lineup"):
                lineups.append({"teamId": str(t.get("id", "")), "formation": t.get("formation") or "",
                                "starters": [pl(p, True) for p in t["lineup"]],
                                "bench": [pl(p, False) for p in t.get("bench") or []]})
        m["lineups"] = lineups
        return m

    return matches_for, standings, match_detail
