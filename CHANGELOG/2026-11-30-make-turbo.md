# Cibles make turbo-off / turbo-on / make turbo-off and turbo-on targets

**Date :** 2026-11-30
**Migration :** Non

## Resume / Summary
**Quoi / What :** deux cibles `make` pour la machine du mainteneur : `make turbo-off` coupe le
turbo du processeur, `make turbo-on` le remet. Ce sont les seules cibles qui utilisent `sudo`.
/ Two `make` targets for the maintainer's machine: turn the CPU turbo off and back on. They
are the only targets using `sudo`.

**Pourquoi / Why :** le banc de charge (`TECH_DOC/SESSIONS/CHARGE/SPEC.md` §5.1) doit donner
des chiffres comparables d'une relance à l'autre. Le turbo fait varier la vitesse du
processeur avec la chaleur ; coupé, la vitesse est fixe. Le banc lui-même ne fera jamais de
`sudo` : il lira l'état du turbo et refusera de démarrer s'il est actif.
/ The load bench needs comparable runs; turbo makes CPU speed depend on heat. The bench will
never use `sudo` itself.

Outil de developpement, sans effet sur l'application. / Development tool, no effect on the app.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Makefile` | cibles `turbo-off` et `turbo-on` (ajoutees a `CIBLES` et a `make help`) |

---

## Comment tester (a la main) / Manual test

### Test 1 — couper et remettre le turbo
1. `cat /sys/devices/system/cpu/intel_pstate/no_turbo` -> `0`
2. `make turbo-off` (mot de passe sudo) -> affiche `Turbo coupe (no_turbo = 1)`
3. `make turbo-on` -> affiche `Turbo remis (no_turbo = 0)`

### Test 2 — aide et mots inconnus
1. `make help` liste les deux cibles.
2. `make turbo` -> erreur « Inconnu : turbo » (le Makefile refuse les mots inconnus).
