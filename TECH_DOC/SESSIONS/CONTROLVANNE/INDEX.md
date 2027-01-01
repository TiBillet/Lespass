# CONTROLVANNE — Hub du chantier

App tireuse à bière connectée (paiement NFC via fedow_core local).
Importée par Mike depuis sa branche `controlvanne-merge` (version nettoyée,
chantiers de review appliqués), câblée dans Lespass le 2026-07-06.

## Documents

| Doc | Contenu | Statut |
|---|---|---|
| [CHANTIER-01-cablage-lespass.md](./CHANTIER-01-cablage-lespass.md) | Câblage complet : settings, urls, asgi/WS, migrations, tests, appairage TI, admin | ✅ FAIT 2026-07-06 (+ écarts documentés dans `A TESTER et DOCUMENTER/controlvanne-cablage.md`) |
| [CHANTIER-02-websockets-prod-supervisord.md](./CHANTIER-02-websockets-prod-supervisord.md) | WebSockets en prod : supervisord mono-conteneur (gunicorn+daphne+celery), nginx /ws/, fix AppRegistryNotReady, flush.sh conscient | ✅ FAIT 2026-07-06 (recette pre-prod restante) |
| [REVIEW-2026-07-06-tour-critique.md](./REVIEW-2026-07-06-tour-critique.md) | Tour critique complet (3 reviewers : monétaire, stock/signaux, vues/JS) : **3 Critical confirmés** (double facturation concurrente, pas de reconnexion WS kiosk, 500 carte sans wallet V2), 4 Important, 8 Minor → CHANTIER-03 | 2026-07-06 |
| [CHANTIER-03-fixes-review.md](./CHANTIER-03-fixes-review.md) | Fixes TDD des findings : C1+I1 (verrou session + atomic, test de concurrence 2 threads), C2 (reconnexion WS backoff + bandeau), C3 (refus propre), I2/I3/I4. Minor en dette | ✅ FAIT 2026-07-06 |
| [DEBUG-2026-07-12-issue-446.md](./DEBUG-2026-07-12-issue-446.md) | Issue #446 (régie, Starsky) : carte de maintenance impossible à créer. `raw_id_fields` → `autocomplete_fields` + **fuite cross-tenant** sur le queryset du champ `carte` | ✅ FAIT 2026-07-12 |
| `controlvanne/Synthese_merge_vs_chantiers.md` | Synthèse du merge de Mike : 6 chantiers de review vs 11 étapes, divergences, PRs déférées | Référence |
| [CHANTIER-04-appairage-unifie.md](./CHANTIER-04-appairage-unifie.md) | **Appairage unifié** : `TireuseBec.pairing_device` → `TireuseBec.terminal`, la tireuse gagne un `TermUser` + un `Terminal` → **elle devient révocable**. PIN expirable. `PairingDevice` devient jetable. **Faille de throttle corrigée** (`NUM_PROXIES`). Tutos et script du Pi corrigés | ✅ **FAIT 2026-07-14** — ⚠️ tireuses à ré-appairer |
| [CHANTIER-05-fiabilite-client-pi.md](./CHANTIER-05-fiabilite-client-pi.md) | **Coupure de la vanne et fiabilité du client Pi** : retour du salon en 4G. Tirage gratuit possible via `card_removed` à 0 ml, calibration non appliquée par le Pi, plafond contrôlé 1×/s, plantages hors `try`, pas de `requests.Session`. Plan : mesurer, harnais de tests, correctifs courts. Message d'envoi : [MESSAGE-2026-11-19-mike.md](./MESSAGE-2026-11-19-mike.md) | EN COURS 2026-11-19 — reste D3 (Mike) et doc utilisateur |
| `CHANGELOG/2026-11-12-tireuse-ecrans-responsive.md`, `CHANGELOG/2026-11-20-tireuse-un-debitmetre-par-tireuse.md` | Écrans responsive (unité `--tireuse-u`) ; débitmètre rangé sur la tireuse (migrations 0002/0003, modèle `Debimetre` supprimé) | ✅ FAIT (hors fiche) |
| [CHANTIER-06-nouvelle-ux-ecran.md](./CHANTIER-06-nouvelle-ux-ecran.md) | **Nouvelle UX de l'écran** (maquette Brann-E v2) : liste de prix 25/50/1 L, boîte Départ / Servi / Reste, étapes allumées selon l'état (sans animation), « Santé » fusionné avec le bilan au retrait de la carte, verre retiré. Pas de détection « manette relevée ». Responsive 800×480 → 1920×1080 | ✅ COMMITÉ 2026-12-08 (`464b0074`) |
| [CHANTIER-07-latence-ecran-et-lecteur-nfc.md](./CHANTIER-07-latence-ecran-et-lecteur-nfc.md) | **Lenteur de l'écran, lecteur NFC, coupure de la vanne** : outils de mesure (journaux Pi et serveur, sonde, OpenObserve), chaîne Pi→écran mesurée rapide (~150-200 ms), WebSocket coupé toutes les ~17 min (ouvert), Pi en Wi-Fi. RC522 : **une lecture sur deux à cause du protocole**, corrigée par la double lecture. Grâce de 3 s remplacée par **3 tours sans lecture (~0,6 s)**, relecture de la carte avant ouverture. Double boucle écartée (avis Fable) | EN COURS 2026-12-08 — étapes 3 et 6 sur le Pi |
| [CHANTIER-08-boucle-locale-et-fil-reseau.md](./CHANTIER-08-boucle-locale-et-fil-reseau.md) | **Boucle locale + fil réseau** sur le Pi : la boucle lit la carte et pilote la vanne sans jamais attendre l'envoi des événements ; un envoyeur (fil à part, une file ordonnée) les envoie au serveur. `authorize` attend que la file soit vide (ordre = facture juste). Motivé par un appel bloqué 10,5 s (CHANTIER-07 §11). Aucun changement serveur | ✅ CODÉ 2026-12-08 (non commité) |
| [CHANTIER-09-carte-gerant-et-etalonnage.md](./CHANTIER-09-carte-gerant-et-etalonnage.md) | **État de la tireuse, carte gérant et étalonnage en une tirée** : sélecteur En service / Rinçage / Maintenance à la place d'`enabled`. Carte gérant (`ResponsableCaisse.edit_mode`) : offert en service, rinçage non compté, refusée en maintenance. `CarteMaintenance`, calibration par séries et 3 entrées de menu supprimées. Contrôles et étalonnage (25/33/50 cl → tirée → « − volume + ») sur `/controlvanne/kiosk/` (page admin). Pi : fermeture de la vanne après 5 min sans débit | CODÉ 2026-12-14, NON commité (migration 0005 appliquée en dev) |
| [CHANTIER-10-articles-pour-tireuses-et-categories.md](./CHANTIER-10-articles-pour-tireuses-et-categories.md) | **Articles pour tireuses connectées** : catégorie obligatoire, TVA et prix d'achat sur la fiche, page rangée dans le module Caisse, TVA reprise de la catégorie quand elle est vide | CODÉ 2027-01-01, NON commité |

