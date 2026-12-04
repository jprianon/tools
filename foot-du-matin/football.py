"""Données foot : scores, classements et fiches match via l'API publique d'ESPN
(sans clé), avec un cache mémoire, et liaison de chaque match à son résumé YouTube
(vidéos collectées par fetch_highlights.py).

Les matchs sont rangés par date de Paris : un match à 21 h à Paris appartient au
jour J même s'il est minuit à La Réunion.
"""
import json
import math
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import fetch_highlights

PARIS = ZoneInfo("Europe/Paris")
API = "https://site.api.espn.com/apis/site/v2/sports/soccer"
API_STANDINGS = "https://site.api.espn.com/apis/v2/sports/soccer"

# (code ESPN, nom affiché, nom court, classement disponible)
LEAGUES = [
    ("fra.1", "Ligue 1", "L1", True),
    ("eng.1", "Premier League", "PL", True),
    ("esp.1", "LaLiga", "Liga", True),
    ("ita.1", "Serie A", "Serie A", True),
    ("ger.1", "Bundesliga", "Bundesliga", True),
    ("uefa.champions", "Ligue des champions", "LdC", True),
    ("uefa.europa", "Europa League", "C3", True),
    ("uefa.europa.conf", "Conference League", "C4", True),
    ("fra.2", "Ligue 2", "L2", True),
    ("fra.coupe_de_france", "Coupe de France", "CdF", False),
]
LEAGUE_NAME = {c: n for c, n, _, _ in LEAGUES}

# ---------------------------------------------------------------- HTTP + cache

_cache, _lock = {}, threading.Lock()
_pool = ThreadPoolExecutor(max_workers=10)


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def cached(key, ttl_fn, loader):
    """ttl_fn(valeur) -> secondes de validité. En cas d'échec, on ressert la dernière valeur connue."""
    now = time.time()
    with _lock:
        hit = _cache.get(key)
    if hit and hit[0] > now:
        return hit[1]
    try:
        val = loader()
    except Exception:
        if hit:
            return hit[1]
        raise
    with _lock:
        _cache[key] = (now + ttl_fn(val), val)
    return val


# ---------------------------------------------------------------- utilitaires

def g(d, *path, default=None):
    for p in path:
        if isinstance(d, dict):
            d = d.get(p)
        elif isinstance(d, list) and isinstance(p, int) and -len(d) <= p < len(d):
            d = d[p]
        else:
            return default
        if d is None:
            return default
    return d


def paris_day(iso):
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt.astimezone(PARIS).strftime("%Y-%m-%d")


