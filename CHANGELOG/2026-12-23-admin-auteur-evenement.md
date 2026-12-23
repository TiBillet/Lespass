# « Créé par » rempli pour les évènements créés dans l'admin / "Created by" filled for events created in the admin

**Date :** 2026-12-23
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/creer-un-nouvel-evenement-de-a-a-z

## Resume / Summary
**Quoi / What :** le champ « Créé par » de la fiche d'un évènement affiche l'e-mail de l'admin qui l'a créé, dupliqué ou importé. Modifier un évènement ne change pas son auteur.
/ The "Créé par" field of an event shows the email of the admin who created, duplicated or imported it. Editing an event never changes its author.

**Pourquoi / Why :** ce champ n'était rempli que pour les propositions faites depuis le site public.
/ It was only filled for proposals made from the public site.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin_tenant.py` | `EventAdmin.save_model`, `EventAdmin._duplicate_event` et `EventResource.before_save_instance` remplissent `created_by` |
| `tests/pytest/test_admin_auteur_evenement.py` | Nouveau : création, modification, duplication, import |

### Documentation

Dans « Créer un nouvel évènement de A à Z », la description de « Créé par » dit maintenant quelle adresse s'affiche : celle de la personne qui a créé, dupliqué, importé ou proposé l'évènement.
/ The "Créé par" description now says whose email is shown.

---

## Comment tester (a la main) / Manual test
1. Admin > Évènements > « + » : créer un évènement, puis rouvrir sa fiche. « Créé par » (bas du bloc « Publier ») affiche votre e-mail.
2. Dupliquer une proposition publique : le doublon porte votre e-mail, l'original garde celui du proposeur.
3. Modifier puis enregistrer une proposition publique : son auteur ne change pas.

Les évènements créés avant ce changement gardent un tiret : leur auteur n'a jamais été enregistré.
