# Bénévolat : les tâches du calendrier rangées par date de début / Volunteering: calendar tasks ordered by start

**Date :** 2026-12-12
**Migration :** Non

## Resume / Summary
**Quoi / What :** Dans la grille d'un planning de bénévoles (vue ordinateur), les lignes (une par tâche) sont rangées par le premier créneau de la tâche dans la semaine : le jour, puis l'heure de début. Avant, elles étaient rangées par nom. / In the volunteer planning grid (desktop), rows (one per task) are ordered by the task's first slot of the week: day, then start time, instead of by name.
**Pourquoi / Why :** La grille se lit comme le déroulé de la semaine : ce qui commence tôt est en haut. / The grid reads like the week's timeline: what starts first is on top.

Un créneau sans heure (toute la journée) passe après les créneaux avec heure du même jour, comme dans la vue mobile. La vue mobile, déjà rangée par jour puis par heure, ne change pas.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `booking/benevolat.py` | `construire_le_planning` : lignes rangées par premier besoin (ordre des besoins déjà trié), plus par nom |
| `tests/pytest/test_benevolat_semaines.py` | Test `test_les_lignes_de_la_grille_sont_rangees_par_premier_debut_de_la_tache` |

---

## Comment tester (a la main) / Manual test
### Test 1 — scénario nominal
1. Dans l'admin, créer un planning publié avec trois tâches : « A ménage » mercredi 8h, « B bar » mardi 18h, « C accueil » mardi 9h (même semaine).
2. Ouvrir la page publique du planning sur un écran large (plus de 760 px).
3. Vérifier l'ordre des lignes : C accueil, B bar, A ménage.

### Test 2 — tâche sur plusieurs jours
1. Ajouter à « A ménage » un créneau le lundi 20h de la même semaine.
2. Recharger : « A ménage » passe en première ligne (son premier créneau est le lundi).

### Verifs automatiques
- `make test ARGS="tests/pytest/test_benevolat_semaines.py"`
