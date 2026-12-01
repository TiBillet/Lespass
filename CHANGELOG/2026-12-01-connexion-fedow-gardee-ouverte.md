# Connexion à l'ancien Fedow gardée ouverte / Keep-alive connection to the old Fedow

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :** `fedow_connect/fedow_api.py` envoie tous les appels à l'ancien Fedow par une
seule session HTTP par processus (`SESSION_HTTP_VERS_FEDOW`). La connexion TCP et TLS reste
ouverte d'un appel à l'autre. La session refuse les cookies. Un nouvel essai est fait une
fois si la connexion ne s'ouvre pas (toutes méthodes), ou si elle est coupée après l'envoi
d'un GET. **Un POST n'est jamais renvoyé** : pas de double débit.
/ One HTTP session per process for every call to the old Fedow: keep-alive, no cookies,
one retry for connect errors (any method) or GET read errors. A POST is never resent.

**Pourquoi / Why :** chaque appel créait une session neuve, donc une connexion et une
poignée de main TLS complètes. Au banc de charge, c'était 12 % du processeur des workers
(`TECH_DOC/SESSIONS/CHARGE/CONSTATS-2026-12-01.md` §7), plus la latence réseau en production.
/ Every call created a new session: a full TLS handshake, 12% of worker CPU under load.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `fedow_connect/fedow_api.py` | `SESSION_HTTP_VERS_FEDOW` (cookies refusés, nouvel essai sans double débit) ; `_get` et `_post` l'utilisent |
| `tests/pytest/test_fedow_connexion_gardee_ouverte.py` | nouveau : 5 tests avec un faux Fedow HTTP local |
| `TECH_DOC/SESSIONS/CHARGE/CHANTIER-10-connexion-fedow-gardee-ouverte.md` | fiche du chantier, mesure avant / après |

### Deploiement / Deployment
Rien de particulier. `supervisorctl restart gunicorn daphne celery` comme toujours.

---

## Comment tester (a la main) / Manual test
1. `docker exec lespass_django poetry run pytest tests/pytest/test_fedow_connexion_gardee_ouverte.py -v`
   -> 5 passés.
2. En dev, une vente FED en caisse aboutit, deux fois de suite.
