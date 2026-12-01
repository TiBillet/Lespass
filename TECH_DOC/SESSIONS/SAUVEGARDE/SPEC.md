# SAUVEGARDE — secours et restauration

**Date :** 2026-12-01
**État :** relue (agent Fable), codée et testée en dev le 2026-12-01. Pas encore lancée en prod ni sur un autre serveur.

## Contexte

La sauvegarde de production est faite par `cron/saveDb.sh`, lancé par la crontab de
l'hôte (`docker exec lespass_django /DjangoFiles/cron/saveDb.sh`, à :00 et :30). Chaque
passage crée deux archives borg dans le dépôt BorgWarehouse :

| Archive | Contenu (chemins tels que borg les stocke) |
|---|---|
| `<DOMAIN>-M<migration>-<AAAA-MM-JJ-HH-MM>` | `Backup/dumps/<même nom>.sql.gz` (`pg_dumpall` gzippé), parfois le dump précédent (30 min), `DjangoFiles/.env` |
| `<DOMAIN>-M<migration>-MEDIA-<même date>` | `DjangoFiles/www/…` (statiques et médias) |

`cron/check_backup.sh` (`make check`) contrôle déjà la dernière sauvegarde : fraîcheur,
contenu (`.env` compris), dump lu en entier.

Il manque :
1. une **preuve** qu'une archive se recharge et que Lespass répond (`make secours`) ;
2. une **vraie restauration** scriptée (`make restore`).

Le modèle des conventions stack-service (Code Commun) sert de référence. Il n'est pas
recopié : il suppose borg sur l'hôte, une archive du dossier entier et un compose sans
`container_name`, ce que Lespass n'a pas.

## Décisions

| # | Décision | Raison |
|---|---|---|
| D1 | Le `.env` entre dans l'archive du dump. **Fait** (`cron/saveDb.sh`, contrôlé par `make check`). | `FERNET_KEY` chiffre des champs en base (ex. `fedow_place_admin_apikey`). Sans le `.env` de la même époque, la base restaurée a des champs illisibles. Le coffre garde sa copie. S'il est illisible par l'uid 1000 du conteneur, la sauvegarde part sans lui (sinon `set -e` arrêterait tout) et `make check` le signale. |
| D2 | `make secours` et `make restore` marchent **sur un autre serveur** que la prod. | Le cas réel est la perte du serveur. Seuls le dépôt git, le `.env` du coffre et la clé SSH du dépôt borg sont nécessaires. |
| D3 | `make secours` **refuse de tourner sur la prod**. | Voir « Détection de la prod ». |
| D4 | borg, gunzip et psql tournent dans un conteneur jetable de l'image Lespass. | borg n'est pas forcément installé sur l'hôte. L'image a le même borg et le même client Postgres (17) que la sauvegarde. Le conteneur de prod n'a pas besoin de tourner. Ce conteneur a besoin d'Internet (SSH vers BWH) : il n'est **jamais** sur le réseau `internal` du secours. |
| D5 | Le Django du secours n'a **aucun accès à Internet** (réseau `internal: true`). | Stripe, Fedow, webhooks, Mastodon/Instagram/Mobilizon, Sentry : leurs clés sont en base, dans des centaines de schémas. Sans réseau sortant, aucun appel ne part. |
| D6 | Les mails du secours vont dans **mailpit**. | Ils ne partent pas, et on vérifie qu'ils sont bien produits. |
| D7 | Le secours ne lance **ni Celery worker ni beat**. | Les tâches périodiques ne doivent pas tourner sur une copie. Les preuves n'en ont pas besoin. |
| D8 | `make restore` **n'efface rien** : l'ancien état est renommé `*.avant-<date>`. | Revenir en arrière = renommer dans l'autre sens. Le mainteneur supprime à la main, plus tard. |
| D9 | Rechargement du dump avec le **psql 17 de l'image Lespass, en TCP**, et une **liste fermée d'erreurs tolérées**. | Voir « Rechargement du dump ». |

## Rechargement du dump (D9)

