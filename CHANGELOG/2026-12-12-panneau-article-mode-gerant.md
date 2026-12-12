# Panneau article du POS : catégorie, points de vente, tarifs, apparence / POS article panel: category, points of sale, prices, appearance

**Date :** 2026-12-12
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans le panneau ouvert par un clic long sur un article, les boutons
« Catégorie », « Points de vente », « Tarifs » et « Apparence » ouvrent chacun un écran.
Le bouton « Dupliquer » est retiré. Ces écrans sont réservés au responsable de caisse en
**mode gérant** (ResponsableCaisse.edit_mode) ; sans lui, les boutons restent grisés et le
serveur répond 403. Après chaque modification, la caisse recharge ses tuiles et ses
catégories, sans toucher au panier en cours. Les autres caisses voient le changement à
leur prochain chargement.
/ The long-press panel gets four manager-mode screens (category, points of sale, prices,
appearance). "Duplicate" is removed. Each change reloads this POS's tiles, cart kept.

**Pourquoi / Why :** modifier un article depuis la caisse, sans passer par l'admin.
/ Edit an article from the POS without going through the admin.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `_responsable_en_mode_gerant()` ; `ArticlePanelViewSet` : `panel()` passe `mode_gerant`, nouvelles méthodes `categorie_detail/choisir`, `points_de_vente_detail`, `point_de_vente_basculer`, `tarifs_detail`, `tarif_modifier`, `apparence_detail/couleur/icone` |
| `laboutik/serializers.py` | `PanneauArticleCategorieSerializer`, `PanneauArticleTarifSerializer`, `PanneauArticleCouleurSerializer`, `PanneauArticleIconeSerializer` |
| `laboutik/urls.py` | 8 routes `article-panel/<uuid>/...` |
| `laboutik/templates/laboutik/partial/article_panel.html` | Boutons actifs en mode gérant, « Dupliquer » retiré |
| `laboutik/templates/laboutik/partial/article_panel_entete.html` | Nouveau : en-tête commun + zone de message |
| `laboutik/templates/laboutik/partial/article_panel_categorie.html` | Nouveau |
| `laboutik/templates/laboutik/partial/article_panel_points_de_vente.html` | Nouveau |
| `laboutik/templates/laboutik/partial/article_panel_tarifs.html` | Nouveau |
| `laboutik/templates/laboutik/partial/article_panel_apparence.html` | Nouveau : palette pastel et icônes de l'admin + couleur libre |
| `laboutik/static/css/articles.css` | Styles des quatre écrans |
| `laboutik/static/js/articles.js` | `rechargerLaGrilleDArticles()` sur l'événement `articleModifieDepuisLePanneau`, puis `remettreLesBadgesDuPanier()` (les badges des tuiles sont recalculés depuis le panier) |
| `tests/pytest/test_panneau_article_mode_gerant.py` | Nouveau : 26 tests |

---

## Comment tester (a la main) / Manual test

### Test 0 — droits
1. Ouvrir la caisse avec un responsable SANS mode gérant. Clic long sur un article.
2. Attendu : Stock actif, les quatre autres boutons grisés avec « mode gérant ». Plus de « Dupliquer ».
3. Recommencer avec un responsable en mode gérant : les quatre boutons sont actifs.

### Test 1 — catégorie
1. Catégorie → appuyer sur une autre catégorie.
2. Attendu : message « Catégorie : … », coche déplacée, la tuile change de couleur
   (si l'article n'a pas sa propre couleur) et apparaît sous le bon bouton de catégorie.
3. « Sans catégorie » : la catégorie est retirée.

### Test 2 — points de vente
1. Points de vente → basculer un autre point de vente : message « Ajouté à … ».
2. Basculer le point de vente ouvert : la tuile disparaît de la grille.
3. Le panier en cours n'est pas vidé.

### Test 3 — tarifs
1. Tarifs → taper `3,50` → Enregistrer. Attendu : message, prix de la tuile à 3,50.
   Seuls les tarifs vendus en caisse sont listés (pas les tarifs récurrents, à validation
   manuelle ou non publiés).
2. Taper `abc` : message d'erreur, ligne entourée de rouge, prix inchangé.
3. Un tarif au poids affiche « €/kg » ou « €/L » ; un prix libre affiche « montant minimum ».

### Test 4 — panier gardé après une modification
1. Mettre 3 Coca au panier. Clic long sur Coca, changer une couleur, fermer.
2. Attendu : le badge de la tuile affiche toujours 3.
3. Toucher Coca : la ligne du panier passe à × 4 (et pas à × 1).

### Test 5 — apparence
1. Appuyer sur une pastille : l'aperçu et la tuile prennent la couleur, texte foncé.
2. Pastille barrée : retour à la couleur de la catégorie.
3. Couleur libre : choisir fond + texte → Appliquer.
4. Icône : un appui change l'icône ; case barrée = icône de la catégorie.

### Verifs DB / Playwright
- `docker exec lespass_django poetry run pytest tests/pytest/test_panneau_article_mode_gerant.py -v`
- Pas de test Playwright : le rechargement de la grille (JS) n'est vérifié qu'à la main.
