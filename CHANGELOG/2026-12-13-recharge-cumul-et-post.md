# Recharge au check carte : boutons « +1 / +5 / +10 » qui s'additionnent, et tout en POST / Check card top-up: adding "+1 / +5 / +10" buttons, all in POST

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- Dans la zone « Recharger » du check carte, les montants deviennent « +1 », « +5 », « +10 ».
  Chaque appui ajoute son montant au cumul. Un bouton « Recharger · 11,00 € » mène à la
  confirmation. « Effacer » remet le cumul à zéro. « Montant libre » ne change pas.
- La vente garde le détail : une ligne par tarif, avec sa quantité (« +5 » deux fois = 2 × « 5 »).
- Toute la zone passe en POST (`hx-post` + `hx-vals`) : le tag de la carte du client ne passe
  plus dans les URL.
- `recharge_carte()` vérifie à chaque appel que le responsable est en « mode recharge »
  (403 sinon). Avant, seuls `payer()` et `identifier_client()` le vérifiaient.

/ "+1 / +5 / +10" taps add up into a sum, then one button goes to confirmation. One sale line
per price with its quantity. The whole zone is POST (no card tag in URLs). `recharge_carte()`
now checks the top-up right on every call.

**Pourquoi / Why :** recharger 11 € demandait le montant libre. Et le GET mettait le tag de la
carte du client dans les journaux d'accès et Sentry.
/ 11 € needed the free amount; the GET leaked the client card tag into access logs and Sentry.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `_construire_contexte_recharge` : cumul des appuis, lignes du formulaire par tarif ; `recharge_carte` en POST, contrôle du mode recharge |
| `laboutik/templates/laboutik/partial/hx_card_recharge.html` | Boutons « +N », cumul, « Effacer », tout en `hx-post` ; une ligne `repid-` par tarif |
| `tests/pytest/test_retour_carte_recharge.py` | POST, cumul ; nouveaux tests : 403 sans droit, 405 en GET, cumul, tarif étranger ignoré, une ligne par tarif |
| `tests/pytest/test_rapatriement_carte_points_de_scan.py` | Test 41 en POST, avec mode recharge |
| `tests/e2e/test_caisse_carte_rapatriee_depuis_fedow.py` | Recharge par « +5 », « +5 », puis le cumul |
| `tests/e2e/test_recharge_pos_puis_qrcode.py` | Tuile retrouvée par `hx-vals` |

---

## Comment tester (a la main) / Manual test
### Test 1 — cumul
1. Ouvrir la caisse avec un responsable en mode recharge (Caissier Démo, par sa carte).
2. CHECK CARTE, poser une carte client, choisir « Monnaie locale ».
3. Appuyer « +5 », « +5 », « +1 » : le bouton affiche « Recharger · 11,00 € ».
4. « Effacer » : le cumul revient à 0, le bouton est désactivé.
5. Refaire le cumul, appuyer dessus : la confirmation affiche + 11,00 € et le nouveau solde.
6. Payer en espèces : la carte reçoit 11 €. La vente a 2 lignes (2 × 5 €, 1 × 1 €).

### Test 2 — confidentialité
1. Ouvrir l'onglet réseau du navigateur pendant le test 1.
2. Toutes les requêtes `recharge_carte/` sont des POST, sans paramètre dans l'URL.

### Test 3 — droit
1. Un responsable sans mode recharge ne voit pas la zone « Recharger ».
2. Un POST forcé vers `/laboutik/paiement/recharge_carte/` répond 403.

### A savoir
- Un appui pendant qu'une requête est en route est ignoré (`hx-sync` « drop »). Le total
  affiché est toujours celui calculé par le serveur.
