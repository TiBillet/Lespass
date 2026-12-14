# FEDOW_IMPORT — Hub du chantier

> **⏩ 2026-12-13 — La suite est dans `../BASCULE_V2/`.** Le mainteneur a décidé de migrer les
> anciens lieux vers le moteur V2 (monnaies locales et cadeau avec tout l'historique, caisse LaBoutik V1
> avec toutes ses ventes). La règle « aucune migration » de S6 ne vaut plus pour ces lieux. Voir
> `../BASCULE_V2/00-DECISION.md`. Attention : ce HANDOFF dit le bug B1 corrigé, c'est faux pour
> `verify_transactions` (voir `../BASCULE_V2/SPEC.md` §2).

**Scénario acté (2026-06-10) : S6 — hybride additif.** Aucune fusion, aucune
migration. Fedow standalone reste en place pour les 500 lieux existants et
pour le FED. La caisse laboutik V2 + `fedow_core` sont copiées de lespass-main
(branche `new_pairing_and_nfc`) : monnaies locales des nouveaux tenants en DB
locale, tokens legacy acceptés au POS via l'API Fedow (signature user, sans
handshake). Feuille de route : **[ROADMAP.md](./ROADMAP.md)** (8-10 sessions).
La fusion complète (S4, strangler fig) reste documentée comme option future.

## Documents

