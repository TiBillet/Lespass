# Tireuse : état en service / rinçage / maintenance, carte gérant, étalonnage en une tirée / Tap: in service / rinse / maintenance state, manager card, one-pour calibration

**Date :** 2026-12-14
**Migration :** Oui — `controlvanne 0005_etat_tireuse_carte_gerant_etalonnage` et
`0006_supprime_configuration_tireuse`
(`docker exec lespass_django poetry run python manage.py migrate_schemas controlvanne`).
Destructive : supprime `CarteMaintenance` et les champs de maintenance des sessions.
Recopie `enabled` → `etat` et les anciens drapeaux de session → `mode`.

## Résumé / Summary

**Quoi / What :**
- Un sélecteur à 3 positions par tireuse (En service / Rinçage / Maintenance) remplace
  la case « En service ». / A 3-position selector per tap replaces the "In service" box.
- La carte gérant (responsable de caisse en « Mode gérant ») remplace la carte de
  maintenance. En service : la bière servie est offerte (fût et stock décrémentés,
  vente entièrement offerte). En rinçage : rien n'est compté. En maintenance : toutes
  les cartes sont refusées. / The manager card replaces the maintenance card.
- Étalonnage en une tirée depuis `/controlvanne/kiosk/` : 25/33/50 cl, la carte gérant
  sert la dose, on règle « − volume + » et le facteur est corrigé. / One-pour calibration.
- Le Pi ferme la vanne après 5 minutes sans débit et l'écran demande de retirer la
  carte. / The Pi closes the valve after 5 minutes without flow.
- Supprimés : cartes de maintenance, calibration par séries, historiques de maintenance
  et de calibration, et leurs trois entrées de menu.
- Page du module Tireuses (`/admin/module/tireuses/`) sur une seule page, sans onglets,
  comme la Caisse, avec un bouton « Gérer les tireuses » (nouvel onglet). / Taps module
  page on a single page, with a "Manage the taps" button.
- `ConfigurationTireuse` supprimé (singleton vide, page d'admin vide). / Removed an empty
  settings singleton. / Removed: maintenance cards,
  series calibration, their histories and menu entries.

**Pourquoi / Why :** la maintenance et la calibration étaient trop compliquées (une
carte à part, plusieurs versements de 50 cl, tireuse à désactiver pour calibrer).
Personne ne versait 3 × 50 cl de bière pour étalonner. / Maintenance and calibration
were over-engineered; nobody poured 3 × 50 cl of beer to calibrate.

Spec : `TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-09-carte-gerant-et-etalonnage.md`

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/models.py` | `TireuseBec.etat`, demande d'étalonnage ; `RfidSession.mode` ; `CarteMaintenance` et 2 proxys supprimés |
| `controlvanne/migrations/0005_…` | Nouvelle migration (ajout, recopie, suppression) |
| `controlvanne/etat_ecran.py` | Nouveau : état d'étalonnage et photo de la tireuse, lus en base |
| `controlvanne/controles_tireuse_views.py` | Nouveau : panneau de `/controlvanne/kiosk/` (état, étalonnage) |
| `controlvanne/viewsets.py` | `authorize` selon l'état et la carte gérant ; clôture selon le mode ; liste kiosk : toutes les tireuses + panneaux |
| `controlvanne/billing.py` | `enregistrer_tirage_offert` : vente entièrement offerte + stock |
| `controlvanne/signals.py`, `consumers.py` | Une seule photo de la tireuse (`etat_ecran.snapshot_de_la_tireuse`) |
| `controlvanne/serializers.py`, `ws_payloads.py` | `carte_a_retirer`, `etat_tireuse`, `mode`, champs d'étalonnage |
| `controlvanne/admin.py`, `Administration/admin/dashboard.py` | `etat` éditable dans la liste, bouton au-dessus de la liste, admins et menus de maintenance retirés |
| `controlvanne/templates/…`, `static/…` | Étapes rincage, maintenance, etalonnage, retirer ; panneau HTMX ; `ecran_tireuse.js` choisit l'étape selon le mode et l'état |
| `controlvanne/Pi/…` | Minuteur de 5 min sans débit, `carte_a_retirer` sur `pour_end` |
| `controlvanne/calibration_views.py`, `templates/calibration/`, `templates/base.html` | Supprimés |
| `tests/pytest/test_controlvanne_carte_gerant.py` | Nouveau : 20 tests |
| `tests/pytest/test_vente_en_points.py` | `enabled` retiré de deux créations de tireuse |
| `Administration/admin/dashboard.py`, `templates/admin/module_page.html` | Module Tireuses en une seule liste, bouton « Gérer les tireuses » |
| `controlvanne/migrations/0006_…` | Suppression de `ConfigurationTireuse` (modèle, admin, menu) |
| `tests/pytest/test_admin_page_de_module.py`, `test_admin_barre_de_module.py` | Page Tireuses ; exemple de singleton passé à `CrowdConfig` |

---

## Comment tester (à la main) / Manual test

Prérequis : un compte avec un `ResponsableCaisse` en « Mode gérant » et une carte liée
(en DEMO : la carte « Carte gérant » du simulateur, `DEMO_TAGID_CM`).

### Test 1 — sélecteur d'état
1. Admin → Tireuses → Écran des tireuses (ou bouton au-dessus de la liste des tireuses).
2. Sous une tireuse, cliquer « Rinçage » : la pastille passe en orange, l'écran du Pi
   affiche « Rinçage — posez une carte gérant ».
3. Badger une carte client : refus. Badger la carte gérant : vanne ouverte, « Volume
   rincé » monte. Retirer : aucune vente, fût inchangé.
4. Cliquer « Maintenance » : pastille rouge, « Tireuse en maintenance ». Carte gérant
   et carte client refusées.
5. Cliquer « En service » : écran normal.

### Test 2 — service offert
1. Tireuse en service, badger la carte gérant : écran de service « Service gérant —
   offert », sans solde.
2. Tirer ~40 cl, retirer la carte.
3. Vérifier : réservoir −40 cl, stock du fût −40 cl, une vente TIREUSE entièrement
   offerte (ligne au prix du fût, source « offert »), `metadata = {"motif": "offert_gerant"}`.

### Test 3 — étalonnage
1. Sur `/controlvanne/kiosk/`, cliquer « 25 cl » : l'écran du Pi affiche
   « Étalonnage — 25 cl, posez votre carte gérant ».
2. Badger la carte gérant (en DEMO : page de la tireuse, simulateur) : la vanne coupe à
   25 cl. Retirer la carte : l'écran reste sur « Le Pi a mesuré X cl ».
3. Le panneau affiche « − [X] cl + » : régler le volume lu, valider.
4. Le panneau affiche « Facteur corrigé : 6,5 → … ». Écran normal.
5. Double validation : message « Aucune tirée mesurée ».
6. Pendant une demande d'étalonnage, badger une carte client : refus « Étalonnage en cours ».
7. Après la dose, reposer la carte gérant puis la retirer sans tirer : la mesure du Pi reste affichée.
8. `/controlvanne/kiosk/` sans être admin du lieu : redirection vers la connexion (ou 403).

### Test 4 — minuteur du Pi (Pi réel)
1. Badger, ne pas tirer pendant 5 minutes.
2. La vanne se ferme, l'écran affiche « Vanne fermée — Retirez la carte ».
3. Retirer la carte : écran de repos.

### Vérifs DB / tests
- `docker exec lespass_django poetry run pytest tests/pytest/test_controlvanne_carte_gerant.py -q`
- Pas de scénario Playwright écrit pour ce chantier (à faire : badge gérant au
  simulateur + étalonnage depuis la liste).
