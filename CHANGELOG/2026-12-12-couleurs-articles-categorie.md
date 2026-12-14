# Fixtures caisse : Softs / Alcools / Boissons chaudes, couleur des articles = couleur de la catégorie, liseré dans le menu / POS fixtures: softs / alcohols / hot drinks, article color = category color, sidebar stripe

**Date :** 2026-12-12
**Migration :** Non

## Résumé / Summary
**Quoi / What :**
- Les articles des fixtures de caisse (`create_test_pos_data`) n'ont plus de couleur propre : ils prennent la couleur de leur catégorie. Relancer la commande remet aussi à zéro les couleurs d'une base existante.
- Les boissons des fixtures sont rangées en trois catégories, chacune avec sa couleur et sa TVA par défaut : **Softs** (cyan `#0891B2`, 10 %), **Alcools** (violet `#7C3AED`, 20 % : bière, vins, pastis), **Boissons chaudes** (brun `#78350F`, 10 %). Restauration et Snacks ont aussi leur TVA à 10 %. Consigne et Retour Consigne ont leur propre catégorie **Consigne** (ardoise `#475569`, sans TVA, compte 707000 comme avant). Sur une base existante, « Bar » devient « Softs » et « Vins & Spiritueux » devient « Alcools » (renommage sur place, même uuid).
- Le menu des catégories de la caisse affiche un liseré de la couleur de chaque catégorie. Il est court et à demi transparent au repos, plein et plus haut sur la catégorie choisie. En mode ligne, il passe en bas.
- / Fixture drinks split into Softs (10 %), Alcohols (20 %) and Hot drinks (10 %), each with its own color and default VAT. Existing "Bar" / "Vins & Spiritueux" categories are renamed in place.
- / Fixture POS articles no longer have their own color: they use their category's. The POS category menu shows a stripe in each category's color (short and faded at rest, full when selected; at the bottom in row mode).

**Pourquoi / Why :** des articles d'une même catégorie avaient des couleurs différentes. Le caissier ne pouvait pas relier un article à sa catégorie d'un coup d'œil. / Articles of one category had different colors; cashiers could not link an article to its category at a glance.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/management/commands/create_test_pos_data.py` | Catégories Softs / Alcools / Boissons chaudes avec TVA ; Bière et Blonde Pression en Alcools ; catégorie Consigne ; couleurs d'articles retirées et remises à zéro |
| `laboutik/views.py` | `couleur_fond` ajoutée aux catégories du menu |
| `laboutik/templates/cotton/categories.html` | Classe `category-item-coloree` + variable `--couleur-categorie` + `data-testid` |
| `laboutik/static/css/categories.css` | Liseré de couleur, état actif à la couleur de la catégorie, variante en ligne |
| `tests/pytest/test_pos_views_data.py` | Bière attendue en `#7C3AED` (Alcools), Coca en `#0891B2` (Softs) |
| `tests/pytest/test_pos_models.py` | La catégorie attendue s'appelle « Softs » au lieu de « Bar » |

Les recharges cashless (TLF, TNF, TIM) gardent leur couleur : elle vient du signal `fedow_core/signals.py`, pas des fixtures.
/ Cashless top-ups keep their color: it comes from the Asset signal, not from fixtures.

---

## Comment tester (à la main) / Manual test

### Test 1 — couleurs des articles
1. `docker exec lespass_django poetry run python manage.py tenant_command create_test_pos_data --schema=lespass`
2. Ouvrir la caisse, PV « Bar ».
3. Coca, Eau, Jus, Limonade : cyan (Softs). Consigne, Retour Consigne : ardoise (Consigne). Bière, Blonde Pression, vins, Pastis : violet (Alcools). Chips, Cacahuètes, Cookies : orange (Snacks).
4. Dans l'admin, catégories : Softs 10 %, Alcools 20 %, Boissons chaudes 10 %, Restauration 10 %, Snacks 10 %. Plus de catégorie « Bar » ni « Vins & Spiritueux ».

### Test 2 — liseré du menu
1. Au repos : un petit trait de couleur à gauche de chaque catégorie (cyan Softs, violet Alcools, orange Snacks).
2. Cliquer sur « Snacks » : le trait devient orange plein et plus haut.
3. « Tous » sélectionné : trait vert, comme avant.
4. Sur un petit écran (menu en ligne, `win_bottom_left.html`) : le trait est en bas de l'élément.

### Test 3 — catégorie sans couleur
1. Dans l'admin, vider la couleur de fond d'une catégorie.
2. Dans la caisse : pas de trait au repos ; trait vert quand elle est choisie.

### Tests automatiques
- `tests/pytest/test_pos_views_data.py::test_donnees_test_pos_couleurs_et_icones`
- `tests/pytest/test_pos_models.py`
- `tests/pytest/test_pos_retour_consigne.py`, `test_admin_retour_de_consigne.py`, `test_fec_equilibre.py`
