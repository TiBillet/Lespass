# Tireuse : refuser un nom déjà pris / Tap: reject a name already in use

**Date :** 2026-12-14
**Migration :** Non

## Resume / Summary
**Quoi / What :** À la création d'une tireuse, le formulaire de l'admin refuse un nom déjà porté par un point de vente ou un terminal, avec un message qui dit quoi faire.
/ On tap creation, the admin form rejects a name already used by a POS or a terminal, with a message telling what to do.

**Pourquoi / Why :** Sentry BILLETTERIE-COOP-WN (https://tibillet.sentry.io/issues/BILLETTERIE-COOP-WN) : `IntegrityError` sur `laboutik_pointdevente_name_key` en ajoutant une tireuse (erreur 500). Le signal de création fabrique un point de vente et un terminal au nom de la tireuse, et ces noms sont uniques. Une tireuse supprimée laisse les siens en base (`on_delete=SET_NULL`), avec le même nom. Ils ne sont volontairement pas repris : le terminal peut être celui d'un Raspberry Pi perdu ou volé, encore appairé.
/ The creation signal makes a POS and a terminal named after the tap; both names are unique. A deleted tap leaves its own behind. They are deliberately not reused: the terminal may belong to a lost or stolen, still-paired Pi.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/admin.py` | `TireuseBecForm.clean_nom_tireuse()` branché sur `TireuseBecAdmin` (création seulement) |
| `controlvanne/signals.py` | Commentaire seulement : renvoie vers `TireuseBecForm` |
| `tests/pytest/test_controlvanne_tireuse_recreee.py` | 4 tests : nom d'une tireuse supprimée, d'un point de vente, d'un terminal refusés ; nom libre accepté |

---

## Comment tester (a la main) / Manual test

### Test 1 — recréer une tireuse supprimée
1. Admin → Tireuses → ajouter une tireuse « Test recréée ».
2. Supprimer cette tireuse.
3. Ajouter de nouveau une tireuse « Test recréée ».
4. Attendu : pas d'erreur 500. Le formulaire affiche « Un point de vente porte déjà ce nom. Choisissez un autre nom, ou renommez l'ancien point de vente. »
5. Renommer l'ancien point de vente, puis réessayer : le message parle maintenant du terminal. Renommer l'ancien terminal, puis réessayer : la tireuse est créée.

### Test 2 — nom d'un point de vente classique
1. Admin → Points de vente : créer « Bar test », type Direct.
2. Ajouter une tireuse « Bar test ».
3. Attendu : le message sur le point de vente.

### Test 3 — modifier une tireuse existante
1. Ouvrir une tireuse existante et l'enregistrer sans rien changer.
2. Attendu : aucune erreur (la vérification ne joue qu'à la création).

### Verifs automatiques
- `tests/pytest/test_controlvanne_tireuse_recreee.py`

### Production (le-shrubbery)
Rien à réparer : la création échouée a été annulée (transaction de l'admin). Pour recréer « pi3 n3 », le gestionnaire choisit un autre nom ou renomme l'ancien point de vente et l'ancien terminal.