Le dump est fait par le `pg_dumpall` **17** de l'image Lespass, sur un serveur
Postgres **13**. Constaté sur un dump de dev le 2026-12-01 :

- `\restrict <jeton>` … `\unrestrict <jeton>` autour de chaque section. Un psql 13
  antérieur à 13.22 répond `invalid command \restrict`. → On recharge avec le **psql 17
  de l'image Lespass** (même version que `pg_dumpall`), qui les connaît.
- `SET transaction_timeout = 0;` (une fois par base) → Postgres 13 :
  `unrecognized configuration parameter "transaction_timeout"`. Sans effet.
- `CREATE DATABASE <POSTGRES_DB> … LOCALE_PROVIDER = libc …` → `option "locale_provider" not recognized`.
- Pas de `CREATE SCHEMA public` dans le dump.

L'image postgres crée `POSTGRES_USER` et `POSTGRES_DB` (vide, UTF8) au premier
démarrage. Donc `CREATE ROLE <POSTGRES_USER>` échoue aussi.

**Méthode :**
1. Postgres neuf. On attend qu'il réponde **en TCP** (`pg_isready -h <hôte>`) : le
   serveur temporaire d'initialisation de l'image n'écoute que sur le socket unix, puis
   s'arrête. Un rechargement lancé sur lui serait coupé en route.
2. Dans le conteneur jetable : `gunzip -c <dump> | psql -X -h <hôte> -U <POSTGRES_USER>
   -d postgres -v ON_ERROR_STOP=0`, stderr dans un fichier. psql sort en code 0 quoi
   qu'il arrive : **tout repose sur le fichier d'erreurs.**
3. Le `CREATE DATABASE` échoue, `\connect <POSTGRES_DB>` réussit sur la base vide : tout
   se charge au bon endroit.
4. **Lignes de stderr tolérées, liste fermée :**
   - `ERROR:  role "<POSTGRES_USER>" already exists`
   - `ERROR:  unrecognized configuration parameter "transaction_timeout"`
   - `ERROR:  option "locale_provider" not recognized`
   - les lignes `LINE n: …` et la ligne du `^` qui suivent **immédiatement** une erreur
     tolérée.
5. **Toute autre ligne de stderr = échec**, avec les lignes en cause affichées. Un
   `\connect` raté, par exemple, ferme la connexion en mode script : tout ce qui suit
   échoue, la base resterait vide.
6. Contrôle final : nombre de schémas de `POSTGRES_DB` (sans `public`,
   `information_schema` ni `pg_%`) = nombre de `CREATE SCHEMA` du dump.

**Option écartée pour l'instant :** faire le dump avec un `pg_dumpall` 13 réduirait la
liste à `role already exists`. Mais les archives déjà faites gardent le format actuel :
la liste reste nécessaire pour elles. Non traitée par le chantier `prune` : à rediscuter
si la liste d'erreurs tolérées pose problème.

## Détection de la prod (D3)

`make secours` refuse de démarrer si l'un de ces signes est présent :

1. `./database/PG_VERSION` existe : ce dossier est la base de la prod
   (`docker-compose.prod.yml` monte `./database`).
2. Un conteneur `lespass_django` tourne **avec `DEBUG` différent de `1`** : une prod
   Lespass tourne sur cette machine. (En dev, `DEBUG=1` : le secours y est permis.)

## Prérequis sur le serveur de secours ou de restauration

- Docker et `docker compose`.
- Le dépôt Lespass cloné (même commit que la prod, de préférence).
- Le `.env` de prod, copié depuis le coffre (il donne `BORG_REPO`, `BORG_PASSPHRASE`,
  `DOMAIN`, `POSTGRES_*`).
- La clé SSH du dépôt borg dans `./ssh/`, et l'hôte BWH dans `./ssh/known_hosts`. Pour
  un exercice : la clé copiée depuis la prod le temps du test, puis supprimée.
- `./backup/` et `./ssh/` appartiennent à l'uid 1000 (l'utilisateur `tibillet` de
  l'image).

