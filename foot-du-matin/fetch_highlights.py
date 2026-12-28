"""Récupère les résumés de foot publiés sur les chaînes officielles — YouTube (flux RSS
publics) et Dailymotion (API publique), sans clé — et les fusionne dans data.json.

Les identifiants YouTube font toujours 11 caractères, ceux de Dailymotion non (« x » + 6 ou 7) :
l'appli s'en sert pour choisir le bon lecteur.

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
    # Diffuseur français de la Serie A et de la Liga : ses résumés passent en France
    ("DAZN France", "UC3ABnxyYGryqn2bSLyQKkYQ", "fr", None),
    # Chaînes des clubs : résumés de leurs propres matchs, rarement bloqués en France
    ("PSG", "UCt9a_qP9CqHCNwilf-iULag", "fr", None),
    ("AS Monaco", "UCHy548EHHX9f-ETJlm18Jiw", "fr", None),
    ("OGC Nice", "UCAvm8jHWe-8K2kZK-7ynIHA", "fr", None),
    ("Toulouse FC", "UCYXs6c0q6Fdlltd5SyrQnjw", "fr", None),
    ("Paris FC", "UCYh5fX_dsAbmpoh5Ihee45A", "fr", None),
    ("FC Lorient", "UC1LeTxFgKYwMeQjRjLyGRTQ", "fr", None),
]

# Comptes Dailymotion officiels : (nom affiché, identifiant, langue, compétition par défaut)
DM_CHANNELS = [
    ("Olympique de Marseille", "olympiquedemarseille", "fr", None),
]
# Chaînes de clubs : on ne garde que les vidéos avec un score dans le titre (vrais résumés de match,
# pas les portraits de joueurs ou les « highlights » d'entraînement)
NEED_SCORE = {"PSG", "AS Monaco", "OGC Nice", "Toulouse FC", "Paris FC", "FC Lorient", "Olympique de Marseille"}
DM_API = "https://api.dailymotion.com"

KEEP = re.compile(r"r[ée]sum[ée]|highlights|temps forts|tous les buts|all goals|extended", re.I)
DROP = re.compile(
    r"#shorts?\b|preview|pr[ée]sentation|avant[- ]match|conf[ée]rence|press conference|reaction|"
    r"r[ée]action|interview|compilation|top 10|best of|skills|du mois|of the month|de la saison|of the season|"
    # autres sports (DAZN, Canal+…) et équipes de jeunes
    r"boxe|boxing|\bko\b|combat|basket|betclic [ée]lite|\bnba\b|euroleague|handball|rugby|top 14|tennis|boxe|\bufc\b|\bmma\b|"
    r"\bu1[5-9]\b|\bu2[0-3]\b|r[ée]serve",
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
    ("National League", r"national league"),
    ("Écosse", r"\bSPFL\b|scottish premiership|scottish cup"),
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
# Mots trop courants pour désigner un club à eux seuls (« Carlisle United » n'est pas en Premier League)
GENERIC = {"united", "city", "real", "town", "athletic", "union", "inter", "paris", "milan", "sporting"}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def get_json(url):
    return json.loads(get(url))


def fr_allowed(geo):
    """Règle de géoblocage Dailymotion : ['allow'] = partout, ['allow', 'fr', …], ['deny', 'fr', …]."""
    if not geo:
        return True
    mode, countries = geo[0], {c.lower() for c in geo[1:]}
    if mode == "allow":
        return not countries or "fr" in countries
    return "fr" not in countries


def item(vid, title, name, lang, default, pub, views, **extra):
    home, away = match_of(title)
    return {
        "id": vid, "title": title, "home": home, "away": away, "channel": name, "lang": lang,
        "league": league_of(title, default), "score": score_of(title),
        "published": pub.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "views": views, "day": match_night(pub), **extra,
    }


def wanted(title, channel=""):
    """Un résumé d'un match précis et récent : pas de compilation, d'archive ou d'autre sport."""
    if channel in NEED_SCORE and not score_of(title):
        return False
    if not match_of(title) or old_season(title):
        return False
    return bool(KEEP.search(title)) and not DROP.search(title)


# ---------------------------------------------------------------- le match dans le titre

SEP = re.compile(r"\s*(?:\||｜|//|\s:\s|:\s|\s–\s|\s—\s|\sI\s|!\s|\?\s)\s*")
PREFIX = re.compile(
    r"^(?:.*?\b(?:le\s+)?(?:r[ée]sum[ée](?:\s+vid[ée]o)?|highlights|extended highlights|temps forts|"
    r"tous les buts|all goals|resumen|sintesi)\b(?:\s+(?:du match|de la rencontre|de la victoire|de|du|:))*[\s,:-]*)", re.I)
