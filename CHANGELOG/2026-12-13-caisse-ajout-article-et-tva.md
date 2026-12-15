# Caisse : ajouter un article au point de vente, couleur, icône et TVA d'une catégorie, TVA et compte sur les tuiles / POS: add an article to the POS, category color, icon and VAT, VAT and account on tiles

**Date :** 2026-12-13
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/modifier-la-caisse-depuis-la-caisse (sections 4 et 5)
**Spec :** `TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-03-articles-de-la-categorie.md`

## Résumé / Summary
**Quoi / What :**
- Mode édition, vue « Tous » : une tuile **« + »** ouvre « Ajouter à <point de vente> ». Recherche par nom parmi les articles du lieu absents de ce point de vente ; chaque ligne montre la **mini-tuile** (couleur et icône réelles), la catégorie et la TVA. Toucher un article l'ajoute au point de vente ; **sa catégorie et sa TVA ne changent pas**. Sa catégorie apparaît dans le menu de gauche avec lui.
- Après un ajout, **seule la ligne touchée s'efface et se replie** (250 ms) ; les lignes du dessous remontent en douceur. L'écran n'est pas redessiné : la recherche reste saisie. Le message s'affiche en bas du panneau, sans pousser la liste.
- Mode édition, menu de gauche : le **crayon** de la catégorie active ouvre « Catégorie <nom> » : **TVA** (pastilles « Aucune », 0 %… 20 %, case « Appliquer ce taux aux N articles de la catégorie »), **couleur** (palette pastel ; une couleur hors palette est proposée cochée, « Actuelle »), **icône**. Le menu et les tuiles suivent. Le nom se change dans l'administration. Pas de création de catégorie depuis le menu.
- Panneau article, écran « Catégorie » : chaque catégorie affiche sa **TVA par défaut** (« TVA non définie » sinon). Si la catégorie choisie a une **TVA différente** de celle de l'article, rien n'est enregistré tout de suite : un écran demande **« Prendre la TVA de la catégorie »** ou **« Garder la TVA de l'article »** (« ← Retour » annule). Une catégorie sans TVA ou de même TVA change tout de suite.
- Mode édition : chaque tuile d'article porte une pastille **« TVA 10 % · 707000 »** (en haut à gauche, à la place de l'icône de catégorie) : la TVA et le compte comptable que la vente prendra, calculés par les règles de la vente et de l'export (`taux_de_tva_du_produit`, `compte_pour_produit`). En orange : article sans TVA propre (taux par défaut du lieu), TVA inconnue, ou « sans compte ».
- Panneau article, **boutons du menu** : Stock montre ce qui reste (« Reste 30 L » ; orange sous le seuil, rouge en rupture ; « non suivi » sinon), Catégorie son nom et sa TVA (« Alcools · TVA 20 % »), Points de vente leurs noms (« Bar, Terrasse » ; « Aucun point de vente » en orange). Tarifs et Apparence inchangés.
- Mode édition : chaque tuile d'un article à **stock suivi** affiche ce qui reste, en haut à droite, comme la pastille d'alerte de seuil (neutre au-dessus du seuil, orange dessous, rouge en rupture). Elle remplace la pastille d'alerte pendant le mode édition.
- Panneau article : **fiche** en tête du menu (mini-tuile, catégorie, badge TVA appliquée — « (taux du lieu) » en orange si l'article n'a pas de TVA —, badge « Compte 707000 · libellé »).
- Correctif : une recherche différée qui arrivait après un toucher retirait le bouton de la page, et la grille ne se rechargeait pas (`hx-sync`).
- / Edit mode "All" view: a "+" tile adds an article to the POS (category and VAT unchanged). After an add, only the tapped row fades and collapses. The category screen shows each category's VAT. Article panel: card with mini tile, category and VAT badge.

