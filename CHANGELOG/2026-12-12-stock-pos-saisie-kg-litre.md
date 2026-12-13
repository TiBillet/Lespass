# Stock au POS : saisie en g ou kg, en cl ou L / POS stock: input in g or kg, in cl or L

**Date :** 2026-12-12
**Migration :** Oui — `inventaire/migrations/0004_libelles_unite_poids_volume.py`
(`AlterField` : libellés et nom du champ seulement, aucun changement SQL).

## Resume / Summary
**Quoi / What :** dans le panneau stock du POS (clic long sur un article), deux boutons
permettent de choisir l'unité de la quantité : g ou kg pour un stock en grammes, cl ou L
pour un stock en centilitres. En kg et en L, les décimales sont acceptées (1,5 kg = 1500 g).
Le serveur convertit dans l'unité de base. L'unité choisie reste cochée après l'action.
/ In the POS stock panel (long press), two buttons pick the quantity unit: g or kg, cl or L.
Decimals are accepted in kg and L; the server converts to the base unit.

**Admin :** le même choix g/kg ou cl/L est proposé dans le panneau d'opérations de
stock de l'admin (réception, ajustement, offert, perte, reprise du suivi). Ce panneau est
le même sur la fiche Stock et sur la fiche produit.
**Libellés :** le champ `Stock.unite` s'appelle « Type de stock », avec les choix
**Unité, Poids, Volume**, partout (admin et panneau de caisse). Une quantité s'écrit avec
le symbole de l'unité de base (« 1250 g ») grâce à `Stock.quantite_avec_unite()`.
/ Admin operations panel gets the same g/kg or cl/L choice. The stock type is labelled
Unit, Weight, Volume everywhere.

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
| `inventaire/models.py` | `UniteStock` : libellés Unité / Poids / Volume ; champ « Type de stock » ; `SYMBOLE_DE_L_UNITE_DE_BASE`, `Stock.quantite_avec_unite()` |
| `inventaire/services.py` | Journaux : symbole de l'unité de base au lieu du libellé |
| `inventaire/views.py` | `_convertir_la_quantite_saisie()` ; `stock_action_view` et `stock_reprendre_suivi_view` convertissent avant leur serializer ; `_rendre_panneau_stock` passe les choix d'unité |
| `Administration/templates/admin/inventaire/stock_actions_partial.html` | Boutons radio g/kg ou cl/L sur les deux champs quantité ; quantité écrite avec `quantite_avec_unite` |
| `Administration/admin/inventaire.py`, `Administration/admin/stock_fiche_produit.py` | Choix d'unité à l'ouverture des deux fiches ; libellé « Type de stock » |
| `laboutik/views.py` | Panneau de caisse : libellés des types lus dans `UniteStock` |
| `tests/pytest/test_stock_unite_saisie_admin.py` | Nouveau : réception en kg, ajustement en L, unité refusée, reprise en kg, stock à l'unité, ouverture des deux fiches |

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

### Test admin — saisie en kg dans la fiche Stock et la fiche produit
1. Admin > Inventaire > Stocks, ouvrir un stock « Poids ». Le panneau « Opérations de
   stock » montre « g » et « kg » à côté de la quantité, « g » coché.
2. Saisir 1.5, cocher kg, « Réception » : « Derniers mouvements » affiche +1500, kg
   reste coché.
3. Même chose depuis la fiche produit (section Stock).
4. Le champ s'appelle « Type de stock », avec les choix Unité, Poids, Volume.

### Verifs DB / Playwright
- `docker exec lespass_django poetry run pytest tests/pytest/test_stock_unite_saisie_pos.py -v`
- Pas de test Playwright écrit pour le clic sur les boutons.
