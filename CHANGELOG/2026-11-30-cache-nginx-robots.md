# Cache nginx de robots.txt et sitemap.xml / nginx cache for robots.txt and sitemap.xml

**Date :** 2026-11-30
**Migration :** Non

## Resume / Summary
**Quoi / What :** nginx garde 24 heures une copie de `/robots.txt` et de `/sitemap.xml`, par
domaine. Pendant ce temps, la reponse est servie par nginx seul. Le cache marche par liste
blanche d'URL (`map` en haut de `lespass_prod.conf`) : toute URL absente de la liste passe
toujours par Django. Un en-tete `X-Cache-Status` (HIT, MISS, BYPASS, EXPIRED) permet de
verifier.
/ nginx keeps a 24-hour copy of `/robots.txt` and `/sitemap.xml`, per domain, served without
Gunicorn. The cache works from a URL whitelist; any other URL always reaches Django. An
`X-Cache-Status` header shows the cache state.

**Pourquoi / Why :** premiere marche du cache nginx des pages publiques. Ces deux URL sont
identiques pour tous les visiteurs d'un domaine et ne posent aucun cookie. Mesure sur les
journaux Traefik (OpenObserve, flux `acces_web`, 21 -> 30 novembre 2026) : robots.txt et
sitemap.xml font 15 % des requetes et 11,5 % du temps de reponse de Django (hors statiques,
media et WebSockets). Les appels sont repartis sur plus de 500 domaines : une copie de
10 minutes n'aurait servi qu'une fois sur 4 (robots.txt) et une fois sur 50 (sitemap.xml).
Avec 24 h, le gain maximal est de 89 % et 74 %, soit environ 9,5 % du temps de Django.
Le flux RSS n'est PAS mis en cache : gain faible (0,4 %) et il doit rester frais.
/ First step of the nginx cache for public pages. Measured on 9 days of Traefik logs: both
URLs are 15% of Django requests and 11.5% of its response time. Calls are spread over 500+
domains, so a 10-minute copy would barely be reused; 24 hours saves about 9.5% of Django's
time. The RSS feed is NOT cached: small gain, and it must stay fresh.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `nginx_prod/lespass_prod.conf` | `proxy_cache_path` (`inactive=24h`) + `map $request_uri $reponse_exclue_du_cache_nginx` (liste blanche, defaut 1) ; `add_header X-Cache-Status` au niveau `server` ; dans `location /` : `proxy_cache`, `proxy_cache_key "$host$request_uri"`, `proxy_cache_bypass`, `proxy_no_cache`, `proxy_cache_valid 200 24h` |

### Deploiement / Deployment
`nginx_prod/` est monte fichier par fichier : le conteneur garde l'ancienne conf tant qu'il
n'est pas recree (`scripts/mise_a_jour_prod.sh` s'arrete pour ce cas).
```bash
docker compose -f docker-compose.prod.yml up -d --no-deps lespass_nginx
```
Les copies vivent dans le conteneur : recreer `lespass_nginx` vide le cache. C'est aussi le
moyen de le vider a la main (par exemple apres un changement de la variable noindex).

---

## Comment tester (a la main) / Manual test

### Test 1 — robots.txt et sitemap.xml passent en cache
1. `curl -sI https://<domaine-d-un-lieu>/robots.txt | grep -i x-cache-status` -> `MISS`
2. Relancer la meme commande -> `HIT`
3. Meme chose avec `/sitemap.xml`.

### Test 2 — chaque lieu a sa propre copie
1. Appeler `/sitemap.xml` sur un 2e domaine -> `MISS` au premier appel.
2. Les `<loc>` du sitemap portent le domaine du 2e lieu, pas celui du 1er.
3. La ligne `Sitemap:` de robots.txt porte le domaine demande.

### Test 3 — rien d'autre n'est mis en cache
1. `curl -sI https://<domaine>/ | grep -i x-cache-status` -> `BYPASS`, a chaque appel.
2. `/rss/latest/feed/` et `/sitemap.xml?section=events` -> `BYPASS`.
3. Les reponses de `/static/` et `/media/` n'ont pas d'en-tete `X-Cache-Status`.

### Test 4 — l'effet en supervision (apres quelques jours)
Dans OpenObserve, flux `acces_web`, service `lespass_nginx@docker` : le temps moyen
(`duree_ms`) de `/robots.txt` et `/sitemap.xml` doit tomber a quelques millisecondes.

### Verifs faites en dev (2026-11-30)
- `nginx -t` dans un `nginx:latest` jetable, sur le reseau `lespass_backend` : syntaxe OK
  (les 222 avertissements `duplicate extension` existaient deja avant).
- nginx jetable devant le Django de dev :
  - robots.txt et sitemap.xml : MISS puis HIT, par domaine ;
  - trois sitemaps differents (lespass 10 895 o, agenda 110 o, racine 684 o) : une cle par
    domaine dans le cache, aucun melange ;
  - BYPASS sur `/`, `/rss/latest/feed/` et `/sitemap.xml?section=events` ;
  - une copie par valeur d'`Accept-Language` (Vary de Django respecte) ;
  - le fichier de cache expire 86 400 s apres sa creation (24 h).
