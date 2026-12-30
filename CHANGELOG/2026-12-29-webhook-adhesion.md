# Webhook d'adhésion : envoyé à la confirmation et au renouvellement / Membership webhook: sent on confirmation and renewal

**Date :** 2026-12-29
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/recevoir-des-evenements-en-temps-reel-avec-les-webhooks (sections « Tester » et « Ce que TiBillet envoie »)

## Resume / Summary
**Quoi / What :** le webhook « Abonnement confirmé » part quand une adhésion est confirmée, renouvelée ou reliée à une personne, et non plus à chaque enregistrement. Il ne part jamais pour une adhésion expirée. Dans l'admin, le bouton « Test » d'un webhook envoie la dernière adhésion. S'il n'y a rien à envoyer, il dit ce qui manque.
/ The membership webhook is sent when a membership is confirmed, renewed or linked to a person, no longer on every save, and never for an expired membership. In the admin, the "Test" button sends the latest membership. With nothing to send, it says what is missing.

**Pourquoi / Why :** il partait à chaque enregistrement d'une adhésion qui a une échéance, même expirée (issue 256). Corriger le nom d'un ancien membre envoyait donc « Abonnement confirmé ». L'afficher aussi : une ancienne adhésion sans échéance en base est enregistrée dès qu'on l'affiche, car `Membership.get_deadline` calcule la date manquante. Une adhésion créée dans l'admin ou renouvelée l'envoyait deux fois. Le bouton « Test » envoyait la plus ancienne adhésion, car `Membership` n'a pas d'ordre par défaut. Dans un lieu sans adhésion ni réservation, il donnait une erreur 500.
/ It was sent on every save of a membership with a deadline: twice for a renewal, and also for an expired membership that was corrected, or only displayed. The "Test" button sent the oldest membership, and gave a 500 error with nothing to send.

Le webhook part maintenant quand l'échéance d'une adhésion valide change, sur tous les canaux : site, admin, API, caisse, renouvellement Stripe. Il part aussi quand une adhésion prise en caisse avec une carte anonyme est reliée à un compte : il donne alors le nom et l'adresse de la personne. C'est le bug n°2 de `TECH_DOC/SESSIONS/TODO/BUGS-constats-chantier-05.md`, avec la piste notée là-bas : « ne notifier que si l'échéance change vraiment ».

À savoir : ces enregistrements n'envoient plus rien
- l'annulation d'une adhésion dans l'admin
- l'arrêt d'un renouvellement automatique
- une correction : nom, réponse au formulaire
- une adhésion expirée, même si on change sa date de fin pour une autre date passée
- en caisse, une seconde cotisation pour le même mois civil, la même année civile ou scolaire

Une adhésion créée par l'API v2 avec `validUntil` envoie encore deux webhooks : son échéance y est posée deux fois.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/signals.py` | `garder_l_ancienne_adhesion` (`pre_save`) garde l'adhésion en base. Le webhook part si l'échéance est différente, à la minute près, ou si la personne vient d'être connue, et seulement pour une adhésion valide |
| `BaseBillet/triggers.py` | Un commentaire mis à jour |
| `Administration/admin_tenant.py` | `WebhookAdmin.test_webhook` prend l'adhésion la plus récente, dit quand il n'y a rien à envoyer, et revient toujours à la page |
| `tests/pytest/test_webhook_adhesion.py` | Nouveau, 8 tests |
| `tests/pytest/test_caracterisation_admin_api.py`, `tests/pytest/test_caracterisation_en_ligne.py`, `tests/pytest/test_caisse_effets_adhesion.py` | Un seul webhook à la création dans l'admin et au renouvellement |
| `tests/pytest/test_caracterisation_annulations.py` | Aucun webhook à l'annulation d'une adhésion |
| `TECH_DOC/SESSIONS/TODO/BUGS-constats-chantier-05.md` | Bug n°2 marqué corrigé |

i18n : 1 nouvelle chaîne traduisible, workflow i18n à lancer par le mainteneur.

### Captures / Screenshots
![Le bouton « Test » sur la fiche d'un webhook, et la réponse reçue](images/2026-12-29-webhook-adhesion/01-bouton-test.jpg)
![Le même bouton dans un lieu qui n'a encore rien à envoyer](images/2026-12-29-webhook-adhesion/02-rien-a-envoyer.jpg)

### Documentation

La page précise quand part le webhook **Abonnement confirmé** : à la confirmation, puis quand la date de fin change, par exemple à un renouvellement, ou quand une carte de la caisse est reliée à un compte. Rien ne part quand on corrige un nom, ni pour une adhésion expirée. Elle ajoute ce qu'il faut pour utiliser le bouton **Test** : un webhook **Actif**, et au moins une réservation valide ou une adhésion.
/ The page now says when the membership webhook is sent: on confirmation, then when the end date changes, for example on a renewal, or when a register card is linked to an account. Nothing is sent when a name is corrected, nor for an expired membership. It adds what the "Test" button needs: an active webhook, and at least one valid booking or membership.

Reste à faire : publier ces changements à la mise en ligne. Le texte est prêt dans la pull request.

---

## Comment tester (a la main) / Manual test

### Test 1 : une adhésion, un webhook
1. Admin, **Paramètres**, onglet **Webhooks** : créer un webhook « Abonnement confirmé », actif, avec une adresse d'écoute (par exemple https://webhook.site)
2. Admin, **Adhésion / Pass**, bouton **+** : créer une adhésion
3. Attendu : un seul webhook reçu
4. Ouvrir cette adhésion, changer le prénom, enregistrer : rien n'est reçu
5. Changer la date de fin, enregistrer : un webhook reçu, avec la nouvelle date
6. Mettre une date de fin passée, enregistrer : rien n'est reçu

### Test 2 : bouton « Test »
1. Sur la fiche du webhook, cliquer sur **Test**
2. Attendu : le webhook reçu contient la dernière adhésion créée

### Verif automatisee / Automated check
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_webhook_adhesion.py -v
```