**Pourquoi / Why :** ajouter un article à une catégorie aurait changé sa famille pour tous les points de vente (une bière ajoutée depuis « Softs » quittait « Alcools »). On ajoute au point de vente ; la catégorie arrive avec l'article. Redessiner toute la liste après chaque ajout faisait tout bouger. / Adding to a category changed the article's family everywhere; we add to the POS. Redrawing the whole list after each add moved everything.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/serializers.py` | `methodes_de_caisse_ajoutables_a_un_point_de_vente()`, `articles_ajoutables_au_point_de_vente()`, `AjoutArticleAuPointDeVenteSerializer`, `CategorieModifierSerializer` (couleur, icône, TVA, « appliquer ») ; `categories_proposees_dans_le_panneau()` : `select_related("tva")` |
| `laboutik/views.py` | `tva_et_compte_de_l_article()`, `_ajouter_la_tva_et_le_compte_aux_tuiles()` (mode gérant, tuiles billet écartées) ; `categorie_choisir` : question « prendre / garder la TVA » ; `apparence_de_l_article()` ; `ModeEditionViewSet.ajout_article_formulaire/ajout_article` (réponse hors bande), `categorie_formulaire/categorie_modifier` ; `ArticlePanelViewSet.panel` : fiche |
| `laboutik/urls.py` | `/laboutik/mode-edition/articles/`, `/laboutik/mode-edition/categories/<uuid>/` |
| `laboutik/templates/laboutik/partial/categorie_panel.html` | **Nouveau** : TVA, couleur, icône, bouton collant |
| `laboutik/templates/cotton/categories.html` | crayon de la catégorie active (mode gérant) |
| `laboutik/templates/laboutik/partial/article_panel_choix_couleur.html` | pastille « Actuelle » (couleur hors palette) |
| `laboutik/templates/laboutik/partial/point_de_vente_ajout_article.html`, `..._liste.html`, `..._reponse.html` | **Nouveaux** |
| `laboutik/templates/laboutik/partial/article_panel_entete.html` | pas de « Retour » sans article ni `url_retour` |
| `laboutik/templates/laboutik/partial/article_panel_categorie.html` | TVA de chaque catégorie |
| `laboutik/templates/laboutik/partial/article_panel_categorie_tva.html` | **Nouveau** : « Prendre la TVA de la catégorie » / « Garder la TVA de l'article » |
| `laboutik/templates/cotton/articles.html` | pastilles compta (TVA · compte) et stock du mode édition, rendues en mode gérant |
| `laboutik/templates/laboutik/partial/article_panel.html` | fiche de l'article : TVA appliquée, compte comptable ; infos des boutons Stock, Catégorie, Points de vente |
| `laboutik/templates/cotton/articles.html` | tuile « + » (vue « Tous ») |
| `laboutik/static/js/mode_edition.js` | tuile « + » limitée à « Tous », `ouvrirLAjoutDArticle()` |
| `laboutik/static/js/articles.js` | évènement `grilleRechargee` en fin de rechargement |
| `laboutik/static/css/mode_edition.css` | crayon, mini-tuile, fiche, badge TVA, pastilles TVA, liste d'ajout, repli de la ligne ajoutée, message collé en bas, bouton collant |
| `laboutik/static/css/articles.css` | `.panel-choix-detail` (ligne TVA sous le nom de la catégorie), grille avec pastille « Actuelle » |
| `tests/pytest/test_point_de_vente_ajout_article.py` | **Nouveau** : 9 tests |
| `tests/pytest/test_panneau_article_mode_gerant.py` | +13 tests (TVA des catégories, fiche, question « prendre / garder », pastille compta, tuile billet, taux du lieu, boutons du menu, pastille stock) |
| `tests/pytest/test_panneau_categorie.py` | **Nouveau** : 9 tests (droits, crayon, couleur, icône, TVA, appliquer) |
| `tests/e2e/test_mode_edition_caisse.py` | Pizza ajoutée au PV Bar depuis « Tous » : seule sa ligne disparaît, Restauration apparaît ; couleur de « Snacks » changée au crayon |

Nouvelles chaînes à traduire (msgid FR) : « Ajouter à %(nom)s », « Rechercher un article », « Sans catégorie », « TVA %(taux)s % », « TVA non définie », « Pas de tarif en caisse : pas de tuile », « Aucun article ne correspond à cette recherche. », « Tous les articles du lieu sont déjà dans ce point de vente. », « L'article garde sa catégorie et sa TVA… », « « %(article)s » ajouté à %(point_de_vente)s. », « Il n'a pas de tarif vendable en caisse : il n'aura pas de tuile. », « Cet article ne peut pas être ajouté ici. », « Choisissez un article. », « Catégorie %(nom)s », « Modifier la catégorie », « Aucune », « Actuelle », « Appliquer ce taux à l'article / aux %(nombre)s articles de la catégorie » (pluriel), « Catégorie « %(nom)s » enregistrée. », « TVA de %(taux)s %% appliquée à %(nombre)s articles. », « Taux de TVA inconnu. », « Choisissez un taux de TVA à appliquer aux articles. », texte d'aide de l'écran catégorie, « TVA ? », « sans compte », « Article sans TVA : taux par défaut du lieu », « TVA inconnue », « TVA %(taux)s % (taux du lieu) », « Compte %(numero)s · %(libelle)s », « Sans compte comptable », « Changer de catégorie », « TVA de la catégorie « %(categorie)s » : %(taux)s %. », « TVA de « %(article)s » : %(taux)s %. », « « %(article)s » n'a pas de TVA : le taux par défaut du lieu s'applique. », « Prendre la TVA de la catégorie », « Garder la TVA de l'article », « aucune TVA (taux par défaut du lieu) », « Dans les deux cas, l'article change de catégorie… », « TVA %(taux)s %% » (message), « Reste %(quantite)s », « Aucun point de vente ».


### Captures / Screenshots

Ajouter un article au point de vente / Add an article to the POS :

![Ajouter un article au point de vente](images/2026-12-12-caisse-mode-edition/05-ajouter-au-point-de-vente.jpg)

Le crayon d'une catégorie : TVA, couleur, icône / Category pencil :

![Le crayon d'une catégorie : TVA, couleur, icône](images/2026-12-12-caisse-mode-edition/06-crayon-categorie.jpg)

La fiche de l'article dans le panneau / Article card in the panel :

![La fiche de l'article dans le panneau](images/2026-12-12-caisse-mode-edition/03-panneau-article.jpg)

### Documentation

Sections « Ajouter un article au point de vente » et « Couleur, icône et TVA d'une catégorie », avec leurs captures.
/ Sections on adding an article to the POS and on category colour, icon and VAT.

---

## Comment tester (à la main) / Manual test

### Test 1 — ajouter un article au point de vente
1. Caisse, PV « Bar », « Modifier », vue « Tous » : une tuile « + Ajouter un article » termine la grille.
2. Toucher « Snacks » : la tuile « + » disparaît. Revenir sur « Tous ».
3. « + », chercher « a » : plusieurs lignes. Pizza montre une mini-tuile rouge, « Restauration · TVA 10 % ».
4. Toucher Pizza : seule sa ligne s'efface et se replie, les autres remontent ; la recherche « a » reste. Message « « Pizza » ajouté à Bar. » en bas. La tuile Pizza et le bouton « Restauration » apparaissent. Pizza est toujours en Restauration.
5. Chercher le nom exact d'un article et l'ajouter : la liste affiche « Aucun article ne correspond à cette recherche. ».
6. Retirer Pizza du Bar : toucher sa tuile, « Points de vente », décocher « Bar ».

### Test 2 — crayon de la catégorie
1. Mode édition, toucher « Snacks » : un crayon vert apparaît sur la catégorie. Hors mode édition, pas de crayon.
2. Crayon : « Catégorie Snacks », TVA en premier (10 % cochée), la couleur actuelle cochée (« Actuelle »), les icônes.
3. Choisir une pastille bleu clair, « Enregistrer » : le liseré de Snacks et ses tuiles sans couleur propre passent au bleu clair ; Snacks reste active.
4. Choisir 20 % sans cocher « Appliquer » : les articles gardent 10 % (fiche du panneau article). Cocher « Appliquer ce taux aux 3 articles » : message « TVA de 20 % appliquée à 3 articles. ». Remettre 10 % appliqué.

### Test 3 — TVA dans l'écran « Catégorie » du panneau article
1. Mode édition, toucher « Biere », « Catégorie » : chaque catégorie affiche sa TVA (« Alcools · TVA 20 % », « Consigne · TVA non définie »).
2. Toucher « Softs » (10 %) : écran « Changer de catégorie », « TVA de la catégorie « Softs » : 10 %. TVA de « Biere » : 20 %. ». « ← Retour » : rien ne change.
3. Refaire, « Garder la TVA de l'article » : Biere passe en Softs, garde 20 %. Refaire vers « Alcools » : même TVA, pas de question.
4. Refaire vers Softs, « Prendre la TVA de la catégorie » : message « Catégorie : Softs · TVA 10 % ». Remettre Biere en Alcools, en prenant 20 %.

### Test 4 — fiche du panneau article
1. Mode édition, toucher « Biere » : en tête, mini-tuile violette, « Alcools », badges « TVA 20 % » et « Compte 707000 · Ventes de marchandises ».
2. Un article sans TVA propre : badge orange « TVA 0 % (taux du lieu) ».

### Test 6 — boutons du menu et pastille stock
1. Mode édition, toucher « Blonde Pression » : Stock « Reste 30 L », Catégorie « Alcools · TVA 20 % », Points de vente « Bar, Terrasse ». Tarifs et Apparence sans info.
2. Sur la grille, « Blonde Pression » et « Vin en vrac » portent leur stock en haut à droite. Mettre un seuil au-dessus du stock (admin) : la pastille passe en orange. « Terminer » : seule la pastille d'alerte habituelle reste.

### Test 5 — pastille compta des tuiles
1. « Modifier » : chaque tuile d'article porte « TVA 20 % · 707000 » en haut à gauche ; l'icône de catégorie disparaît. « Terminer » : la pastille disparaît.
2. Consigne (sans TVA propre) : la TVA est en orange.
3. PV Billetterie en mode gérant : la page s'ouvre (les tuiles billet n'ont pas de pastille).

### Tests automatiques
- `tests/pytest/test_point_de_vente_ajout_article.py`, `tests/pytest/test_panneau_article_mode_gerant.py`, `tests/pytest/test_panneau_categorie.py`
- `tests/e2e/test_mode_edition_caisse.py`
