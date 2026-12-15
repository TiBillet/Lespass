# Bilan des heures de bénévolat / Volunteering hours report

**Date :** 2026-12-13
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/bilan-des-heures-de-benevolat

## Resume / Summary
**Quoi / What :** Une page d'admin « Bilan des heures » dans le module Bénévolat (dernière ligne de la page du module) : pour une année, les heures données par les bénévoles, par mois et par tâche, avec le nombre de personnes. Un bouton télécharge les mêmes chiffres en CSV. / A "Hours report" admin page in the Volunteering module (last row of the module page): one year's volunteering hours per month and task, with head counts, plus a CSV download of the same figures.

**Pourquoi / Why :** Les lieux doivent rendre compte du bénévolat (subventions, rapport d'activité) sans exposer de données personnelles. Aucun nom ni e-mail n'apparaît : seulement des totaux. / Venues need to report volunteering (grants, activity reports) without exposing personal data.

**Règles de calcul / Counting rules :**
- seuls les créneaux terminés comptent ;
- heures = durée du créneau × personnes inscrites ; un créneau de nuit (21:00 → 00:00) compte 3 h ;
- un créneau « toute la journée » compte 7 h ;
- personnes = personnes différentes (une personne venue trois fois dans le mois compte une fois dans le mois).

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `booking/bilan_benevolat.py` | Nouveau : le calcul (`bilan_du_benevolat`) et le CSV (`generer_csv_du_bilan`) |
| `Administration/admin/benevolat.py` | Routes `bilan/` et `bilan/csv/` sur `PlanningBenevoleAdmin` |
| `Administration/templates/admin/booking/bilan_benevolat.html` | Nouveau : la page |
| `Administration/admin/dashboard.py` | Entrée « Bilan des heures » du module, description, catégorie « analyser » |
| `booking/tests/test_benevolat_bilan.py` | Nouveau : 10 tests (calcul, page, CSV, droits) |
| `tests/pytest/test_benevolat_module.py` | Le module a maintenant quatre pages |
| `booking/management/commands/create_booking_fixtures.py` | Historique du « Bar associatif » : 12 semaines passées avec inscriptions, pour que le bilan ait des données en démo |

### Captures / Screenshots
![Le bilan du bénévolat 2026 : trois cartes de totaux, puis un tableau par mois et par tâche](images/2026-12-13-bilan-benevolat/02-bilan-de-l-annee.jpg)
![La page du module Bénévolat, avec la ligne « Bilan des heures » en bas](images/2026-12-13-bilan-benevolat/01-module-benevolat.jpg)
![L'aide « Comment ces chiffres sont-ils calculés ? » dépliée](images/2026-12-13-bilan-benevolat/03-comment-on-compte.jpg)

### Documentation

Nouvelle rubrique « Bénévolat » dans le Guide des lieux, avec cinq pages : créer un planning, gérer les créneaux et les inscriptions, le planning côté bénévoles, les semaines passées, et le bilan des heures (où le trouver, comment on compte, le fichier CSV).
/ New "Volunteering" section in the venue guide, five pages: creating a planning, managing slots and sign-ups, the volunteers' side, past weeks, and the hours report.

Pages : `benevolat` (parente), `creer-un-planning-de-benevoles`, `gerer-les-creneaux-et-les-inscriptions`, `le-planning-cote-benevoles`, `les-semaines-passees-du-planning`, `bilan-des-heures-de-benevolat`. Captures prises sur les données de démo (`create_booking_fixtures`, après un flush). Pas de capture du bouton « Je veux être bénévole sur cet évènement » : la démo n'a pas d'évènement le jour d'un créneau.

---

## Comment tester (a la main) / Manual test

### Test 1 — la page
1. Admin → Bénévolat → « Bilan des heures » (dernière ligne de la page du module).
2. L'année en cours s'affiche. Les flèches mènent à l'année précédente ; pas de flèche au-delà de l'année en cours.
3. Vérifier : trois cartes (heures, personnes différentes, créneaux tenus), puis un tableau par mois, du plus récent au plus ancien, avec une ligne « Toutes les tâches ».
4. Aucun nom, prénom ni e-mail sur la page.

### Test 2 — le CSV
1. Cliquer « Télécharger (CSV) ».
2. Ouvrir dans LibreOffice ou Excel : colonnes `Année ; Mois ; Tâche ; Nombre de personnes ; Total d'heures`, accents corrects, heures en nombres (`12,5`) additionnables.
3. Après les tâches de chaque mois, une ligne « Toutes les tâches ».

### Test 3 — cas limites
- Un créneau d'aujourd'hui ou à venir n'apparaît pas.
- Un créneau sans heures (journée) compte 7 h.
- `?annee=abc` ou une année future : la page affiche l'année en cours.
- Un compte qui n'est pas admin du lieu n'ouvre ni la page ni le CSV.

### Verifs DB / Playwright
- `docker exec -w /DjangoFiles lespass_django poetry run pytest booking/tests/test_benevolat_bilan.py -v`
