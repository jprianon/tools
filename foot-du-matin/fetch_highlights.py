"""Récupère les résumés de foot publiés sur les chaînes YouTube officielles
(flux RSS publics, sans clé API) et les fusionne dans data.json.

Chaque vidéo est rangée dans la « soirée de match » où elle a été publiée :
une vidéo mise en ligne entre midi le jour J et midi le jour J+1 (heure de Paris)
appartient à la soirée du jour J. On garde les 7 dernières soirées.
"""
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
KEEP_DAYS = 7
WINDOW_HOURS = 36

# Chaînes qui interdisent la lecture de leurs résumés hors de YouTube (droits TV).
# Leurs vidéos ne sont jamais lancées dans l'appli : bouton « Regarder dans YouTube »,
# et une autre version du même match est proposée en priorité quand elle existe.
YOUTUBE_ONLY = {"beIN SPORTS France"}

# (nom affiché, channel_id, langue, compétition par défaut)
CHANNELS = [
    ("Ligue 1 McDonald's", "UCQsH5XtIc9hONE1BQjucM0g", "fr", "Ligue 1"),
    ("beIN SPORTS France", "UCfj4kQ6_mYO5r4hzX5KloVw", "fr", None),
    ("CANAL+ Sport", "UC8ggH3zU61XO0nMskSQwZdA", "fr", None),
    ("Canal+ Foot", "UCfv72sRV77ZEZJNwD1MQApg", "fr", None),
    ("Premier League", "UCG5qGWdu8nIRZqJ_GgDwQ-w", "en", "Premier League"),
    ("LaLiga", "UCTv-XvfzLX3i4IGWAm4sbmA", "en", "Liga"),
    ("Serie A", "UCBJeMCIeLQos7wacox4hmLQ", "en", "Serie A"),
    ("CBS Sports Golazo", "UCET00YnetHT7tOpu12v8jxg", "en", None),
    ("UEFA", "UCyGa1YEx9ST66rYrJTGIKOw", "en", "Ligue des champions"),
    ("Sky Sports Football", "UCZ7wY7MRDSygp63HIEfdQZA", "en", None),
    ("DAZN Football", "UCSZ21xyG8w_33KriMM69IxQ", "en", None),
    ("TNT Sports Football", "UC4i_9WvfPRTuRWEaWyfKuFw", "en", None),
]

KEEP = re.compile(r"r[ée]sum[ée]|highlights|temps forts|tous les buts|all goals|extended", re.I)
DROP = re.compile(
    r"#shorts?\b|preview|pr[ée]sentation|avant[- ]match|conf[ée]rence|press conference|reaction|"
    r"r[ée]action|interview|compilation|top 10|best of|skills|du mois|of the month|de la saison|of the season",
    re.I,
)