NOT_TEAM = re.compile(r"\b(?:highlights?|r[ée]sum[ée]|goals?|buts?|best|every|all|extended|matchweek|journ[ée]e|"
                      r"saison|season|live|replay|vs|contre|minute|semaine|week|ko)\b", re.I)
SEASON = re.compile(r"\b(20\d\d)\s*[-/]\s*(?:20)?(\d\d)\b")
SHORT_UPPER = {"FC", "AC", "AS", "SC", "RC", "OM", "OL", "PSG", "OGC", "ESTAC", "LOSC", "AJ", "SM", "US",
               "SCO", "HAC", "RB", "VFB", "VFL", "TSG", "SSC", "AFC", "CF", "UD", "CD", "RCD", "FK", "SK", "PSV", "AZ"}


def _team(t):
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)
    t = re.sub(r"[^\w\s.'’&-]", " ", t)          # émojis et ponctuation
    t = re.sub(r"\s+", " ", t).strip(" .-'’")
    if not t or len(t) > 32 or len(t.split()) > 4 or not re.search(r"[^\W\d_]{2}", t) or NOT_TEAM.search(t):
        return ""
    if t.isupper() and len(t) > 3:  # « PARIS FC » -> « Paris FC », mais « PSG » reste « PSG »
        t = " ".join(w if w in SHORT_UPPER else "-".join(x.capitalize() for x in w.split("-")) for w in t.split())
    return t


def match_of(title):
    """(domicile, extérieur) lus dans le titre, ou None si le titre ne parle pas d'un match précis."""
    t = re.sub(r"\[.*?\]", " ", title)
    t = SEASON.sub(" ", t)
    for seg in SEP.split(t):
        seg = PREFIX.sub("", seg.strip())
        seg = re.sub(r"\s+\d{1,2}\s*\.?$", "", re.sub(r"\(.*", "", seg)).strip(" ,.-")  # « (2-0) », « 12ème journée… »
        seg = re.sub(r",.*$", "", seg)
        m = re.match(r"^(.+?)\s+\d{1,2}\s*[-–:]\s*\d{1,2}\s+(.+)$", seg)          # « Nice 4-1 Troyes »
        if not m:
            m = re.match(r"^(.+?)\s+(?:vs\.?|v\.?|contre|-|–|x)\s+(.+)$", seg, re.I)   # « Napoli - Lecce »
        if not m and seg.isupper() and seg.count("-") == 1 and " " not in seg:
            m = re.match(r"^(.+)-(.+)$", seg)                                           # « JUVENTUS-SASSUOLO »
        if m:
            home, away = _team(m.group(1)), _team(m.group(2))
            if home and away and home.lower() != away.lower():
                return home, away
    return None


def old_season(title, now=None):
    """Vrai pour un titre qui parle d'une saison passée (« Résumé Ligue Europa 2017-2018 »)."""
    now = now or datetime.now(PARIS)
    current = now.year if now.month >= 7 else now.year - 1
    return any(int(m.group(1)) < current for m in SEASON.finditer(title))


def league_of(title, default):
    t = title.lower()
    for name, pat in LEAGUES:
        if re.search(pat, t, re.I):
            return name
    if default:
        return default
    for name, teams in TEAMS.items():
        for team in sorted(teams.split(" "), key=len, reverse=True):
            if len(team) > 3 and team not in GENERIC and re.search(r"\b" + re.escape(team) + r"\b", t):
                return name
    return "Foot"


def score_of(title):
    for m in re.finditer(r"(?<![\d:])(\d{1,2})\s*[-–:/]\s*(\d{1,2})(?![\d:])", title):
        a, b = int(m.group(1)), int(m.group(2))
        if a >= 20 and b == a + 1:  # « 26-27 » : la saison, pas un score
            continue
        return f"{a}-{b}"
    return ""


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
            if pub < since or "/shorts/" in link or not wanted(title, name):
                continue
            stats = ent.find("media:group/media:community/media:statistics", NS)
            views = int(stats.get("views", "0")) if stats is not None else 0
            items[vid] = item(vid, title, name, lang, default, pub, views)
    for name, user, lang, default in DM_CHANNELS:
        try:
            data = get_json(f"{DM_API}/user/{user}/videos?sort=recent&limit=50&fields="
                            "id,title,created_time,views_total,allow_embed,geoblocking,private")
        except Exception as e:
            errors.append(f"{name} (Dailymotion): {e}")
            continue
        for v in data.get("list", []):
            pub = datetime.fromtimestamp(v.get("created_time", 0), timezone.utc)
            title = v.get("title", "")
            # On ne garde que ce que la chaîne autorise à lire ailleurs, et en France
            if pub < since or v.get("private") or not v.get("allow_embed") or not fr_allowed(v.get("geoblocking")) \
                    or not wanted(title, name):
                continue
            items[v["id"]] = item(v["id"], title, name, lang, default, pub, int(v.get("views_total") or 0),
                                  provider="dailymotion")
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
