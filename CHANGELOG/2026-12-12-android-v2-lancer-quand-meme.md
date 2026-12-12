# App Android V2 : bouton « Lancer quand même » / Android V2 app: "Launch anyway" button

**Date :** 2026-12-12
**Migration :** Non

## Resume / Summary
**Quoi / What :** l'écran des périphériques de l'app Android LaBoutik V2 (NFC absent, NFC désactivé,
pas de réseau) propose un bouton « Lancer quand même ». Il ouvre la liste des lieux malgré l'alerte.
L'écran « NFC désactivé » s'affiche enfin : le plugin renvoie `disable`, le code attendait `disabled`.
Le bloc NFC ne s'ajoute plus quand seul le réseau manque.
/ The devices screen of the LaBoutik V2 Android app gets a "Launch anyway" button that opens the
places list despite the warning. The "NFC disabled" screen now shows (plugin returns `disable`).
The NFC block is no longer added when only the network is missing.

**Pourquoi / Why :** le NFC n'est plus indispensable (une caisse peut s'ouvrir sans carte). Un
appareil sans NFC restait bloqué sur « No NFC on this device » avec un seul bouton « Exit app ».
/ NFC is no longer mandatory; a device without NFC was stuck with only an "Exit app" button.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik_client_android_v2/mobile-app/www/assets/js/modules/renderHtml.js` | Bouton « Lancer quand même » + `launchAnyway()`, valeur `disable`, balises du bloc NFC refermées |
| `laboutik_client_android_v2/mobile-app/www/assets/css/index.css` | Style `.bt-launch-anyway` |

---

## Comment tester (a la main) / Manual test

### Test 1 — appareil sans NFC
1. Installer l'APK sur un appareil sans NFC (ou un émulateur).
2. Attendu : « No NFC on this device », « Exit app » et « Lancer quand même ».
3. Toucher « Lancer quand même » : la liste des lieux et « Add place » s'affichent.
4. Ajouter un lieu par pin-code : on reste sur la liste (le choix tient jusqu'à la fermeture de l'app).

### Test 2 — NFC désactivé
1. Couper le NFC dans les réglages Android, lancer l'app.
2. Attendu : « NFC disabled », « Settings NFC » et « Lancer quand même ».

### Test 3 — tout va bien
1. NFC actif et réseau présent : la liste des lieux s'affiche directement, sans bouton.
