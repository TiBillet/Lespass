# VERIFICATION — Comment on prouve que la migration est juste

**Date :** 2026-12-13. **Statut :** proposée au mainteneur.

Cinq couches de vérification. Chaque couche s'appuie sur la précédente. Aucune ne remplace une autre.

---

## Couche A — Relecture adverse

- Chaque document de décision (SPEC, fiches) est relu par un agent **Fable**, en lecture seule.
- Sa consigne : **réfuter**, preuve dans le code à l'appui, et signaler la **sur-ingénierie**
  (un garde-fou pour un cas qui n'arrive pas sur le terrain, règle D-22). Il ne fait pas que chercher
  les manques.
- Ses constats sont triés par le mainteneur. Un constat retenu devient une session « -bis ».
- Fait le 2026-12-13 sur la recherche : `recherche/10-fable-A-argent.md`, `recherche/11-fable-B-caisse-ventes.md`.

## Couche B — Des outils justes avant tout

Rien ne se migre tant que les outils de mesure ne sont pas prouvés (fiche 02) :

- `verify_transactions` corrigé : mêmes règles que `fedow_core/services.py`, règle V1 pour les
  transactions `migrated=True`, code de sortie 1 en cas d'écart, `--fix-tokens` retiré.
- Une commande de **réconciliation en lecture seule** : elle compare une copie SQLite de l'ancien Fedow
  à `fedow_core`, wallet par wallet et monnaie par monnaie. Elle rend des nombres, jamais un nom ni un
  mail. Code de sortie 1 si un écart existe.
- Une commande de **comparaison LaBoutik V1 / Lespass** : le TTC au centime, par ligne, par
  encaissement, par journée, par clôture V1 et au total (SPEC §7.5).
- Chaque outil est d'abord vu **rouge** sur un cas faux fabriqué, puis vert. Chaque assertion qui
  compte est prouvée par une **mutation** : on casse le code volontairement, le test doit échouer.

## Couche C — Les tests

| Type | Ce qu'on prouve | Où |
|---|---|---|
| Unitaires, TDD | Chaque règle d'import (action V1 → V2, regroupement des ventes, doublons, exclusions). Rouge d'abord, vert ensuite, une mutation par assertion. | `tests/pytest/` |
| Propriétés | Le passage à blanc n'écrit rien. Relancer l'import ne double rien. La somme des soldes est conservée. Toute ligne V1 est importée, rapprochée ou exclue avec une raison. | `tests/pytest/` |
| Conservation de la monnaie | Après une rafale d'opérations V2 (ventes, recharges, remboursements, fusions), pour chaque monnaie : solde rejoué = `Token.value`. | `tests/pytest/` |
| Intégration avec le vrai Fedow | Sur le Fedow docker de dev : une monnaie avec de l'argent, migrée de bout en bout, puis vérifiée des deux côtés. | `tests/pytest/` (marqueur `integration`) |
| E2E | Sur un lieu migré : vente en caisse, paiement QR, vidage de carte, borne, « Mon compte ». | `tests/e2e/` |

**Règles :** aucun `pytest.skip` silencieux. Jamais deux pytest en parallèle. `ulimit -v 8000000` et
sortie dans un fichier lisible en cours de route. Suite complète seulement avec l'accord du mainteneur.
Lire `tests/PIEGES.md` avant d'écrire un test.

## Couche D — Les répétitions

1. **En dev** : un lieu legacy fabriqué, avec de l'argent dans le Fedow docker et une base LaBoutik V1
   de démo.
2. **Sur une copie de la production**, dans une pile isolée (réseau interne, pas de Celery, mails captés),
   avec les trois bases : Lespass, Fedow, LaBoutik V1 du lieu pilote. La procédure de la nuit est jouée
   en entier, chronométrée, sorties gardées. Modèle : `../COMPTABILITE/CHANTIER-05-R-copie-prod.md`.
3. **Règle sur la copie :** l'agent ne lit que des agrégats (`COUNT`, `SUM`, `GROUP BY`). Jamais un nom,
   un mail, un tag NFC. Toute écriture sur la copie est lancée par le mainteneur.

## Couche E — La production

- Sauvegarde à froid de **Lespass et de l'ancien Fedow** avant de commencer. Le retour arrière se fait
  par échange de dossiers.
- Une étape à la fois. Un STOP écrit à chaque étape, avec le contrôle qui la prouve (SPEC §3).
- Point de non-retour écrit : la mise à zéro dans l'ancien Fedow (SPEC §3, étape 6).
- Contrôles **indépendants du script d'import** :
  - copie SQLite figée (`immutable=1`) comparée à `fedow_core`, wallet par wallet ;
  - empreinte des tables avant et après (`scripts/montee_postgres_17/empreinte.sql`) : seules les tables
    attendues changent ;
  - nombre de transactions et date de la dernière, sur la monnaie archivée, inchangés après la migration.
- Après l'ouverture : vente de test, vidage de test, surveillance pendant la première heure.

## Les rôles

Méthode du chantier 15-10-14 (`../FEDOW_IMPORT/CHANTIER-15-10-14-SUIVI.md`) :

| Rôle | Fait | Ne fait pas |
|---|---|---|
| Orchestrateur (Opus) | Écrit les briefs, prouve le rouge, joue les mutations, lit le `git diff`, tient le SUIVI. | N'écrit pas le code. |
| Ouvrier | Exécute un seul brief, sur un périmètre de fichiers fermé, puis s'arrête. | N'invente rien hors du brief. |
| Relecteur Opus | Relit le brief avant l'ouvrier. | — |
| Relecteur Fable | Relit chaque fiche finie : diff, CHANGELOG, sorties de tests. | Ne corrige pas. |
| Mainteneur | Tranche, lance les écritures sur la copie et en production, commite. | — |

Chaque brief commence par la règle git : jamais de commit, jamais de `Co-Authored-By`, rien de
destructif.
