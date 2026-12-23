# Release : invite de mise en prod en fin de `make release` / Release: prod update prompt at the end of `make release`

**Date :** 2026-12-15
**Migration :** Non
**Documentation :** aucune page publique (outil du mainteneur) ; référence : `TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md`, geste 1, étape 8

## Resume / Summary
**Quoi / What :** à la fin de `make release`, une question : « Programmer la mise en prod de
<version> cette nuit (02:05) ? [ok/N] ». Sur « ok », la machine du mainteneur se connecte au
serveur de prod (`PROD_SSH`), annule une mise à jour déjà programmée et lance
`make update_nuit`. `make check-release` contrôle le serveur en lecture seule. Les titres
qui contiennent eux-mêmes « / » ne sont plus coupés dans l'annonce Discord.
/ At the end of `make release`, an "ok" schedules tonight's prod update over ssh (replacing
an already scheduled one). `make check-release` checks the server read-only. Titles that
contain " / " are no longer cut in the Discord announcement.

**Pourquoi / Why :** la release et la mise en prod se suivent presque toujours ; un seul geste
évite d'oublier la seconde ou d'en programmer deux.
/ Release and prod update almost always follow each other.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `scripts/release.sh` | Lecture et découpage de `PROD_SSH`, script envoyé au serveur (contrôle ou programmation), invite en étape 7, contrôle dans `check-release` ; un échec Discord n'arrête plus avant l'invite |
| `scripts/notes_de_release.py` | `partie_francaise()` : un texte français qui contient « / » n'est plus coupé (séparateur du milieu) |
| `tests/pytest/test_notes_de_release.py` | +1 test (13) |
| `env_example` | Variable `PROD_SSH` |
| `TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md` | Étape 8 et contrôle de `check-release` |

Règles :
- `PROD_SSH` : `ssh://utilisateur@serveur:port/dossier` (port facultatif) ou
  `alias:/dossier` (alias de `~/.ssh/config`). Sans port écrit, pas d'option `-p` : ssh prend le
  port de la config ssh, ou 22. Vide : pas d'invite. Mal formé : avertissement.
- L'annonce Discord dit « Lespass X est publiée » (et non « en ligne ») : la prod n'est mise à
  jour que la nuit, sur « ok ».
- Seuls `ok`, `o`, `oui` programment. Entrée seule, `n`, `non`, `no` : rien. Sans terminal :
  pas d'invite.
- (2026-12-22) Toute autre réponse est affichée telle que le script l'a lue, puis la question
  est reposée.
- (2026-12-22) Ce que le terminal a reçu pendant la construction est vidé avant la question.
  Sinon ces restes se collent devant la réponse : l'écran montre « ok », le script lit « xok »
  et ne programme rien.
- L'annulation est dans le script envoyé par ssh, pas dans `update_nuit` : le serveur exécute
  le Makefile d'avant la mise à jour. Chaque tâche annulée est affichée.

---

## Comment tester (a la main) / Manual test

### Test 1 — contrôle (lecture seule)
1. `.env` : `PROD_SSH=ssh://utilisateur@serveur:port/dossier`.
2. `make check-release` : section « Mise en prod » : serveur, port, dossier, puis « Serveur … :
   dossier, branche main à <sha> » et « Aucune mise à jour déjà programmée » (ou la tâche).

### Test 2 — vraie release
1. `make release` : après l'annonce Discord, la question. Répondre `ok`.
2. Attendu : « Annulée et remplacée : … » si une tâche existait, puis la sortie de
   `make update_nuit` (cible figée, commits, `atq`).
3. Sur le serveur : `atq` montre une seule tâche à 02:05.

### Test 3 — refus
1. Répondre Entrée : « Pas de mise en prod programmée. », rien côté serveur.

### Test 4 — touches tapées pendant la construction
1. Pendant la construction de l'image, taper quelques lettres et une flèche.
2. À la question, répondre `ok` : la mise en prod est programmée.
3. Répondre `okk` : « Reponse non comprise : okk. Taper ok ou n. », puis la question revient.
