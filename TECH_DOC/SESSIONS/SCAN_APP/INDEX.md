# SCAN_APP — dossier de suivi de l'application mobile Scan

Point d'entrée pour tout agent qui travaille sur l'application de scan des billets
(Cordova, Android) et sur son API serveur.

- **Code de l'app :** `scan-app/` (importé depuis l'ancien dépôt TiBillet/Scan, archivé,
  avec tout son historique git). Code web dans `scan-app/scan-app/www/`.
- **API serveur :** `BaseBillet/views_scan.py` (routes `/scan/*`), permission `HasScanApi`
  dans `BaseBillet/permissions.py`, modèles `ScanApp`, `ScannerAPIKey`, `Ticket`.
- **Admin :** page « Application de Scan » (`Administration/admin_tenant.py`, `ScanAppAdmin`),
  bouton de téléchargement dans `Administration/templates/admin/scanapp/list_before.html`.
- **Banc de test navigateur :** `scan-app/banc/` (simulation Cordova, relais vers le Lespass de dev) et `make e2e scan`.
- **Build et release :** `scan-app/README.md`, section « Publier une release ». Clé de
  signature hors dépôt (dossier interne des secrets, `Secrets/Scan-apk/`). Releases sur
  TiBillet/Lespass avec des tags `scan-vX.Y.Z`.
- **Doc utilisateur :** notes.liiib.re, « Application de Scan - Télécharger/Appairer/Scanner »
  et « Scanner les billets dans l'administration ».
- **Issues :** projet GitHub TiBillet n° 12, domaine « Scan App ».

## Chantiers

| # | Chantier | Statut | Docs |
|---|---|---|---|
| — | Recherche lente (#517) : clé privée chargée une fois par requête, recherche après la frappe | Livré en 1.1.2 (2026-12-07) | `CHANGELOG/2026-12-07-scan-recherche-lente.md` |
| 01 | V1.2 : sécurité, blocages, lisibilité, issues #534 #536 #537 #538 #539, hors ligne réparé | Commité (cc11bf06, branche `scan-app`, pas encore fusionnée dans PreProd ni main). pytest scan 113 verts, E2E `make e2e scan` 39 verts, testé dans Chrome via le banc. Pré-release `scan-v1.2.0-beta.1` publiée le 2026-12-08, à tester sur téléphone. Reste : fusion et déploiement du serveur, tests sur téléphone et Sunmi, traduction d'une chaîne de l'admin, puis passage en stable (release `scan-v1.2.0`, lien de `list_before.html`, QR et liens de la doc Docs) | [REVIEW-2026-12-08.md](REVIEW-2026-12-08.md), [SPEC-V1.2.md](SPEC-V1.2.md), CHANGELOG `2026-12-08-scan-*` |
| 02 | D.A. de l'app (#532) : charte, thème `scan-app/design/css/theme-tibillet.css`, maquettes `scan-app/design/maquettes/` | Branchée dans l'app 1.2 (mode clair seulement depuis la 1.2.2, repli Chromium < 84) | [DESIGN-V1.2.md](DESIGN-V1.2.md) |

## Prochains chantiers (décidés, pas planifiés)

Détail, analyse et ordre recommandé : [PROCHAINS-CHANTIERS.md](PROCHAINS-CHANTIERS.md).
À commencer seulement après la fusion, le déploiement et le passage en stable de la V1.2.

| # | Chantier | Coût | Valeur |
|---|---|---|---|
| 02 | Hors ligne complet (#531) : état des billets téléchargé pour refuser sans réseau | moyen | forte |
| 03 | PWA (#524) : app sans APK, iPhone | lourd | stratégique (choix de cap) |
| 04 | Websocket des billets scannés (#521) | lourd | faible (le compteur #538 couvre le besoin) |
| — | Migration vers l'API v2 et retrait de la v1 ; retrait de `qrcode_data` ; image Docker de build figée | — | — |
