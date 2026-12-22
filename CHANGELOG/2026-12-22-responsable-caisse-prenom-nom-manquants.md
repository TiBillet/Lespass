# Responsable de caisse : prénom et nom complétés s'ils manquent / Register manager: missing names filled in

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/creer-une-carte-primaire

## Résumé / Summary

**Quoi / What :** À l'ajout d'un responsable de caisse, le prénom et le nom saisis remplissent la fiche de la personne s'ils y manquent, même si son compte existe déjà. Un prénom ou un nom déjà connu n'est jamais remplacé. / When adding a register manager, the typed first and last names fill the person's account if missing, even for an existing account. A known name is never replaced.

**Pourquoi / Why :** Pour un compte existant sans nom, la saisie était ignorée et la caisse affichait l'email. / For an existing account without a name, the input was ignored and the register showed the e-mail.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/laboutik.py` | `ResponsableCaisseAdmin.save_model` remplit `first_name` et `last_name` du compte seulement s'ils sont vides ; textes d'aide des deux champs |
| `tests/pytest/test_caisse_responsable_ouverture.py` | Nouveau test : compte sans nom, avec prénom seul, avec nom complet |

### Captures / Screenshots

![Le formulaire d'ajout d'un responsable de caisse](images/2026-12-22-responsable-caisse-prenom-nom-manquants/01-formulaire-ajout.jpg)

### Documentation

La page « Créer un responsable de caisse » explique que le prénom et le nom saisis sont enregistrés seulement s'ils manquent au compte. La capture du formulaire d'ajout est refaite.
/ The page now explains that typed names are only saved when missing from the account. The add form screenshot was redone.

---

## Comment tester (à la main) / Manual test

### Test 1 — compte existant sans nom

1. Admin → Caisse & Restaurant → Responsables de caisse → **+**.
2. Saisir l'email d'un compte qui n'a ni prénom ni nom, puis un prénom et un nom.
3. Enregistrer : la liste affiche le prénom et le nom à la place de l'email.

### Test 2 — compte qui a déjà un nom

1. Même parcours avec un compte qui a déjà un prénom et un nom, en saisissant d'autres valeurs.
2. Enregistrer : le nom d'origine est gardé.
