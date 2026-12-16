# Un seul écran de vente pour le service direct et le restaurant / One sales screen for direct service and restaurant

**Date :** 2026-12-14
**Migration :** Non

## Resume / Summary
**Quoi / What :** l'écran restaurant (`views/restaurant_interface.html`) est supprimé.
`views/common_user_interface.html` sert tous les points de vente. Seuls la grille des tables et
`restaurant_interface.css` dépendent de `pv.service_direct`. L'écran restaurant gagne le mode
édition (bouton « Modifier », tuile « + », glisser-déposer) et le marqueur « articles
modifiés ». L'écran du service direct gagne la zone des alertes d'impression.
/ The restaurant template is removed: one sales template for every point of sale. Only the
table grid and its CSS depend on `pv.service_direct`. The restaurant screen gets edit mode and
the "articles changed" marker; direct service gets the printing alert area.

**Pourquoi / Why :** après la fusion de `main`, la tuile « Ajouter un article » de l'écran
restaurant levait `ouvrirLAjoutDArticle is not defined`. `main` avait mis le mode édition dans
le seul gabarit du service direct. Avec deux gabarits presque identiques, chaque ajout risque
de manquer dans l'un des deux.
/ After merging `main`, the "+" tile on the restaurant screen raised a JS error: edit mode
lived only in the direct-service template.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/templates/laboutik/views/common_user_interface.html` | Grille des tables et `restaurant_interface.css` si `not pv.service_direct` ; `#alerte-impression` ; flux du mode restaurant dans l'en-tête |
| `laboutik/templates/laboutik/views/restaurant_interface.html` | Supprimé (`#win-under`, inutilisé, disparaît avec lui) |
| `laboutik/views.py` | `CaisseViewSet.point_de_vente` : un seul gabarit, seul le titre dépend du mode |
| `tests/pytest/test_panneau_article_mode_gerant.py` | 3 tests : mode édition sur l'écran restaurant, absent hors mode gérant, service direct sans grille ni CSS restaurant |
| `tests/e2e/test_mode_edition_caisse.py` | 2 tests E2E sur « Terrasse » (écran restaurant) : la tuile « + » ouvre l'ajout sans erreur JavaScript, puis « Terminer » ; une tuile glissée garde sa place après rechargement |
| `tests/pytest/test_resto_touches_et_tables.py`, `test_resto_addition_table.py` | Gabarit attendu : `common_user_interface.html`, et le CSS restaurant chargé |
| Commentaires (`cotton/header.html`, `cotton/tables_definition.html`, `partial/*.html`, `addition.js`, `printing/tasks.py`, CSS `win_bottom_*`, `restaurant_interface.css`, `views/tables.html`) | Pointent vers `common_user_interface.html` |

---

## Comment tester (a la main) / Manual test

### Test 1 — mode édition sur l'écran restaurant
1. Ouvrir la caisse avec un responsable en mode gérant, sur un point de vente sans service direct.
2. Choisir une table, ou « Continuer sans table ».
3. Cliquer sur « Modifier » : le bandeau apparaît, puis la tuile « + » dans la vue « Tous ».
4. Cliquer sur « + » : l'écran d'ajout d'un article s'ouvre, sans erreur dans la console.
5. Glisser une tuile, puis cliquer sur « Terminer » : l'ordre est gardé.

### Test 2 — rien ne change ailleurs
1. Écran restaurant : la grille des tables s'affiche sans table choisie, et le ticket défile.
2. Service direct : pas de grille des tables, et la même mise en page qu'avant.
3. Hors mode gérant : ni bouton « Modifier », ni tuile « + ».

### Verifs automatiques
- `poetry run pytest tests/pytest/test_panneau_article_mode_gerant.py tests/pytest/test_resto_touches_et_tables.py tests/pytest/test_resto_addition_table.py -q`
- `poetry run pytest tests/e2e -m "caisse or caisse_composants" -q`
- `poetry run pytest tests/e2e/test_mode_edition_caisse.py -k ecran_restaurant -q`
