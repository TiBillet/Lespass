# Application Scan 1.2.2 : plus de mode sombre, la caméra reste visible / Scan app 1.2.2: no more dark mode, the camera stays visible

**Date :** 2026-12-25
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/application-de-scan-telecharger-appairer-scanner

## Resume / Summary
**Quoi / What :** l'application Scan reste en mode clair, même si le téléphone est en mode sombre. L'application passe en version 1.2.2.
/ The Scan app stays in light mode, even on a phone set to dark mode. The app moves to version 1.2.2.

**Pourquoi / Why :** une personne a signalé un cadre de lecture tout noir (Galaxy S26 FE, Android 17, Scan 1.2.1). La caméra est affichée derrière la page. En mode sombre, Chromium peint un fond opaque derrière la page, et ce fond cache la caméra. Le défaut est reproduit dans Chromium. La 1.2.2 est vérifiée sur un téléphone.
/ A user reported a fully black scan frame. In dark mode, Chromium paints an opaque canvas that hides the camera shown behind the page. Reproduced in Chromium. Version 1.2.2 was checked on a phone.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `scan-app/scan-app/www/css/theme-tibillet.css` | Couleurs du mode sombre retirées, `color-scheme: only light` |
| `scan-app/scan-app/www/*.html` | Balise `color-scheme` : `light` |
| `scan-app/scan-app/config.xml` | Thème Android `Theme.AppCompat.Light.NoActionBar`, version 1.2.2 |
| `scan-app/scan-app/package.json`, `package-lock.json` | Version 1.2.2 |
| `www/img/tibillet-volutes-fond-nuit.svg` | Supprimé (fond du mode sombre) |
| `scan-app/design/` | Mêmes changements dans le thème source et les maquettes |
| `TECH_DOC/SESSIONS/SCAN_APP/` | Doc de design à jour |
| `tests/e2e/test_scan_app_mode_clair.py` | Nouveau : téléphone en sombre, la caméra reste visible |

### Captures / Screenshots
![Écran de scan sur un téléphone en mode sombre (image de la caméra simulée par un fond vert-gris)](images/2026-12-25-scan-mode-clair/01-ecran-de-scan-telephone-en-sombre.jpg)

### Documentation

La page de téléchargement de l'application de Scan donne la version 1.2.2 : nouveau QR code, nouveau nom de fichier et nouveau lien vers la release. Elle précise que l'application reste toujours en mode clair.
/ The Scan app download page now points to version 1.2.2 (QR code, file name, release link) and says the app always stays in light mode.

La page « Comment fonctionne l'application de Scan » est corrigée aussi : elle disait que l'application suit le mode clair ou sombre du téléphone. Aucun slug n'a changé.

---

## Comment tester (a la main) / Manual test

### Test 1 — le défaut, puis la correction
1. Mettre un téléphone Android en mode sombre.
2. Avec la 1.2.1, ouvrir l'écran de scan. Attendu : cadre noir.
3. Installer la 1.2.2 par-dessus. L'appairage doit être conservé.
4. Ouvrir l'écran de scan. Attendu : l'image de la caméra est visible, l'app est en clair.

### Test 2 — appairage
1. Téléphone en mode sombre, app pas encore appairée.
2. Toucher le bouton d'appairage. Attendu : l'image de la caméra est visible.

### Test 3 — téléphone en mode clair
1. Refaire le test 1 en mode clair. Attendu : rien ne change par rapport à la 1.2.1.

### Verifs automatiques
- `docker exec lespass_django poetry run pytest tests/e2e/test_scan_app_mode_clair.py -q`

### Publication
- Release : https://github.com/TiBillet/Lespass/releases/tag/scan-v1.2.2 (publiée le 2026-12-27).
- Partage Nextcloud du bouton de l'admin : vérifier en ligne qu'il sert `tibillet-scan-1.2.2.apk`.
