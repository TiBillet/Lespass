# Contrôle de la sauvegarde borg (make check) / Borg backup check (make check)

**Date :** 2026-12-01
**Migration :** Non

## Résumé / Summary
**Quoi / What :** nouveau script `cron/check_backup.sh` et cible `make check`. Le script vérifie que la dernière sauvegarde faite par `cron/saveDb.sh` est restaurable, sans rien restaurer. Il contrôle trois choses : la fraîcheur des deux archives (dump et médias), leur contenu, et une lecture complète du dump. Il sort en code non nul en cas de problème.
/ New `cron/check_backup.sh` script and `make check` target: checks that the latest borg backup is restorable (freshness, content, full dump read), non-zero exit code on failure.

**Pourquoi / Why :** jusqu'ici, rien ne vérifiait la sauvegarde. Un cron arrêté, un dump vide ou tronqué passaient inaperçus. C'est l'étape « check » des conventions stack-service.
/ Nothing checked the backup: a dead cron or a truncated dump went unnoticed.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `cron/check_backup.sh` | Nouveau : contrôle de la dernière sauvegarde borg |
| `Makefile` | Cible `make check` (lance le script dans `lespass_django`) |

---

## Comment tester (à la main) / Manual test

### Test 1 — en production
1. Sur le serveur, dans le dossier Lespass : `make check`.
2. Attendu : trois sections, toutes en `[ok]`, et la ligne finale « La dernière sauvegarde est restaurable. ».
3. Regarder le nombre de schémas affiché à l'étape 3 : il doit être proche du nombre de lieux (environ 500).
4. Le script télécharge tout le dump : la durée dépend de sa taille.

### Test 2 — brancher le contrôle dans la crontab de l'hôte (à faire par le mainteneur)
Une fois par jour, pas après chaque sauvegarde, car il télécharge tout le dump :
```
15 6 * * * docker exec lespass_django /DjangoFiles/cron/check_backup.sh >> <journal> 2>&1
```
Le journal doit être dans un fichier où l'utilisateur de la crontab a le droit d'écrire. Sinon, cron n'exécute rien.

### Test 3 — cas d'échec (déjà joués dans un conteneur jetable, dépôt borg temporaire)
| Scénario | Résultat attendu |
|---|---|
| Sauvegarde normale | `[ok]` partout, code 0 |
| Dump SQL tronqué (gzip valide) | `[KO] dump INCOMPLET`, code 1 |
| Fichier gzip coupé | `[KO] dump illisible`, code 1 |
| Dump vide (0 octet) | `[KO] … est vide`, code 1 |
| Dump absent de l'archive | `[KO] … absent de l'archive`, code 1 |
| Archives vieilles d'un mois | `[KO]` fraîcheur sur les deux archives, code 1 |
| Aucune archive | `[KO] aucune archive`, code 1 |
| Dépôt illisible | `ARRET INATTENDU`, code 2 |

### Réglages
- `AGE_MAX_HEURES` (défaut 2) : âge maximal de la dernière archive.
- Le script attend jusqu'à 30 min que le dépôt soit libre si `saveDb.sh` est en cours.

### Limite
Le script ouvre le dépôt avec la passphrase du `.env`, pas avec celle du coffre. Il faut vérifier une fois, depuis une autre machine, que la passphrase du coffre ouvre bien le dépôt.
