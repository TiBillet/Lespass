# Planning des bénévoles : le passé, visible et modifiable sur réglage / Volunteer planning: configurable past

**Date :** 2026-12-13
**Migration :** Oui — `booking/0013_configuration_benevolat` (`docker exec -w /DjangoFiles lespass_django poetry run python manage.py migrate_schemas booking`)

## Resume / Summary
**Quoi / What :** Une page « Configuration du planning de bénévoles » (singleton `ConfigurationBenevolat`) dans le module Bénévolat, carte orange « Configurer ». Trois réglages : permettre de voir le passé ; passé visible par tout le monde (sinon l'équipe seulement) ; permettre à tout le monde d'éditer dans le passé. Le module Bénévolat s'affiche désormais en une seule liste, comme « Caisse & Restaurant » (cartes Gérer / Configurer / Analyser). / A volunteer planning settings page with three switches for the past; the module now shows as a single list like the POS module.

**Pourquoi / Why :** Permettre aux bénévoles de valoriser le temps donné : retrouver leurs créneaux passés et noter après coup ceux qu'ils ont vraiment tenus. Le bilan des heures les compte. / Let volunteers record the time they actually gave.

**Règles / Rules (booking/benevolat.py, `droits_sur_le_passe`) :**
- tout décoché (défaut) : comportement d'origine, ni passé visible, ni modification ;
- passé visible : l'équipe du lieu (admins) voit ET modifie le passé (inscrire quelqu'un, ajouter un créneau, s'inscrire, se retirer) ;
- les autres voient le passé si « visible par tout le monde », et le modifient si, en plus, « éditer dans le passé » est coché ;
- un créneau terminé en lecture seule affiche « Terminé », sans bouton ; le serveur refuse aussi (422) ;
- sur un créneau terminé : aucun mail de confirmation, aucun mail de désistement à l'équipe.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `booking/models.py` | Modèle `ConfigurationBenevolat` (django-solo) |
| `booking/migrations/0013_configuration_benevolat.py` | Nouveau |
| `booking/benevolat.py` | `droits_sur_le_passe`, semaine passée dans `choisir_la_semaine`, `construire_le_planning`, état « termine » dans `case_du_besoin` |
| `booking/views_benevolat.py` | `inscrire`, `retirer`, `inscrire_une_personne`, `ajouter_un_creneau` : passé autorisé selon les droits, sans mail |
| `booking/templates/booking/benevolat/partials/besoin.html`, `zone.html`, `bouton_ajouter_un_creneau.html` | Badge « Terminé », navigation, bouton « + » des jours passés |
| `booking/static/booking/css/benevolat.css` | `.bv-besoin--termine`, `.bv-badge--termine` |
| `Administration/admin/benevolat.py` | `ConfigurationBenevolatAdmin` (champs conditionnels) |
| `Administration/admin/dashboard.py` | Entrée du module, catégorie « configurer », module en une seule liste |
| `tests/pytest/test_benevolat_passe.py` | Nouveau : 19 tests |
| `tests/pytest/test_benevolat_module.py` | Le module a cinq pages |

---

## Comment tester (a la main) / Manual test

### Test 1 — défaut inchangé
1. Sans rien régler, ouvrir un planning public : pas de « Semaine précédente » sur la semaine en cours.
2. `?semaine=` d'une semaine passée : retour à la semaine par défaut.

### Test 2 — passé réservé à l'équipe
1. Admin → module Bénévolat → carte orange « Configuration du planning de bénévoles » → cocher « Permettre de voir le passé ». Les deux autres cases apparaissent.
2. Connecté·e en admin, ouvrir le planning : « Semaine précédente » jusqu'au premier créneau du planning.
3. Les créneaux finis portent « Terminé », les jours finis disent « Terminé ». « Inscrire quelqu'un » et « + » marchent dans le passé ; aucun mail ne part.
4. En navigation privée (ou avec un compte bénévole) : le passé reste invisible.

### Test 3 — passé visible par tout le monde, lecture seule
1. Cocher « Passé visible par tout le monde ».
2. Compte bénévole : le passé s'affiche, avec « Terminé » et aucun bouton.

### Test 4 — passé modifiable par tout le monde
1. Cocher aussi « Permettre à tout le monde d'éditer dans le passé ».
2. Compte bénévole : « Je viens » sur un créneau passé → toast « merci pour ce temps donné », pas de mail ; « Me retirer » → pas de mail à l'équipe.
3. Le bilan des heures compte l'inscription.

### Verifs DB / Playwright
- `docker exec -w /DjangoFiles lespass_django poetry run pytest tests/pytest/test_benevolat_passe.py -v`
- E2E existant : `tests/e2e/test_benevolat_flow.py` (vert, réglages par défaut).
