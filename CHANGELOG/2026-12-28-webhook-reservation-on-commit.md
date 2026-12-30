# Webhook d'une réservation gratuite : envoyé après l'enregistrement en base / Free booking webhook: sent after the database commit

**Date :** 2026-12-28
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/recevoir-des-evenements-en-temps-reel-avec-les-webhooks (inchangée)

## Resume / Summary
**Quoi / What :** le webhook « Réservation confirmée » part à chaque réservation gratuite créée par l'API v2 ou par le panier. Il se perdait parfois, et rien ne le montrait dans l'admin.
/ The booking webhook is now sent for every free booking created through API v2 or the cart. It was sometimes lost, and nothing showed it in the admin.

**Pourquoi / Why :** ces deux parcours créent la réservation dans une transaction, et `reservation_paid` demandait le webhook avant le `COMMIT`. Quand le worker Celery était plus rapide, il ne trouvait pas la réservation (`Reservation.DoesNotExist`) et ne réessayait pas. Mesuré en local : 6 webhooks perdus pour 20 réservations par l'API, 1 pour 50 par le panier gratuit.
/ Both paths create the booking in a transaction, and the webhook was requested before the `COMMIT`. When the Celery worker was faster, it could not find the booking and did not retry.

La demande passe maintenant par `transaction.on_commit`, comme pour l'adhésion (`2026-07-25-webhook-adhesion-on-commit.md`). Si la transaction est annulée, aucun webhook ne part. Hors transaction (retour de Stripe), rien ne change : il part tout de suite.

Le mail des billets (`ticket_celery_mailer`), lancé au même endroit, n'est pas modifié : il réessaie quand il ne trouve pas la réservation.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/signals.py` | `reservation_paid` : le webhook passe par `transaction.on_commit` |
| `api_v2/views.py` | Commentaire de `ReservationViewSet.create` mis à jour |
| `tests/pytest/test_webhook_reservation_on_commit.py` | Nouveau, 2 tests : envoi après le `COMMIT`, aucun envoi si la transaction est annulée |
| `tests/pytest/test_caracterisation_en_ligne.py` | Ordre des tâches : le webhook part après le `COMMIT` |
| `tests/pytest/test_parite_avec_sans_panier.py`, `tests/pytest/test_reservation_gratuite_validee_tout_de_suite.py` | Les tâches demandées au `COMMIT` sont exécutées avant d'être comptées |
| `TECH_DOC/SESSIONS/OTP/CHANTIER-02-connexion-par-code-guichet.md`, `TECH_DOC/SESSIONS/OTP/CHANTIER-06-suites-guichet-securite-ux.md`, `TECH_DOC/SESSIONS/PANIER/SPEC.md` | Décision E1 : fait pour le webhook, le mail reste en attente |

---

## Comment tester (a la main) / Manual test

### Test 1 : réservations par l'API
1. Admin, **Paramètres**, onglet **Webhooks** : créer un webhook « Réservation confirmée », actif, avec une adresse d'écoute (par exemple https://webhook.site)
2. Créer 20 réservations gratuites avec `POST /api/v2/reservations/`
3. Attendu : 20 webhooks reçus, et aucune erreur `webhook_reservation raised unexpected: DoesNotExist` dans les logs de Celery

### Test 2 : panier gratuit
1. Sur le site, mettre deux billets gratuits de deux évènements dans le panier, puis valider
2. Attendu : deux webhooks reçus, un par réservation

### Verif automatisee / Automated check
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_webhook_reservation_on_commit.py -v
```
