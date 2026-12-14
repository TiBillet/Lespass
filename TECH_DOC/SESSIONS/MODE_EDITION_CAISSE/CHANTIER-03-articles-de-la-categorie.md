# Chantier 03 — Ajouter un article au point de vente, TVA visible

**Hub :** [INDEX.md](INDEX.md). **Prérequis :** chantier 01.
**Migration :** Non.

/ Chantier 03 — Add an article to the point of sale; VAT shown.

> **Historique de la décision.** La première version rangeait un article **dans une
> catégorie** (en changeant sa `categorie_pos`). Le mainteneur l'a refusée le 2026-12-13 :
> ajouter une bière depuis « Softs » l'aurait sortie d'« Alcools », pour tous les points de
> vente. On ajoute un article **au point de vente**, depuis « Tous » ; l'article garde sa
> catégorie. Le nom du fichier est gardé pour les liens.

## Décisions du mainteneur (2026-12-13)

| # | Décision |
|---|---|
| D7 | On ajoute un article au **point de vente**, jamais à une catégorie. La tuile « + » n'existe que dans la vue « Tous ». |
| D8 | La **TVA de la catégorie** est modifiable par le crayon du menu (chantier 02 réduit, D14), avec « Appliquer ce taux aux N articles ». Elle est aussi **affichée** dans l'écran « Catégorie » du panneau article. |
| D9 | La **TVA de l'article** est visible dans le panneau article (fiche en tête du menu). |
| D10 | Dans la liste « Ajouter un article », chaque article montre sa **couleur et son icône** (mini-tuile), sa catégorie et sa TVA. |
| D11 | Retirer un article du point de vente : l'écran « Points de vente » du panneau article suffit. |
| D13 | Après un ajout, **seule la ligne touchée disparaît** (elle se replie, les lignes du dessous remontent). Rien d'autre ne bouge. |

## 1. Ajouter un article au point de vente

- Mode édition, vue « Tous » : une tuile **« + »** termine la grille (`#tuile-ajouter-article`,
  `cotton/articles.html`, pas en PV Billetterie). `mode_edition.js:mettreAJourLaTuileAjouter()`
  ne l'affiche que si la catégorie active est « Tous » (`lireLaCategorieActive() === 'cat-all'`),
  en entrant dans le mode, après un toucher dans le menu, et après chaque rechargement
  (évènement `grilleRechargee`, émis par `articles.js:rechargerLaGrilleDArticles`).
- Elle ouvre l'écran **« Ajouter à <point de vente> »** : recherche par nom, liste des articles
  du lieu **absents de ce point de vente**.
- Chaque ligne : mini-tuile (`apparence_de_l_article()` : couleur et icône de l'article, sinon
  de sa catégorie — même règle que les tuiles), nom, catégorie, TVA (« TVA non définie » sinon),
  alerte « Pas de tarif en caisse : pas de tuile ».
- Toucher un article : `point_de_vente.products.add(produit)`. Catégorie, TVA et `poids`
  inchangés. Réponse avec `HX-Trigger: articleModifieDepuisLePanneau` : la tuile apparaît, et
  sa catégorie avec elle dans le menu.

### Après le toucher : seule la ligne disparaît (D13)
- Le bouton porte `hx-target="this"` et `hx-swap="delete swap:250ms"`. Pendant les 250 ms,
  htmx lui pose `htmx-swapping` : la ligne s'efface et se replie (`max-height`, `padding`, marge
  basse de −8 px qui absorbe le `gap` de la liste). Puis htmx la supprime : rien ne saute.
  L'animation d'entrée des lignes est en `backwards`, pas `both` : sinon elle fige l'opacité.
- La réponse (`point_de_vente_ajout_article_reponse.html`) ne contient que des morceaux hors
  bande : le message (`#point-de-vente-ajout-message`), et la liste **seulement si elle est
  devenue vide** (état vide). Le bouton envoie la recherche (`hx-include`) pour le savoir.
- Le message est **sous la liste, collé au bas du panneau** (`position: sticky`). En haut, son
  apparition faisait redescendre toute la liste de 44 px (mesuré dans Chrome).
- Un refus (article déjà présent) répond aussi en 200 : la ligne disparaît, l'erreur s'affiche.
  htmx n'applique pas une réponse 4xx.

### Articles proposés — `articles_ajoutables_au_point_de_vente(point_de_vente)`
`Product` avec `archive=False`, `methode_caisse` dans la **liste blanche**
`methodes_de_caisse_ajoutables_a_un_point_de_vente()` (vente, retour de consigne, adhésion),
absents du M2M du point de vente. Restent dehors : recharges (signal Asset), « Vider carte »,
paiement fractionné, billets, fidélité, virement reçu. Même fonction pour l'affichage et la
validation (`AjoutArticleAuPointDeVenteSerializer`).

### Vues — `ModeEditionViewSet`
| Méthode | URL | Action |
|---|---|---|
| GET | `/laboutik/mode-edition/articles/?uuid_pv=…&q=…` | écran ; `liste_seulement=1` → la liste seule (recherche) |
| POST | `/laboutik/mode-edition/articles/` | ajoute l'article au point de vente |

Le point de vente est validé par `_point_de_vente_du_responsable_ou_404()` : visible, ouvrable
par le responsable, pas Billetterie (404 sinon). Garde mode gérant (403).

