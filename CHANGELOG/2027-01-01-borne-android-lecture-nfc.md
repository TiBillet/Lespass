# La borne Android lit de nouveau les cartes / The Android kiosk reads cards again

**Date :** 2027-01-01
**Migration :** Non
**Documentation :** Aucune page : correction d'un bug, l'usage ne change pas.

## Resume / Summary
**Quoi / What :** sur une borne Android ou Sunmi, poser une carte TiBillet ouvre de nouveau l'écran de recharge. / On an Android or Sunmi kiosk, tapping a TiBillet card opens the top-up screen again.
**Pourquoi / Why :** la borne appelait un plugin NFC absent de l'application LaBoutik actuelle. Elle utilise maintenant le même plugin que la caisse. / The kiosk called an NFC plugin the current app does not ship. It now uses the same plugin as the POS.

Aucun nouvel APK n'est nécessaire : le script est servi par le serveur. `collectstatic` est obligatoire au déploiement.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `kiosk/static/kiosk/js/nfc.js` | Lecture avec `nfcPlugin` ; une carte refusée relance l'écoute |
| `tests/e2e/test_kiosk_nfc_android.py` | La borne lit une carte avec une imitation du plugin Android |

---

## Comment tester (a la main) / Manual test
### Test 1 — une borne Android réelle
1. Appairer un téléphone ou un Sunmi avec le type **Borne**, et lui associer un TPE.
2. Poser une carte TiBillet : l'écran du solde s'affiche.
3. Revenir à l'accueil et poser une autre carte : elle est lue aussi.

### Test 2 — la modale Admin
1. Toucher **Admin**, lancer la lecture, puis fermer la fenêtre sans poser de carte.
2. Poser une carte client : elle est lue par l'écran d'accueil.

### Test automatique
`docker exec lespass_django poetry run pytest tests/e2e/test_kiosk_nfc_android.py`
