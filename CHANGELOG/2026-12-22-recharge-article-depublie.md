# Recharger une carte même si l'article de recharge est dépublié / Top up a card even when the top-up product is unpublished

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** Aucune page mise à jour

## Résumé / Summary

**Quoi / What :** à la caisse, dépublier un article de recharge ne cache plus la recharge au check carte. Pour retirer une recharge, on désactive ou on archive sa monnaie. / At the register, unpublishing a top-up product no longer hides the top-up in the card check. To remove a top-up, disable or archive its currency.

**Pourquoi / Why :** la zone de recharge disparaissait sans message, alors que la monnaie était active et le responsable en mode recharge. / The top-up zone vanished without any message, although the currency was active and the manager was in top-up mode.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `_produits_de_recharge_du_lieu()` ne filtre plus sur `publish` |
| `tests/pytest/test_retour_carte_recharge.py` | Recharge dépubliée affichée et créditée ; monnaie désactivée cachée |

---

## Comment tester (à la main) / Manual test

1. Dans l'admin, dépublier l'article « Recharge … » d'une monnaie active.
2. Ouvrir la caisse avec un responsable en « Mode recharge », puis scanner une carte : la monnaie est proposée.
3. Recharger 5 € en espèces : la carte est créditée.
4. Désactiver la monnaie, puis scanner de nouveau : elle n'est plus proposée.
