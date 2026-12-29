# Webhook de réservation : envoyé aussi depuis l'admin / Booking webhook: also sent from the admin

**Date :** 2026-12-29
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/recevoir-des-evenements-en-temps-reel-avec-les-webhooks (section « Ce que TiBillet envoie »)

## Resume / Summary
**Quoi / What :** une réservation ajoutée dans l'admin envoie le webhook « Réservation confirmée », comme une réservation faite sur le site.
/ A booking added in the admin now sends the booking webhook, like a booking made on the website.

**Pourquoi / Why :** le webhook est demandé quand une réservation change de statut. Dans l'admin, elle est créée déjà validée : aucun changement, donc aucun webhook. Les billets partaient par mail, mais un outil relié à TiBillet (n8n, un tableur) ne voyait pas cette réservation.
/ The webhook is requested when a booking changes status. In the admin, the booking is created already valid: no change, so no webhook.

`ReservationAddAdmin.save` le demande maintenant, avec `on_commit` : il part une fois la réservation enregistrée, et pas du tout si l'enregistrement est annulé.

À savoir : un lieu qui a déjà un webhook « Réservation confirmée » recevra aussi les réservations ajoutées dans l'admin. Comme avant, une vente faite dans l'admin n'est pas envoyée à l'ancienne caisse LaBoutik.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin_tenant.py` | `ReservationAddAdmin.save` demande `webhook_reservation` après le `COMMIT` |
| `tests/pytest/test_admin_reservation_add.py` | 1 test de plus : un seul webhook, demandé après le `COMMIT` |
| `tests/pytest/test_caracterisation_admin_api.py` | Billets vendus dans l'admin : le webhook fait partie des tâches attendues |

### Documentation

La page précise qu'une réservation ajoutée dans l'administration envoie aussi le webhook **Réservation confirmée**.
/ The page now says that a booking added in the admin also sends the booking webhook.

Reste à faire : publier ce changement à la mise en ligne. Le texte est prêt dans la pull request.

---

## Comment tester (a la main) / Manual test

### Test 1 : réservation ajoutée dans l'admin
1. Admin, **Paramètres**, onglet **Webhooks** : créer un webhook « Réservation confirmée », actif, avec une adresse d'écoute (par exemple https://webhook.site)
2. Admin, **Réservations**, bouton **+** : choisir un tarif, 2 billets et un moyen de paiement, puis enregistrer
3. Attendu : un seul webhook reçu, avec l'identifiant de la réservation, et les billets par mail

### Verif automatisee / Automated check
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_admin_reservation_add.py -v
```
