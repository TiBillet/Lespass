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
| 01 | V1.2 : sécurité, blocages, lisibilité, issues #534 #536 #537 #538 #539, hors ligne réparé | Codé et relu la nuit du 2026-12-08 (non commité) : pytest scan 113 verts, E2E `make e2e scan` 39 verts, testé dans Chrome via le banc ; APK 1.2.0 bêta signé, à tester sur téléphone | [REVIEW-2026-12-08.md](REVIEW-2026-12-08.md), [SPEC-V1.2.md](SPEC-V1.2.md), CHANGELOG `2026-12-08-scan-*` |
| 02 | D.A. de l'app (#532) : charte, thème `scan-app/design/css/theme-tibillet.css`, maquettes `scan-app/design/maquettes/` | Branchée dans l'app 1.2 (clair et sombre, repli Chromium < 84) | [DESIGN-V1.2.md](DESIGN-V1.2.md) |

## Plus tard (décidé, pas planifié)

- Migrer l'app vers l'API v2 et retirer l'API v1 (`/api/events`).
- Retirer `qrcode_data` de la liste et de la recherche quand plus aucune app < 1.2 ne tourne.
- #531 (hors ligne complet, au-delà de la réparation), #524 (PWA), #532 (design), #521 (websocket).
- Image Docker de build figée (sommes, versions), mise à jour des plugins Cordova.
