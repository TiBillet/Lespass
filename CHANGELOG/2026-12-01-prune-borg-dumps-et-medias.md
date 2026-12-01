# Prune borg : dumps et médias séparés, puis compact / Borg prune: dumps and medias apart, then compact

**Date :** 2026-12-01
**Migration :** Non

## Résumé / Summary
**Quoi / What :** `cron/saveDb.sh` lance deux `borg prune` au lieu d'un : un pour les dumps
(`--glob-archives "<DOMAIN>-M????-20*"`), un pour les médias (`"<DOMAIN>-M????-MEDIA-*"`).
Les règles de conservation ne changent pas. Puis `borg compact` libère la place.
/ Two prunes instead of one (dumps, medias), same retention rules, then `borg compact`.

**Pourquoi / Why :** un seul prune mélangeait les deux sortes d'archives. Chaque jour,
`--keep-daily` ne gardait que la dernière archive créée : celle des médias. Au-delà de
7 jours, il ne restait **aucun dump** de la base. Et depuis borg 1.2, `prune` ne libère pas
la place sans `compact`.
/ A single prune kept only the media archive of each day: no database dump survived past
7 days. Since borg 1.2, prune frees no space without compact.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `cron/saveDb.sh` | Deux prunes avec `--glob-archives`, puis `borg compact` |
| `TECH_DOC/SESSIONS/SAUVEGARDE/SPEC.md` | Le prune n'est plus hors périmètre |

---

## Comment tester (à la main) / Manual test

### Test 1 — avant de déployer, en prod, à blanc
Ce que le nouveau prune garderait (rien n'est effacé avec `--dry-run`) :
```bash
docker exec lespass_django bash -c 'borg prune --dry-run --list --keep-within=7d --keep-daily=30 --keep-weekly=12 --keep-monthly=-1 --keep-yearly=-1 --glob-archives "$DOMAIN-M????-20*" $BORG_REPO 2>&1 | grep -c "^Keeping"'
```
Attendu : environ 7 × 48 dumps (les 7 derniers jours). Les jours plus vieux n'ont plus de dump : ils ont déjà été effacés par l'ancien prune.

### Test 2 — archives qu'aucun motif ne couvre
```bash
docker exec lespass_django bash -c 'borg list --short $BORG_REPO | grep -vE -- "-M[0-9]{4}-(MEDIA-)?20" | head'
```
Ces archives (ancien nommage) ne sont plus jamais élaguées. À effacer à la main si besoin.

### Test 3 — après déploiement
Le journal de la sauvegarde suivante montre deux blocs « on prune », puis « on compacte ».
Puis `make check` : tout en `[ok]`.

### Test déjà joué (banc jetable, borg 1.4 de l'image, dépôt local)
90 jours d'archives, 2 passages par jour (dump + MEDIA), deux numéros de migration :
| Prune | Dumps gardés | Médias gardés |
|---|---|---|
| Ancien (un seul, sans glob) | 16 (les 7 derniers jours seulement) | 53 |
| Nouveau (deux prunes) | 54, le plus vieux à J-90 | 54 |

Chaque dump gardé a son archive MEDIA du même passage. `borg compact` sort en code 0.
