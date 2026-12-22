# Check carte : les appuis de recharge ne passent plus par le réseau / Card check: top-up taps no longer use the network

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** Aucune page : le geste du caissier et l'écran ne changent pas

## Resume / Summary
**Quoi / What :** dans le check carte, les boutons « +1 », « +5 », « +10 » et « Effacer » répondent tout de suite, même avec un réseau lent. / In the card check, the "+1", "+5", "+10" and "Clear" buttons answer at once, even on a slow network.

**Pourquoi / Why :** chaque appui faisait un appel au serveur, et un appui fait pendant cet appel était ignoré. Trois appuis rapides sur « +5 » pouvaient donner 5 € au lieu de 15 €. Le navigateur additionne maintenant pour l'affichage. Le serveur recalcule toujours le montant à l'appui sur « Recharger ». / Each tap called the server, and a tap made during that call was dropped. The browser now sums for display; the server still computes the amount on "Top up".

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/templates/laboutik/partial/hx_card_recharge.html` | Cumul dans `#card-recharge-cumul-form`, mis à jour en JS |
| `laboutik/views.py` | `prix_centimes` par tarif, `ajouts_apres_cet_appui` supprimé |
| `tests/pytest/test_retour_carte_recharge.py` | Deux tests adaptés au formulaire |
| `tests/e2e/test_check_carte_recharge_cumul.py` | Nouveau : appuis rapides sans appel réseau |
| `tests/e2e/test_caisse_carte_rapatriee_depuis_fedow.py` | Plus d'attente entre deux « +5 » |

### Captures / Screenshots
![Check carte : trois appuis sur « +5 », le bouton affiche 15 €](images/2026-12-22-recharge-check-carte-cumul-js/01-cumul-15-euros.jpg)

---

## Comment tester (a la main) / Manual test
### Test 1 — appuis rapides
1. Ouvrir la caisse avec un responsable en mode recharge, toucher « Check carte », scanner une carte.
2. Choisir la monnaie locale, puis appuyer trois fois très vite sur « +5 ».
3. Le bouton affiche « Recharger · 15,00 € ». L'onglet Réseau du navigateur ne montre aucun appel à `recharge_carte` pendant ces appuis.

### Test 2 — effacer et annuler
1. « Effacer » : le cumul revient à 0, « Recharger » est grisé, « Effacer » disparaît.
2. Appuyer sur « +5 », puis « Recharger » : la confirmation affiche 5 €.
3. « Annuler » : le cumul de 5 € est toujours là, et « +5 » le fait passer à 10 €.

### Test 3 — monnaie cadeau
1. Choisir la monnaie cadeau et appuyer sur un montant : le cumul s'affiche sans symbole €.

### Verifs DB / Playwright
- `make e2e ARGS="tests/e2e/test_check_carte_recharge_cumul.py"`
