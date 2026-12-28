# Foot du matin

Une appli perso (PWA) à la TikTok : un fil vertical avec les résumés des matchs de la veille, une vidéo par écran.

- Chaque vidéo est titrée par **son match** (« Juventus – Sassuolo », avec le score), pas par le titre YouTube.
- **Une vidéo par match** : quand plusieurs chaînes publient le même match, l'appli garde la meilleure version (française d'abord) et garde les autres en secours.
- On ne garde que les résumés d'un match précis. Les compilations (« tous les buts de la journée »), les archives, les interviews et les autres sports sont écartés.
- La vidéo se lit **dans l'appli**. Si une chaîne bloque la lecture hors de son site (droits TV, pays), l'appli le repère à l'avance et passe à une autre version du match. Sans autre version, elle affiche « Regarder dans YouTube », qui ouvre l'app YouTube sur iPhone.
- On peut changer de soirée (7 derniers jours) et filtrer par compétition.

Les résumés sont récupérés toutes les heures :
- sur les chaînes YouTube officielles (Ligue 1, beIN SPORTS, CANAL+, DAZN France, Premier League, LaLiga, Serie A, UEFA, chaînes de clubs…) ;
- sur Dailymotion (compte officiel de l'OM).

Aucune clé API n'est nécessaire.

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
- Chaînes suivies : listes `CHANNELS` (YouTube) et `DM_CHANNELS` (Dailymotion) dans `fetch_highlights.py`.
- Lecture du match dans le titre : `match_of` dans `fetch_highlights.py`.
- Surnoms d'équipes pour regrouper les versions d'un même match : `ALIASES` dans `server.py`.

## Limites

- Le son démarre coupé (les navigateurs bloquent la lecture automatique avec le son). Un tap sur « Muet » ou sur la vidéo l'active pour toute la session.
- Quelques chaînes interdisent la lecture hors de YouTube (beIN, LaLiga, et des chaînes étrangères bloquées en France). Sans autre version du match, le bouton ouvre la vidéo dans l'app YouTube.
- Le match et la compétition sont lus dans le titre de la vidéo. Un résumé dont le titre ne cite pas les deux équipes n'apparaît pas.
