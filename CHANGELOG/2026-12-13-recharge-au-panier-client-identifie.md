# Caisse : ajouter une recharge au panier à l'écran « client identifié » / Add a top-up to the cart on the identified-client screen

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- À l'écran « client identifié » (après la carte posée), une zone « Ajouter une recharge » propose
  « +1 », « +5 », « +10 » pour chaque monnaie locale payante. Chaque appui ajoute une ligne de
  recharge au panier : le détail, le total et les moyens de paiement se mettent à jour.
  « Retirer la recharge » enlève toutes les recharges ajoutées. Un seul paiement encaisse
  l'adhésion (ou le billet) et la recharge.
- La zone s'affiche si : responsable en mode recharge, carte posée, panier de la grille sans
  recharge, panier en euros.
- Admin d'un point de vente : la liste « Produits » ne propose plus de produit de recharge.
- Le bouton « check carte » ne change pas : il recharge toujours tout de suite.

/ On the identified-client screen, a "Add a top-up" zone adds top-up lines to the cart
("+1 / +5 / +10"); one payment cashes the membership (or ticket) and the top-up. The POS
admin "Products" list no longer offers top-up products. "Check card" is unchanged.

**Pourquoi / Why :** faire adhésion + recharge en un seul paiement, sans reposer la carte.
Le point de vente Cashless n'existe plus : plus aucune grille ne porte de tuile de recharge.
/ Membership + top-up in one payment, one card scan.

Spec : `TECH_DOC/SESSIONS/RECHARGE_CAISSE/CHANTIER-02-recharge-au-panier-client-identifie.md`

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `identifier_client` traite un appui de la zone ; nouvelles fonctions `_produits_de_recharge_payante_du_lieu`, `_la_zone_de_recharge_du_client_est_permise`, `_appliquer_l_appui_de_la_zone_de_recharge`, `_contexte_de_la_zone_de_recharge_du_client` ; `payer()` affiche à l'écran de succès le total calculé par le serveur, plus celui du formulaire |
| `laboutik/serializers.py` | `AppuiZoneRechargeClientSerializer` : valide l'appui (« +N » ou « Retirer ») |
| `laboutik/templates/laboutik/partial/hx_display_type_payment.html` | Zone « Ajouter une recharge » ; conteneur hors bande `#addition-recharges-du-client` ; pas d'animation d'entrée après un appui ; `aria-live` sur la racine `#messages` |
| `laboutik/templates/cotton/addition.html` | Conteneur `#addition-recharges-du-client` dans `#addition-form` |
| `laboutik/static/js/addition.js` | `additionOublierLeClient` vide le conteneur |
| `laboutik/static/js/tibilletUtils.js` | `initUrlAddition` vide le conteneur |
| `laboutik/static/css/overlay.css` | `.card-modal-box--sans-animation` |
| `Administration/admin/laboutik.py` | Liste « Produits » d'un PV sans les recharges |
| `tests/pytest/test_recharge_client_identifie.py` | Nouveau : 12 tests |
| `tests/pytest/test_admin_point_de_vente_type.py` | Aucune recharge dans la liste « Produits » |
| `tests/e2e/test_caisse_vraie_interface.py` | Billet + recharge payés ensemble ; une recharge abandonnée quitte le panier |

---

## Comment tester (a la main) / Manual test
### Test 1 — adhésion + recharge
1. Ouvrir la caisse avec un responsable en mode recharge (Caissier Démo, par sa carte).
2. PV « Adhesions » : mettre une adhésion au panier, VALIDER, poser la carte d'un adhérent.
3. La zone « Ajouter une recharge » s'affiche sous le détail.
4. « +5 », « +5 » : deux lignes de 5 € apparaissent (ou une ligne × 2), le total monte de 10 €,
   la tuile « Carte TiBillet » disparaît.
5. ESPÈCE, Valider : succès. L'écran de succès affiche le total avec la recharge.
   L'adhésion est créée, la carte a 10 € de plus.

### Test 2 — retirer et abandonner
1. Même début, « +5 », puis « Retirer la recharge » : le total revient au prix de l'adhésion.
2. « +5 », puis la croix. VALIDER à nouveau : le panier n'a plus de recharge.

### Test 3 — zone absente
- Responsable sans mode recharge : pas de zone.
- Client identifié par email, sans carte : pas de zone.

### Test 4 — admin
Admin > Points de vente > un PV : la liste « Produits » ne contient aucune recharge.

### A savoir
- Chaque appui refait l'identification du client, donc relit le solde de la carte (ancien Fedow
  compris) : un appui peut prendre un peu de temps. Pendant la requête, tous les boutons de la
  popup sont désactivés.
- Le ticket à droite de l'écran n'affiche pas la recharge : elle n'existe que dans la popup.
- Un PV qui avait une tuile de recharge la perd au prochain enregistrement de son formulaire.
