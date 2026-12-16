# Une seule vente, étape 2 : une table se paie en cashless et s'offre / One sale, step 2: a table bill can be paid by cashless and gifted

**Date :** 2026-12-07
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- **Nouveau service `appliquer_le_paiement_a_un_article`** (`BaseBillet/services_vente.py`). Il recalcule les montants d'un article **déjà écrit** selon la façon dont il est payé : part en jetons cadeau (hors TVA, D8 bis) ou article entièrement offert (TVA 0, règlement FREE).
  - Il passe par la seule formule d'argent (`calculer_montants_article`). Le total catalogue reste celui de la commande.
  - Il est refusé si la vente n'est plus en attente (D14).
  - Il écrit en `.update()`, jamais par `save()`.
  / Recomputes an existing item's amounts from how it is paid, while the sale is pending.
- **Une addition de table se paie par tous les moyens de la caisse** : `MOYENS_D_UNE_ADDITION_DE_TABLE` = espèces, CB, chèque, **cashless**, **OFFRIR**. Le TODO « NFC désactivé » posé au lot 1 de la revue est levé.
  - **Cascade NFC** (seul, complément, 2ᵉ carte) : pour un article de l'addition (`deja_commande`), aucune ligne n'est créée. La part payée en jetons est répartie sur les lignes déjà écrites de l'article, dans l'ordre d'écriture et sans dépasser le total de chaque ligne. La garde « débits = total des lignes » est conservée (`_appliquer_les_debits_a_l_article_deja_commande`).
  - **OFFRIR** (carte primaire en mode gérant) : les lignes déjà écrites deviennent entièrement offertes.
  - **Refus maintenu :** une addition qui contient un article en points ou en temps ne se paie pas en cashless. Ses lignes sont dans une vente en euros, et une vente en points ne se mêle jamais à de l'argent.
  / A table bill can be paid by cashless and gifted; tokens and gifts are set on the existing lines.
- **Le comptoir garde son chemin.** Ses lignes sont écrites au paiement, déjà avec leurs jetons ou leur part offerte. Le nouveau service ne sert qu'aux lignes écrites avant le paiement (table, et bientôt la pause). / The counter keeps writing lines at payment.

**Pourquoi / Why :**
- Les lignes d'une addition sont écrites à la commande. Jusqu'ici, on pensait qu'elles ne pouvaient plus changer, à cause du chaînage par ligne. Or c'est la vente qu'on chaîne (D18), et son empreinte n'est posée qu'à l'encaissement. Tant qu'elle est en attente, ses lignes peuvent recevoir leurs jetons ou leur part offerte.
- Prérequis de l'étape 6 : une vente en pause est une addition sans table, et elle doit rester payable en cashless ou offerte, comme aujourd'hui.

/ It is the sale that is chained, not the lines: a pending sale's lines can still receive their payment amounts.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/services_vente.py` | `appliquer_le_paiement_a_un_article` |
| `laboutik/views.py` | `_lignes_deja_ecrites_de_l_article`, `_appliquer_les_debits_a_l_article_deja_commande` ; cascade et `_creer_lignes_articles` (OFFRIR) appliquent le paiement aux articles `deja_commande` ; `MOYENS_D_UNE_ADDITION_DE_TABLE` élargi ; `_refus_si_moyen_interdit_pour_une_table` ne refuse plus que le cashless d'une addition en points ; commentaires |
| `laboutik/services_table.py` | Docstring du module : une addition se paie par tous les moyens |
| `tests/pytest/test_addition_payee_en_nfc_et_offerte.py` | Nouveau, 7 tests : table payée en NFC sans nouvelle ligne, NFC puis complément en espèces, jetons répartis sur deux envois, addition en points refusée en cashless, table offerte, tuiles OFFRIR et cashless, service refusé sur une vente réglée |
| `tests/pytest/test_lignes_des_la_commande.py` | Le test « pas de cashless pour une table » est retiré ; l'écran des moyens propose le cashless ; OFFRIR refusé sans mode gérant |

**i18n :** 2 nouvelles chaînes (msgid FR) : « Une table se paie en espèces, CB, chèque, cashless, ou s'offre. » et « Cette table a un article en points : elle ne se paie pas en cashless. ». L'ancienne chaîne « Une table se paie en espèces, CB ou chèque. » n'est plus utilisée. Le workflow de traduction est à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

### Test 1 — table payée en cashless
1. Créditer une carte de 3,00 € de jetons cadeau et de 20,00 € de monnaie locale.
2. Envoyer 2 bières (5,00 €) et 1 jus (3,50 €) à une table.
3. « Encaisser la table » : la tuile cashless est proposée. Passer la carte.
4. La table est libérée. Dans l'admin, la vente a toujours 2 articles. La bière a une « part en jetons » de 3,00 €, et les règlements sont jetons 3,00 € + monnaie locale 10,50 €.

### Test 2 — table offerte
1. Carte primaire en mode gérant. Envoyer 2 bières à une table.
2. « Encaisser la table » : la tuile OFFRIR est proposée. Offrir.
3. Dans l'admin, l'article est entièrement offert (TVA 0) et la vente a un règlement « offert » de 10,00 €.

### Test 3 — complément
1. Carte avec 5,00 € seulement, table à 13,50 €.
2. Payer en cashless, puis compléter en espèces : un seul encaissement, et aucun article en double.
