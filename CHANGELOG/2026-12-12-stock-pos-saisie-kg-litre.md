# Stock au POS : saisie en g ou kg, en cl ou L / POS stock: input in g or kg, in cl or L

**Date :** 2026-12-12
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans le panneau stock du POS (clic long sur un article), deux boutons
permettent de choisir l'unité de la quantité : g ou kg pour un stock en grammes, cl ou L
pour un stock en centilitres. En kg et en L, les décimales sont acceptées (1,5 kg = 1500 g).
Le serveur convertit dans l'unité de base. L'unité choisie reste cochée après l'action.
/ In the POS stock panel (long press), two buttons pick the quantity unit: g or kg, cl or L.
Decimals are accepted in kg and L; the server converts to the base unit.

**Pourquoi / Why :** une livraison se compte souvent en kg ou en litres. Taper 25000 g
au lieu de 25 kg est source d'erreurs.
/ Deliveries are usually counted in kg or litres; typing 25000 g is error-prone.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/serializers.py` | `UNITES_DE_SAISIE_PAR_UNITE_DE_STOCK`, `SaisieQuantiteStockSerializer` (conversion kg → g, L → cl, unité inconnue refusée) |
| `laboutik/views.py` | `_build_stock_context` (boutons + unité cochée), `ArticlePanelViewSet.stock_action` (serializer de saisie avant le serializer de mouvement) |
| `laboutik/templates/laboutik/partial/article_panel_stock.html` | Boutons radio g/kg ou cl/L, `step="any"` sur le champ quantité |
| `laboutik/static/css/articles.css` | Style `.stock-unite-toggle` (deux boutons collés) |
| `tests/pytest/test_stock_unite_saisie_pos.py` | Nouveau : conversion + rendu des boutons |

---

## Comment tester (a la main) / Manual test

### Test 1 — réception en kg
1. Ouvrir la caisse. Faire un clic long sur un article dont le stock est en grammes.
2. Ouvrir « Stock ». Les boutons `g` et `kg` sont à droite du champ quantité, `g` est coché.
3. Cocher `kg`, taper `1,5`, cliquer « Réception ».
4. Attendu : le stock augmente de 1,5 kg. `kg` reste coché.

### Test 2 — ajustement en litres
1. Même chose sur un article en centilitres : boutons `cl` et `L`.
2. Cocher `L`, taper `12`, cliquer « Ajustement inventaire ».
3. Attendu : stock actuel = 12 L.

### Test 3 — cas limites
- `L` coché, taper `0,3335` : message « Quantité trop précise : le stock se compte en cl entiers. »
- `g` coché, taper `1,5` : refus du serializer (entier attendu), comme avant.
- Article en pièces : aucun bouton, « pièces » affiché comme avant.

### Verifs DB / Playwright
- `docker exec lespass_django poetry run pytest tests/pytest/test_stock_unite_saisie_pos.py -v`
- Pas de test Playwright écrit pour le clic sur les boutons.
