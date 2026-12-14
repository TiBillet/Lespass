# Formulaire dynamique : questions « Date » et « Date et heure » / Dynamic form: "Date" and "Date and time" questions

**Date :** 2026-12-12
**Migration :** Oui — `BaseBillet/0253_alter_productformfield_field_type` (choix du champ seulement, aucune donnée touchée).
`docker exec lespass_django poetry run python manage.py migrate_schemas --executor=standard`

## Resume / Summary
**Quoi / What :** deux nouveaux types de question dans les formulaires dynamiques des produits
(adhésion, réservation d'évènement, réservation de ressource booking) : « Date » (`DT`) et
« Date et heure » (`DH`). Le champ est natif : un clic n'importe où dans le champ ouvre le
calendrier du navigateur (`showPicker()`). Le serveur vérifie que la date existe, puis la range
au format ISO : `2026-12-12` ou `2026-12-12T14:30`. L'API v2 accepte `date` et `dateTime`.
/ Two new dynamic form question types: "Date" (`DT`) and "Date and time" (`DH`). Native browser
picker opened on click. The server checks the value and stores it as an ISO string.

**Pourquoi / Why :** demander une date de naissance ou une heure d'arrivée en texte libre donne
des réponses impossibles à trier ou à relire.
/ Free-text dates are inconsistent and hard to read back.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `ProductFormField.FieldType.DATE` (`DT`) et `DATETIME` (`DH`) |
| `BaseBillet/migrations/0253_alter_productformfield_field_type.py` | Nouveaux choix du champ `field_type` |
| `BaseBillet/validators.py` | `build_custom_form_from_request` : obligatoire + date ISO valide, sinon « Date invalide. » |
| `BaseBillet/templates/commun/formulaires/champs_produit.html` | Champ `date` / `datetime-local` (booking ressource), avec préremplissage |
| `BaseBillet/templates/commun/formulaires/reservation.html` | Idem (réservation d'évènement) |
| `BaseBillet/templates/commun/adhesion/form.html` | Idem (adhésion), avec préremplissage |
| `Administration/templates/admin/membership/partials/custom_form_edit.html` | Édition admin des réponses d'une adhésion : même champ natif |
| `api_v2/serializers.py`, `api_v2/openapi-schema.yaml` | `fieldType` accepte `date` et `dateTime` |
| `tests/pytest/test_formulaire_dynamique_champ_date.py` | Nouveau : validation et rendu |

---

## Comment tester (a la main) / Manual test

### Test 1 — adhésion
1. Admin > Produits > une adhésion > formulaire dynamique : ajouter « Date de naissance » (type Date, obligatoire) et « Heure d'arrivée » (type Date et heure).
2. Côté public, ouvrir le formulaire d'adhésion.
3. Cliquer au milieu du champ « Date de naissance » : le calendrier du navigateur s'ouvre.
4. Cliquer sur « Heure d'arrivée » : le sélecteur date + heure s'ouvre.
5. Valider sans remplir la date : le navigateur bloque (champ obligatoire).
6. Remplir et payer : dans l'admin, la fiche adhésion montre `1990-05-17` et `2026-12-12T14:30`.
7. Admin > adhésion > modifier les réponses : les deux champs s'affichent avec la valeur, et s'ouvrent au clic.

### Test 2 — réservation d'évènement et ressource booking
Mêmes étapes avec un produit billet d'un évènement, puis avec le produit d'une ressource booking.
Après une erreur du formulaire booking, la date saisie doit être toujours là.

### Test 3 — cas limites
- Firefox et Safari : le calendrier s'ouvre aussi au clic.
- Envoyer `2026-02-31` à la main (outils du navigateur) : refus « Date invalide. ».

### Verifs DB / Playwright
- `make test ARGS="tests/pytest/test_formulaire_dynamique_champ_date.py"`
- Pas de test Playwright : l'ouverture du calendrier natif ne se voit pas dans le DOM.
