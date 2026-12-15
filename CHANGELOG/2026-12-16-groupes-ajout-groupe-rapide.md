# Groupes : l'ajout groupé tient des milliers de personnes / Groups: the bulk add handles thousands of people

**Date :** 2026-12-16
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/badges-et-valorisation (section 4, inchangée)

## Resume / Summary
**Quoi / What :** l'action « Ajouter ou retirer d'un groupe » ajoute toutes les personnes d'un
coup (une requête pour les membres déjà là, puis une création groupée), au lieu de 3 à 4
requêtes par personne. Mesuré en dev sur 2 423 personnes : 0,84 s et 10 requêtes SQL, au lieu
de 6,35 s et 8 990. L'envoi vers Brevo et Ghost reste une tâche par nouvelle personne, après
l'enregistrement.
/ The bulk action adds everyone at once: 0.84 s and 10 SQL queries for 2,423 people instead of
6.35 s and 8,990. The Brevo/Ghost push stays one task per new person, after commit.

**Pourquoi / Why :** « tout sélectionner » sur une grande liste approchait le délai de 30 s de
gunicorn : au-delà, rien n'était ajouté et l'admin voyait une erreur 502.
/ "Select all" on a large list was getting close to gunicorn's 30 s timeout.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/openbadge.py` | Ajout par `bulk_create` ; la tâche Brevo/Ghost est lancée par l'action (pas de `post_save` avec `bulk_create`) |
| `openbadge/signals.py`, `openbadge/services.py` | Commentaires : l'action groupée est l'exception au « tout passe par le post_save » |
| `tests/pytest/test_openbadge_admin.py` | +1 test : un membre déjà là n'est ni dupliqué ni renvoyé vers Brevo/Ghost |

Limite connue : les tâches Brevo/Ghost (une par nouvelle personne) partent après l'enregistrement,
dans la même requête HTTP ; leur coût n'est pas compté dans la mesure ci-dessus.

---

## Comment tester (a la main) / Manual test
1. Admin → Comptes utilisateur·ice : cocher la case d'en-tête, puis « Sélectionner les N ».
2. Action « Ajouter ou retirer d'un groupe », un groupe, « Ajouter », « Valider ».
3. Attendu : réponse en quelques secondes, message « N personne(s) ajoutée(s) ».
4. Refaire la même action : « 0 personne(s) ajoutée(s) » (les membres déjà là sont ignorés).
