# Secours et restauration de la sauvegarde borg / Borg backup rescue drill and restore

**Date :** 2026-12-01
**Migration :** Non

## Résumé / Summary
**Quoi / What :**
- `.env` ajouté à l'archive du dump (`cron/saveDb.sh`), sa présence est contrôlée par `make check`.
- `make secours` : remonte une sauvegarde dans une copie jetable, **sur un autre serveur**, sans accès à Internet, avec les mails dans mailpit, et prouve qu'elle répond. Refuse de tourner sur la prod.
- `make restore` : vraie restauration de la base et de `www`, sur la prod ou sur un serveur neuf. Rien n'est effacé : l'état d'avant est renommé `*.avant-<date>`.

/ `.env` now archived with the dump. `make secours`: throwaway, offline copy of a backup on another server, with proofs. `make restore`: real restore (database + www), previous state kept aside.

**Pourquoi / Why :** une sauvegarde n'existe que si on sait la recharger. Rien ne le prouvait, et aucune restauration n'était scriptée. Sans le `.env` (`FERNET_KEY`), une base restaurée a des champs chiffrés illisibles.
/ A backup only exists if it can be reloaded; nothing proved it.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `cron/saveDb.sh` | Le `.env` part dans l'archive du dump, s'il est lisible par le conteneur |
| `cron/check_backup.sh` | Contrôle « `.env` présent dans l'archive » |
| `scripts/sauvegarde_commun.sh` | Nouveau : choix des archives, espace disque, extraction, lecture et rechargement du dump |
| `scripts/secours_sauvegarde.sh` | Nouveau : `make secours`, `make secours-stop` |
| `scripts/restaurer_sauvegarde.sh` | Nouveau : `make restore` |
| `docker-compose.secours.yml` | Nouveau : pile jetable `lespass-secours` (réseau sans Internet, mailpit, pas de Celery) |
| `Makefile` | Cibles `secours`, `secours-stop`, `restore` |
| `TECH_DOC/SESSIONS/SAUVEGARDE/SPEC.md` | Spec du chantier |

---

## Comment tester (à la main) / Manual test

### Test 1 — `make check` sur la prod, après déploiement
1. Attendre une sauvegarde (:00 ou :30), puis `make check`.
2. Attendu : `[ok] .env : present dans l'archive`.
3. En cas de `[KO] .env absent` : le `.env` n'est pas lisible par l'uid 1000 du conteneur. Vérifier avec `docker exec lespass_django test -r /DjangoFiles/.env && echo lisible`.

### Test 2 — `make secours` sur un autre serveur
1. Cloner le dépôt sur le même commit que la prod.
2. Copier le `.env` de prod depuis le coffre.
3. Copier la clé SSH du dépôt borg dans `./ssh/`, et l'hôte BWH dans `./ssh/known_hosts`. Les supprimer après le test.
4. `make secours`.
5. Attendu : `SECOURS OK`, avec 3 lieux en HTTP 200, `mail de test recu par mailpit` et `Internet coupe pour Django`.
6. `make secours-stop`.

**Durée :** le rechargement de 500 schémas n'a pas été mesuré. Prévoir de quelques minutes à plus d'une heure.

### Test 3 — refus sur la prod
Sur le serveur de prod, `make secours` doit s'arrêter tout de suite : `./database/PG_VERSION existe`.

### Test 4 — `make restore` (à ne faire qu'en vrai besoin, ou sur un serveur de test)
1. `make restore` (ou `make restore ARCHIVE=<nom>`).
2. Taper le domaine pour confirmer.
3. Attendu : `Restauration terminee`, puis la liste « A FAIRE » et les commandes de retour arrière.
4. Le journal complet est dans `logs/restauration_<date>.journal`.

### Tests déjà joués en dev (banc jetable, dépôt borg local, base de dev)
| Scénario | Résultat |
|---|---|
| `saveDb.sh` réel, puis `check_backup.sh` | `.env` archivé, tout `[ok]` |
| `.env` illisible | sauvegarde faite sans lui (code 0), `make check` en `[KO]` |
| `make secours` complet | 15 schémas rechargés, 3 lieux en 200, mail dans mailpit, Internet coupé |
| Secours : copie déjà présente / `./database/PG_VERSION` | refus |
| Secours : dump avec une requête SQL fausse | arrêt, erreur affichée |
| Secours : archive sans `.env` | `.env` local utilisé, avertissement |
| `make restore` sur serveur neuf (pas de `./database`) | base rechargée, HTTP 200 |
| `make restore` sur une prod qui tourne | `database`, `www` et le marqueur mis de côté ; nginx sert le nouveau `www` ; HTTP 200 |
| Restore : dump avec une erreur SQL | arrêt, commandes de retour arrière affichées |
| Restore : mauvais domaine tapé / `FERNET_KEY` différent / espace disque insuffisant | refus, rien de modifié |
| Commandes de retour arrière affichées | ancienne base et ancien `www` revenus, HTTP 200 |