def parse_dt(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


STATUS_FR = {
    "FT": "Terminé", "Full Time": "Terminé", "Final": "Terminé", "AET": "Terminé a.p.",
    "FT-Pens": "Terminé t.a.b.", "Pens": "Terminé t.a.b.", "HT": "Mi-temps", "Halftime": "Mi-temps",
    "Postponed": "Reporté", "Postp": "Reporté", "Canceled": "Annulé", "Cancelled": "Annulé",
    "Abandoned": "Arrêté", "Suspended": "Suspendu", "Delayed": "Retardé",
}


def status_of(st):
    t = g(st, "type", default={}) or {}
    short = t.get("shortDetail") or t.get("detail") or t.get("description") or ""
    name = t.get("name", "")
    state = t.get("state", "pre")
    if "POSTPONED" in name or "CANCELED" in name or "ABANDONED" in name or "SUSPENDED" in name:
        state = "off"
    label = STATUS_FR.get(short, STATUS_FR.get(t.get("description", ""), ""))
    if not label:
        if state == "in":
            label = g(st, "displayClock", default="") or short
        elif state == "post":
            label = "Terminé"
        elif state == "off":
            label = t.get("description", "Reporté")
    return state, label


def team_of(c):
    t = c.get("team", {}) or {}
    logo = t.get("logo") or g(t, "logos", 0, "href", default="")
    return {
        "id": str(t.get("id", "")),
        "name": t.get("displayName") or t.get("name") or "",
        "short": t.get("shortDisplayName") or t.get("displayName") or "",
        "abbr": t.get("abbreviation", ""),
        "logo": logo,
        "score": c.get("score") if not isinstance(c.get("score"), dict) else c["score"].get("displayValue"),
        "shootout": c.get("shootoutScore"),
        "winner": bool(c.get("winner")),
        "form": c.get("form", ""),
    }


def athlete(d):
    a = d.get("athletesInvolved") or d.get("participants") or []
    if not a:
        return ""
    first = a[0].get("athlete", a[0]) if isinstance(a[0], dict) else {}
    return first.get("displayName") or first.get("shortName") or ""


# ---------------------------------------------------------------- scores

def _scoreboard(league, ymd):
    def load():
        return get_json(f"{API}/{league}/scoreboard?dates={ymd}&limit=200")

    def ttl(val):
        evs = val.get("events", [])
        if any(g(e, "status", "type", "state") == "in" for e in evs):
            return 60
        day = datetime.strptime(ymd, "%Y%m%d").date()
        today = datetime.now(PARIS).date()
        if day < today - timedelta(days=2):
            return 6 * 3600
        return 5 * 60
    return cached(("sb", league, ymd), ttl, load)


def normalize_event(ev, league):
    comp = g(ev, "competitions", 0, default={}) or {}
    cs = comp.get("competitors", [])
    home = next((c for c in cs if c.get("homeAway") == "home"), cs[0] if cs else {})
    away = next((c for c in cs if c.get("homeAway") == "away"), cs[1] if len(cs) > 1 else {})
    state, label = status_of(ev.get("status") or comp.get("status") or {})
    goals, reds = [], []
    for d in comp.get("details", []) or []:
        minute = g(d, "clock", "displayValue", default="")
        tid = str(g(d, "team", "id", default=""))
        if d.get("scoringPlay"):
            goals.append({"minute": minute, "teamId": tid, "player": athlete(d),
                          "pen": bool(d.get("penaltyKick")), "og": bool(d.get("ownGoal"))})
        elif d.get("redCard"):
            reds.append({"minute": minute, "teamId": tid, "player": athlete(d)})
    return {
        "id": str(ev.get("id")),
        "league": league,
        "leagueName": LEAGUE_NAME.get(league, league),
        "date": ev.get("date") or comp.get("date"),
        "state": state,
        "status": label,
        "venue": g(comp, "venue", "fullName", default=""),
        "round": g(comp, "notes", 0, "headline", default=""),
        "home": team_of(home),
        "away": team_of(away),
        "goals": goals,
        "reds": reds,
    }


def matches_for(day):
    """Tous les matchs des ligues suivies dont le coup d'envoi tombe le `day` (YYYY-MM-DD, heure de Paris)."""
    d = datetime.strptime(day, "%Y-%m-%d").date()
    ymds = [(d + timedelta(days=k)).strftime("%Y%m%d") for k in (-1, 0, 1)]
    jobs = {(lg, y): _pool.submit(_scoreboard, lg, y) for lg, *_ in LEAGUES for y in ymds}
    seen, out, errors = set(), {}, []
    for (lg, y), fut in jobs.items():
        try:
            data = fut.result()
        except Exception as e:
            errors.append(f"{lg} {y}: {e}")
            continue
        for ev in data.get("events", []):
            eid = str(ev.get("id"))
            if eid in seen or not ev.get("date") or paris_day(ev["date"]) != day:
                continue
            seen.add(eid)
            out.setdefault(lg, []).append(normalize_event(ev, lg))
    leagues = []
    for code, name, short, _ in LEAGUES:
        if code in out:
            ms = sorted(out[code], key=lambda m: (m["date"], m["home"]["name"]))
            leagues.append({"code": code, "name": name, "short": short, "matches": ms})
    return leagues, errors


# ---------------------------------------------------------------- classements

STAT_KEYS = {"rank": "rank", "gamesPlayed": "played", "wins": "won", "ties": "drawn", "losses": "lost",
             "pointsFor": "gf", "pointsAgainst": "ga", "pointDifferential": "gd", "points": "pts"}


def standings(league):
    def load():
        data = get_json(f"{API_STANDINGS}/{league}/standings")
        groups = []
        blocks = data.get("children") or [data]
        for b in blocks:
            rows = []
            for e in g(b, "standings", "entries", default=[]) or []:
                st = {}
                for s in e.get("stats", []):
                    k = STAT_KEYS.get(s.get("name") or s.get("type"))
                    if k:
                        v = s.get("value")
                        st[k] = int(v) if isinstance(v, (int, float)) and not math.isnan(v) else v
                t = e.get("team", {})
                note = e.get("note") or {}
                rows.append({
                    "id": str(t.get("id", "")), "name": t.get("displayName", ""),
                    "short": t.get("shortDisplayName") or t.get("displayName", ""),
                    "abbr": t.get("abbreviation", ""),
                    "logo": g(t, "logos", 0, "href", default="") or t.get("logo", ""),
                    "note": {"color": note.get("color", ""), "text": note.get("description", "")} if note else None,
                    **st,
                })
            rows.sort(key=lambda r: (r.get("rank") or 999, -(r.get("pts") or 0)))
            if rows:
                groups.append({"name": b.get("name") or b.get("abbreviation") or "", "rows": rows})
        season = g(data, "season", "displayName", default="") or g(data, "seasons", 0, "displayName", default="")
        return {"league": league, "name": LEAGUE_NAME.get(league, data.get("name", league)),
                "season": season, "groups": groups}
    return cached(("st", league), lambda v: 15 * 60, load)


# ---------------------------------------------------------------- fiche match

STAT_ORDER = [
    ("possessionPct", "Possession", "%"), ("totalShots", "Tirs", ""), ("shotsOnTarget", "Tirs cadrés", ""),
    ("wonCorners", "Corners", ""), ("foulsCommitted", "Fautes", ""), ("offsides", "Hors-jeu", ""),
    ("yellowCards", "Cartons jaunes", ""), ("redCards", "Cartons rouges", ""), ("saves", "Arrêts", ""),
    ("accuratePasses", "Passes réussies", ""), ("passPct", "Précision des passes", "%"),
]


def _kind(ev):
    t = (g(ev, "type", "type", default="") + " " + g(ev, "type", "text", default="")).lower()
    if ev.get("scoringPlay") or ("goal" in t and "kick" not in t and "disallowed" not in t):
        return "goal"
    if "red" in t:
        return "red"
    if "yellow" in t:
        return "yellow"
    if "substitution" in t:
        return "sub"
    return None


def match_detail(league, eid):
    def load():
        return get_json(f"{API}/{league}/summary?event={urllib.parse.quote(str(eid))}")

    def ttl(val):
        return 60 if g(val, "header", "competitions", 0, "status", "type", "state") == "in" else 3600
    data = cached(("sum", league, str(eid)), ttl, load)

    comp = g(data, "header", "competitions", 0, default={}) or {}
    ev = {"id": str(eid), "date": comp.get("date"), "status": comp.get("status"), "competitions": [comp]}
    m = normalize_event(ev, league)
    m["venue"] = m["venue"] or g(data, "gameInfo", "venue", "fullName", default="")
    m["attendance"] = g(data, "gameInfo", "attendance", default=None)

    timeline = []
    for k in data.get("keyEvents", []) or []:
        kind = _kind(k)
        if not kind:
            continue
        names = [g(p, "athlete", "displayName", default="") for p in k.get("participants", []) or []]
        timeline.append({"minute": g(k, "clock", "displayValue", default=""), "kind": kind,
                         "teamId": str(g(k, "team", "id", default="")), "players": [n for n in names if n],
                         "text": k.get("shortText") or k.get("text") or ""})
    if not timeline:  # repli : buts et rouges du tableau des scores
        timeline = [{"minute": x["minute"], "kind": "goal", "teamId": x["teamId"], "players": [x["player"]],
                     "text": ""} for x in m["goals"]] + \
                   [{"minute": x["minute"], "kind": "red", "teamId": x["teamId"], "players": [x["player"]],
                     "text": ""} for x in m["reds"]]
    def minute_key(e):
        n = re.findall(r"\d+", e.get("minute") or "")
        return (int(n[0]) if n else 999) + (int(n[1]) / 100 if len(n) > 1 else 0)
    timeline.sort(key=minute_key)
    m["timeline"] = timeline

    teams = g(data, "boxscore", "teams", default=[]) or []
    by_team = {}
    for t in teams:
        by_team[str(g(t, "team", "id", default=""))] = {s.get("name"): s.get("displayValue") for s in t.get("statistics", [])}
    hs, as_ = by_team.get(m["home"]["id"], {}), by_team.get(m["away"]["id"], {})
    m["stats"] = [{"label": lab, "home": hs.get(k), "away": as_.get(k), "unit": u}
                  for k, lab, u in STAT_ORDER if hs.get(k) is not None and as_.get(k) is not None]

    lineups = []
    for r in data.get("rosters", []) or []:
        players = [{"n": p.get("jersey", ""), "name": g(p, "athlete", "displayName", default=""),
                    "pos": g(p, "position", "abbreviation", default=""), "starter": bool(p.get("starter")),
                    "subIn": bool(p.get("subbedIn")), "subOut": bool(p.get("subbedOut"))}
                   for p in r.get("roster", []) or []]
        if players:
            lineups.append({"teamId": str(g(r, "team", "id", default="")), "formation": r.get("formation", ""),
                            "starters": [p for p in players if p["starter"]],
                            "bench": [p for p in players if not p["starter"]]})
    m["lineups"] = lineups
    return m


# ---------------------------------------------------------------- liaison résumés YouTube

STOP = set("fc afc cf sc ac as ssc rc ogc osc us sv vfb vfl tsg fsv bv cd ud rcd sd ca club de del la le les "
           "of the and 1 04 05 1899 1909 1846 1907 1910 1913".split())
GENERIC = set("united city real sporting olympique stade racing borussia wanderers albion rovers county town "
              "athletic saint sport madrid milan manchester paris west hove internacional inter".split())
ALIASES = {
    "paris saint germain": ["psg", "paris sg"], "marseille": ["om"], "lyon": ["ol"],
    "olympique lyonnais": ["lyon", "ol"], "olympique de marseille": ["marseille", "om"], "lille": ["losc"],
    "saint etienne": ["asse", "sainte", "st etienne"], "manchester united": ["man utd", "man united", "manchester utd"],
    "manchester city": ["man city"], "tottenham hotspur": ["spurs", "tottenham"],
    "wolverhampton wanderers": ["wolves"], "brighton and hove albion": ["brighton"],
    "nottingham forest": ["forest", "nott m forest"], "west ham united": ["west ham"],
    "newcastle united": ["newcastle"], "afc bournemouth": ["bournemouth"], "leeds united": ["leeds"],
    "barcelona": ["barca"], "atletico madrid": ["atletico", "atleti"], "real madrid": ["real madrid"],
    "athletic club": ["athletic bilbao", "bilbao"], "real betis": ["betis"], "real sociedad": ["sociedad", "la real"],
    "celta vigo": ["celta"], "rayo vallecano": ["rayo"], "alaves": ["alaves"], "deportivo alaves": ["alaves"],
    "internazionale": ["inter", "inter milan", "inter milano"], "ac milan": ["milan", "ac milan"],
    "juventus": ["juve"], "as roma": ["roma"], "hellas verona": ["verona"],
    "bayern munich": ["bayern", "bayern munchen"], "borussia dortmund": ["dortmund", "bvb"],
    "bayer leverkusen": ["leverkusen"], "rb leipzig": ["leipzig"],
    "borussia monchengladbach": ["gladbach", "monchengladbach"], "fc koln": ["koln", "cologne"],
    "1 fc koln": ["koln", "cologne"], "fc cologne": ["koln", "cologne"],
}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().replace("&", " and ").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def team_keys(team):
    base = {norm(team.get("name")), norm(team.get("short"))}
    keys = set(base)
    for b in base:
        toks = b.split()
        core = " ".join(t for t in toks if t not in STOP)
        if core:
            keys.add(core)
        keys.update(t for t in toks if len(t) >= 4 and t not in GENERIC and t not in STOP)
    for k in list(keys):
        keys.update(ALIASES.get(k, []))
    return {k for k in keys if k}


def _hit(title_n, keys):
    return any(f" {k} " in title_n for k in keys)


def load_videos(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        return []
    vids = [v for day in data.get("days", {}).values() for v in day]
    for v in vids:
        v["_n"] = " " + norm(v.get("title", "")) + " "
        try:
            v["_t"] = parse_dt(v["published"])
        except Exception:
            v["_t"] = None
    return vids


def known_video(path, vid):
    """Vrai si la vidéo fait partie des résumés récupérés (évite qu'on remplisse la liste de n'importe quoi)."""
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        return False
    return any(v.get("id") == vid for day in data.get("days", {}).values() for v in day)


def is_blocked(v, blocked):
    """Vidéo à ne pas lancer dans l'appli : signalée bloquée, ou chaîne « YouTube seulement »."""
    return v.get("id") in blocked or v.get("channel") in fetch_highlights.YOUTUBE_ONLY


def attach_highlights(match, videos, blocked=frozenset()):
    if match["state"] != "post" or not match.get("date"):
        match["highlight"], match["alternates"] = None, []
    else:
        ko = parse_dt(match["date"])
        hk, ak = team_keys(match["home"]), team_keys(match["away"])
        sc = {f"{match['home']['score']}-{match['away']['score']}", f"{match['away']['score']}-{match['home']['score']}"}
        cands = []
        blocked_channels = {}
        for v in videos:
            if is_blocked(v, blocked):
                blocked_channels[v.get("channel")] = blocked_channels.get(v.get("channel"), 0) + 1
        for v in videos:
            if not v["_t"] or not (ko <= v["_t"] <= ko + timedelta(hours=72)):
                continue
            if not (_hit(v["_n"], hk) and _hit(v["_n"], ak)):
                continue
            score = 10 + (5 if v.get("score") in sc else 0) + (2 if v.get("lang") == "fr" else 0) \
                + math.log10(1 + v.get("views", 0))
            if is_blocked(v, blocked):
                score -= 100  # la chaîne bloque la lecture hors YouTube : en dernier recours seulement
            elif blocked_channels.get(v.get("channel"), 0) >= 3:
                score -= 8    # chaîne qui bloque souvent : on préfère une autre version
            cands.append((score, v))
        cands.sort(key=lambda x: -x[0])
        pub = lambda v: {"id": v["id"], "title": v["title"], "channel": v["channel"], "lang": v["lang"],
                         "views": v.get("views", 0), "blocked": is_blocked(v, blocked)}
        match["highlight"] = pub(cands[0][1]) if cands else None
        match["alternates"] = [pub(v) for _, v in cands[1:4]]
    q = f"résumé {match['home']['short']} {match['away']['short']}"
    match["search"] = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)
    return match


# ---------------------------------------------------------------- source alternative

# ESPN refuse souvent les serveurs hébergés (VPS). Avec une clé football-data.org
# (variable FOOTBALL_DATA_TOKEN), les scores, classements et fiches viennent de là.
import footballdata  # noqa: E402

SOURCE = "espn"
if footballdata.TOKEN:
    SOURCE = "football-data.org"
    matches_for, standings, match_detail = footballdata.make(cached, paris_day, PARIS)
    LEAGUES = [(c, n, s, True) for c, (_, n, s) in footballdata.LEAGUES_FD.items()]
    LEAGUE_NAME = {c: n for c, n, _, _ in LEAGUES}
