# Reprendre une vente en pause ouvre l'écran de vente, sans la grille des tables / Resuming a paused sale opens the sales screen, without the table grid

**Date :** 2026-12-14
**Migration :** Non

## Resume / Summary
**Quoi / What :** sur un point de vente en mode table, la reprise d'une vente en pause
ouvre directement l'écran de vente, comme après « Continuer sans table ». La grille des
tables ne s'affiche plus par-dessus. Le bouton « Tables » de l'en-tête la ramène.
/ On a table point of sale, resuming a paused sale opens the sales screen directly, as
after "Continue without table". The header "Tables" button brings the grid back.

**Pourquoi / Why :** une vente en pause est toujours une vente au comptoir, sans table.
Le caissier devait fermer la grille à la main à chaque reprise.
/ A paused sale is always a counter sale; the cashier had to close the grid each time.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `CaisseViewSet.point_de_vente` : nouveau booléen `afficher_la_grille_des_tables` (faux avec une table choisie ou une vente en pause reprise) |
| `laboutik/templates/laboutik/views/restaurant_interface.html` | La grille dépend de `afficher_la_grille_des_tables` |
| `tests/pytest/test_ventes_en_pause.py` | 2 tests : reprise sans grille, ouverture normale avec grille |

---

## Comment tester (a la main) / Manual test

### Test 1 — reprise sur un point de vente à tables
1. Ouvrir un point de vente en mode table (pas en service direct).
2. Cliquer sur « Continuer sans table », ajouter des articles, puis « Mettre en pause ».
3. Aller sur l'écran Ventes et cliquer sur « Reprendre » pour cette vente.
4. Attendu : l'écran de vente s'ouvre avec les articles dans le panier. La grille des
   tables n'est pas affichée.
5. Cliquer sur « Tables » dans l'en-tête : la grille revient.

### Test 2 — ouverture normale
1. Ouvrir le même point de vente depuis le menu.
2. Attendu : la grille des tables s'affiche, comme avant.

### Test 3 — vente déjà reprise
1. Ouvrir deux fois le lien de reprise (deux onglets).
2. Attendu sur le second : l'écran de vente, avec le bandeau « Cette vente en pause n'est
   plus disponible… ». Pas de grille.

### Verifs automatiques
- `poetry run pytest tests/pytest/test_ventes_en_pause.py -q`
