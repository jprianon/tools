# Foot du matin

Un fil vertical à la TikTok des résumés de foot de la veille. Les vidéos se lisent directement dans l'app (lecteur YouTube intégré).

Le conteneur va chercher tout seul, toutes les heures, les résumés publiés sur les chaînes YouTube officielles (Ligue 1, beIN SPORTS, CANAL+, Premier League, LaLiga, Serie A, UEFA, CBS Sports Golazo, Sky Sports, DAZN, TNT Sports). Il garde les 7 dernières soirées. Aucune clé API n'est nécessaire.

## Lancer

Il faut [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
git clone -b claude/practical-ritchie-tsl81g https://github.com/jprianon/tools.git
cd tools/foot-du-matin
docker compose up -d --build
```

Ouvre ensuite http://localhost:8080. La première récupération prend quelques secondes.

Le conteneur redémarre tout seul avec Docker (`restart: unless-stopped`).

## Sur ton téléphone

Si ton téléphone est sur le même Wi-Fi que l'ordi, ouvre `http://<IP-de-ton-ordi>:8080`, puis « Ajouter à l'écran d'accueil ». L'app s'ouvre alors en plein écran comme une vraie app.

## Commandes utiles

```bash
docker compose logs -f          # voir les récupérations
docker compose restart          # forcer une récupération tout de suite
docker compose down             # arrêter
docker compose up -d --build    # mettre à jour après un git pull
```

## Réglages

- Fréquence de récupération : `REFRESH_MINUTES` dans `docker-compose.yml` (60 par défaut).
- Port : change `"8080:8080"` en `"3000:8080"` pour utiliser le port 3000.
- Chaînes suivies : liste `CHANNELS` dans `fetch_highlights.py`.

## Limites

- Le son démarre coupé (les navigateurs bloquent la lecture automatique avec le son). Un tap sur « Muet » ou sur la vidéo l'active pour toute la session.
- Quelques chaînes interdisent la lecture hors de YouTube sur certaines vidéos. Le bouton YouTube les ouvre alors dans l'app YouTube.
- La compétition est devinée à partir du titre et peut parfois être fausse.
