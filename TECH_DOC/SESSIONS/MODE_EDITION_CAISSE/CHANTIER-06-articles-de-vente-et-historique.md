# Chantier 06 — Articles de vente seulement, historique admin, minimum de 1 €

**Hub :** [INDEX.md](INDEX.md). **Prérequis :** chantiers 01 à 04.
**Migration :** Non.

/ Chantier 06 — Sale articles only, admin history, 1 € minimum.

## Décisions du mainteneur (2026-12-13)

| # | Décision |
|---|---|
| D25 | Le mode édition ne modifie que les **articles de vente**. Adhésion et billetterie : administration seulement. |
| D26 | Chaque modification faite depuis la caisse s'écrit dans l'**historique de l'admin** de la fiche concernée. |
| D27 | Le refus d'un tarif **entre 0 et 1 €** ne vaut que pour un produit **vendu en ligne** (minimum de Stripe). En caisse, aucune limite. |

## 1. Articles de vente seulement (D25)

Une seule règle : `filtre_des_articles_modifiables_depuis_la_caisse()` (un `Q`) et
`l_article_se_modifie_depuis_la_caisse(produit)` (laboutik/serializers.py) :
`methode_caisse == VT` et `categorie_article` ni adhésion, ni billet, ni réservation gratuite.
Restent dehors : adhésions (`AD`), recharges, retour de consigne, vider carte, produits
techniques. L'ordre d'une adhésion (`Product.poids`) range aussi les pages du site : elle ne
se déplace pas non plus.

| Endroit | Effet |
|---|---|
| `ArticlePanelViewSet.initial()` | Garde centrale : tous les écrans et toutes les actions du panneau → 403 pour un autre article, même forgés. |
| `ArticlePanelViewSet.panel()` | Autre article : écran `article_panel_admin_seulement.html` (« se modifie dans l'administration »). |
| `OrdreDesProduitsSerializer` | Refuse une liste qui contient un autre article (400). |
| `articles_ajoutables_au_point_de_vente()` | « Ajouter au point de vente » : articles de vente seulement (avant : vente, retour de consigne, adhésion). |
| `ModeEditionViewSet.categorie_modifier` | « Appliquer ce taux aux N articles » ne touche que les articles de vente ; N les compte. |
| Tuiles (`cotton/articles.html`) | `article-deplacable` (vente) ou `article-admin-seulement` (estompée, fixe ; un toucher ouvre le renvoi). |

La protection propre aux tarifs d'adhésion du chantier 04 est retirée : la garde centrale la
couvre.

## 2. Historique de l'admin (D26)

L'historique existe déjà : c'est celui de Django, bouton « Historique » en haut à droite de
chaque fiche (URL `/admin/<app>/<modèle>/<uuid>/history/`, table `django_admin_log`, dans le
schéma `public`). `laboutik/historique_admin.py:noter_dans_l_historique_de_l_admin()` y écrit,
au nom du **compte du responsable de caisse**, un message « Depuis la caisse : … ».

INDISPENSABLE : l'admin range l'historique par type de fiche (le proxy). Un article de caisse
s'écrit au nom de `POSProduct` (« Articles de caisse »), un fût au nom de `FutProduct`.

| Action de la caisse | Fiche | Message |
|---|---|---|
| Tarif modifié | article | « tarif « Pinte » : 3,00 → 3,50 € » |
| Tarif créé, apparence, suivi du stock, mouvement de stock, vente hors stock | article | le message affiché au gérant |
| Catégorie de l'article | article | « catégorie : Alcools → Softs ; TVA : 20 → 10 % » |
| Nouvelle catégorie | catégorie (ajout) + article | « créée pour l'article … » |
| Point de vente coché / décoché, nouveau point de vente | article (+ PV en ajout) | « Ajouté à « Bar » »… |
| Ajouter au point de vente (« Tous ») | article | « ajouté au point de vente « Bar » » |
| Crayon de la catégorie | catégorie | « couleur : … → … ; icône : … ; TVA : 10 → 20 % » |
| « Appliquer ce taux » | chaque article dont la TVA change | « TVA : 10 → 20 % (appliquée depuis la catégorie « Snacks ») » |

Non tracé : l'ordre des tuiles et des catégories (glisser-déposer), trop bruyant.
Le passage commun est `ArticlePanelViewSet._repondre_avec_rechargement_de_la_grille()`
(appelée seulement après un enregistrement réussi) ; `context["message_pour_l_historique"]`
donne un message plus précis que celui affiché.

## 3. Minimum de 1 € (D27)

`Product.est_vendu_en_ligne()` (BaseBillet/models.py) : billet, réservation gratuite,
adhésion, ressource.

| Formulaire de l'admin | Règle |
|---|---|
| `BasePriceInlineForm` (billets, adhésions, ressources, pass) | inchangée : refus entre 0 et 1 € |
| `POSPriceInlineForm` / `POSPriceInlineFormSet` (articles de caisse) | refus seulement si le produit est vendu en ligne (adhésion vendue en caisse), jugé par le formset qui connaît le produit |
| `FutPriceInlineForm` | aucune limite |
| `PriceChangeForm` (fiche Tarif seule) | refus seulement si le produit est vendu en ligne |

La caisse n'a jamais eu cette limite. Le test existant
`test_vente_en_points.py::test_un_tarif_en_euros_a_cinquante_centimes_...` affirmait l'ancienne
règle : il vérifie maintenant que 0,50 € est accepté pour un article de caisse.

## 4. Tests

- `tests/pytest/test_panneau_article_mode_gerant.py` : article hors vente (adhésion, retour de
  consigne, recharge) → renvoi + 403 partout ; ordre refusé ; tuile non déplaçable ;
  historique (tarif avant → après, auteur = responsable, page « Historique » de l'admin ;
  catégorie avant → après ; action refusée = rien).
- `tests/pytest/test_panneau_categorie.py` : « appliquer » épargne une adhésion ; historique de
  la catégorie et de l'article.
- `tests/pytest/test_point_de_vente_ajout_article.py` : adhésion et retour de consigne refusés ;
  historique de l'ajout.
- `tests/pytest/test_admin_tarif_entre_0_et_1_euro.py` (nouveau) : caisse, adhésion, fût, fiche
  Tarif.
- Mutations vues échouer sur chaque règle.
