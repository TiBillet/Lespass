# Mise à jour de nuit : image vérifiée et mail de fin / Night update: verified image and end mail

**Date :** 2026-12-16
**Migration :** Non
**Documentation :** aucune page publique (outil du mainteneur) ; référence : `TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md`, risques « update_nuit »

## Resume / Summary
**Quoi / What :** `make update_nuit` vérifie dès la programmation que l'image
`tibillet/lespass:latest` est la release du commit figé (même commit, même `VERSION`). À 02:05,
le même contrôle refuse la mise à jour, avant toute modification, si une autre release a été
faite entre-temps sans reprogrammer la nuit. À la fin d'une mise à jour programmée, un mail
part vers `ADMIN_EMAIL` : réussie, ÉCHOUÉE (avec la raison et la fin du journal) ou rien à faire.
/ `make update_nuit` checks at scheduling time that `latest` is the frozen commit's release
(same commit and VERSION); at 02:05 the same check refuses the update if another release was
made meanwhile. A scheduled update ends with a mail to ADMIN_EMAIL (succeeded, FAILED, nothing to do).

**Pourquoi / Why :** la nuit, personne ne lit la sortie : un échec ne se voyait que le lendemain,
dans le journal. Et une release faite le soir rendait l'image différente du commit prévu.
/ At night nobody reads the output; an evening release made the image differ from the planned commit.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `scripts/verifier_image_de_release.sh` | **Nouveau** : `latest` = commit ET `VERSION` du commit donné |
| `scripts/mise_a_jour_prod.sh` | Contrôle de l'image avec `CIBLE` (deux voies, avant toute modification) ; gestionnaire de sortie unique `a_la_sortie` (worker en trop + mail) ; raison gardée par `arreter` ; résultats « rien à faire » et « réussie » |
| `Makefile` | `update_nuit` : contrôle de l'image avant de programmer, `PREVENIR_PAR_MAIL=1` dans la tâche `at` |
| `Administration/management/commands/mail_mise_a_jour.py` | **Nouveau** : fabrique et envoie le mail (fin du journal sur l'entrée standard) |
| `tests/pytest/test_mail_mise_a_jour.py` | **Nouveau** : 7 tests |
| `TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md` | Risques « update_nuit », étape 5, ligne du Makefile |

Règles :
- Le mail ne part que pour une mise à jour programmée (`PREVENIR_PAR_MAIL=1`, posé par
  `update_nuit`). `make update` à la main : pas de mail, sauf `PREVENIR_PAR_MAIL=1 make update`.
- Il passe par Django dans `lespass_django`, vers `ADMIN_EMAIL` du `.env`. Si le conteneur ne
  répond plus, pas de mail : le journal reste dans `logs/mise_a_jour_*.journal`.
- Expéditeur : `DEFAULT_FROM_EMAIL`, sinon `EMAIL_HOST_USER` (même repli que le reste du projet).
- Contrôle de nuit : si Docker Hub ne répond pas, le contrôle porte sur l'image déjà tirée à la
  programmation. La voie avec image garde un pull strict.
- Un échec du ménage des images (après la mise à jour) n'est plus un échec : la prod est à jour.
- Le serveur exécute ses scripts d'AVANT la mise à jour : la première nuit qui suit le
  déploiement de ce changement tourne encore avec l'ancien script (ni contrôle de version, ni mail).

---

## Comment tester (a la main) / Manual test

### Test 1 — programmation
1. Sur le serveur, juste après une release : `make update_nuit`.
   Attendu : « Image vérifiée : tibillet/lespass:latest = version X, commit … », puis la tâche `at`.
2. `at -c <numéro>` : la dernière ligne contient `PREVENIR_PAR_MAIL=1 COMPLET=... make update`.
3. Pousser un commit sans release, puis `make update_nuit` : refus « … pas celle de … ».

### Test 2 — mail, sans attendre la nuit
1. Sur le serveur, déjà à jour : `PREVENIR_PAR_MAIL=1 make update`.
   Attendu : « Déjà à jour… Rien à faire » et un mail « rien à faire » à ADMIN_EMAIL.

### Test 3 — refus de nuit
1. Programmer la nuit sur la release A, puis faire la release B sans répondre « ok ».
2. Le lendemain : mail « ÉCHOUÉE », raison « … est la release B … », prod inchangée.

### Verifs
- `make test ARGS="tests/pytest/test_mail_mise_a_jour.py"`
- `bash scripts/verifier_image_de_release.sh <commit>` sur une machine qui a l'image.
