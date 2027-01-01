# Admin événements : ce qui est déjà prévu s'affiche pendant la saisie / Event admin: live time slot check

**Date :** 2026-12-30
**Migration :** Oui — `BaseBillet 0267_verification_creneau_en_direct` (deux champs ajoutés sur `Configuration`) : `docker exec lespass_django poetry run python manage.py migrate_schemas --executor=multiprocessing`
**Documentation :** https://doc.tibillet.coop/docs/creer-un-nouvel-evenement-de-a-a-z

## Resume / Summary
**Quoi / What :** Sur la fiche d'un événement, dans l'admin, une zone « Déjà prévu » montre les événements et les réservations de ressources dès que la date de début est saisie. Elle se précise avec l'heure de début, la date de fin et l'heure de fin. Rien n'est bloqué. / On the event admin page, an "already planned" zone shows events and resource bookings as soon as the start date is typed, and narrows as fields are filled. Nothing is blocked.
**Pourquoi / Why :** L'avertissement n'arrivait qu'après l'enregistrement, et seulement pour la ressource bloquée par l'événement. / The warning only came after saving, and only for the event's own blocked resource.

Réglages : Paramètres, onglet « Réglages ».
- « Vérifier le créneau pendant la saisie d'un événement » : cochée par défaut.
- « Ressources à surveiller » : vide par défaut, visible si le module réservation est actif. Ces ressources sont signalées pendant la saisie **et** après l'enregistrement.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/verification_creneau.py` | Neuf : fenêtre à regarder, recherche des occupations, commune à la saisie et à l'enregistrement |
| `Administration/admin_tenant.py` | `EventAdmin` : zone, réponse HTMX, avertissement branché sur la recherche commune. `ConfigurationAdmin` : deux réglages |
| `Administration/templates/admin/event/zone_verification_creneau.html` | Neuf : la zone HTMX |
| `Administration/templates/admin/event/partials/verification_creneau.html` | Neuf : le résultat |
| `Administration/admin/resources.py` | Recherche par nom : utilisée par le réglage, elle ajoute aussi une barre de recherche à la liste des ressources |
| `BaseBillet/models.py`, `0267` | `verifier_creneau_en_direct`, `ressources_a_surveiller` |
| `tests/pytest/test_verification_creneau_en_direct.py` | Neuf : un test par scénario |
| `tests/pytest/test_admin_configuration_onglets.py` | Les deux champs ajoutés à la liste attendue |
| `tests/e2e/test_admin_event_verification_creneau.py` | Neuf : calendrier, liste d'heures et clavier dans le navigateur |

### Captures / Screenshots
![La fiche d'un événement signale un concert et une salle réservée](images/2026-12-30-verification-creneau-en-direct/01-creneau-occupe.jpg)
![Les deux réglages, dans Paramètres, onglet Réglages](images/2026-12-30-verification-creneau-en-direct/02-reglages.jpg)

### Documentation

Nouvelle partie « Voir ce qui est déjà prévu pendant la saisie » dans la page sur les évènements. Les deux réglages sont expliqués dans la page « Paramétrer TiBillet », onglet « Réglages ».
/ New section about the live time slot check in the events page; both settings are explained in the settings page.

Deuxième page modifiée : `parametrer-lespass-informations-generales`, avec sa capture de l'onglet « Réglages » refaite. Publiée le 2026-12-30, avant la mise en production. Dans la page des évènements, la capture du formulaire vide (partie 2) est refaite aussi.

---

## Comment tester (a la main) / Manual test
### Test 1 — la zone s'affine
1. Créer un événement demain de 9 h à 11 h.
2. Évènements → Ajouter. Choisir demain dans le calendrier : l'événement apparaît sous « Déjà prévu ».
3. Choisir « Midi » comme heure de début : il disparaît.
4. Mettre 10:00, puis une fin à 10:30 : « Ce créneau est déjà occupé ».

### Test 2 — ressource surveillée
1. Paramètres → Réglages : chercher une ressource par son nom, la choisir. Enregistrer.
2. Réserver cette ressource, puis saisir un événement au même moment : la réservation et la personne s'affichent.
3. Enregistrer l'événement : l'avertissement jaune cite aussi la ressource.

### Test 3 — réglage décoché
1. Décocher « Vérifier le créneau pendant la saisie d'un événement » : la zone disparaît de la fiche.
2. L'avertissement après l'enregistrement reste.
