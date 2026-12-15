# Caisse : mode édition, ordre des tuiles et des catégories au glisser-déposer, fin du clic long / POS: edit mode, drag-and-drop ordering, long press removed

**Date :** 2026-12-12
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/modifier-la-caisse-depuis-la-caisse (sections 1 et 2)
**Spec :** `TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/SPEC.md` (chantier 01)

## Résumé / Summary
**Quoi / What :**
- En mode gérant, l'écran de vente a un bouton **« Modifier »** (grand écran : à côté de « Ventes » ; petit écran : à côté du burger). Il passe la caisse en **mode édition** : bandeau en bas avec « Terminer », tuiles qui tremblent, VALIDER inactif, panier gardé.
- En mode édition : **toucher une tuile** ouvre le panneau article (Stock, Catégorie, Points de vente, Tarifs, Apparence), même une tuile « Épuisé » ; **appui court puis glisser** déplace une tuile ou une catégorie du menu ; **glisser directement** fait défiler la grille.
- L'ordre est **global au lieu** (`Product.poids`, `CategorieProduct.poid_liste`) : les produits déplacés échangent les places qu'ils occupaient. Dans « Tous », l'ordre est libre ; dans une catégorie, seules ses tuiles échangent leurs places.
- Après un glissé ou une modification du panneau, la grille et le menu se rechargent **sans perdre la catégorie affichée**.
- Le **clic long est supprimé** (`longpress.js`).
- Le bandeau du mode édition ne recouvre ni le bas de la grille, ni le bas du menu des catégories (marge basse sur `#products` et `#categories`).
- Le clic qui peut suivre un lâcher est avalé pendant 400 ms : il n'ouvre plus le panneau article et ne sélectionne plus la catégorie déposée (SortableJS ne l'avale que si l'élément n'a pas bougé, et jamais sous Chrome Android).
- / Manager mode gets an "Modifier" button: edit mode where a tap opens the article panel and hold-then-drag reorders tiles and categories (venue-wide order). The long press is removed. Reloads keep the active category.

**Pourquoi / Why :** ranger la caisse depuis la caisse, au doigt, sans passer par l'admin ; un seul point d'entrée visible pour toutes les modifications, au lieu d'un clic long caché. / Order the POS from the POS, by touch, with one visible entry point.