## Écarts au plan (découverts au câblage)

- Migration `0004` générée (`reservoir_illimite` hors migrations du merge).
- `SaleOrigin.TIREUSE` porté (BaseBillet 0226) — requis par `billing.py`.
- Fix `TermUserManager` (filtre `client_source`) — terminaux invisibles sinon.
- Menu « Terminaux hardware » → changelist PairingDevice (décision mainteneur) ;
  `terminal_role` exposé dans le form PairingDevice (LB/KI, TI auto-créé).

## Actions au merge de main-fedow-import (ne pas oublier)

- **Repointer la branche par défaut du client Pi** vers la branche stable :
  `controlvanne/Pi/install_pi.sh` (`DEFAULT_BRANCH`) et les URLs
  wget des deux README (`controlvanne/README.md` ×2, `controlvanne/Pi/README.md`).
  Actuellement : `main`. La branche n'est plus écrite dans le `.env`
  (2026-12-08) : c'est celle du clone qui est suivie.

## Reste à faire (par priorité)

1. ~~**CHANTIER-02 — WebSocket prod**~~ ✅ **FAIT 2026-07-06** : supervisord
   mono-conteneur (gunicorn 8002 + daphne 7999 + celery), `location /ws/`
   dans `nginx_prod/lespass_prod.conf`, service celery retiré du compose
   pre-prod, fix `AppRegistryNotReady` dans asgi.py. Recette pre-prod à
   faire après rebuild : `A TESTER et DOCUMENTER/supervisor-websockets-prod.md`.
2. **PRs déférées de Mike** (cf. Synthese, section « PRs déférées ») :
   PR 2 balance estimée JS kiosk, PR 3 URL http:// Pi LAN en DEBUG,
   PR 4 AUTH_KIOSK complet (TermUser + django.login), simplification calibration.
3. **Tests E2E controlvanne** à porter depuis lespass-main
   (`test_controlvanne_admin.py`, `test_controlvanne_kiosk.py`).
4. ~~Smokes Chrome~~ ✅ faits en session (2026-07-06) : appairage LB/TI bout en
   bout, kiosk, WS, tirage complet avec facturation vérifiée en base.

## Specs Atomic

- « Spec — Integration controlvanne dans Lespass » (WebSocket, facturation fedow_core)
- « Spec — Phase 6 : Client Pi controlvanne » (appairage PIN, kiosk Chromium)
- « Spec — Simulateur Pi3 » (panneau debug `DEMO=1`)
