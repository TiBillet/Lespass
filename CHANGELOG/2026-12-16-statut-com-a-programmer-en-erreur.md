# Statut de la com' : « À programmer » et « En erreur » / Communication status: "To schedule" and "In error"

**Date :** 2026-12-16
**Migration :** Oui : `BaseBillet 0262_statut_communication_a_programmer_en_erreur` (choix du champ seulement, aucune donnée modifiée). Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`
**Documentation :** https://doc.tibillet.coop/docs/reseaux-sociaux

## Resume / Summary

**Quoi / What :** le « Statut de la com' » d'un événement passe de quatre à six valeurs. Posées par une personne : « Pas besoin de com' », « Com' à faire » (on attend les images et les textes, rien ne part) et « À programmer » (les textes sont prêts : l'enregistrement programme les annonces). Posées par TiBillet : « Programmée », « Publiée » (ancien libellé « Faite ») et « En erreur » (une annonce a échoué, ou la reprogrammation après un changement de date est refusée). Pour relancer un événement en erreur, une personne le repasse à « À programmer ». Les événements déjà en « Com' à faire » y restent : l'équipe les passe à la main à « À programmer ». / The status grows from four to six values. "To do" no longer schedules anything: "To schedule" does. A failed announcement puts the event "In error". Events already in "To do" stay there.

**Pourquoi / Why :** « Com' à faire » déclenchait la programmation. Il n'existait aucun état pour dire « pas encore prêt », et un échec de publication renvoyait l'événement dans la même case, sans le distinguer. / "To do" triggered scheduling: there was no "not ready yet" state, and a failure was not visible as such.

### Fichiers modifies / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | Constantes `COMMUNICATION_A_PROGRAMMER` (R) et `COMMUNICATION_EN_ERREUR` (E) ; libellé de F : « Publiée » |
| `BaseBillet/migrations/0262_statut_communication_a_programmer_en_erreur.py` | `AlterField` des choix |
| `reseaux_sociaux/programmation.py` | Seul « À programmer » programme ; « Com' à faire » supprime les annonces prévues comme « Pas besoin » ; « En erreur » ne programme rien et ne supprime les annonces prévues que si la date change ; reprogrammation refusée → « En erreur » |
| `reseaux_sociaux/publication.py` | Échec d'une annonce (Mastodon, Instagram) → « En erreur » au lieu de « Com' à faire » |
| `Administration/admin_tenant.py` | Sans le module, « À programmer », « Programmée » et « En erreur » sont masqués (sauf si un événement du lieu a déjà l'un d'eux) |
| `tests/pytest/test_reseaux_sociaux_*.py` | Tests adaptés ; nouveaux : « Com' à faire » ne programme rien, « En erreur » garde ses annonces prévues, « En erreur » + nouvelle date les supprime, choix sans le module avec un événement en erreur |

### Captures / Screenshots

![Les six statuts proposés dans la liste des événements, module allumé](images/2026-12-16-statut-com-a-programmer-en-erreur/01-six-statuts.jpg)

### Documentation

La section « Lancer la programmation » dit maintenant de passer le statut à « À programmer », et de laisser « Com' à faire » tant que les images ou les textes ne sont pas prêts. Elle explique le statut « En erreur » et comment relancer, et le statut final s'appelle « Publiée ». La partie « Suivre les publications » précise que le récap du matin liste les annonces en échec de la veille.
/ The "Start scheduling" section now uses "To schedule", explains "In error" and how to restart, and the morning recap's failure lines.

Captures à refaire (montrent encore les anciens libellés) : `06-statut`, `06b-statut-erreur`, `06c-statut-programmee`. Elles sont restées en place.

---

## Comment tester (a la main) / Manual test

Prérequis : module **Réseaux sociaux** allumé, Mastodon connecté, un événement publié à plus de 7 jours.

### Test 1 — « Com' à faire » ne programme rien
1. Passer l'événement à **Com' à faire**, enregistrer.
2. Attendu : aucun message rouge, aucune ligne dans **Publications**, le statut reste « Com' à faire ».

### Test 2 — « À programmer » programme
1. Remplir les textes de l'onglet **Réseaux sociaux**, passer à **À programmer**, enregistrer.
2. Attendu : message de succès, statut « Programmée », annonces « Prévue » dans **Publications**.
3. Vider le texte Mastodon, repasser à **À programmer**, enregistrer : message rouge, le statut reste « À programmer ».

### Test 3 — un échec met l'événement « En erreur »
1. Programmer, puis déconnecter Mastodon (ou mettre un jeton faux) et forcer l'envoi d'une annonce (**Publier maintenant**).
2. Attendu : l'annonce passe à « Échec », l'événement à « En erreur ». Si c'est le post « avant l'événement », les admins reçoivent un e-mail.
3. Le lendemain matin, le récap (rubrique **Communication publiée**) contient la ligne « … : échec — <message> ». Le récap ne part qu'aux adresses de **Réglages des envois** (liste vide = aucun mail).
4. Repasser l'événement à **À programmer** et enregistrer : les annonces non publiées sont recréées.

### Test 4 — module éteint
1. Éteindre le module. Le menu du statut ne propose que « Pas besoin de com' », « Com' à faire » et « Publiée », sauf si un événement du lieu est en « À programmer », « Programmée » ou « En erreur ».

### Verifs DB
- `Event.objects.values("statut_communication").annotate(n=Count("pk"))` : aucun « R » ni « E » juste après la migration.
- Tests : `tests/pytest/test_reseaux_sociaux_*.py` et `tests/pytest/test_recap_quotidien.py`.