## Choix et extraction de l'archive (secours et restore)

- `ARCHIVE=<nom du dump>`, sinon la dernière archive sans `-MEDIA-`. L'archive MEDIA est
  celle de la même date.
- Extraction dans `./backup/<dossier>/` (`/Backup/<dossier>/` dans le conteneur), par
  **chemin exact** : `Backup/dumps/<archive>.sql.gz` et `DjangoFiles/.env` depuis
  l'archive du dump, `DjangoFiles/www` depuis l'archive MEDIA. `--strip-components`
  ramène tout à plat : `<dossier>/<archive>.sql.gz`, `<dossier>/.env`, `<dossier>/www/`.
- Contrôle d'espace avant extraction : taille de **ce** fichier de dump × 10 (base
  chargée) + taille de `DjangoFiles/www`, lues avec `borg list`. Refus si l'espace libre
  est insuffisant.
- Dump lu en entier (fin de `pg_dumpall` présente) avant toute autre action.

## `make secours` (exercice, D2 à D7)

Fichiers : `scripts/secours_sauvegarde.sh`, `docker-compose.secours.yml`.
Projet compose `lespass-secours`, sans `container_name` : il ne gêne aucune autre pile.

**Compose :**
- Services nommés `postgres`, `redis`, `memcached` : `settings.py` vise ces noms en dur
  (`:435`, `:633`, `:812`). Plus `mailpit`, `django`, et `outils` (conteneur jetable D4).
- `postgres`, `redis`, `memcached`, `mailpit`, `django` : réseau `internal: true` seul.
- `outils` : réseau sortant (borg vers BWH) et réseau interne (psql vers `postgres`).
- `django` : code du dépôt monté en **lecture seule**, plus deux montages écrits :
  `www` extrait sur `/DjangoFiles/www`, et un dossier de logs neuf sur
  `/DjangoFiles/logs` (`LOGGING` ouvre `logs/Djangologfile` dès le démarrage). Les points
  de montage `www/` et `logs/` existent dans un clone. Gunicorn seul, logs sur stdout.
