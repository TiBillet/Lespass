# BASCULE_V2 — Hub du chantier

**Le but :** faire passer les anciens lieux sur le moteur V2. On migre leurs monnaies
locales et cadeau de l'ancien Fedow vers `fedow_core`, avec tout l'historique. On bascule
leur caisse LaBoutik V1 vers la caisse intégrée, avec tout le catalogue et toutes les ventes.

**L'enjeu :** plusieurs centaines de milliers d'euros. On travaille « ceinture et bretelles » :
preuves avant chaque étape, relectures Fable, répétitions sur une copie de la production.

**Ouvert le :** 2026-12-13. **Statut :** SPEC en brouillon, à relire par le mainteneur puis par Fable.

## Documents

| Fichier | Contenu |
|---|---|
| [00-DECISION.md](./00-DECISION.md) | Les décisions du mainteneur (D-01 à D-22). **À lire en premier.** |
| [SPEC.md](./SPEC.md) | Ce qu'on construit : les fiches de chantier, l'ordre de migration d'une monnaie, les risques retenus. |
| [VERIFICATION.md](./VERIFICATION.md) | Comment on prouve que c'est juste : les 5 couches de vérification, les rôles, les règles de test. |
| [SUIVI.md](./SUIVI.md) | Le journal du chantier : sessions, preuves, questions ouvertes. |
| [recherche/](./recherche/) | Les 11 rapports d'exploration (lecture seule) qui ont préparé la SPEC. |

## Les fiches de chantier (prévues)

Elles seront écrites une par une, après la relecture de la SPEC. Ordre prévu :

| Fiche | Sujet |
|---|---|
| CHANTIER-01 | Paiement QR en V2 (**prioritaire**, D-20). |
| CHANTIER-02 | Outils de preuve : `verify_transactions` corrigé, réconciliation entre les deux moteurs, test de conservation de la monnaie, pile de copie de la production. |
| CHANTIER-03 | Ancien Fedow : action « Migration vers V2 », commandes de migration et d'isolement. Lespass apprend la nouvelle action **avant** tout passage en production. |
| CHANTIER-04 | Lespass branché sur le moteur du lieu : vidage de carte, borne, « Mon compte », récompenses, chemin de bascule dédié. |
| CHANTIER-05 | Créances entre lieux dans `fedow_core` (D-21). |
| CHANTIER-06 | Import de l'historique de l'ancien Fedow. |
| CHANTIER-07 | Import de LaBoutik V1 : catalogue, membres, ventes, renumérotation, clôtures relancées. |
| CHANTIER-08 | Bascule de la caisse : terminaux, coupure de LaBoutik V1. |
| CHANTIER-09 | Répétitions sur une copie de la production et procédure de nuit. |
| CHANTIER-10 | Pilote sur un lieu simple, puis la nuit CLAF. |

## Liens

- Le chantier qui précède : `../FEDOW_IMPORT/` (scénario S6, hybride).
- La reprise des ventes du chantier 05, modèle de méthode : `../COMPTABILITE/CHANTIER-05-R-reprise-ventes.md`, `../COMPTABILITE/CHANTIER-05-R-nuit-procedure.md`.
- Le rapatriement des cartes : `../QRCODECASHLESS/CHANTIER-02-rapatriement-cartes-fedow.md`.
- L'ancien Fedow : `/home/jonas/TiBillet/dev/Fedow` (dérive des soldes : `TECH_DEV/DRIFT/README.md`).
- LaBoutik V1 : `/home/jonas/TiBillet/dev/LaBoutik`.
