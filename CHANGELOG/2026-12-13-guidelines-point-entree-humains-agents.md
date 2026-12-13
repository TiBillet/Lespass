# GUIDELINES.md, point d'entrée unique pour les humains et les agents IA / GUIDELINES.md, single entry point for humans and AI agents

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :** `GUIDELINES.md` devient le point d'entrée du projet pour tout contributeur,
humain ou agent IA : plan de la documentation, règle git des agents (jamais d'opération git sans
accord humain, jamais de `Co-Authored-By`), skills de `TECH_DOC/SKILLS/`, règles du `CHANGELOG/`
et de `TECH_DOC/SESSIONS/`. Le README renvoie vers ce fichier dès son en-tête. `tests/PIEGES.md`
reçoit un sommaire par thème. Les nombres de tests, toujours périmés, sont retirés.
Le README présente les 14 modules de l'admin, rangés par domaine, et une architecture technique
de la trentaine d'apps. Les sections Tests et Mise en production passent dans `GUIDELINES.md`.
« Conforme LNE » est remplacé par l'offre d'attestation légale pour les instances hébergées par
la coopérative.
/ `GUIDELINES.md` becomes the project entry point for every contributor, human or AI agent:
documentation map, git rule for agents (no git operation without human approval, never
`Co-Authored-By`), skills in `TECH_DOC/SKILLS/`, rules for `CHANGELOG/` and `TECH_DOC/SESSIONS/`.
The README points to it from its header. `tests/PIEGES.md` gets a table of contents by theme.
Test counts, always out of date, are removed.
The README presents the 14 admin modules, grouped by domain, and a technical architecture of the
thirty or so apps. The Tests and Production update sections move to `GUIDELINES.md`. "LNE-compliant"
is replaced by the offer of a legal certificate for instances hosted by the cooperative.

**Pourquoi / Why :** `CLAUDE.md` et `AGENTS.md` ne sont pas versionnés (choix du projet). Un
agent qui clone le dépôt ne recevait donc aucune règle, et les conventions du `CHANGELOG/`, de
`TECH_DOC/SESSIONS/` et les skills n'étaient décrits nulle part où il les trouverait.
/ `CLAUDE.md` and `AGENTS.md` are not versioned (project choice). An agent cloning the repository
received no rules, and the `CHANGELOG/` and `TECH_DOC/SESSIONS/` conventions and the skills were
not described anywhere it would find them.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `README.md`, `README.en.md` | Encadré « Vous voulez contribuer ? » (GUIDELINES.md, Matrix, Discord) ; fediverse ; « tout logiciel de caisse et de restauration » ; tableau des fonctionnalités par domaine ; attestation légale au lieu de « conforme LNE » ; « plusieurs centaines de lieux » ; coquilles ; architecture technique ; badges de tests liés à la méthode de lancement ; Tests et Mise en production déplacés |
| `GUIDELINES.md` | Sections « A lire d'abord », « Agents IA », « CHANGELOG », « Specs et plans », « Mettre a jour la production » ; Tests repris du README (`make`) ; section Git ; nombres et durées de tests retirés ; lien `crowds/README.md` corrigé |
| `tests/PIEGES.md` | Sommaire par thème (60 sections, ancres vérifiées), méthode de recherche par `grep` |
| `TECH_DOC/SKILLS/README.md` | Un piège nouveau s'ajoute aussi au sommaire de `PIEGES.md` |

---

## Comment tester (a la main) / Manual test
### Test 1 — rendu sur la forge
1. Ouvrir `README.md` sur GitHub : l'encadré « Vous voulez contribuer ? » apparaît sous l'en-tête.
2. Cliquer sur `GUIDELINES.md`, puis sur les liens internes du tableau « A lire d'abord » :
   chacun mène à la bonne section.
3. Dans le README, cliquer sur un badge de tests : il mène à `GUIDELINES.md#tests`. Cliquer sur
   quelques liens `Code` du tableau des fonctionnalités : chaque dossier existe.
4. Ouvrir `tests/PIEGES.md`, cliquer sur quelques liens du sommaire : chacun mène à sa section.

### Test 2 — agent neuf
1. Cloner le dépôt dans un dossier vide, sans `CLAUDE.md` ni `.claude/`.
2. Ouvrir un agent IA et lui demander « comment contribuer à ce projet ? ».
3. Vérifier qu'il trouve `GUIDELINES.md` et cite la règle git des agents.
