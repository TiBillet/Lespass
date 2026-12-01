# Banc de charge : pile, fixtures, faux Stripe / Load bench: stack, fixtures, fake Stripe

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :** un banc de mesure de charge dans `benchmark/` : une pile docker a part
(projet compose `charge`) qui reproduit la production (Gunicorn, Daphne, Celery dans un
conteneur, nginx de production, Postgres 13, memcached, redis) en `DEBUG=0`, avec un vrai
ancien Fedow (Fedow V1, SQLite), un faux Stripe a etat, mailpit et un point TLS. Une commande
`preparer_banc_de_charge` fabrique les festivals, terminaux, tireuses et cartes. Un script
rend les comptes rendus HTML des relances. Nouvelle variable `STRIPE_API_BASE` (sans effet si
absente).
/ A load-measurement bench in `benchmark/`: a separate docker stack reproducing production
with DEBUG=0, a real old Fedow on SQLite, a stateful fake Stripe, mailpit and a TLS endpoint;
a fixtures command; an HTML report renderer; a new optional `STRIPE_API_BASE` setting.

**Pourquoi / Why :** mesurer avant d'optimiser (cache, workers) : un festival de 30 000
personnes, 100 terminaux LaBoutik, 80 % de paiements FED. Spec :
`TECH_DOC/SESSIONS/CHARGE/SPEC.md`.
/ Measure before optimising. Spec: `TECH_DOC/SESSIONS/CHARGE/SPEC.md`.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `TiBillet/settings.py` | `STRIPE_API_BASE` : si la variable existe, `stripe.api_base` la prend (decision D12) |
| `.gitignore` | dossiers du banc a ne jamais commiter (instantanes, bruts, pile, certificats, .env du banc) |
| `benchmark/docker-compose.charge.yml` | la pile du banc, avec ses limites de CPU et de RAM |
| `benchmark/nginx/front_tls.conf` | point TLS (role de Traefik) |
| `benchmark/supervisor/conf.d/*.conf` | Gunicorn, Daphne, Celery du banc (workers par variables) |
| `benchmark/scripts/start_banc_django.sh`, `benchmark/fedow/start_banc_fedow.sh` | demarrage des conteneurs Django et ancien Fedow |
| `benchmark/scripts/fabriquer_certificats.sh`, `benchmark/scripts/fabriquer_env_banc.py` | autorite TLS locale, `.env` du banc |
| `benchmark/faux_stripe/faux_stripe.py` | faux Stripe a etat (sessions payees, webhooks signes) |
| `benchmark/scripts/rendre_comptes_rendus.py`, `benchmark/scripts/exemple_resultat.json` | comptes rendus HTML et format des resultats |
| `Administration/management/commands/preparer_banc_de_charge.py` | fixtures du banc (temps 1), avec stocks de festival, portefeuille du lieu et `ProductSold` deja crees |
| `benchmark/locust/commun.py`, `benchmark/locust/locustfile.py` | parcours partages et scenarios S1 caisse, S5 tireuses, S6 web anonyme |
| `benchmark/locust/construire_argent.py` | temps 2 : recharge en ligne (connexion par code, faux Stripe, webhook vers l'ancien Fedow) et recharge en especes en caisse |
| `benchmark/scripts/banc.sh` | preparer, instantane (dump SQL + SQLite + faux Stripe), recharger depuis zero, mesurer, arreter |
| `benchmark/scripts/mesurer.py` | une mesure : releves toutes les 5 s, Locust, controles, JSON, comparaison, HTML |
| `benchmark/README.md` | mode d'emploi du banc |
| `Makefile` | `bench`, `bench-preparer`, `bench-recharger`, `bench-rendre`, `bench-arreter` |
| `benchmark/resultats/*.json`, `benchmark/comptes-rendus/*.html` | les deux premieres mesures et leurs comptes rendus |

Depot Fedow (branche `benchmark`) : `fedowallet_django/settings.py`, meme `STRIPE_API_BASE`.

### Premiers constats / First findings
Mesures du 2026-12-01 (echelle moyenne : 108 terminaux a 2 ventes/min, 10 tireuses, 20
visiteurs web, 10 min ; turbo actif, donc non comparables) :
`benchmark/resultats/2026-12-01-0734-3676b0d9.json` (gabarit production : 1,8 vCPU, 2,3 Go) et
`benchmark/resultats/2026-12-01-0747-3676b0d9.json` (4 vCPU, 2,3 Go).

| p95 | Production | 4 vCPU | Seuil D1 |
|---|---|---|---|
| Vente complete (3 requetes) | 13 s | 12 s | — |
| `payer` NFC (FED) | 5,9 s | 9,6 s | 1 s |
| `payer` especes | 4,6 s | 1,9 s | 1 s |
| `moyens_paiement` | 4,4 s | 1,6 s | 1 s |
| Tireuse `authorize` | 4 s (delai du Pi) | 4 s | 1 s |
| `pour_update` sans reponse en 1 s | 814 / 2 259 | 614 / 2 729 | — |
| Accueil d'un lieu | 4,7 s | 4,2 s | 2 s |

- Le processeur de Lespass sature au gabarit production (204 % sur 2 coeurs).
- Avec 4 vCPU, tout ce qui reste dans Lespass s'ameliore, mais le paiement FED empire :
  l'ancien Fedow (SQLite, 3 appels par vente) monte a 192 % de ses 2 coeurs.
- Django frole 2,3 Go en mesure (2 299 Mo) ; en preparation, avec Celery chaud, il en faut ~2,8.
- Deux bugs de concurrence (`get_or_create` sans contrainte d'unicite : portefeuille du lieu,
  `ProductSold`) donnent des 500 permanents : voir `TECH_DOC/SESSIONS/CHARGE/INDEX.md`.
/ Lespass CPU saturates at the production template; with 4 vCPU the old Fedow becomes the
bottleneck for FED payments. Two concurrency bugs found (see the CHARGE hub).

---

## Comment tester (a la main) / Manual test

### Test 1 — `STRIPE_API_BASE` sans effet hors du banc
1. Le `.env` de dev n'a pas `STRIPE_API_BASE` : `docker exec lespass_django poetry run python -c "import django,os;os.environ.setdefault('DJANGO_SETTINGS_MODULE','TiBillet.settings');django.setup();import stripe;print(stripe.api_base)"` -> `https://api.stripe.com`.

### Test 2 — le banc complet
1. `make turbo-off`
2. `make bench-preparer ECHELLE=petite` : se termine par « Instantane ecrit ».
3. `make bench ARGS="--duree 120"` : ecrit `benchmark/resultats/<id>.json` et `benchmark/comptes-rendus/<id>.html`.
4. Ouvrir le compte rendu : verdict, tableaux par scenario, graphiques, controles.
5. `make turbo-on`

### Test 3 — rien n'est partage avec la pile de dev
Pendant le banc, la pile de dev continue de repondre ; `logs/` et `www/` du depot ne bougent pas
(les journaux du banc sont dans `benchmark/pile/logs/`).
