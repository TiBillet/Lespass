# Image de production sans le groupe dev, Chromium dans l'image de dev / Production image without the dev group, Chromium in the dev image

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- L'image de production (`make release`) et le demarrage de production (`start.sh`) font
  `poetry install --without dev` : plus de pytest, Playwright, ruff, profileur ni outils de
  debug en production.
- L'image de dev est construite avec `AVEC_LE_DEV=1` (`docker-compose.yml`) : groupe dev ET
  Chromium de Playwright **dans l'image**. Un `docker compose down` / `up` ne perd plus le
  navigateur des tests E2E (ni `pyinstrument`).
- Le code de production n'importe plus aucun paquet du groupe dev.
/ Production installs without the Poetry dev group; the dev image bakes in the dev group and
Playwright's Chromium, so E2E tests survive a compose down/up.

**Pourquoi / Why :** la production installait tout le groupe dev. Chromium etait installe a la
main dans le conteneur de dev, et disparaissait a chaque recreation du conteneur.
/ Production installed the whole dev group; Chromium vanished on every container recreation.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `dockerfile` | argument `AVEC_LE_DEV` (0 par defaut) : `poetry install --without dev`, ou `poetry install` + `playwright install chromium` |
| `docker-compose.yml` | `lespass_django` et `lespass_celery` construits avec `AVEC_LE_DEV: "1"` |
| `start.sh` | `poetry install --without dev` |
| `scripts/mise_a_jour_prod.sh` | controle du venv de prod en `--without dev --dry-run` (sinon le groupe dev absent bloquerait chaque mise a jour) |
| `pyproject.toml`, `poetry.lock` | `playwright`, `ruff`, `yamllint`, `djangorestframework-stubs` passent dans le groupe dev ; `pytest` en double retire du groupe principal ; `faker` passe dans le groupe principal (commandes `demo_data`, `demo_data_v2`). Aucune version ne change. |
| `TiBillet/settings.py` | import mort `from faker.utils.text import slugify` retire ; `django_extensions` declare seulement avec `DEBUG` |
| `root_billet/utils.py` | fonction `pp()` inutilisee retiree, avec son import d'`IPython` |

### A faire une fois en dev / One-time dev action
`docker compose build lespass_django lespass_celery` puis `docker compose up -d` : le
conteneur de dev prend la nouvelle image (le serveur du pane byobu est a relancer).

### Premier deploiement en production / First production deployment
Le venv de production actuel contient encore le groupe dev : `--without dev` ne retire rien
(pas de `--sync`), le controle de `mise_a_jour_prod.sh` passe donc. La nouvelle image arrive
sans le groupe dev.

---

## Comment tester (a la main) / Manual test

### Test 1 — image de production
1. `docker build -t lespass-verif-prod:local .`
2. Dans cette image, avec `DEBUG=0` : `poetry run python manage.py check` -> aucun probleme ;
   `pytest`, `playwright`, `ruff`, `pyinstrument`, `django_extensions` absents ; `faker`
   present ; `TiBillet.asgi`, `TiBillet.wsgi` et les taches Celery se chargent.
3. `docker rmi lespass-verif-prod:local`

### Test 2 — Chromium apres down / up
1. `docker compose build lespass_django lespass_celery && docker compose down && docker compose up -d`
2. `make e2e` (ou un seul test E2E) : le navigateur est trouve sans `playwright install`.
