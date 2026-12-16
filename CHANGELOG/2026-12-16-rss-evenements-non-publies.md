# Le flux RSS ne publie plus les évènements non publiés / RSS feed no longer lists unpublished events

**Date :** 2026-12-16
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/flux-rss

## Resume / Summary
**Quoi / What :** le flux RSS d'un lieu (`/rss/latest/feed/`) ne liste plus que les évènements publiés et non archivés, comme l'agenda.
/ The venue RSS feed only lists published, non-archived events, like the agenda.
**Pourquoi / Why :** le flux prenait les 20 derniers évènements créés sans filtre. Un évènement en brouillon (« Publier » décoché) ou archivé apparaissait donc dans le flux public.
/ The feed took the 20 latest events with no filter, so drafts and archived events leaked publicly.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `tibrss/views.py` | `LatestEntriesEvent.items()` filtre `published=True` et `archived=False` |
| `tests/pytest/test_rss_evenements_publics.py` | Nouveau test : publié dedans, non publié et archivé dehors |

### Documentation

Nouveau point dans « Ce que contient le flux » : seuls les évènements publiés et non archivés y figurent, comme dans l'agenda.
/ New item in "What the feed contains": only published, non-archived events are listed, like the agenda.

---

## Comment tester (a la main) / Manual test
### Test 1 — évènement non publié
1. Dans l'admin, créer un évènement et décocher **Publier**.
2. Ouvrir `https://lespass.tibillet.localhost/rss/latest/feed/`.
3. L'évènement n'apparaît pas. Cocher **Publier** : il apparaît.

### Test 2 — évènement archivé
1. Cocher **Archiver** sur un évènement publié.
2. Recharger le flux : l'évènement n'apparaît plus.

### Test automatique
```bash
docker exec lespass_django bash -c "cd /DjangoFiles && poetry run pytest tests/pytest/test_rss_evenements_publics.py -q"
```
