# Webhook d'adhésion : le bouton « Test » envoie la dernière adhésion / Membership webhook: the "Test" button sends the latest membership

**Date :** 2026-12-29
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/recevoir-des-evenements-en-temps-reel-avec-les-webhooks (section « Tester »)

## Resume / Summary
**Quoi / What :** dans l'admin, le bouton « Test » d'un webhook d'adhésion envoie la dernière adhésion, comme le dit la documentation. S'il n'y a rien à envoyer, il dit ce qui manque.
/ In the admin, the "Test" button of a membership webhook now sends the latest membership, as documented. With nothing to send, it says what is missing.

**Pourquoi / Why :** `Membership` n'a pas d'ordre par défaut, donc `.first()` rendait la plus ancienne. Dans un lieu sans adhésion ni réservation, le bouton donnait une erreur 500.
/ `Membership` has no default ordering, so `.first()` returned the oldest one. In a venue with nothing to send, the button gave a 500 error.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin_tenant.py` | `WebhookAdmin.test_webhook` prend l'adhésion la plus récente, dit quand il n'y a rien à envoyer, et revient toujours à la page |
| `tests/pytest/test_webhook_adhesion.py` | Nouveau : 3 tests |

i18n : 1 nouvelle chaîne traduisible, workflow i18n à lancer par le mainteneur.

### Captures / Screenshots
![Le bouton « Test » sur la fiche d'un webhook, et la réponse reçue](images/2026-12-29-webhook-adhesion/01-bouton-test.jpg)
![Le même bouton dans un lieu qui n'a encore rien à envoyer](images/2026-12-29-webhook-adhesion/02-rien-a-envoyer.jpg)

### Documentation

La page précise ce qu'il faut pour utiliser le bouton **Test** : un webhook **Actif**, et au moins une réservation valide ou une adhésion.
/ The page now says what the "Test" button needs: an active webhook, and at least one valid booking or membership.

Reste à faire : publier ce changement à la mise en ligne. Le texte est prêt dans la pull request.

---

## Comment tester (a la main) / Manual test

### Test 1 : bouton « Test »
1. Admin, **Paramètres**, onglet **Webhooks** : créer un webhook « Abonnement confirmé », actif, avec une adresse d'écoute (par exemple https://webhook.site)
2. Admin, **Adhésion / Pass**, bouton **+** : créer une adhésion
3. Sur la fiche du webhook, cliquer sur **Test**
4. Attendu : le webhook reçu contient l'adhésion qui vient d'être créée

### Verif automatisee / Automated check
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_webhook_adhesion.py -v
```
