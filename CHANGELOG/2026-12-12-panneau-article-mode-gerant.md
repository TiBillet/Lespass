# Panneau article du POS : catégorie, points de vente, tarifs, apparence / POS article panel: category, points of sale, prices, appearance

**Date :** 2026-12-12
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans le panneau ouvert par un clic long sur un article, les boutons
« Catégorie », « Points de vente », « Tarifs » et « Apparence » ouvrent chacun un écran.
Le bouton « Dupliquer » est retiré. **Tout le panneau est réservé au responsable de caisse
en mode gérant** (ResponsableCaisse.edit_mode), écran Stock compris : sans lui, la caisse
ne branche pas le clic long (un appui long reste un appui normal) et le serveur répond 403
au panneau et à tous ses écrans. Après chaque modification, la caisse recharge ses tuiles et ses
catégories, sans toucher au panier en cours. Les autres caisses voient le changement à
leur prochain chargement.
Depuis les écrans Catégorie et Points de vente, le gérant peut aussi **créer** une
catégorie (nom, couleur pastel, icône) ou un point de vente (nom, type Direct ou
Billetterie, moyens de paiement, icône). La catégorie créée est donnée à l'article ;
le point de vente créé reçoit l'article et est donné au responsable qui le crée.
L'écran Points de vente ne liste que les points de vente que ce responsable peut ouvrir.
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
| `laboutik/templates/laboutik/partial/article_panel.html` | Quatre nouveaux boutons, « Dupliquer » retiré |
| `laboutik/templates/laboutik/views/common_user_interface.html` | `longpress.js` chargé et initialisé seulement si `card.mode_gerant` |
| `laboutik/templates/laboutik/partial/article_panel_entete.html` | Nouveau : en-tête commun + zone de message |
| `laboutik/templates/laboutik/partial/article_panel_categorie.html` | Nouveau |
| `laboutik/templates/laboutik/partial/article_panel_points_de_vente.html` | Nouveau |
| `laboutik/templates/laboutik/partial/article_panel_tarifs.html` | Nouveau |
| `laboutik/templates/laboutik/partial/article_panel_apparence.html` | Nouveau : palette pastel et icônes de l'admin + couleur libre |
| `laboutik/templates/laboutik/partial/article_panel_choix_couleur.html` | Nouveau : pastilles pastel (inclus par Apparence et Nouvelle catégorie) |
| `laboutik/templates/laboutik/partial/article_panel_choix_icone.html` | Nouveau : grille d'icônes (inclus par les trois formulaires) |
| `laboutik/templates/laboutik/partial/article_panel_categorie_nouvelle.html` | Nouveau : formulaire de création de catégorie |
| `laboutik/templates/laboutik/partial/article_panel_point_de_vente_nouveau.html` | Nouveau : formulaire de création de point de vente |
| `laboutik/static/css/articles.css` | Styles des quatre écrans |
| `laboutik/static/js/articles.js` | `rechargerLaGrilleDArticles()` sur l'événement `articleModifieDepuisLePanneau`, puis `remettreLesBadgesDuPanier()` (les badges des tuiles sont recalculés depuis le panier) |
| `tests/pytest/test_panneau_article_mode_gerant.py` | Nouveau : 43 tests, dont le stock non suivi (`Stock.actif=False`) : bouton Stock grisé et 404 sur les routes du stock |

---

## Comment tester (a la main) / Manual test

### Test 0 — droits
1. Ouvrir la caisse avec un responsable SANS mode gérant. Appui long sur un article.
2. Attendu : aucun panneau ; l'article s'ajoute au panier comme un appui normal.
3. Recommencer avec un responsable en mode gérant : le panneau s'ouvre, avec Stock,
   Catégorie, Points de vente, Tarifs, Apparence. Plus de « Dupliquer ».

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

### Test 6 — créer une catégorie
1. Catégorie → « Nouvelle catégorie ». Nom, pastille, icône → « Créer la catégorie ».
2. Attendu : retour à l'écran Catégorie, nouvelle catégorie cochée, elle apparaît en
   dernier dans la colonne des catégories de la caisse.
3. Un nom déjà pris (même avec d'autres majuscules) : message d'erreur, saisie gardée.

### Test 7 — créer un point de vente
1. Points de vente → « Nouveau point de vente ». Nom, type, paiements → « Créer ».
2. Attendu : il apparaît dans la liste, interrupteur allumé ; il est dans le menu
   des points de vente du responsable (en-tête de la caisse, après rechargement).
3. Les points de vente que le responsable ne peut pas ouvrir ne sont pas listés.

### Test 5 — apparence
1. Appuyer sur une pastille : l'aperçu et la tuile prennent la couleur, texte foncé.
2. Pastille barrée : retour à la couleur de la catégorie.
3. Couleur libre : choisir fond + texte → Appliquer.
4. Icône : un appui change l'icône ; case barrée = icône de la catégorie.

### Verifs DB / Playwright
- `docker exec lespass_django poetry run pytest tests/pytest/test_panneau_article_mode_gerant.py -v`
- Pas de test Playwright : le rechargement de la grille (JS) n'est vérifié qu'à la main.
