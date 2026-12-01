# Outils de profilage, en dev et sur le banc / Profiling tools, dev and bench

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :** deux outils pour savoir ou part le temps processeur, jamais actifs en
production.
- **pyinstrument** (groupe dev de Poetry) : un middleware qui ecrit un rapport HTML par
  requete dans `profilage/`. Actif seulement si `DEBUG=1` ET `PROFILAGE_PYINSTRUMENT=1`.
- **py-spy** sur le banc de charge : `make bench ARGS="--profiler"` ou
  `banc.sh profiler`. Il tourne dans un conteneur jetable qui partage les processus de
  `charge_django` ; il n'est installe ni dans l'image ni dans `pyproject.toml`.
/ pyinstrument middleware in dev only (DEBUG=1 and PROFILAGE_PYINSTRUMENT=1); py-spy flamegraphs
on the load bench from a throwaway sidecar container.

**Pourquoi / Why :** le banc montre un processeur sature (`TECH_DOC/SESSIONS/CHARGE/CONSTATS-2026-12-01.md`) ;
avant de changer `moyens_paiement`, `lire_nfc` ou `payer`, il faut savoir ce qui coute.
/ Measure what costs before optimising.

**Garde-fou production / Production guard :** la production fait `poetry install` sans
exclure le groupe dev (`dockerfile`, `start.sh`) : pyinstrument y est donc installe, mais le
middleware n'est ajoute que si `DEBUG=1`, que la production n'a jamais.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `pyproject.toml`, `poetry.lock` | `pyinstrument` dans le groupe dev |
| `TiBillet/settings.py` | middleware pyinstrument si `DEBUG` et `PROFILAGE_PYINSTRUMENT=1` |
| `.gitignore` | `profilage/` |
| `benchmark/scripts/banc.sh` | sous-commande `profiler [attente_s] [duree_s]` (py-spy) |
| `benchmark/scripts/mesurer.py` | option `--profiler` |
| `benchmark/README.md` | section « Profiler » |

---

## Comment tester (a la main) / Manual test

### Test 1 — pyinstrument en dev
1. Dans le pane du serveur de dev : `export PROFILAGE_PYINSTRUMENT=1; rsp`.
2. Ouvrir une page de `https://lespass.tibillet.localhost/`.
3. Un fichier `profilage/<duree>s <chemin> <horodatage>.html` apparait ; l'ouvrir.
4. `unset PROFILAGE_PYINSTRUMENT; rsp` : plus aucun rapport.

### Test 2 — jamais en production
`docker exec lespass_django bash -c 'cd /DjangoFiles && DEBUG=0 PROFILAGE_PYINSTRUMENT=1 poetry run python -c "import django,os;os.environ.setdefault(\"DJANGO_SETTINGS_MODULE\",\"TiBillet.settings\");django.setup();from django.conf import settings as s;print(any(\"pyinstrument\" in m for m in s.MIDDLEWARE))"'`
-> `False`.

### Test 3 — py-spy sur le banc
`make bench ARGS="--duree 300 --profiler --accepter-turbo"` puis ouvrir
`benchmark/bruts/<identifiant>/profil_gunicorn.svg`.
