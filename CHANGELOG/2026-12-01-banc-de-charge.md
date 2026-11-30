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
| `Administration/management/commands/preparer_banc_de_charge.py` | fixtures du banc (temps 1) |

Depot Fedow (branche `benchmark`) : `fedowallet_django/settings.py`, meme `STRIPE_API_BASE`.

### Premier constat / First finding
Le conteneur Django de production ne tient pas dans 2 Go : 5 workers Gunicorn (~210 Mo
chacun), Celery x6 et Daphne y depassent la limite, et Celery est tue en boucle. Le banc
reprend le maximum mesure en production (2,3 Go).
/ The production Django container does not fit in 2 GB: Celery gets OOM-killed in a loop.

---

## Comment tester (a la main) / Manual test

### Test 1 — `STRIPE_API_BASE` sans effet hors du banc
1. Le `.env` de dev n'a pas `STRIPE_API_BASE` : `docker exec lespass_django poetry run python -c "import django,os;os.environ.setdefault('DJANGO_SETTINGS_MODULE','TiBillet.settings');django.setup();import stripe;print(stripe.api_base)"` -> `https://api.stripe.com`.

### Test 2 — la pile du banc
Voir `benchmark/README.md` (cibles `make bench*`).
