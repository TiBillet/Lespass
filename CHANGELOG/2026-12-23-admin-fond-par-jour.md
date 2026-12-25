# Admin : un fond pastel pour les événements du même jour / Admin: pastel background for same-day events

**Date :** 2026-12-23
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/gerer-les-reservations-de-ressources

## Resume / Summary
**Quoi / What :** dans l'admin, les lignes qui partagent le même jour ont un fond pastel, dans la liste des événements et dans celle des réservations de ressources. Une ligne seule dans sa journée reste sans couleur. Deux pastels, vert et bleu, se relaient pour séparer deux journées chargées qui se suivent. Les réservations de ressources sont maintenant triées par créneau, le plus lointain en haut.
/ In the admin, rows sharing a day get a pastel background, in the events and resource bookings lists. Lone rows stay plain. Bookings are now sorted by slot, furthest first.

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
![Liste des événements : un pastel par journée partagée](images/2026-12-23-admin-fond-par-jour/01-liste-evenements.jpg)

### Documentation

La page explique le nouveau tri par **Créneau** de la liste des réservations, comment revenir aux dernières réservations reçues, et le fond pastel des réservations du même jour.
/ The page explains the new sort by slot, how to get back to the latest bookings, and the pastel background for same-day bookings.

Reste à faire : refaire la capture de la liste des réservations.

---

## Comment tester (a la main) / Manual test
1. Admin › **Évènements** : les événements qui commencent le même jour ont le même fond pastel. Un événement seul dans sa journée n'est pas coloré.
2. Trier par nom : le fond par jour disparaît, car les jours sont mélangés.
3. Admin › **Réservations de ressources** : la liste est triée par **Créneau**, avec les mêmes fonds.
4. Passer en mode sombre : les blocs restent visibles.

Un événement sur plusieurs jours compte pour son jour de début.

### Test automatique
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_admin_fond_par_jour.py -q
```
