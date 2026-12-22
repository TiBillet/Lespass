# Caisse : une page explique qu'un appareil n'a plus accès / POS: a page explains that a device lost access

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** aucune page : la page affichée dit elle-même quoi faire

## Resume / Summary
**Quoi / What :** quand un appareil révoqué ouvre un lieu, il affiche « Cet appareil n'a plus accès à ce lieu » et les étapes pour le relier à nouveau. Dans l'application Android, un bouton ramène à l'application.
/ A revoked device opening a place now shows "This device no longer has access to this place" and the steps to pair it again. In the Android app, a button leads back to the app.

**Pourquoi / Why :** le serveur répondait 401 sans texte. L'appareil affichait un écran blanc.
/ The server answered an empty 401, so the device showed a blank screen.

Le statut reste 401. La page est identique pour une clé absente, inconnue ou révoquée : elle ne dit pas pourquoi l'accès est refusé.
/ Still a 401. Same page for a missing, unknown or revoked key: the reason is not revealed.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `LaBoutikAuthBridgeView._refuser_l_appareil()`, appelée par les trois refus 401 |
| `laboutik/templates/laboutik/views/appareil_refuse.html` | Nouveau gabarit autonome, sans JavaScript |
| `tests/pytest/test_hardware_auth_bridge.py` | 2 tests : même page pour les trois refus, lien de retour dans l'app Android seulement |

i18n : 5 nouvelles chaînes traduisibles (msgid en français), workflow i18n à lancer par le mainteneur.

### Captures / Screenshots
![Appareil refusé](images/2026-12-22-caisse-appareil-refuse/01-appareil-refuse.jpg)

---

## Comment tester (a la main) / Manual test

### Test 1 — appareil révoqué
1. Relier un appareil Android à un lieu, vérifier que « Ouvrir » affiche la caisse, puis revenir à l'application.
2. Admin, menu « Terminaux » : action « Révoquer le terminal (coupe son accès) ».
3. Dans l'application, toucher « Ouvrir ». Attendu : la page de refus.
4. Toucher « Retour à l'application » : la liste des lieux s'affiche.

### Test 2 — non-régression
1. Un appareil non révoqué ouvre toujours la caisse.

### Tests automatiques
`tests/pytest/test_hardware_auth_bridge.py`
