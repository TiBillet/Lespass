# App Android LaBoutik : écrans refaits, en français simple / LaBoutik Android app: new screens in plain French

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** à mettre à jour à la publication de l'APK (l'application publiée n'a pas encore ces écrans)

## Resume / Summary
**Quoi / What :** les écrans de l'app Android LaBoutik (appairage, liste des lieux, NFC et réseau, suppression) reprennent l'apparence de l'app Scan, en français simple. L'adresse du serveur est repliée dans « Réglages avancés », avec la consigne « Ne changez cette adresse que si vous hébergez TiBillet vous-même. ». Avant de supprimer un lieu, l'app dit ce qui va se passer. Chaque message d'erreur dit quoi faire.
/ The LaBoutik Android app screens now look like the Scan app, in plain French. The server address is folded into advanced settings, for self-hosters only. Removing a place explains the consequences first. Every error message says what to do.

**Pourquoi / Why :** plusieurs défauts corrigés / several defects fixed:
- L'adresse du serveur n'était enregistrée que par la touche Entrée du clavier. Sinon elle était perdue, et le code PIN partait vers l'ancien serveur. / The server address was only saved by the Enter key.
- Une adresse sans `https://` était enregistrée alors qu'elle ne pouvait pas marcher. / An address without `https://` was saved although it could not work.
- Deux lieux avec le même nom d'appareil : en supprimer un supprimait les deux, et « ouvrir » ouvrait toujours le premier. / Two places sharing a device name: removing one removed both, opening always opened the first.
- La pastille d'état était verte avec le NFC éteint, si le réseau marchait. / The status dot was green with NFC off if the network worked.
- Après avoir allumé le NFC, il fallait relancer l'app. Il y a maintenant un bouton « Vérifier à nouveau ». / A "check again" button replaces restarting the app.
- Si le fichier de réglages était abîmé, l'app affichait une liste vide. Ajouter un lieu effaçait alors les autres. / A damaged settings file showed an empty list.

### Fichiers modifies / Modified files
Dans / In `laboutik_client_android_v2/mobile-app/www/` :

| Fichier / File | Changement / Change |
|---|---|
| `../config.xml` | Version 2.1.0 |
| `index.html` | Formulaires d'appairage, fenêtre de confirmation de suppression |
| `assets/css/ecrans.css` | Nouveau : couleurs, blocs, champs et boutons de l'app Scan |
| `assets/css/index.css` | Styles des anciens écrans retirés |
| `assets/js/index.js` | Écoute `submit` (bouton et touche Entrée) au lieu de `keydown`, écran d'erreur si les réglages sont illisibles |
| `assets/js/modules/utils.js` | `normalizeServerUrl()`, `saveServerUrl()`, `pairDevice()`, `pairingErrorMessage()` ; lieux désignés par leur position ; le serveur est testé avant d'ouvrir un lieu |
| `assets/js/modules/renderHtml.js` | Une fonction par écran : périphériques, liste, erreur de réglages |
| `assets/css/fonts/`, `assets/images/` | Police Unbounded, licences, volutes (copiées de l'app Scan) |

### Captures / Screenshots
![Écran d'appairage](images/2026-12-22-android-ecran-appairage/01-code-pin.jpg)
![Réglages avancés ouverts](images/2026-12-22-android-ecran-appairage/02-reglages-avances.jpg)
![Liste des lieux](images/2026-12-22-android-ecran-appairage/03-liste-des-lieux.jpg)
![Confirmation de suppression](images/2026-12-22-android-ecran-appairage/04-suppression.jpg)
![NFC éteint](images/2026-12-22-android-ecran-appairage/05-nfc-eteint.jpg)

---

## Comment tester (a la main) / Manual test

### Test 1 — appairage
1. Admin du lieu, menu « Terminaux » : créer un terminal, noter le code PIN.
2. Dans l'app : « Ajouter un lieu », taper le code, toucher « Valider ».
3. Attendu : l'écran se ferme et le lieu est dans la liste. Refaire avec la touche Entrée du clavier.

### Test 2 — adresse du serveur
1. « Ajouter un lieu », ouvrir « Réglages avancés », taper une adresse sans `https://`.
2. Toucher « Enregistrer l'adresse ». Attendu : « Adresse enregistrée. », avec `https://` ajouté.
3. Fermer puis relancer l'app : l'adresse est conservée.
4. Changer l'adresse puis toucher « Retour » : à la réouverture, l'ancienne adresse est là.
5. Changer l'adresse sans l'enregistrer, puis valider un code PIN : l'adresse est enregistrée et le code part vers ce serveur.

### Test 3 — erreurs
1. Code de moins de 6 chiffres, code faux, réseau coupé, adresse inconnue : un message en français s'affiche sous le champ.

### Test 4 — clavier virtuel
1. Sur un petit écran (Sunmi), clavier ouvert : l'écran défile et le bouton reste atteignable.

### Test 5 — liste des lieux et suppression
1. Relier l'appareil à deux lieux, avec le même nom de terminal. « Ouvrir » ouvre le bon lieu.
2. « Supprimer » sur le deuxième : la fenêtre montre son nom et son adresse. « Non, garder ce lieu » ne change rien.
3. « Oui, supprimer de cet appareil » : seul ce lieu disparaît. Relancer l'app : il n'est pas revenu.
4. Couper internet, toucher « Ouvrir » : « Le lieu ne répond pas. » s'affiche et on reste dans l'app.

### Test 6 — NFC et réseau
1. NFC éteint, lancer l'app : « Le NFC est éteint », pastille rouge.
2. « Ouvrir les réglages NFC », allumer le NFC, revenir, toucher « Vérifier à nouveau » : la liste des lieux s'affiche.
3. Mode avion : « Pas de connexion internet ». « Lancer quand même » ouvre la liste.
