# Une seule vente, étape 5 : les parts « articles » sans commande / One sale, step 5: "articles" parts without orders

**Date :** 2026-12-07
**Migration :** Oui — `BaseBillet/migrations/0232_part_des_articles.py` (nouvelle table, sans reprise de données)

## Resume / Summary
**Quoi / What :**
- **Nouveau modèle `PartDesArticles`** (`BaseBillet/models_vente.py`, à côté de `Reglement`). Champs :
  - `reglement` (CASCADE) ;
  - `ligne` (`LigneArticle`, PROTECT) ;
  - `quantite` (> 0, contrainte en base).

  Il note les unités d'une ligne payées par une part « articles ». Les unités encore dues d'une ligne valent `qty` − Σ de ses parts. Le modèle est hors empreinte : c'est un détail du service, pas une donnée comptable.

  / New `PartDesArticles` model: the units of a line paid by an "articles" part.
- **Le partage lit les lignes et ces parts** (`laboutik/services_addition_partagee.py`) :
  - `enregistrer_les_unites_payees` remplace `scinder_les_unites_choisies`. Elle est appelée **après** le règlement de la part, et note une `PartDesArticles` par ligne touchée, dans l'ordre d'écriture, sous verrou (table, vente, lignes). **Aucune ligne n'est coupée ni modifiée**, et plus aucune commande PAID n'est créée.
  - La dernière part « articles » note aussi ses unités : chaque part garde la liste de ce qu'elle a payé.
  - `articles_du_partage_de_la_vente` et `articles_panier_de_la_vente` lisent les lignes O, moins leurs parts.
  - `ventes_partagees_du_comptoir` (nouveau) : ventes de caisse EN_ATTENTE, sans table, avec un règlement. Elle sert à `additions_partagees_en_cours`, à la reprise depuis l'écran Ventes et à `_lire_l_addition`. Le point de vente vient de `Vente.point_de_vente`, et non plus de la commande.

  / Sharing reads lines and parts; lines are never split.
- **Montants du partage** (`services_table.montants_du_partage_de_la_vente`) : le total est la somme des totaux catalogue des lignes O, le déjà payé la somme des règlements. `unites_payees_par_ligne` (nouveau) sert au bandeau et au panier de l'addition. / Bill amounts read from lines and payments.
- **Écran de partage** : les articles de chaque part déjà payée viennent de ses `PartDesArticles`. / Each paid part lists its items from its rows.
- Retirés : `articles_a_payer_de_la_vente`, `articles_payes_par_des_parts`, `_prix_unitaire_fige_en_centimes`, `scinder_les_unites_choisies`. / Removed.
- **Écriture en double restante** : la commande de l'addition est toujours créée à l'envoi et passée PAID à la fin (`cloturer_l_addition_sans_table`), pour les pauses et les routes historiques (étapes 6 et 7). / Orders still written until steps 6–7.

**Pourquoi / Why :** le partage ne dépend plus des commandes. Les lignes restent celles de la commande, et les parts disent qui a payé quoi. / Sharing no longer depends on orders.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models_vente.py`, `BaseBillet/models.py` (import) | Modèle `PartDesArticles` |
| `BaseBillet/migrations/0232_part_des_articles.py` | Nouvelle migration |
| `laboutik/services_addition_partagee.py` | Parts sur les lignes ; `enregistrer_les_unites_payees`, `ventes_partagees_du_comptoir`, `_lignes_encore_dues_de_la_vente` |
| `laboutik/services_table.py` | `montants_du_partage_de_la_vente` et `_articles_dus_de_l_addition` sur les lignes et `PartDesArticles` ; `unites_payees_par_ligne` |
| `laboutik/views.py` | `PartageViewSet` : règlement puis parts ; liste des parts ; recherche de l'addition du comptoir ; reprise depuis l'écran Ventes |
| `tests/pytest/test_addition_partagee.py` | Une part note ses unités sans couper la ligne ; la page liste les articles d'une part |

**i18n :** 2 nouvelles chaînes (msgid FR) : « Part des articles », « Parts des articles ». Le workflow de traduction est à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test
1. Appliquer la migration : `poetry run python manage.py migrate_schemas --executor=multiprocessing`.
2. Envoyer 2 burgers et 1 bière à une table, puis « Partager ».
3. Payer une part « articles » : 1 burger en CB. Le reste diminue de son prix. L'écran montre « 1 × Burger » sous la part, et il reste 1 burger à choisir.
4. Payer le reste. La vente est réglée, avec 3 articles (2 burgers, 1 bière) et deux règlements. La table est libérée.
5. Au comptoir : panier de 2 burgers, « Partager », payer 10 €, puis « Reprendre plus tard ». L'addition attend dans l'écran Ventes. « Reprendre » rouvre sa page de partage, et on termine.
