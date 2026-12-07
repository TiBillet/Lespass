# Paiement de table, impression, ventes en pause : rien en double / Table payment, printing, paused sales: nothing twice

**Date :** 2026-12-07
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- **Clôture de l'addition sous le verrou d'idempotence :** dans `payer()` et `payer_complementaire()`, la clôture (`_cloturer_l_addition_payee`) s'exécute dans la fonction passée à `_executer_avec_cle_idempotence`, donc sous le même verrou que le paiement. Le panier en cours et la clôture tiennent dans une seule transaction. Le panier ne rejoint la vente réglée que si c'est CE paiement qui l'a réglée (`Vente.idempotency_key` = clé du paiement). Une vente réglée dont la clôture a été interrompue est clôturée au paiement suivant, sans le panier. / Bill closure runs under the payment's idempotency lock; the cart only joins the sale this payment settled.
- **`services_table` :** `vente_reglee_de_l_addition_de_la_table` devient `ventes_reglees_de_l_addition_de_la_table`, qui renvoie la liste des ventes. L'addition (`_articles_a_payer_de_la_table`) ne compte que les commandes d'une vente EN_ATTENTE. / The bill only counts orders of a pending sale.
- **Impression :**
  - Après « Ajouter à la table », l'impression part avec `on_commit(..., robust=True)` : si Celery ne répond pas, l'erreur est journalisée et la réponse reste un succès.
  - « Réimprimer » affiche un message (400) au lieu d'une erreur 500.
  / Printing after commit no longer turns a saved order into a 500.
- **Ventes en pause :**
  - Reprise sous verrou (`reprendre_la_vente_en_pause`) : une seule caisse reçoit les lignes. L'autre voit un bandeau « plus disponible sur cette caisse ».
  - `supprimer` vérifie que la carte primaire a accès au point de vente de la vente en pause.
  / Paused sales are resumed once, under lock; deletion checks the primary card.

**Pourquoi / Why :**
- Un double envoi du paiement d'une table pouvait créer deux fois la commande du panier.
- Une clôture interrompue faisait échouer le paiement suivant de la table, ou rattachait un panier à la vente d'une autre requête.
- Si Celery ne répondait pas, une 500 survenait après l'enregistrement de la commande : un 2e appui la doublait, avec le stock sorti deux fois.
- Deux caisses pouvaient reprendre la même vente en pause et l'encaisser deux fois.

/ Prevents duplicate orders, duplicate stock exits and double-paid paused sales.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `payer`, `payer_complementaire` : paiement puis clôture sous le verrou ; `_cloturer_l_addition_payee(…, cle_du_paiement)` ; `on_commit(robust=True)` ; `reimprimer` protégé ; `point_de_vente` : reprise via le service ; `VentesEnPauseViewSet.supprimer` : contrôle de la carte primaire |
| `laboutik/services_table.py` | `ventes_reglees_de_l_addition_de_la_table` (liste) ; addition = commandes d'une vente EN_ATTENTE |
| `laboutik/services_ventes_en_pause.py` | `reprendre_la_vente_en_pause` (lecture et suppression sous verrou) |
| `laboutik/templates/laboutik/partial/_reprendre_la_vente.html` | Bandeau `vente-reprise-introuvable` |
| `tests/pytest/test_resto_addition_table.py` | 4 tests : vente réglée par une autre requête, double envoi, réimpression et ajout avec Celery injoignable |
| `tests/pytest/test_ventes_en_pause.py` | 3 tests : reprise unique, bandeau, contrôle de la carte à la suppression |

**i18n :** 2 nouvelles chaînes (msgid FR). Le workflow de traduction est à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

### Test 1 — double appui sur Valider
1. Ajouter un burger à une table, puis un café au panier.
2. « Encaisser la table » en espèces, puis appuyer deux fois très vite sur Valider.
3. Un seul encaissement. Dans l'admin, la table a 2 commandes PAID (le burger et le café), pas 3.

### Test 2 — Celery arrêté
1. Arrêter le worker et le broker Celery.
2. Ajouter un plat à une table (catégorie avec imprimante) : succès, le panier est vidé, la commande apparaît une seule fois.
3. Cliquer sur « Réimprimer » : le message « Les tickets n'ont pas pu être envoyés » s'affiche, sans erreur 500.

### Test 3 — vente en pause reprise sur deux caisses
1. Mettre un panier en pause.
2. Ouvrir l'écran Ventes sur deux terminaux, puis cliquer sur « Reprendre » sur les deux.
3. Un seul terminal reçoit les articles. L'autre affiche le bandeau « plus disponible sur cette caisse ».
