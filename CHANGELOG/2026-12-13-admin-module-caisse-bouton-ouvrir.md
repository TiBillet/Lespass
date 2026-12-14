# Admin : bouton « Ouvrir la caisse » sur la page du module Caisse / Admin: "Open the POS" button on the Caisse module page

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :** la page `/admin/module/caisse/` porte un bouton « Ouvrir la caisse », à droite du titre. Il mène à `/laboutik/caisse/`.
/ The `/admin/module/caisse/` page has an "Open the POS" button next to its title, leading to `/laboutik/caisse/`.
**Pourquoi / Why :** depuis cette page, on ne pouvait pas ouvrir la caisse : le lien n'existait que sur la carte du tableau de bord.
/ The link only existed on the dashboard card.

Le bouton ouvre la caisse dans un nouvel onglet. Même règle que la carte du tableau de bord : pas de bouton pour un lieu encore en moteur legacy (la caisse V2 le refuse).
/ Same rule as the dashboard card: no button for a still-legacy venue.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/dashboard.py` | `page_de_module()` : `lien_ouvrir_la_caisse` dans le contexte (module `caisse`, lieu V2) |
| `Administration/templates/admin/module_page.html` | Titre et bouton sur une même ligne |
| `static/css/tibillet-admin.css` | Classe `.tb-entete-ligne` : titre à gauche, bouton à droite |
| `tests/pytest/test_admin_page_de_module.py` | 2 tests : bouton présent sur Caisse, absent sur Agenda |

---

## Comment tester (a la main) / Manual test
### Test 1 — lieu V2, caisse active
1. Ouvrir `https://lespass.tibillet.localhost/admin/module/caisse/`.
2. Le bouton vert « Ouvrir la caisse → » est à droite du titre « Caisse & Restaurant ».
3. Clic : la caisse (`/laboutik/caisse/`) s'ouvre dans un nouvel onglet.

### Test 2 — autres modules
1. Ouvrir `/admin/module/agenda/` : pas de bouton.

### Test 3 — lieu legacy
1. Sur un lieu en moteur legacy avec la caisse active : pas de bouton sur la page du module Caisse.

### Tests automatiques
- `docker exec lespass_django poetry run pytest tests/pytest/test_admin_page_de_module.py -q`