- `mailpit` : `MP_SMTP_AUTH_ACCEPT_ANY=1` et `MP_SMTP_AUTH_ALLOW_INSECURE=1`. Le `.env` de
  prod garde `EMAIL_HOST_USER` (il sert d'expéditeur) : Django tente une authentification.
- `django` : `env_file` = le `.env` de l'archive (sinon le `.env` local), surchargé par
  `EMAIL_HOST=mailpit`, `EMAIL_PORT=1025`, `EMAIL_USE_SSL=False`, `EMAIL_USE_TLS=False`,
  `SENTRY_DNS=` (vide), `DEBUG=0`.
- Rien n'est publié : ni Traefik, ni port.

**Déroulé :**
1. Refus si la prod est détectée, ou si `./backup/secours/` existe déjà
   (→ `make secours-stop` d'abord).
2. Choix, contrôle d'espace, extraction et lecture du dump (section commune).
3. Comparaison du numéro de migration de l'archive (`M<NNNN>`) avec la dernière
   migration de `BaseBillet` du dépôt. S'ils diffèrent : avertissement (le code ne
   correspond pas à la base).
4. Postgres seul, puis rechargement (D9).
5. Démarrage de redis, memcached, mailpit et django.
6. **Preuves**, toutes exigées :
   - nombre de schémas = nombre de `CREATE SCHEMA` du dump (D9, point 6) ;
   - HTTP sur 3 domaines **principaux** (`is_primary`) de lieux, sous `DOMAIN`, appelés
     depuis le réseau interne avec `Host:` et `X-Forwarded-Proto: https`. Au moins **un
     200** exigé, les autres en 2xx ou 3xx. (Un domaine secondaire répond 302 par
     `CanonicalDomainRedirectMiddleware` ; un domaine personnalisé absent de
     `ADDITIONAL_DOMAINS` répond 400.)
   - `manage.py sendtestemail` : le mail arrive dans mailpit (API de mailpit) ;
   - `curl https://api.stripe.com` depuis django **échoue** (réseau sortant coupé).
7. La copie reste démarrée pour inspection.

## `make secours-stop`

`down -v` du projet `lespass-secours`, puis suppression de `./backup/secours/` par un
conteneur (les fichiers de la base appartiennent à l'uid 999).

## `make restore` (vraie restauration, D2, D8, D9)

Fichier : `scripts/restaurer_sauvegarde.sh`. Il agit sur la pile de
`docker-compose.prod.yml`, sur la prod existante ou sur un serveur neuf. Le conteneur
jetable (D4) est `docker compose -f docker-compose.prod.yml run --rm --no-deps
lespass_django …` (même forme que `make update`, `run` ignore `container_name`).

1. Choix de l'archive (lecture seule du dépôt). Si son numéro de migration diffère du
   dépôt, le dire **avant** la confirmation.
2. **Confirmation** : taper le `DOMAIN`. Le message rappelle que l'ancienne prod doit
   être arrêtée si elle tourne ailleurs (deux prods parleraient à Fedow et à Stripe).
3. Verrou partagé avec `saveDb.sh` et `make update` (`logs/mise_a_jour.lock`,
   `umask 022`, comme `make update`).
4. Contrôle d'espace, extraction dans `./backup/restauration-<date>/`, dump lu en entier.
5. Si le `.env` archivé a un `FERNET_KEY` différent du `.env` en place : **arrêt**. Les
   champs chiffrés de la base restaurée ne seraient pas lisibles. Archive sans `.env` :
   avertissement seulement.
6. Arrêt de **toute** la pile (`stop`). Nginx monte `./www` : un montage suit le dossier,
   pas son nom. Sans redémarrage, il servirait `www.avant-<date>`.
7. `database` → `database.avant-<date>`, `www` → `www.avant-<date>` (s'ils existent), puis
   le `www` extrait prend la place. Le marqueur `logs/dernier_commit_migre` est renommé
   `logs/dernier_commit_migre.avant-<date>` : le prochain `make update` migrera (sinon il
   croirait la base au niveau du code).
8. Postgres démarre sur un dossier neuf, rechargement (D9). En cas d'échec : arrêt, avec
   les commandes pour revenir en arrière. **Pas de retour arrière automatique** : le
   mainteneur décide.
9. Redis démarre, `redis-cli FLUSHALL` (la file Celery d'avant viserait des lignes
   disparues). Memcached repart vide (redémarré à l'étape 6).
10. `up -d` de toute la pile, puis attente d'un HTTP 200 sur un lieu principal (10 min
    au plus : `start.sh` fait `poetry install` et `collectstatic`).
11. Compte rendu : nombre de schémas, avertissement Fedow (la base revient à un instant
    passé ; Fedow fait foi), `MIGRER=1 make update` si le numéro de migration diffère,
    commandes de retour arrière, rappel de `make check` après la prochaine sauvegarde.

## Hors périmètre

- Le `prune` a été corrigé à part (2026-12-01, `CHANGELOG/2026-12-01-prune-borg-dumps-et-medias.md`) :
  un prune par sorte d'archive (`--glob-archives`), puis `borg compact`.
- Les websockets (daphne) et Celery ne sont pas testés par le secours.
- Le DNS et Traefik d'un serveur neuf : prérequis de `make env`, pas de ce chantier.
- La lecture du dépôt depuis une réplique Syncthing locale : seul l'accès SSH est prévu.

## Tests prévus

- En dev, avec un dépôt borg local (`BORG_REPO` = chemin sous `./backup/`) et le dump de
  dev : `make secours` de bout en bout, puis `make secours-stop`.
- `make restore` en dev, dans un dossier jetable avec une copie de
  `docker-compose.prod.yml` sans `container_name` (sinon conflit avec les conteneurs de
  dev).
- Cas d'échec : dump tronqué, erreur SQL hors liste, `FERNET_KEY` différent, prod détectée.
- Le premier `make secours` réel est lancé par le mainteneur sur un autre serveur.
