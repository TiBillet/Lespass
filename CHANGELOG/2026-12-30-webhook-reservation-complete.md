# Webhook de réservation : toute la réservation, en JSON / Booking webhook: the whole booking, as JSON

**Date :** 2026-12-30
**Migration :** Non. Redémarrer Celery
**Documentation :** https://doc.tibillet.coop/docs/recevoir-des-evenements-en-temps-reel-avec-les-webhooks (section « Ce que TiBillet envoie »)

## Resume / Summary
**Quoi / What :** le webhook « Réservation confirmée » contient toute la réservation : l'évènement et sa date, la personne, les billets par tarif, le montant payé et les réponses au formulaire. Il est envoyé en JSON, comme celui d'une adhésion.
/ The booking webhook holds the whole booking: event and date, person, tickets per price, amount paid and form answers. It is sent as JSON, like the membership one.

**Pourquoi / Why :** il donnait seulement 4 informations (`object`, `uuid`, `state`, `datetime`), dans un formulaire. Pour avoir un nom ou un montant, l'outil relié à TiBillet devait redemander la réservation à l'API, avec une clé.
/ It only gave 4 fields, as a form: the connected tool had to ask the API for the rest.

Ce que reçoit le webhook :
- les 4 informations d'avant, avec les mêmes noms
- puis la réponse de `GET /api/v2/reservations/<uuid>/`, sans rien d'autre à demander

La réservation de l'API v2 donne aussi deux informations de plus : la date de l'évènement, à l'heure du lieu (`reservationFor.startDate`), et le nom de chaque tarif (`reservedTicket[].name`).

À savoir :
- le corps n'est plus un formulaire : un outil qui le lisait comme un formulaire doit maintenant lire du JSON
- le webhook contient le nom et l'e-mail de la personne : corriger un ancien webhook qui aurait encore une adresse en http

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/tasks.py` | `webhook_reservation` envoie la réservation de l'API v2. `envoyer_au_webhook` envoie toujours du JSON |
| `api_v2/serializers.py` | `ReservationSchemaSerializer` : date de l'évènement et nom des tarifs |
| `api_v2/openapi-schema.yaml`, `api_v2/GUIDELINES.md` | Ce que contient un webhook, et les deux nouveaux champs |
| `api_v2/views_webhooks.py` | Un commentaire mis à jour |
| `tests/pytest/test_api_v2_reservation_liste.py` | 1 nouveau test : la date et le nom du tarif |
| `tests/pytest/test_webhooks_api.py` | Le test d'envoi vérifie toute la réservation |

### Documentation

La page dit que le webhook **Réservation confirmée** contient toute la réservation, en JSON, et donne la liste des champs.
/ The page now says that the booking webhook holds the whole booking, as JSON, and lists the fields.

Reste à faire : publier ce changement à la mise en ligne. Le texte est prêt dans la pull request.

---

## Comment tester (a la main) / Manual test

### Test 1 : une réservation complète
1. Admin, **Paramètres**, onglet **Webhooks** : créer un webhook « Réservation confirmée », actif, avec une adresse d'écoute (par exemple https://webhook.site)
2. Sur le site, réserver 2 places à un évènement
3. Attendu : un webhook en JSON, avec le nom de l'évènement, sa date, l'e-mail de la personne, le tarif et le nombre de billets

### Verif automatisee / Automated check
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_webhooks_api.py tests/pytest/test_api_v2_reservation_liste.py -v
```
