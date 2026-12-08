# Banc de charge de Lespass

Le banc mesure ce que Lespass encaisse pendant un festival : ventes LaBoutik sur des dizaines
de terminaux, tireuses connectees, pages publiques. Il tourne sur la machine du mainteneur,
dans une pile docker **a part** (projet compose `charge`), qui reproduit la production.

Spec complete : `TECH_DOC/SESSIONS/CHARGE/SPEC.md`. Hub : `TECH_DOC/SESSIONS/CHARGE/INDEX.md`.

## En trois commandes

```bash
make turbo-off                       # vitesse du processeur fixe (sudo), pour des chiffres comparables
make bench-preparer ECHELLE=moyenne  # une fois : pile neuve, fixtures, argent, instantane (~50 min)
make bench                           # une mesure : JSON + compte rendu HTML (~15 min)
make turbo-on                        # a la fin
```

Le compte rendu s'ouvre dans un navigateur : `benchmark/comptes-rendus/<identifiant>.html`.
L'historique de toutes les relances : `benchmark/comptes-rendus/index.html`.

## Les cibles

| Cible | Ce qu'elle fait |
|---|---|
| `make turbo-off` / `make turbo-on` | coupent et remettent le turbo du processeur (`sudo`). Le banc refuse de mesurer turbo actif, sauf `ARGS="--accepter-turbo"` (resultat marque non comparable). |
| `make bench-preparer ECHELLE=…` | **recree les volumes du banc** (jamais ceux de dev), installe Lespass et l'ancien Fedow, fait les fixtures (temps 1) et l'argent des cartes par les vrais parcours (temps 2), puis un instantane. Echelles : `petite` (mise au point), `moyenne` (100 terminaux, 10 tireuses, 2 400 cartes), `complete` (cas de reference : 10 festivals, 48 000 cartes, plusieurs heures). |
| `make bench` | recharge le dernier instantane depuis zero, mesure, controle, ecrit `resultats/<id>.json` et le compte rendu HTML. Options : `ARGS="--duree 300 --ventes-par-minute 6 --visiteurs 50"` (voir `python3 benchmark/scripts/mesurer.py --help`). |
| `make bench-recharger` | recharge le dernier instantane (dump SQL + SQLite + faux Stripe), sans mesurer. |
| `make bench-rendre` | refait tous les comptes rendus HTML a partir des JSON. |
| `make bench-arreter` | arrete la pile du banc (garde ses volumes). |

## Le dossier

```
benchmark/
├── docker-compose.charge.yml    la pile du banc (gabarits par variables BANC_*)
├── nginx/front_tls.conf         point TLS (role de Traefik)
├── supervisor/conf.d/           Gunicorn, Daphne, Celery du banc
├── fedow/                       demarrage de l'ancien Fedow du banc (SQLite)
├── faux_stripe/                 faux Stripe a etat (sessions, webhooks signes)
├── locust/                      scenarios (locustfile.py) et argent des cartes (construire_argent.py)
├── scripts/                     banc.sh, mesurer.py, rendre_comptes_rendus.py, certificats, .env
├── resultats/                   un JSON par relance                    -> commite
├── comptes-rendus/              un HTML par relance + index.html       -> commite
├── instantanes/                 dump SQL, SQLite, faux Stripe, cles    -> ignore par git
├── bruts/                       CSV Locust, sortie des mesures          -> ignore par git
└── pile/                        logs et www de la pile du banc          -> ignore par git
```

## Changer de gabarit

Les limites de la pile se reglent par variables d'environnement, lues par
`docker-compose.charge.yml` au demarrage des conteneurs :

