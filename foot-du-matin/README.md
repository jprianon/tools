# Foot du matin

Une appli foot perso (PWA) :

- **Accueil** : les résultats de la veille (Ligue 1, Premier League, LaLiga, Serie A, Bundesliga, coupes d'Europe, Ligue 2, Coupe de France), avec les résumés vidéo en tête. Un appui sur ▶ lance le résumé YouTube **dans l'appli**. On peut changer de jour (J-7 à J+3) et filtrer par compétition. Les scores en direct se rafraîchissent toutes les minutes.
- **Fiche match** : score, buteurs, résumé vidéo (avec les autres versions FR/EN), faits de match, stats et compos.
- **Classements** des championnats et de la Ligue des champions, avec les zones (C1, relégation…).
- **Fil résumés** : l'ancien fil vertical à la TikTok (`/fil.html`).

Les scores, classements et fiches viennent de l'API publique d'ESPN. Les résumés sont récupérés toutes les heures sur les chaînes YouTube officielles (Ligue 1, beIN SPORTS, CANAL+, Premier League, LaLiga, Serie A, UEFA…) puis reliés automatiquement au bon match (noms des deux équipes + score). Aucune clé API n'est nécessaire. Les journées sont découpées à l'heure de Paris, et les horaires sont affichés à l'heure de ton téléphone.

## Sans Docker (Mac)

```bash
cd ~
git clone -b claude/practical-ritchie-tsl81g https://github.com/jprianon/tools.git
cd tools/foot-du-matin
mkdir -p data
DATA_FILE=$PWD/data/data.json python3 server.py
```

Python 3.9 ou plus récent, rien à installer.

## Lancer

Il faut Docker ([OrbStack](https://orbstack.dev) ou Docker Desktop sur Mac).

```bash
git clone -b claude/practical-ritchie-tsl81g https://github.com/jprianon/tools.git
cd tools/foot-du-matin
docker compose up -d --build
```

Ouvre ensuite http://localhost:8095. La première récupération prend quelques secondes.

Le conteneur redémarre tout seul avec Docker (`restart: unless-stopped`).

## Sur un VPS (avec HTTPS)

L'app tourne derrière [Caddy](https://caddyserver.com), qui crée et renouvelle tout seul le certificat HTTPS (Let's Encrypt).

**Avant de commencer**

- Un nom de domaine (ou sous-domaine, ex. `foot.mondomaine.fr`) avec un enregistrement DNS **A** qui pointe vers l'IP du VPS.
- Les ports **80** et **443** ouverts sur le VPS, et pas déjà pris par un autre serveur web (Nginx, Apache…).
- Docker installé : `curl -fsSL https://get.docker.com | sh`

**Installer**

```bash
git clone -b claude/practical-ritchie-tsl81g https://github.com/jprianon/tools.git
cd tools/foot-du-matin
cp .env.example .env
nano .env                     # mets ton domaine dans DOMAIN=
docker compose -f docker-compose.vps.yml up -d --build
```

Ouvre `https://ton-domaine` : le certificat est créé à la première visite (quelques secondes). Sur ton téléphone, « Ajouter à l'écran d'accueil » installe l'app.

Si le pare-feu `ufw` est actif : `sudo ufw allow 80,443/tcp && sudo ufw allow 443/udp`.

**Mettre à jour**

```bash
cd tools/foot-du-matin
git pull
docker compose -f docker-compose.vps.yml up -d --build
```

**Voir ce qui se passe** : `docker compose -f docker-compose.vps.yml logs -f`

Si tu as déjà un proxy (Nginx, Traefik…) sur le VPS, n'utilise pas ce fichier : lance `docker compose up -d --build` (port 8095) et fais pointer ton proxy vers `http://127.0.0.1:8095`.

## Scores et classements sur un VPS (clé football-data.org)

ESPN bloque souvent les serveurs hébergés (erreur 403 dans les logs). Dans ce cas, utilise football-data.org, une API officielle et gratuite :

1. Crée un compte gratuit sur https://www.football-data.org/client/register. La clé arrive par e-mail.
2. Dans le dossier `foot-du-matin`, ajoute la clé au fichier `.env` : `FOOTBALL_DATA_TOKEN=ta_cle`
3. Relance : `docker compose up -d --build`

Les logs affichent alors `scores : football-data.org`. L'offre gratuite couvre la Ligue 1, la Premier League, la Liga, la Serie A, la Bundesliga et la Ligue des champions (pas la Ligue 2, l'Europa League ni la Coupe de France). Les fiches match y sont plus courtes : score, buteurs et cartons, sans les statistiques.

## Sur ton téléphone (en local)

Si ton téléphone est sur le même Wi-Fi que l'ordi, ouvre `http://<IP-de-ton-ordi>:8095`, puis « Ajouter à l'écran d'accueil ». L'app s'ouvre alors en plein écran comme une vraie app.

## Commandes utiles

```bash
docker compose logs -f          # voir les récupérations
docker compose restart          # forcer une récupération tout de suite
docker compose down             # arrêter
docker compose up -d --build    # mettre à jour après un git pull
```

## Réglages

- Fréquence de récupération : `REFRESH_MINUTES` dans `docker-compose.yml` (60 par défaut).
- Port : change `"8095:8089"` en `"3000:8089"` pour utiliser le port 3000.
- Chaînes suivies : liste `CHANNELS` dans `fetch_highlights.py`.
- Compétitions suivies : liste `LEAGUES` dans `football.py` (codes ESPN, ex. `ger.2`, `ned.1`, `por.1`).
- Surnoms d'équipes pour relier les vidéos : `ALIASES` dans `football.py`.

## Limites

- Le son démarre coupé (les navigateurs bloquent la lecture automatique avec le son). Un tap sur « Muet » ou sur la vidéo l'active pour toute la session.
- Quelques chaînes interdisent la lecture hors de YouTube sur certaines vidéos. Le bouton YouTube les ouvre alors dans l'app YouTube.
- La compétition est devinée à partir du titre et peut parfois être fausse.
- Scores et classements dépendent de l'API non officielle d'ESPN : si elle change, l'accueil affiche une erreur avec un bouton « Réessayer », et le fil résumés continue de marcher.
- Un résumé n'est relié à un match que si son titre cite les deux équipes. Sinon la fiche propose « Chercher sur YouTube ».
