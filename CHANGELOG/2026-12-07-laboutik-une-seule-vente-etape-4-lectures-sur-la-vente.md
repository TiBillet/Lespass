# Une seule vente, étape 4 : la table se lit dans sa vente / One sale, step 4: a table is read from its sale

**Date :** 2026-12-07
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- **Ce que la table doit se lit dans sa vente** (`laboutik/services_table.py`). La vente est la `Vente` EN_ATTENTE de `Vente.table`, et ses articles sont ses lignes O. Les commandes ne sont plus lues pour ça.
  - `vente_de_l_addition_de_la_table` : `Vente.table` + EN_ATTENTE.
  - `lignes_de_l_addition` (nouveau) : les lignes O, avec `demande_une_preparation`, calculé d'après l'imprimante de la catégorie **pour le point de vente de la ligne**.
  - `_articles_dus_de_l_addition` (nouveau) : les lignes regroupées, moins les unités déjà payées par une part « articles ». Jusqu'à l'étape 5, ces parts restent lues dans les commandes PAID. Les lignes, elles, ne sont jamais coupées.
  - `articles_panier_de_l_addition`, `resume_de_l_addition` (bandeau), `additions_de_tables_non_encaissees` (clôture), statut LIBRE après `cloturer_l_addition` et `abandonner_les_additions_ouvertes` : tous lisent la vente.

  / What a table owes is read from its pending sale and its CREATED lines.
- **Plus d'article « à envoyer »**. Une ligne n'existe que si elle a été envoyée, car « Ajouter à la table » et « Envoi prépa » écrivent et impriment en un seul geste. Ce qui disparaît :
  - le badge « X à envoyer », l'icône horloge, le bouton « Encaisser » grisé et son aide ;
  - le refus « Envoyez les articles en préparation avant d'encaisser », au paiement comme au partage ;
  - `envoyer_l_addition_en_preparation` et les statuts EN_COURS/PRET des articles de commande.

  Ce qui reste : le refus d'un **panier en cours** à préparer, payé avec la table sans être envoyé. « Envoi prépa » avec un panier vide répond toujours « Rien à envoyer ».

  / No "to send" state any more: a line exists because it was sent.
- **Impression par envoi** (`laboutik/printing/tasks.py:imprimer_commande`). La tâche lit les **lignes** qui partagent l'`uuid_transaction` de l'envoi, et non plus la commande. Le nom de la table vient de `Vente.table` et les imprimantes du point de vente de la ligne. La signature ne change pas : l'uuid d'un envoi est toujours celui de sa commande. `formatter_ticket_commande(nom_de_la_table, uuid_de_l_envoi, lignes, imprimante)`. / Printing reads the send's lines.
- **Réimpression** : `envois_a_reimprimer_de_la_table` renvoie chaque envoi de l'addition qui a une ligne à préparer. `noms_des_imprimantes_desactivees` reçoit des uuid d'envoi. / Reprint per send.
- **Fin de service** (`_terminer_le_service`) : une table reste occupée seulement si elle a une `Vente` EN_ATTENTE. / End of service reads pending sales.
- **Admin des tables** :
  - l'archivage reste refusé si la table a une vente en attente ;
  - la **suppression** est refusée dès que la table a eu une vente (`Vente.table` en PROTECT). Le bouton disparaît, et la suppression groupée affiche la page « objets protégés » de Django.

  / Archive refused with a pending sale; delete refused once the table had any sale.
- **Écriture en double maintenue** : une `CommandeSauvegarde` est toujours créée à chaque envoi, puis passée PAID ou CANCEL. Elle sert au partage (étape 5), aux pauses (étape 6) et aux routes historiques (étape 7). / Orders are still written for sharing, pauses and legacy routes.

**Reporté / Postponed :** l'annulation d'un article d'une addition (supprimer une ligne O) n'est pas faite ici. Aucun écran ne retire aujourd'hui un article d'une table : elle arrivera avec la reprise d'une pause (étape 6), qui en a besoin. / Cancelling a bill item comes with step 6.