| Variable | Defaut (gabarit « production ») | Role |
|---|---|---|
| `BANC_CPUSET` | `1-2` | coeurs de toute la pile Lespass (1 vCPU = 1 fil) |
| `BANC_CPUS_DJANGO` | `1.8` | quota du conteneur Django |
| `BANC_MEM_DJANGO` | `2300m` | RAM du conteneur Django |
| `BANC_MEM_POSTGRES` | `700m` | RAM de Postgres |
| `BANC_MEM_DJANGO_PREPARATION` | `4000m` | RAM de Django pendant `bench-preparer` seulement (ce n'est pas une mesure) |
| `BANC_GUNICORN_WORKERS` | `5` | workers Gunicorn |
| `BANC_GUNICORN_THREADS` | `1` | threads par worker (> 1 : workers `gthread`) |
| `BANC_CELERY_CONCURRENCY` | `6` | workers Celery |
| `BANC_CPUSET_FEDOW` | `10-11` | coeurs de l'ancien Fedow et de son memcached |
| `BANC_FEDOW_WORKERS` | `5` | workers Gunicorn de l'ancien Fedow (5 comme en production) |

Exemple : `BANC_CPUSET=1-4 BANC_CPUS_DJANGO=3.6 BANC_GABARIT=4vcpu make bench`. Le
conteneur Django doit etre recree pour prendre les nouvelles limites : `make bench` le fait en
rechargeant l'instantane. Deux relances ne sont comparees que si elles ont la meme machine,
la meme echelle d'instantane, la meme version des scenarios, et pour Django le meme nombre
de workers, la meme RAM et le meme quota CPU.

## Les ecrans des tireuses (S5)

Chaque tireuse du banc ouvre aussi le WebSocket de son ecran, comme le Chromium du Pi
(`locust/ecran_tireuse.py`, active par defaut, `BANC_ECRANS_TIREUSES=0` pour couper). Le
compte rendu ajoute la ligne **« S5 tireuses — ecran (WebSocket) »** : le temps entre l'envoi
d'un `pour_update` et l'arrivee du message sur l'ecran. Un message qui n'arrive pas dans les
3 s apres la fin du tirage compte comme une erreur (« message de l'ecran perdu »). Les
ouvertures ratees et les coupures sont comptees dans les issues (`ecran : …`).

Depuis la version 3 des scenarios (2026-12-08), S5 envoie toujours `card_removed` juste
apres `pour_end`, comme le Pi qui voit le retrait en ~0,6 s (CHANTIER-07/08 du dossier
`TECH_DOC/SESSIONS/CONTROLVANNE/`). Les resultats de version 2 ne se comparent pas aux
suivants.

## Les Pi simules (`pi_simule/`) — hors du banc de charge

**Attention : contrairement au banc, cet outil ecrit dans la base de DEV** (tireuses
« Pi simule N », cartes, sessions et factures). Il refuse de tourner si `DEBUG` est faux.

Il ne mesure pas le serveur : il mesure le **client du Pi** sous un reseau degrade. Chaque Pi
simule fait tourner le vrai code de `controlvanne/Pi/` (controleur, envoyeur, client HTTP),
avec un faux lecteur NFC, une fausse vanne et un faux debitmetre. Un relais TCP ajoute de la
latence et des decrochages. Il affiche, par Pi puis pour tous : le temps entre le retrait de
la carte et la fermeture de la vanne, et le plus long trou de lecture vanne ouverte.

    docker exec -i -e NOMBRE_DE_PIS=3 lespass_django poetry run python manage.py shell \
        < benchmark/pi_simule/preparer.py | tail -1 > /tmp/pis_simules.json
    python3 benchmark/pi_simule/pi_simule.py /tmp/pis_simules.json --duree 90 \
        --latence-ms 50 --decrochage-toutes-les 15 --duree-decrochage 3

`--code-du-pi <dossier>` fait tourner une autre version du code du Pi (par exemple un
worktree du dernier commit) : c'est ainsi qu'on compare avant / apres. Resultats et
limites : `TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-08-boucle-locale-et-fil-reseau.md`, section 10.

## Profiler

Deux outils, jamais actifs en production :

- **Sous charge, sur le banc : py-spy.** `make bench ARGS="--profiler"` profile les workers
  Gunicorn pendant le regime etabli (de 60 s apres le debut a 60 s avant la fin) et ecrit un
  flamegraph : `benchmark/bruts/<identifiant>/profil_gunicorn.svg`, a ouvrir dans un
  navigateur. Seul, pendant une mesure lancee a cote : `bash benchmark/scripts/banc.sh
  profiler 0 120`. py-spy tourne dans un conteneur jetable qui partage les processus de
  `charge_django`, sur les coeurs du generateur, sans mettre les workers en pause
  (`--nonblocking` : quelques lectures ratees, signalees « Errors », c'est normal). Rien
  n'est installe dans l'image de Lespass.
- **Une requete seule, en dev : pyinstrument.** Dans le pane du serveur de dev :
  `export PROFILAGE_PYINSTRUMENT=1; rsp`. Chaque requete ecrit un rapport HTML dans
  `profilage/` (ignore par git). Il faut aussi `DEBUG=1` : la production ne l'active jamais.
  Pour arreter : `unset PROFILAGE_PYINSTRUMENT; rsp`.

## Ce qui n'est jamais touche

La base de dev, l'ancien Fedow de dev (`fedow_django`), les dossiers `logs/` et `www/` du
depot. Le banc n'appelle jamais le vrai Stripe (`STRIPE_API_BASE` vers le faux) ni l'ancien
Fedow de production.
