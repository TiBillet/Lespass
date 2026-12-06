# Période d'ouverture vide : erreur de champ au lieu d'un plantage / Empty opening entry: field error instead of a crash

**Date :** 2026-12-06
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans l'admin, enregistrer un horaire hebdomadaire avec une ligne « période d'ouverture » incomplète affiche les erreurs « champ obligatoire ». La page ne plante plus.
/ In the admin, saving a weekly opening with an incomplete opening entry now shows "required field" errors instead of a 500.

**Pourquoi / Why :** Django appelle `OpeningEntry.clean()` même quand un champ a déjà une erreur. `clean()` comparait `None` à `30` : `TypeError`, erreur 500 (Sentry BILLETTERIE-COOP-WK, en production).
/ Django calls `clean()` even when a field already failed; comparing `None` to `30` raised a `TypeError`.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `booking/models.py` | `OpeningEntry.clean()` s'arrête si un champ obligatoire est vide ; le contrôle `start_time` devenu inutile est retiré |
| `booking/tests/test_weekly_opening_overlap.py` | Test : une ligne vide lève `ValidationError` sur les 4 champs, pas `TypeError` |

---

## Comment tester (a la main) / Manual test
### Test 1 — ligne incomplète
1. Admin > Réservations > Horaires hebdomadaires > ouvrir un horaire.
2. Ajouter une période d'ouverture, ne remplir aucun champ (ou seulement le jour).
3. Enregistrer.
4. Attendu : la page se réaffiche avec « Ce champ est obligatoire » sur les champs vides. Pas d'erreur 500.

### Test 2 — non-régression
1. Remplir correctement la ligne (lundi, 09:00, 60 min, 3 créneaux).
2. Enregistrer : la ligne est créée.
3. Ajouter une ligne qui chevauche : l'erreur de chevauchement s'affiche toujours.

### Tests auto
`docker exec lespass_django poetry run pytest booking/tests/test_weekly_opening_overlap.py -v`