**Pourquoi / Why :** la vente et ses lignes deviennent la seule source de ce que la table doit, ce qui prépare la suppression des commandes. / The sale becomes the single source of truth.

**Changements de comportement à noter / Behaviour changes :**
- Une ancienne commande **sans vente** (routes historiques `ouvrir_commande`) ne garde plus la table occupée après le paiement de son addition. Ces routes disparaissent à l'étape 7.
- Une catégorie qui reçoit une imprimante **après** l'envoi : ses lignes apparaissent maintenant comme « parties en préparation ». Avant, elles comptaient « à envoyer ». « Réimprimer » sort leur ticket.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/services_table.py` | Lectures sur la vente et ses lignes ; `lignes_de_l_addition`, `_articles_dus_de_l_addition`, `l_envoi_demande_une_preparation`, `envois_a_reimprimer_de_la_table` (nouveaux) ; `envoyer_l_addition_en_preparation`, `commandes_a_reimprimer_de_la_table` et les statuts de préparation retirés ; docstring du module |
| `laboutik/printing/tasks.py`, `laboutik/printing/formatters.py` | Impression d'un envoi depuis ses lignes |
| `laboutik/views.py` | `_ajouter_le_panier_et_envoyer` (un envoi, un ticket), `reimprimer`, `_terminer_le_service`, gardes « à envoyer » retirées (paiement, partage), route historique `ouvrir_commande` |
| `Administration/admin/laboutik.py` | `_la_table_doit_encore_quelque_chose` sur la vente ; `_la_table_a_deja_eu_une_vente` pour la suppression |
| `laboutik/templates/laboutik/partial/_addition_de_table.html`, `_encaisser_la_table.html`, `laboutik/static/js/addition.js`, `laboutik/static/css/addition_table.css` | État « à envoyer » retiré |
| `tests/pytest/test_resto_addition_table.py` | Tests « à envoyer » retirés (5) ; envoi, impression et réimpression vérifiés sur les lignes ; nouveau : un envoi sans ligne n'imprime rien |
| `tests/pytest/test_admin_tables_definitives.py` | La table doit quelque chose = une vente en attente ; nouveau : une table qui a eu une vente s'archive mais ne se supprime pas |
| `tests/pytest/test_addition_partagee.py` | Le bandeau retire les unités payées par une part |
| `tests/pytest/test_formatters_fuseau_du_lieu.py` | Nouvelle signature du formateur |

**i18n :** aucune nouvelle chaîne. Quatre chaînes ne sont plus utilisées : « %(nombre)s à envoyer » (pluriel), « à envoyer », « Des articles n'ont pas été envoyés : ajoutez un article à la table pour les envoyer » et « Envoyez les articles en préparation avant d'encaisser. ». Le workflow de traduction est à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

### Test 1 — envoi et ticket
1. Une catégorie « Cuisine » avec une imprimante pour le point de vente, et une boisson sans imprimante.
2. Ajouter à une table 1 burger et 2 bières. Un ticket cuisine sort, avec le burger seul et le nom de la table.
3. Dans le bandeau, le burger a une coche et la bière l'icône « bar » (« sans préparation »). Le badge « à envoyer » n'existe plus.
4. « Envoi prépa » avec un panier vide affiche « Rien à envoyer ».

### Test 2 — réimpression
1. Sur la même table, « Réimprimer » : le ticket cuisine ressort, une fois par envoi.

### Test 3 — encaissement et statut
1. Encaisser la table en espèces : elle redevient libre.
2. Envoyer un article, puis faire la clôture de caisse : l'addition est listée. Forcer la clôture : la table est libérée.

### Test 4 — admin
1. Admin > Tables : une table qui a eu une vente n'a plus de bouton « Supprimer ». Elle s'archive si elle ne doit rien.