### Piège : course entre la recherche et l'ajout (`hx-sync`)
La recherche est différée de 300 ms. Un toucher juste après la frappe envoyait le POST, puis la
recherche remplaçait la liste : le bouton touché quittait la page, et l'évènement `HX-Trigger`,
déclenché par htmx sur ce bouton détaché, n'atteignait jamais `<body>` — la grille ne se
rechargeait pas. Correctif : `hx-sync="closest .panel-body:drop"` sur la recherche,
`hx-sync="closest .panel-body:replace"` sur les boutons. Vu échouer sans (mutation).

## 2. TVA des catégories (écran « Catégorie » du panneau article)

Chaque catégorie proposée affiche sa TVA par défaut sous son nom (« TVA non définie » sinon),
`categories_proposees_dans_le_panneau()` fait un `select_related("tva")`. Choisir une catégorie
ne change **pas** la TVA de l'article. Régler la TVA d'une catégorie, ou l'appliquer à ses
articles : crayon de la catégorie dans le menu (chantier 02), ou administration
(« Synchroniser la TVA »).

## 3. TVA et compte comptable de l'article (tuiles et panneau article)

Décisions D15 et D16 du mainteneur (2026-12-13) :
- **D15** — En mode édition, chaque tuile d'article affiche la **TVA et le compte comptable**
  que la vente prendra ; la fiche en tête du panneau article aussi.
- **D16** — Changer la catégorie d'un article dont la TVA diffère de celle de la catégorie
  **demande une confirmation** : prendre la TVA de la catégorie, ou garder celle de l'article.

### Une seule source : les règles de la vente et de l'export
`tva_et_compte_de_l_article(product, comptes_du_plan_par_defaut, taux_du_lieu)` (views.py)
appelle `taux_de_tva_du_produit()` et `compte_pour_produit()` (laboutik/plan_comptable.py),
sans rien réécrire. TVA : celle de l'article, sinon le taux par défaut du lieu (jamais celle
de la catégorie) ; 0 pour une recharge ; celle du gobelet pour un retour de consigne. Compte :
en général celui de la catégorie de caisse. `tva_du_lieu` signale un article sans TVA propre.

### Tuiles
`_ajouter_la_tva_et_le_compte_aux_tuiles(articles)` n'est appelée que si le responsable est en
mode gérant (`CaisseViewSet.point_de_vente`) : trois requêtes au total. Les tuiles billet
(clé `event`) sont écartées : leur id `<évènement>__<tarif>` n'est pas un uuid de produit, et
`uuid__in` lève `ValidationError` (la page de caisse plantait en PV Billetterie, vu par l'E2E).
La pastille `.article-compta` remplace l'icône de catégorie, en haut à gauche, en mode édition
seulement (le haut à droite est pris par la pastille de stock).

### Fiche du panneau article
Mini-tuile, catégorie, badge TVA appliquée (« (taux du lieu) » en orange), badge
« Compte 707000 · libellé » (« Sans compte comptable » en orange).

### Changer de catégorie : prendre ou garder la TVA
`categorie_choisir` : si la nouvelle catégorie a une TVA et qu'elle diffère de celle de
l'article, rien n'est enregistré ; l'écran `article_panel_categorie_tva.html` propose
« Prendre la TVA de la catégorie » / « Garder la TVA de l'article » (même POST, avec
`tva_de_la_categorie=prendre|garder`). Une catégorie sans TVA ou de même TVA change tout de suite.

### Boutons du menu et pastille stock (D17, 2026-12-13)
- **D17** — Le menu du panneau article informe : Stock = ce qui reste (couleurs de la pastille
  d'alerte des tuiles) ; Catégorie = nom et TVA ; Points de vente = leurs noms (visibles).
  Tarifs et Apparence : sans info. En mode édition, chaque tuile à stock suivi montre ce qui
  reste, à la place et avec l'aspect de la pastille d'alerte de seuil (neutre au-dessus du seuil).
- La pastille stock du mode édition (`.article-stock-edition`) n'est pas mise à jour par le
  WebSocket : la vente est coupée en mode édition, et la grille se recharge après chaque
  modification.

## 4. Tests

- pytest `tests/pytest/test_point_de_vente_ajout_article.py` (9) : droits, PV interdit (404),
  catégorie/TVA/poids inchangés, recharge et article déjà présent refusés, sans tarif vendable,
  recherche + mini-tuile + TVA, réponse hors bande (message seul ; liste vide remplacée).
- pytest `tests/pytest/test_panneau_article_mode_gerant.py` (+10) : TVA de chaque catégorie,
  fiche (TVA, compte, taux du lieu), question prendre/garder (posée, prendre, garder, même TVA),
  pastille compta en mode gérant seulement, tuile billet écartée ; (+3) boutons Stock, Catégorie,
  Points de vente, pastille stock en mode gérant seulement.
- E2E `tests/e2e/test_mode_edition_caisse.py::test_ajouter_pizza_au_point_de_vente_depuis_la_vue_tous` :
  recherche « a », seule la ligne Pizza disparaît, la recherche reste, Restauration apparaît.
- Mutations vues échouer : exclusion des articles présents, `hx-swap="delete"`, réponse hors
  bande, liste vide, ligne TVA des catégories.
- `hx-sync` n'est plus couvert : depuis que la ligne est la cible, le POST local finit avant la
  recherche différée et la course ne se reproduit plus (tests sans `hx-sync` verts). Il reste
  en place pour un réseau lent.

## 5. Hors périmètre

Créer un article neuf depuis la caisse ; retirer un article du point de vente depuis la grille
(D11 : l'écran « Points de vente » du panneau article le fait).
