# SUIVI — Journal du chantier BASCULE_V2

Le SUIVI est la mémoire durable du chantier. On le met à jour à chaque étape.

## État

| Étape | Statut |
|---|---|
| Recherche (9 explorations + 2 contre-expertises Fable) | faite le 2026-12-13, lecture seule |
| Décisions du mainteneur | actées le 2026-12-13 ([00-DECISION.md](./00-DECISION.md)) |
| SPEC | brouillon, à relire par le mainteneur |
| Relecture Fable de la SPEC | à faire après la relecture du mainteneur |
| Fiche 01 — paiement QR en V2 | à écrire en premier (prioritaire) |

## Questions ouvertes

| # | Question | Statut |
|---|---|---|
| Q-01 | Lever le refus D1 des cartes d'un lieu legacy au scan d'un lieu V2 (SPEC §6) ? | proposé, à confirmer |

## Journal

### 2026-12-13 — Ouverture

- Inventaire de l'existant : aucun chantier ouvert sur la migration des données. Le sujet était
  « hors périmètre » dans `../FEDOW_IMPORT/15-spec-verrou-moteur-legacy.md` §10 et
  `../FEDOW_IMPORT/ROADMAP.md` §8.
- 9 explorations en lecture seule (`recherche/01` à `09`), puis 2 contre-expertises Fable
  (`recherche/10`, `11`).
- Erreurs relevées dans les documents existants :
  - `../FEDOW_IMPORT/HANDOFF.md` dit le bug B1 corrigé : faux pour `verify_transactions`.
  - L'audit de juin (B7) parlait de deux instances `.coop` / `.re` : faux, une seule instance.
  - L'audit B4 avait raté l'écart sur la recharge (REF) entre les deux moteurs.
- Points des rapports de recherche écartés par le mainteneur (sur-ingénierie ou décision contraire) :
  voir [00-DECISION.md](./00-DECISION.md) §4. **Les rapports de `recherche/` sont des sorties de modèle :
  quand ils contredisent 00-DECISION ou la SPEC, ce sont ces deux documents qui font foi.**
