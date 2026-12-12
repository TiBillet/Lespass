# Mode édition de la caisse — Index

Hub permanent du **mode édition** de la caisse LaBoutik : réorganiser les tuiles et les
catégories au glisser-déposer, modifier une catégorie, ranger des articles dans une catégorie.
Le mode édition **remplace le clic long** (supprimé).

/ Permanent hub of the POS **edit mode**: drag-and-drop ordering of tiles and categories,
category editing, adding articles to a category. Edit mode **replaces the long press**.

## Décisions du mainteneur (2026-12-12)

| # | Décision |
|---|---|
| D1 | Un **mode édition** explicite, réservé au mode gérant (`ResponsableCaisse.edit_mode`). Ni toujours actif, ni mêlé à la vente. |
| D2 | Lib : **SortableJS**. Catégories **et** tuiles. |
| D3 | **Ordre global** : `Product.poids` et `CategorieProduct.poid_liste`, les mêmes pour tous les points de vente. Pas d'ordre propre à un PV. |
| D4 | La vue **« Tous »** reste triée par `poids` global. On peut y glisser les tuiles : les articles d'une même catégorie peuvent se trouver **au début ET à la fin** de « Tous ». |
| D5 | Ajouter un article à une catégorie depuis un PV l'**ajoute aussi à ce PV**. |
| D6 | Le **clic long est supprimé**. Toucher une tuile en mode édition ouvre le panneau article actuel. |

## Chantiers

| # | Chantier | Statut | Spec |
|---|---|---|---|
| 01 | Mode édition, ordre des tuiles et des catégories, fin du clic long | À faire | [SPEC.md](SPEC.md) |
| 02 | Panneau catégorie : nom, couleur, icône, création depuis le menu | À faire | [CHANTIER-02-panneau-categorie.md](CHANTIER-02-panneau-categorie.md) |
| 03 | Articles de la catégorie : ajouter un article absent de ce PV | À faire | [CHANTIER-03-articles-de-la-categorie.md](CHANTIER-03-articles-de-la-categorie.md) |

Ordre : 01, puis 02, puis 03. Chaque chantier se livre seul (CHANGELOG, tests).

Idée écartée pour l'instant : lâcher une tuile sur une catégorie du menu pour changer sa
catégorie (SortableJS le permet entre deux listes). À reprendre après le 03 si besoin.

## Ajouter un chantier

Créer `CHANTIER-NN-<slug>.md`, l'ajouter au tableau ci-dessus.