| Doc | Contenu | Statut |
|---|---|---|
| [HANDOFF.md](./HANDOFF.md) | **Point d'entrée pour reprendre le chantier** : état, prochain lot, prompt de démarrage. **Maj 2026-06-20 : C-A FAIT + admin + révision conception (handshake auto)** | 2026-06-20 |
| [ROADMAP.md](./ROADMAP.md) | **Feuille de route S6** : C-A → C-B → C-C → C-D. **Maj 2026-06-20 : C-A ✅ + C-B ✅ (G1/G8 caducs), prochain = C-C (interop FED), + dette admin ([doc 12](./12-dette-admin-modulaire.md))** | 2026-06-20 |
| [TESTS-STRATEGIE.md](./TESTS-STRATEGIE.md) | Stratégie de tests : non-régression (735 tests), invariant de conservation de la monnaie, concurrence/stress, mocks à payloads réels, intégration Fedow docker, fixture « pont » | 2026-06-10 |
| [SPEC.md](./SPEC.md) | Spec S5 d'origine (D1-D6) — D3-D6 toujours valables, découpage remplacé par ROADMAP | 2026-06-10 — révisée |
| [01-recherche-etat-des-lieux.md](./01-recherche-etat-des-lieux.md) | Recherche initiale : cartographie des deux moteurs, points durs, questions ouvertes | 2026-06-10 — terminé |
| [02-audit-profond.md](./02-audit-profond.md) | Audit multi-agents (42 agents) : 9 bloquants, verdict + plan révisé | 2026-06-10 — gap+portage (17) relancés → [doc 10](./10-contre-expertises-relance-s6.md) ; 6 migration-données encore ⏳ |
| [02b-audit-findings-detail.md](./02b-audit-findings-detail.md) | Annexe générée : détail des 68 findings avec verdicts | 2026-06-10 |
| [03-scenarios-coexistence.md](./03-scenarios-coexistence.md) | Comparaison S1 (population) / S2 (zéro migration) / S3 (split par asset, FED legacy) | 2026-06-10 — dépassé par S4 |
| [04-scenario-S4-strangler.md](./04-scenario-S4-strangler.md) | S4 : import de Fedow tel quel + bascule DNS + désamorçage progressif (strangler fig). Verdict : S4 > S3 > S2 > S1 | 2026-06-10 — arbitrage en attente |
| [05-scenario-S5-laboutik-sur-fedow-distant.md](./05-scenario-S5-laboutik-sur-fedow-distant.md) | S5 : aucune fusion — Fedow reste en place, LaBoutik V2 (intégré) s'y branche en HTTP via FedowAPI. Composable avec S4 (phase produit → phase infra) | 2026-06-10 — **ACTÉ** |
| [06-revue-laboutik-new-pairing-estimation.md](./06-revue-laboutik-new-pairing-estimation.md) | Revue complète branche `new_pairing_and_nfc` (appairage PIN, NFC, 2 clients matériels) + estimation S5 : **15-22 sessions** | 2026-06-10 |
| [07-variante-additive.md](./07-variante-additive.md) | Variante additive (renommée **S6**) : fedow_core local conservé (copier-coller), interop legacy EN AJOUT | 2026-06-10 — creusée en doc 08 |
| [08-s6-creusage-profond.md](./08-s6-creusage-profond.md) | Creusage S6 : débit legacy sans handshake CONFIRMÉ, pont cartes à construire, 4 parades obligatoires, périmètre phase 1 (cartes liées). **8-10 sessions** | 2026-06-10 — arbitrage en attente |
| [09-philosophie-v2-vs-s6.md](./09-philosophie-v2-vs-s6.md) | La V2 a choisi S2-présent + S1-différé (réseau scindé, migration repoussée). S6 = V2 moins une décision. **C-A + C-B = tronc commun**, embranchement au C-C. **→ Tranché 2026-06-20 : voie S6 réseau unique (V2-pure écartée)** | 2026-06-10 / 06-20 |
| [10-contre-expertises-relance-s6.md](./10-contre-expertises-relance-s6.md) | Relance des 17 contre-expertises ⏳ (gap+portage) recadrées S6 : 0 réfuté, **3 vrais bugs résiduels** (G1/G6/G8), **P4 retourné** (ne PAS porter Client.FED), G10 déjà résolu. Net actionnable par lot C-A/C-B/C-D | 2026-06-20 |
| [11-spec-cc-segment-legacy.md](./11-spec-cc-segment-legacy.md) | **Spec C-C** : le FED legacy = **cran de cascade TRANSPARENT** (pas un bouton), lu en **temps réel (sans cache)**, **appel Fedow à chaque paiement carte même en V2**, débité **à la validation** (FED partiel naturel). Pont carte safe + handshake place. **Aucune modif JS** | 2026-06-20 |
| [14-spec-tests-federation-inter-lieux.md](./14-spec-tests-federation-inter-lieux.md) | **Spec tests** : fédération d'assets entre deux lieux avec le vrai Fedow. A = portage du test Playwright `fedow_core` supprimé ; B = invitation/acceptation legacy `AssetFedowPublic` (jamais testée) ; C = adhésion récompensée chez lespass → QR créé et payé chez festival → ventilation → remise en banque | 2026-10-06 |
| [15-spec-verrou-moteur-legacy.md](./15-spec-verrou-moteur-legacy.md) | **Spec verrou de moteur** : `Client.moteur_monnaie` (legacy / v2). Lieux existants → legacy, nouveaux → v2. Ferme modules V2, admin `fedow_core` et invitations V2 aux lieux legacy ; section « Monnaies » qui suit le moteur (« Assets legacy ») ; deux migrations (`Customers 0006`, `BaseBillet 0227` : lieux avec un module V2 actif → v2) ; cases du chantier R (`compter_avant`). **Sessions 15-1 à 15-3 prouvées, 15-4 (documents) faite** | 2026-10-06 |
| [../SKINS/CHANTIER-10-V2-BOUTONS-QRCODE-MON-ESPACE.md](../SKINS/CHANTIER-10-V2-BOUTONS-QRCODE-MON-ESPACE.md) | **Spec 10 (hub SKINS)** : remettre les boutons de paiement QR code dans « Mon espace » du skin V2 ; défauts D1-D4 corrigés au passage (D3 = prérequis de la spec 14). Deuxième spec du chantier 15 · 10 · 14 | 2026-10-06 |
| [CHANTIER-15-10-14-SUIVI.md](./CHANTIER-15-10-14-SUIVI.md) | **Suivi du chantier intermédiaire 15 · 10 · 14** (avant la reprise des ventes 05-R) : règles des ouvriers, méthode, sessions (15-1 à 14-2) avec preuves rouge / vert / mutations, constats de relecture, décisions Q1-Q9, journal, état des suites. Briefs des ouvriers dans [`briefs/`](./briefs/) | 2026-10-06 |
| [12-dette-admin-modulaire.md](./12-dette-admin-modulaire.md) | **Dette C-A** : admin rendu fonctionnel mais `admin_tenant.py` reste monolithique (180 Ko). Cadre le lot de modularisation : porter/retirer booking/controlvanne/cards, aligner TermUser, **retirer `_safe_rev`** (tolérance provisoire), vider le monolithe modèle par modèle | 2026-06-20 |

## Branche de travail

`main-fedow-import` (Lespass V1, ce repo).

## Repères

- **Fedow standalone** : `/home/jonas/TiBillet/dev/Fedow` (branche `main`)
- **Prototype V2** : `/home/jonas/TiBillet/dev/lespass-main` (branche `V2`) — contient
  un `fedow_core` réécrit (modèles + services) dont les décisions sont réutilisables.
