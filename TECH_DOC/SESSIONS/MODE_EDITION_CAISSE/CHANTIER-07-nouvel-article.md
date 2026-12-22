# Chantier 07 — Créer un article depuis la caisse

**Hub :** [INDEX.md](INDEX.md). **Prérequis :** chantiers 03, 04 et 06.
**Migration :** Non.

/ Chantier 07 — Create an article from the POS.

## Décision du mainteneur (2026-12-22)

| # | Décision |
|---|---|
| D28 | Créer un article de vente depuis l'écran « Ajouter à <point de vente> », avec des informations minimales : nom, prix de vente, prix d'achat (facultatif), catégorie, couleur, icône. La **catégorie est obligatoire** et l'article **prend sa TVA**. |

Pourquoi la catégorie est obligatoire : le compte comptable d'une vente est celui de la
catégorie de caisse (`compte_pour_produit`, laboutik/plan_comptable.py). Un article de vente
sans catégorie n'a pas de compte, et l'export comptable le signale en erreur.

## Approches étudiées

| Approche | Verdict |
|---|---|
| **Un seul formulaire** | Choisie : tout s'enregistre d'un coup, jamais d'article à moitié créé. |
| Nom et prix, puis le panneau article | Écartée : la catégorie s'oublie facilement. |
| Lien vers l'administration | Écartée : on quitte la caisse. |

## Ce que voit le gérant

- Écran « Ajouter à <point de vente> » : bouton « Créer un nouvel article » sous la recherche.
  Le texte recherché devient le nom proposé.
- Formulaire « Nouvel article ». Chaque catégorie affiche sa TVA. Couleur et icône : par
  défaut, celles de la catégorie.
- Après la création : retour à l'écran « Ajouter à… » avec un message, pour enchaîner. La tuile
  apparaît, en dernier dans l'ordre global.
- Saisie refusée : le formulaire revient avec le message et les valeurs saisies.

## Serveur

| Méthode | URL | Action |
|---|---|---|
| GET | `/laboutik/mode-edition/articles/nouveau/?uuid_pv=…&q=…` | `ModeEditionViewSet.nouvel_article_formulaire` |
| POST | `/laboutik/mode-edition/articles/nouveau/` | `ModeEditionViewSet.nouvel_article` |

- Gardes : mode gérant (403), point de vente du responsable (404), comme le chantier 03.
- `NouvelArticleSerializer` hérite du champ `prix` de `PanneauArticleTarifSerializer`. Le prix
  d'achat est saisi en euros et enregistré en centimes ; vide = 0 = inconnu.
- Nom déjà pris (sans tenir compte des majuscules) par un article non archivé du même type :
  refusé. La contrainte `unique_product_non_archive_par_categorie_et_nom` l'exige.
- Dans une seule transaction : l'article (`methode_caisse=VT`, TVA de la catégorie), son tarif
  fixe en euros nommé « 3,50 € », et son entrée dans le point de vente.
- Catégorie sans TVA : l'article n'a pas de TVA propre, la vente prend le taux du lieu.
- Historique de l'admin : une ligne d'ajout sur la fiche de l'article.
- Les autres caisses se rechargent (chantier 05).

## Hors périmètre

Stock, prix libre et autres tarifs : panneau article, en touchant la nouvelle tuile. Vente au
poids ou au volume, image : administration. Créer une catégorie : panneau article d'un article
existant, ou administration.

## Tests

- pytest `tests/pytest/test_nouvel_article_depuis_la_caisse.py`.
- E2E `tests/e2e/test_mode_edition_caisse.py::test_creer_un_article_depuis_la_vue_tous`.