**Dépendance / Dependency :** SortableJS 1.15.6 (MIT), fichier `laboutik/static/js/ext/Sortable.min.js`.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/ordre_affichage.py` | **Nouveau** : redistribution des places, renumérotation 1..N si doublon |
| `laboutik/serializers.py` | `OrdreDesProduitsSerializer`, `OrdreDesCategoriesSerializer` ; commentaires « clic long » |
| `laboutik/views.py` | `ModeEditionViewSet` (2 POST, mode gérant obligatoire) ; clé `deplacable` des catégories ; commentaires |
| `laboutik/urls.py` | `/laboutik/mode-edition/ordre-des-articles/` et `/ordre-des-categories/` |
| `laboutik/static/js/mode_edition.js` | **Nouveau** : état du mode, SortableJS réglé pour le tactile, envoi de l'ordre |
| `laboutik/static/css/mode_edition.css` | **Nouveau** : bandeau, tremblement, VALIDER inactif, tuile « Épuisé » touchable, marge basse de la grille et du menu |
| `laboutik/static/js/ext/Sortable.min.js` | **Nouveau** : SortableJS 1.15.6 |
| `laboutik/static/js/articles.js` | toucher en mode édition = panneau ; rechargement qui garde la catégorie active ; écouteur `longpress` retiré |
| `laboutik/static/js/longpress.js` | **Supprimé** |
| `laboutik/templates/cotton/header.html` | bouton « Modifier » (deux tailles d'écran), seulement si `bouton_modifier` et mode gérant |
| `laboutik/templates/cotton/articles.html`, `cotton/categories.html` | classes `article-deplacable`, `category-item-deplacable` |
| `laboutik/templates/laboutik/views/common_user_interface.html` | bandeau, chargement de SortableJS et `mode_edition.js` à la place du clic long |
| `laboutik/templates/laboutik/partial/hx_return_payment_success.html` | texte d'aide : « bouton Modifier » au lieu de « clic long » |
| `tests/pytest/test_mode_edition_ordre.py` | **Nouveau** : 10 tests (droits, redistribution, doublons, listes invalides, catégories, page) |
| `tests/e2e/test_mode_edition_caisse.py` | **Nouveau** : 7 tests (souris + téléphone Android émulé, gestes tactiles réels) |
| `tests/pytest/test_panneau_article_mode_gerant.py`, `test_stock_negatif.py`, `test_stock_unite_saisie_pos.py` | adaptés : plus de clic long |

Nouvelles chaînes à traduire (msgid FR) : « Modifier », « Terminer », « Mode édition : touchez une tuile pour la modifier, appuyez puis glissez pour la déplacer. », « Vous pouvez bloquer la vente avec le bouton Modifier, en touchant cet article. », « Un élément est envoyé deux fois. », « Un élément est introuvable. », « Aucun article à ranger. », « Aucune catégorie à ranger. ».


### Captures / Screenshots

Le bouton « Modifier » en mode gérant / The « Modifier » button :

![Le bouton « Modifier » en mode gérant](images/2026-12-12-caisse-mode-edition/01-ecran-de-vente.jpg)

Le mode édition : bandeau, TVA et compte sur les tuiles, tuile « + » / Edit mode :

![Le mode édition : bandeau, TVA et compte sur les tuiles, tuile « + »](images/2026-12-12-caisse-mode-edition/02-mode-edition.jpg)

### Documentation

Nouvelle page « Modifier la caisse depuis la caisse (mode édition) » : entrer en mode édition, ranger les tuiles et les catégories au doigt. Les pages « Créer des articles » et « Créer des catégories d'articles » y renvoient.
/ New page on the POS edit mode; the article and category pages link to it.

---

## Comment tester (à la main) / Manual test

### Test 1 — entrer et sortir du mode
1. Ouvrir la caisse avec un responsable en mode gérant (« Caissier Démo »), PV « Bar ».
2. Le bouton « Modifier » est dans l'en-tête. Avec un responsable sans mode gérant, il n'y est pas.
3. « Modifier » : bandeau en bas, tuiles qui tremblent, VALIDER grisé.
4. Toucher une tuile : le panneau article s'ouvre, rien n'entre au panier.
5. « Terminer » : un toucher ajoute de nouveau au panier.

### Test 2 — ranger les tuiles
1. En mode édition, vue « Tous » : appuyer ~1/4 s sur une tuile, puis la glisser en tête.
2. Recharger la page : l'ordre tient. Une autre caisse du lieu voit le même ordre à son prochain chargement.
3. Toucher « Snacks », réordonner ses tuiles : la vue reste sur Snacks. Revenir sur « Tous » : les Snacks ont échangé leurs places entre eux, les autres articles n'ont pas bougé.

### Test 3 — ranger les catégories
1. En mode édition, glisser une catégorie du menu de gauche (« Tous » ne bouge pas).
2. Recharger : l'ordre tient.

### Test 4 — sur un vrai appareil (Sunmi, téléphone Android, écran tactile)
1. Glisser directement le doigt sur la grille : elle défile, aucune tuile ne bouge.
2. Appui court puis glisser : la tuile suit le doigt, la grille ne défile pas.
3. Glisser une tuile vers le bas de l'écran : la grille défile toute seule (auto-défilement).
4. Une tuile « Épuisé » s'ouvre au toucher.

### Verifs DB
```bash
docker exec lespass_django poetry run python manage.py tenant_command shell --schema=lespass -c "
from laboutik.models import PointDeVente
print(list(PointDeVente.objects.get(name='Bar').products.order_by('poids','name').values_list('name', flat=True)))"
```

### Tests automatiques
- `tests/pytest/test_mode_edition_ordre.py`, `tests/pytest/test_panneau_article_mode_gerant.py`
- `tests/e2e/test_mode_edition_caisse.py` (remet l'ordre du lieu à la fin de chaque test)
