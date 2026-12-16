# Une seule vente, étape 1 : le stock sort à l'encaissement / One sale, step 1: stock goes out at settlement

**Date :** 2026-12-07
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- **Les lignes d'une vente de caisse naissent « créées » (statut O).** `_creer_lignes_articles` (avec une vente) et `_creer_lignes_articles_cascade` écrivent leurs lignes au statut O, sans sortie de stock. / Register lines are born CREATED, without taking stock out.
- **Un seul point d'encaissement : `encaisser_et_valider`** (nouveau module `laboutik/validation_des_lignes.py`).
  - Il encaisse la vente, puis passe ses lignes O en V et sort leur stock. Les deux étapes sont dans la même transaction.
  - L'empreinte de chaque ligne est recalculée, puisque le statut en fait partie.
  - Tous les encaissements de la caisse l'utilisent : espèces, CB, chèque, NFC (seul, complément, 2ᵉ carte), table, dernière part d'un partage, retour de consigne, recharge cadeau, vidage de carte, correction de moyen.
  - Rejouer l'encaissement n'a aucun effet, et aucune vente réglée ne garde de ligne O.
  - Les deux copies de la sortie de stock (comptoir et cascade) sont remplacées par une seule (`valider_les_lignes_de_la_vente`).
  / A single settlement point validates the lines and takes their stock out, once.
- **Stock réservé :** les lignes O des ventes en attente réservent leur stock.
  - Le contrôle de stock (`_valider_stock_panier`), la vérification à l'ajout d'un article et les pastilles des tuiles (`donnees_badge_stock`, construction des tuiles) montrent le stock **disponible** : le stock réel moins le stock réservé.
  - Les pastilles sont renvoyées aux caisses quand une table envoie des articles, et quand une addition est abandonnée ou une table supprimée.
  / Pending sales reserve stock; checks and badges show available stock.
- **API `/api/v2/sales/` :** une ligne de caisse n'apparaît qu'une fois sa vente encaissée, même avec `?status=ALL`. / Register lines show only once their sale is settled.

**Pourquoi / Why :**
- Première étape du chantier « une seule vente » : supprimer `CommandeSauvegarde` et `ArticleCommandeSauvegarde`, et porter la table, le partage et la pause par `Vente` + `LigneArticle`.
- Le stock ne doit sortir que pour un article vendu. Avec cette règle :
  - une addition abandonnée ou un article retiré n'ont rien à remettre en stock ;
  - une vente en pause pourra avoir des lignes sans sortir de stock.
- `laboutik/reports.py` (ancien moteur) cesse de compter les lignes des additions non payées. C'est voulu.

/ Stock should only go out for a sold item; abandoning a bill then has nothing to restore.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/validation_des_lignes.py` | Nouveau : `encaisser_et_valider`, `valider_les_lignes_de_la_vente`, stock réservé et disponible, envoi des pastilles |
| `laboutik/views.py` | Lignes O sans sortie de stock, pour le comptoir et la cascade ; tous les encaissements passent par `encaisser_et_valider` ; stock disponible dans le contrôle, la vérification d'ajout et les tuiles ; `_ecrire_les_lignes_de_la_commande` ne renvoie plus rien |
| `laboutik/services_table.py` | Pastilles mises à jour à l'abandon d'une addition et à la suppression d'une table ; docstrings |
| `wsocket/broadcast.py` | `donnees_badge_stock` montre le stock disponible |
| `api_v2/views.py` | `/sales` exclut les lignes d'une vente de caisse non encaissée |
| `tests/pytest/test_lignes_des_la_commande.py` | Le test « l'envoi sort le stock » devient « l'envoi réserve le stock » ; 6 nouveaux tests : 2ᵉ table refusée sur le stock réservé, validation unique, empreinte recalculée, addition abandonnée, aucune ligne O dans une vente réglée, API des ventes |
| `tests/pytest/test_addition_partagee.py`, `test_caisse_ecrit_la_vente.py`, `test_caisse_vider_carte_deux_fedow.py` | Mocks pointés sur `laboutik.validation_des_lignes.encaisser_vente` |

**i18n :** aucune nouvelle chaîne.

---

## Comment tester (a la main) / Manual test

### Test 1 — une table réserve, l'encaissement sort
1. Dans l'admin, donner un stock de 3 au burger, vente hors stock interdite.
2. Caisse en salle : envoyer 2 burgers à la Table 1. La pastille du burger affiche **1** sur toutes les caisses. Dans l'admin, le stock réel est toujours **3** et il n'y a aucun mouvement.
3. Table 2 : demander 2 burgers → « Stock insuffisant ». 1 burger passe.
4. Encaisser la Table 1 en espèces. Dans l'admin, le stock réel passe à **1**, avec un mouvement « Vente ».

### Test 2 — une addition abandonnée ne sort rien
1. Envoyer 1 burger à une table, puis faire une clôture forcée.
2. Dans l'admin, aucun mouvement de stock. La pastille revient au stock réel.

### Test 3 — comptoir
1. Vendre 2 burgers au comptoir (espèces, puis NFC).
2. Le stock baisse comme avant, et l'écran de fin signale un stock négatif si besoin.