LEAGUES = [
    ("Ligue des champions", r"champions league|ligue des champions|\bUCL\b|\bC1\b"),
    ("Europa League", r"europa league|\bUEL\b|\bC3\b"),
    ("Conference League", r"conference league|\bUECL\b|\bC4\b"),
    ("Coupe de France", r"coupe de france"),
    ("Coppa Italia", r"coppa italia"),
    ("FA Cup", r"fa cup|carabao|league cup|efl cup"),
    ("EFL", r"\bEFL\b|championship|league one|league two"),
    ("Coupe d'Allemagne", r"dfb|pokal|coupe d'allemagne"),
    ("Copa del Rey", r"copa del rey"),
    ("Ligue 1", r"ligue 1|\bL1\b"),
    ("Premier League", r"premier league|\bEPL\b"),
    ("Liga", r"laliga|la liga|\bliga\b"),
    ("Serie A", r"serie a\b"),
    ("Bundesliga", r"bundesliga"),
    ("Ligue 2", r"ligue 2|\bL2\b"),
    ("Sélections", r"coupe du monde|world cup|euro 20|nations league|ligue des nations"),
]
TEAMS = {
    "Ligue 1": "psg paris saint-germain marseille om lyon ol monaco lille losc lens rennes nice nantes strasbourg brest toulouse auxerre angers lorient metz le havre paris fc",
    "Premier League": "arsenal chelsea liverpool man city manchester city man united manchester united tottenham spurs newcastle aston villa brighton west ham everton fulham brentford crystal palace wolves bournemouth nottingham forest leeds sunderland burnley",
    "Liga": "real madrid barcelona barça barca atlético atletico sevilla betis villarreal real sociedad athletic bilbao valencia girona osasuna celta mallorca getafe rayo espanyol alavés alaves elche levante oviedo",
    "Serie A": "inter milan ac milan juventus juve napoli roma lazio atalanta fiorentina bologna torino genoa udinese lecce cagliari como verona parma sassuolo cremonese pisa",
    "Bundesliga": "bayern dortmund leverkusen leipzig stuttgart frankfurt wolfsburg gladbach mönchengladbach monchengladbach freiburg hoffenheim union berlin werder mainz augsburg hertha hamburg köln cologne kiel darmstadt schalke",
}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def league_of(title, default):
    t = title.lower()
    for name, pat in LEAGUES:
        if re.search(pat, t, re.I):
            return name
    if default:
        return default
    for name, teams in TEAMS.items():
        for team in sorted(teams.split(" "), key=len, reverse=True):
            if len(team) > 3 and re.search(r"\b" + re.escape(team) + r"\b", t):
                return name
    return "Foot"


def score_of(title):
    m = re.search(r"(?<![\d:])(\d{1,2})\s*[-–:]\s*(\d{1,2})(?![\d:])", title)
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def match_night(pub):
    """Date de la soirée de match : publication (heure de Paris) moins 12 h."""
    return (pub.astimezone(PARIS) - timedelta(hours=12)).strftime("%Y-%m-%d")


def fetch():
    since = datetime.now(timezone.utc) - timedelta(hours=WINDOW_HOURS)
    items, errors = {}, []
    for name, cid, lang, default in CHANNELS:
        try:
            root = ET.fromstring(get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"))
        except Exception as e:  # une chaîne en panne ne bloque pas les autres
            errors.append(f"{name}: {e}")
            continue
        for ent in root.findall("a:entry", NS):
            title = html.unescape(ent.findtext("a:title", "", NS))
            vid = ent.findtext("yt:videoId", "", NS)
            pub = datetime.fromisoformat(ent.findtext("a:published", "", NS))
            link = ent.find("a:link", NS).get("href", "")
            if pub < since or "/shorts/" in link or not KEEP.search(title) or DROP.search(title):
                continue
            stats = ent.find("media:group/media:community/media:statistics", NS)
            items[vid] = {
                "id": vid, "title": title, "channel": name, "lang": lang,
                "league": league_of(title, default), "score": score_of(title),
                "published": pub.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "views": int(stats.get("views", "0")) if stats is not None else 0,
                "day": match_night(pub),
            }
    return list(items.values()), errors


def update(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        data = {"days": {}}
    by_id = {v["id"]: v for vids in data["days"].values() for v in vids}
    new, errors = fetch()
    added = 0
    for v in new:
        if v["id"] in by_id:
            by_id[v["id"]]["views"] = v["views"]  # on garde le jour d'origine, on rafraîchit les vues
        else:
            by_id[v["id"]] = v
            added += 1
    days = {}
    for v in by_id.values():
        days.setdefault(v["day"], []).append(v)
    keep = sorted(days, reverse=True)[:KEEP_DAYS]
    data = {
        "days": {d: sorted(days[d], key=lambda x: -x["views"]) for d in keep},
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "errors": errors,
    }
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)
    return added, errors


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "data.json"
    added, errors = update(out)
    print(f"{added} nouveaux résumés, {len(errors)} erreurs")
