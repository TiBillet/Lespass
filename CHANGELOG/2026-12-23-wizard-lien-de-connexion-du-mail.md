# Wizard : le mail « espace prêt » connecte toujours l'admin / Wizard: the "space ready" email always logs the admin in

**Date :** 2026-12-23
**Migration :** Non
**Documentation :** Aucune page : le parcours décrit dans la documentation ne change pas.

## Résumé / Summary
**Quoi / What :** le mail « votre espace est prêt » contient le lien qui connecte directement l'admin, même quand son compte n'existe pas encore. / The "space ready" email holds the direct login link even when the admin account does not exist yet.
**Pourquoi / Why :** la tâche créait ce compte sans lieu réel, échouait, et envoyait un simple lien `/admin/`. / The task created the account without a real venue, failed, and sent a plain `/admin/` link.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `onboard/tasks.py` | `onboard_ready_mailer` prépare le compte dans le contexte du nouveau lieu |
| `onboard/tests/test_tasks_mailers.py` | Le test exige le lien de connexion, et n'accepte plus le lien de secours |

---

## Comment tester (à la main) / Manual test
1. Redémarrer Celery (`rsc`).
2. Créer un lieu avec le wizard, avec une adresse e-mail neuve.
3. Ouvrir le mail « votre espace est prêt » dans Mailpit : le lien contient `/emailconfirmation/`.
4. Cliquer : on arrive dans l'admin du nouveau lieu, connecté.

### Tests automatiques
`make test ARGS="onboard/tests/"`
