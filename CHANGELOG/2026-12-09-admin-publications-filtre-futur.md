# Publications réseaux sociaux : filtres et affichage comme les événements / Social publications: same filters and display as events

**Date :** 2026-12-09
**Migration :** Non

## Resume / Summary
**Quoi / What :** La liste admin des publications (`/admin/reseaux_sociaux/publication/`)
n'affiche par défaut que les publications à venir, les prochaines en premier. Un filtre
« Dans le futur / Passé / Tous » s'ajoute, ainsi qu'une plage de dates (à l'heure du lieu)
et la navigation par date. La date prévue est précédée du jour de la semaine (« Ven 11 décembre
2026 20:50 »), comme la liste des événements.
/ The admin publication list shows upcoming publications first and only by default, with a
Future / Past / All filter, a date range filter, date navigation and the weekday before the date.

**Pourquoi / Why :** Retrouver vite les prochaines publications, avec les mêmes repères
que la liste des événements.
/ Find the next publications quickly, with the same landmarks as the event list.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/filtres.py` | Nouveau : accueille `RangeDateTimeFilterWithTimeZone`, déplacé d'`admin_tenant.py` (sinon import circulaire) |
| `Administration/admin_tenant.py` | Importe `RangeDateTimeFilterWithTimeZone` depuis `filtres.py` ; imports devenus inutiles retirés |
| `Administration/admin/reseaux_sociaux.py` | `PublicationDateFilter`, plage de dates, `date_hierarchy`, tri croissant, jour de la semaine |

---

## Comment tester (a la main) / Manual test

### Test 1 — liste par défaut
1. Ouvrir `/admin/reseaux_sociaux/publication/`.
2. Seules les publications dont la date prévue est dans le futur s'affichent.
3. La plus proche est en haut. La date commence par le jour abrégé (« Lun », « Mar »…).

### Test 2 — filtre Passé / Tous
1. Dans le panneau des filtres, « Date prévue » : choisir « Passé ».
2. Seules les publications passées s'affichent.
3. Choisir « Tous » : tout s'affiche, triées de la plus ancienne à la plus récente.

### Test 3 — plage de dates
1. Choisir « Tous », puis une plage « du … au … » dans le filtre de dates.
2. Seules les publications de la plage s'affichent (bornes à l'heure du lieu).

### Test 4 — non-régression
1. Listes Événements et Ventes : le filtre de plage de dates fonctionne toujours.
