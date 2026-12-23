# Admin : un fond de couleur par jour dans les listes / Admin: one background colour per day in lists

**Date :** 2026-12-23
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/gerer-les-reservations-de-ressources

## Resume / Summary
**Quoi / What :** dans l'admin, les lignes d'un même jour ont le même fond, dans la liste des événements et dans celle des réservations de ressources. Le fond change à chaque nouveau jour : vert, neutre, vert, neutre. Les réservations de ressources sont maintenant triées par créneau, le plus lointain en haut.
/ In the admin, rows of the same day share a background, in the events list and the resource bookings list. Bookings are now sorted by slot, furthest first.

**Pourquoi / Why :** voir d'un coup d'œil les événements ou les créneaux du même jour, pour repérer ceux qui se chevauchent.
/ Spot same-day events or slots at a glance, to notice overlaps.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/mixins.py` | `FondParJourMixin` : pose le fond de chaque ligne |
| `Administration/templates/admin/fond_par_jour/list_before.html` | Les couleurs, en clair et en sombre |
| `Administration/admin_tenant.py` | `EventAdmin` : utilise le mixin, attribut dans la colonne Date |
| `Administration/admin/resources.py` | `BookingAdmin` : utilise le mixin, tri par créneau |
| `tests/pytest/test_admin_fond_par_jour.py` | Tests |

### Captures / Screenshots
![Liste des événements : un fond par jour](images/2026-12-23-admin-fond-par-jour/01-liste-evenements.jpg)

---

## Comment tester (a la main) / Manual test
1. Admin › **Évènements** : les événements qui commencent le même jour ont le même fond.
2. Trier par nom : le fond par jour disparaît, car les jours sont mélangés.
3. Admin › **Réservations de ressources** : la liste est triée par **Créneau**, avec un fond par jour.
4. Passer en mode sombre : les blocs restent visibles.

Un événement sur plusieurs jours compte pour son jour de début.

### Test automatique
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_admin_fond_par_jour.py -q
```
