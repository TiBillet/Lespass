# Groupes : filtre et action groupée dans la liste des personnes / Groups: filter and bulk action in the people list

**Date :** 2026-12-15
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/badges-et-valorisation (section « 4. Ajouter ou retirer des personnes à la main »)

## Resume / Summary
**Quoi / What :** dans l'admin, la liste des personnes a un filtre « Groupe » et une action
groupée « Ajouter ou retirer d'un groupe ». L'action affiche d'abord un écran (le groupe,
ajouter ou retirer), puis l'applique. Les deux n'existent que si le module « Groupes et
reconnaissance » est actif.
/ The admin people list gets a "Groupe" filter and an "Add to or remove from a group" bulk
action (choice screen, then apply). Both exist only when the module is on.

**Pourquoi / Why :** écrire à un groupe précis (Ghost, Brevo) demande de mettre beaucoup de
personnes dans un groupe d'un coup, et de voir qui y est. Jusqu'ici, il fallait passer par la
fiche de chaque personne. Idée reprise de `TECH_DOC/SESSIONS/TODO/USERS-etiquettes.md` (§4).
/ Writing to a group needs bulk membership and a way to see who is in it.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/openbadge.py` | `GroupeDeLaPersonneFilter`, `FormulaireDuChoixDuGroupe`, `afficher_ou_appliquer_le_choix_du_groupe` |
| `Administration/admin_tenant.py` | `HumanUserAdmin` : `get_list_filter`, `actions`, `get_actions`, action `ajouter_ou_retirer_d_un_groupe` |
| `Administration/templates/admin/openbadge/choisir_le_groupe.html` | Nouveau : l'écran de choix |
| `tests/pytest/test_openbadge_admin.py` | 8 tests (filtre, action, module éteint, « tout sélectionner ») |
| `CHANGELOG/images/2026-12-15-groupes-filtre-et-action-groupee/` | Nouveau : les 3 captures (e-mail de l'admin flouté) |

Règles :
- **Ajouter** : origine « Ajouté par un admin », `attribue_par` = l'admin. Chaque personne
  ajoutée part vers Brevo et Ghost (post_save habituel). Une personne déjà dans le groupe ne
  change pas.
- **Retirer** : supprime l'appartenance, quelle que soit son origine (comme l'onglet de la
  fiche). Rien n'est retiré chez Brevo ni chez Ghost : le message le rappelle.
- « Tout sélectionner » marche sur une grande liste : l'écran renvoie `select_across` et l'URL
  filtrée, pas un identifiant par personne (limite de 1000 champs d'un POST).

### Captures / Screenshots

Le filtre « Par groupe » / The "Par groupe" filter :

![Filtre Par groupe](images/2026-12-15-groupes-filtre-et-action-groupee/01-filtre.jpg)

L'action dans la barre verte / The action in the green bar :

![Action Ajouter ou retirer d'un groupe](images/2026-12-15-groupes-filtre-et-action-groupee/02-action.jpg)

L'écran de choix du groupe / The group choice screen :

![Écran de choix du groupe](images/2026-12-15-groupes-filtre-et-action-groupee/03-ecran.jpg)

### Documentation

Nouvelles sous-sections « Plusieurs personnes d'un coup » et « Voir les membres d'un groupe »,
avec les captures. Toute la page parle maintenant de « groupes » et de « reconnaissance ».
/ New subsections on bulk changes and group members; the whole page now says "groups" and
"recognition".

Détail : titre de la page « Groupes et reconnaissance », slug `badges-et-valorisation` gardé
pour ne pas casser les liens. Les 10 anciennes captures montrent encore les libellés « Badge » :
à refaire.

---

## Comment tester (a la main) / Manual test

Pré-requis : module « Groupes et reconnaissance » allumé, au moins un groupe créé.

### Test 1 — ajouter
1. Admin → Comptes utilisateur → liste des personnes.
2. Cocher deux personnes, action « Ajouter ou retirer d'un groupe », « Exécuter ».
3. L'écran liste les deux emails. Choisir le groupe, laisser « Ajouter », « Valider ».
4. Attendu : retour à la liste, message « 2 personne(s) ajoutée(s) au groupe … ». Sur la fiche
   de chaque personne, onglet « Groupes » : le groupe, origine « Ajouté par un admin ».

### Test 2 — filtrer
1. Dans la colonne des filtres, « Groupe » → le groupe du test 1.
2. Attendu : seules les deux personnes restent.

### Test 3 — retirer
1. Avec le filtre du test 2, cocher une personne, même action, « Retirer », « Valider ».
2. Attendu : message avec le rappel Brevo/Ghost ; le filtre ne montre plus qu'une personne.

### Test 4 — tout sélectionner
1. Filtrer sur un groupe, cocher la case d'en-tête puis « Sélectionner les N » (si plusieurs
   pages), lancer l'action vers un autre groupe.
2. Attendu : l'écran annonce N personnes ; après « Valider », les N sont dans l'autre groupe.

### Test 5 — module éteint
1. Éteindre le module. Attendu : ni le filtre « Groupe », ni l'action dans la liste.

### Verifs DB / Playwright
- `make test ARGS="tests/pytest/test_openbadge_admin.py"`
