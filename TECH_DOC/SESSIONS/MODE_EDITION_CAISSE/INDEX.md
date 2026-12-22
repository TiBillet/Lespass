# Mode édition de la caisse — Index

Hub permanent du **mode édition** de la caisse LaBoutik : réorganiser les tuiles et les
catégories au glisser-déposer, couleur, icône et TVA d'une catégorie, ajouter un article au point de vente.
Le mode édition **remplace le clic long** (supprimé).

/ Permanent hub of the POS **edit mode**: drag-and-drop ordering of tiles and categories,
category color, icon and VAT, adding an article to the point of sale. Edit mode **replaces the long press**.

## Décisions du mainteneur (2026-12-12)

| # | Décision |
|---|---|
| D1 | Un **mode édition** explicite, réservé au mode gérant (`ResponsableCaisse.edit_mode`). Ni toujours actif, ni mêlé à la vente. |
| D2 | Lib : **SortableJS**. Catégories **et** tuiles. |
| D3 | **Ordre global** : `Product.poids` et `CategorieProduct.poid_liste`, les mêmes pour tous les points de vente. Pas d'ordre propre à un PV. |
| D4 | La vue **« Tous »** reste triée par `poids` global. On peut y glisser les tuiles : les articles d'une même catégorie peuvent se trouver **au début ET à la fin** de « Tous ». |
| D5 | ~~Ajouter un article à une catégorie depuis un PV l'ajoute aussi à ce PV.~~ Remplacée le 2026-12-13 par D7 (chantier 03) : on ajoute au **point de vente**, depuis « Tous ». |
| D6 | Le **clic long est supprimé**. Toucher une tuile en mode édition ouvre le panneau article actuel. |
| D12 | (2026-12-13) **Pas de création de catégorie ni de catégories vides dans le menu de gauche.** Une catégorie apparaît dans le menu quand un de ses articles entre dans le point de vente. Une catégorie neuve se crée depuis l'écran « Catégorie » du panneau article. |
| D14 | (2026-12-13) Le **crayon** de la catégorie active reste, **seulement pour la couleur, l'icône et la TVA** (avec « Appliquer ce taux aux N articles »). Le nom se change dans l'administration. |
| D15 | (2026-12-13) En mode édition, chaque tuile affiche la **TVA et le compte comptable** que la vente prendra ; la fiche du panneau article aussi. |
| D16 | (2026-12-13) Changer de catégorie quand la TVA diffère **demande une confirmation** : prendre la TVA de la catégorie, ou garder celle de l'article. |
| D17 | (2026-12-13) Menu du panneau article : Stock montre ce qui reste, Catégorie son nom et sa TVA, Points de vente leurs noms. En mode édition, chaque tuile à stock suivi montre ce qui reste, comme la pastille d'alerte de seuil. |
| D18 | (2026-12-13) Créer un tarif depuis le panneau article : montant en euros et « prix libre » oui/non seulement ; le reste dans l'administration (chantier 04). |
| D19-D24 | (2026-12-13, validées) Rechargement des autres caisses par WebSocket, au moment libre : voir CHANTIER-05. |
| D25 | (2026-12-13) Le mode édition ne modifie que les **articles de vente** ; adhésion et billetterie : administration seulement. |
| D26 | (2026-12-13) Chaque modification faite depuis la caisse s'écrit dans l'**historique de l'admin** de la fiche. |
| D27 | (2026-12-13) Le refus d'un tarif entre 0 et 1 € ne vaut que pour un produit vendu en ligne (minimum Stripe). |
| D28 | (2026-12-22) Créer un article de vente depuis la caisse : nom, prix, prix d'achat facultatif, couleur, icône, et une **catégorie obligatoire** dont l'article prend la TVA (chantier 07). |

## Chantiers

| # | Chantier | Statut | Spec |
|---|---|---|---|
| 01 | Mode édition, ordre des tuiles et des catégories, fin du clic long | Codé 2026-12-12, non commité — `CHANGELOG/2026-12-12-caisse-mode-edition.md` | [SPEC.md](SPEC.md) |
| 02 | Crayon de la catégorie : couleur, icône, TVA | Réduit le 2026-12-13 (D12, D14), non commité — `CHANGELOG/2026-12-13-caisse-ajout-article-et-tva.md` | [CHANTIER-02-panneau-categorie.md](CHANTIER-02-panneau-categorie.md) |
| 03 | Ajouter un article au point de vente (vue « Tous »), TVA visible (catégories, article) | Codé 2026-12-13, non commité — `CHANGELOG/2026-12-13-caisse-ajout-article-et-tva.md` | [CHANTIER-03-articles-de-la-categorie.md](CHANTIER-03-articles-de-la-categorie.md) |
| 04 | Créer un tarif (euros, prix libre) depuis le panneau article | Codé 2026-12-13, non commité — `CHANGELOG/2026-12-13-caisse-nouveau-tarif.md` | [CHANTIER-04-nouveau-tarif.md](CHANTIER-04-nouveau-tarif.md) |
| 05 | Les autres caisses se rechargent par WebSocket quand le panier est vide | Codé 2026-12-13, non commité — `CHANGELOG/2026-12-13-caisse-rechargement-websocket.md` | [CHANTIER-05-rechargement-par-websocket.md](CHANTIER-05-rechargement-par-websocket.md) |
| 06 | Articles de vente seulement, historique admin, minimum de 1 € en ligne seulement | Codé 2026-12-13, non commité — `CHANGELOG/2026-12-13-caisse-articles-de-vente-et-historique.md` | [CHANTIER-06-articles-de-vente-et-historique.md](CHANTIER-06-articles-de-vente-et-historique.md) |
| 07 | Créer un article depuis « Ajouter à <point de vente> » | Commité 2026-12-22 (04d91bef9, c7b565aa9) — `CHANGELOG/2026-12-22-caisse-creer-un-article.md` | [CHANTIER-07-nouvel-article.md](CHANTIER-07-nouvel-article.md) |

Chaque chantier se livre seul (CHANGELOG, tests).

Idée écartée pour l'instant : lâcher une tuile sur une catégorie du menu pour changer sa
catégorie (SortableJS le permet entre deux listes). À reprendre après le 03 si besoin.

## Ajouter un chantier

Créer `CHANTIER-NN-<slug>.md`, l'ajouter au tableau ci-dessus.
