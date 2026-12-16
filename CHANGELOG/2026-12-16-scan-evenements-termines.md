# Scan : les événements terminés ne sont plus listés / Scan: finished events are no longer listed

**Date :** 2026-12-16
**Migration :** Non
**Documentation :** Aucune page : la doc de l'app Scan ne décrit pas la règle de la liste des événements.

## Resume / Summary
**Quoi / What :** l'app Scan (route `GET /scan/events/`) ne montre plus un événement dont
l'heure de fin est passée. Même règle que `Event.est_termine` : avec une heure de fin,
l'événement reste listé jusqu'à cette heure ; sans heure de fin, il reste 24 h après son début.
/ The Scan app no longer lists an event whose end time has passed (same rule as `Event.est_termine`).

**Pourquoi / Why :** un concert fini à 23 h apparaissait encore le lendemain matin, car son
début était dans les dernières 24 h (issue #537). Reprise de la PR #541 (Mr-Neutr0n), partie scan seulement.
/ A concert that ended at 11 pm was still listed the next morning (issue #537). Taken over from PR #541, scan part only.

La route publique v1 `GET /api/events?only_futur=true`, lue par l'app 1.1, ne change pas :
elle reste alignée sur l'API v2.
/ The public v1 route `only_futur` (read by app 1.1) is unchanged, to stay aligned with API v2.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views_scan.py` | `list_events` : filtre « pas encore terminé » (fin pas passée, ou sans fin et début dans les dernières 24 h) |
| `tests/pytest/test_scan_liste_des_evenements.py` | Test : un concert commencé il y a 6 h et fini il y a 4 h n'est plus listé |

---

## Comment tester (a la main) / Manual test

### Test 1 — concert terminé
1. Dans l'admin, créer un événement qui a commencé il y a 6 h et s'est terminé il y a 4 h.
2. Ouvrir l'app Scan 1.2 sur le lieu, écran de choix de l'événement.
3. Vérifier : l'événement n'apparaît pas.

### Test 2 — soirée sans heure de fin
1. Créer un événement commencé il y a 20 h, sans heure de fin.
2. Vérifier : il apparaît dans l'app Scan.

### Test 3 — festival en cours
1. Créer un événement commencé hier, qui finit demain.
2. Vérifier : il apparaît dans l'app Scan.

### Cas limite — l'événement se termine pendant le scan
L'événement sort de la liste à la minute même de son heure de fin.
- App 1.2 : un événement déjà choisi reste ouvert, le scan continue. Seul un appareil qui
  ouvre l'événement APRÈS l'heure de fin ne le trouve plus.
- App 1.1 : elle lit `only_futur`, qui n'a pas changé. Elle montre encore les événements
  terminés depuis moins d'un jour.

### Verifs automatiques
- `tests/pytest/test_scan_liste_des_evenements.py`
