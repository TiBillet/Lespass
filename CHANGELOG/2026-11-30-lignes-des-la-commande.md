# Lignes de vente dès « Ajouter et envoyer » / Sale lines written when ordered (table mode)

**Date :** 2026-11-30
**Migration :** Non

## Resume / Summary
**Quoi / What :** Les `LigneArticle` d'une table sont écrites dans la vente en attente de
l'addition dès « Ajouter et envoyer » (`uuid_transaction` = uuid de la commande). Le stock
sort à ce moment-là. Le paiement de la table n'écrit plus que ses règlements (et les lignes
du panier en cours). Une table se paie en espèces, CB ou chèque (ou par le partage). Une
clôture avec des tables non encaissées affiche une alerte, avec « Tout clôturer quand même ».
/ A table's sale lines are written to the pending bill sale on "Add and send"; stock leaves
then. Paying writes only payments (and the current cart's lines). Tables are paid by cash,
card or cheque. A closure with unpaid tables shows an alert with a "close anyway" button.

**Pourquoi / Why :** La facture se construit au fil des commandes et le stock suit ce qui
est réellement servi. / The invoice builds up as orders come, stock follows what is served.

Conséquences :
- **Cashless et OFFRIR ne paient plus une table** : ils fixent des montants sur la ligne au
  paiement (part en jetons cadeau, part offerte), or les lignes sont déjà écrites et
  chaînées (HMAC ligne). Ils restent disponibles au comptoir. Une addition à 0 € se valide
  toujours avec VALIDER. TODO : OFFRIR sur une table (offert à la commande, ou ligne de remise).
- **Plus de réservation de stock** pour les tables (`quantites_reservees_des_additions`
  supprimée) : le stock est déjà sorti.
- **Partage** : la 1re part du comptoir écrit les lignes du panier ; une part « articles »
  et la dernière part n'en écrivent plus. La commande PAID d'une part porte l'uuid de son
  règlement (liste des articles payés).
- **Clôture forcée** : chaque addition non encaissée est annulée (ses lignes restent dans
  une vente ANNULÉE, hors rapports), commandes CANCEL, tables LIBRES. Le stock n'est pas
  remis (articles servis). Pendant un partage, la clôture reste refusée, même forcée.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `_ecrire_les_lignes_de_la_commande`, saut des articles `deja_commande`, moyens d'une table, gardes payer / complément, partage, clôture avec alerte |
| `laboutik/services_table.py` | Réservation supprimée, `additions_de_tables_non_encaissees`, `abandonner_les_additions_ouvertes`, en-tête |
| `laboutik/services_addition_partagee.py` | Plus d'écriture de lignes, commande PAID nommée par la part |
| `laboutik/templates/laboutik/partial/hx_cloture_tables_ouvertes.html` | Nouveau : alerte de clôture |
| `laboutik/static/css/overlay.css` | Styles de l'alerte |
| `tests/pytest/test_lignes_des_la_commande.py` | Nouveau (9 tests) |
| `tests/pytest/test_resto_addition_table.py`, `tests/pytest/test_addition_partagee.py` | Adaptés |

---

## Comment tester (a la main) / Manual test

### Test 1 — la facture se construit
1. Mettre un stock de 10 sur un article. Table X : « Ajouter et envoyer » 2 de cet article.
2. Admin, Ventes : la vente en attente a déjà 1 ligne (quantité 2). Le stock est à 8.
3. Encaisser en CB avec un café dans le panier : la vente est réglée, 2 lignes, pas de doublon.

### Test 2 — moyens d'une table
1. Sur une table avec une addition, ouvrir les moyens de paiement : pas de CASHLESS ni d'OFFRIR.
2. Au comptoir, sans table : les deux tuiles sont là.

### Test 3 — clôture
1. Laisser une table non encaissée, lancer la clôture : alerte avec la table et son reste.
2. « Retour » : rien n'est clôturé. Relancer, « Tout clôturer quand même » : le Z est fait,
   la table est libre, sa vente est annulée.
3. Avec une part payée (partage en cours) : la clôture est refusée, même forcée.

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_lignes_des_la_commande.py -v`
- Scénario Playwright à écrire : alerte de clôture et bouton « Tout clôturer quand même ».
