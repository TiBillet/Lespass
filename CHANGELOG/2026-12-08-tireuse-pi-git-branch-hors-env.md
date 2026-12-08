# Tireuse : GIT_BRANCH et GIT_REPO retirés du .env du Pi / Tap: GIT_BRANCH and GIT_REPO removed from the Pi .env

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :** `make claim` n'écrit plus `GIT_BRANCH` ni `GIT_REPO` dans le `.env` du Pi.
Le Makefile ne les lit plus et `make claim` n'accepte plus `REPO=` ni `BRANCH=`.
/ `make claim` no longer writes `GIT_BRANCH` nor `GIT_REPO` to the Pi `.env`; the Makefile
no longer reads them and `make claim` no longer takes `REPO=` / `BRANCH=`.

**Pourquoi / Why :** ces deux variables ne servaient à rien. `git-update.sh` et `make update`
font un simple `git pull` : ils suivent la branche du clone, choisie par `install_pi.sh`.
Modifier `GIT_BRANCH` dans le `.env` ne changeait pas la branche, contrairement à ce que
disait la doc.
/ Both variables were dead: updates run a plain `git pull` on the clone's tracked branch,
so editing `GIT_BRANCH` in the `.env` changed nothing, contrary to the docs.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/config/env_example` | Section « Git » retirée |
| `controlvanne/Pi/config/claim.sh` | Arguments 4 et 5 (dépôt, branche) retirés |
| `controlvanne/Pi/Makefile` | `DEFAULT_REPO` / `DEFAULT_BRANCH` et `REPO=` / `BRANCH=` retirés |
| `controlvanne/Pi/install_pi.sh` | N'envoie plus dépôt et branche à `make claim` (les questions restent : elles fixent le clone) |
| `controlvanne/Pi/README.md`, `controlvanne/README.md` | Variables retirées de la doc du `.env` |
| `TECH_DOC/SESSIONS/CONTROLVANNE/INDEX.md` | Note « Actions au merge » mise à jour |

Les Pi déjà installés gardent ces deux lignes dans leur `.env`. Elles sont ignorées, sans effet.
/ Already installed Pis keep both lines in their `.env`; they are ignored.

---

## Comment tester (a la main) / Manual test

### Test 1 — appairage
1. Sur un Pi (ou une copie de `controlvanne/Pi/`), générer un code PIN dans l'admin.
2. `make claim PIN=<code> SERVER=https://<racine>`
3. Vérifier que `.env` est créé, sans ligne `GIT_REPO` ni `GIT_BRANCH`, et sans `__...__` restant :
   `grep -E "GIT_|__" .env` ne renvoie rien.

### Test 2 — commande générée par le Makefile (sans Pi)
`make -n -C controlvanne/Pi claim PIN=123456 SERVER=https://x.tld` affiche un appel
`claim.sh` à trois arguments.

### Test 3 — installation complète
`install_pi.sh` sur un Pi neuf : le clone se fait sur la branche demandée, puis l'appairage réussit.
