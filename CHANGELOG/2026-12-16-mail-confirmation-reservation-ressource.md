# Mail « réservation confirmée » pour les ressources / "Booking confirmed" mail for resources

**Date :** 2026-12-16
**Migration :** Oui — `booking/migrations/0015_texte_du_mail_de_confirmation.py` (`AddField` nullable sur `Resource`). `manage.py migrate`.
**Documentation :** https://doc.tibillet.coop/docs/reservation-de-ressources

## Resume / Summary
**Quoi / What :** quand une réservation de ressource devient confirmée, la personne reçoit un mail « Votre réservation est confirmée » (ressource, créneau, montant payé). Il part pour une réservation gratuite, payée par Stripe, prise au panier, acceptée par l'admin (si elle est gratuite) ou posée par l'admin. Chaque ressource peut ajouter son propre texte à ce mail (champ **Texte du mail de confirmation** de la fiche ressource).
/ When a resource booking becomes confirmed, the person gets a "Your booking is confirmed" mail. Each resource can add its own text to it.
**Pourquoi / Why :** une réservation directe ou payée n'envoyait aucun mail. Les lieux veulent aussi y donner des consignes propres à chaque ressource (clés, accès, contact).
/ Direct or paid bookings sent no mail at all. Venues also want per-resource instructions in it.

Le mail « Votre demande de réservation est acceptée » ne sert plus qu'aux demandes qui restent à payer. Une demande gratuite acceptée par l'admin reçoit le mail de confirmation.
/ The "request accepted" mail is now only for requests still to pay.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `booking/models.py` | Nouveau champ `Resource.texte_du_mail_de_confirmation` |
| `booking/migrations/0015_texte_du_mail_de_confirmation.py` | Migration du champ |
| `booking/tasks.py` | Nouvelle tâche `send_booking_confirmed_user` ; `send_booking_accepted_user` ne garde que le cas « reste à payer » |
| `booking/booking_engine.py` | Mail demandé après le commit dans `confirmer_booking_gratuit` (direct gratuit, demande gratuite acceptée) et `creer_booking_par_admin` |
| `BaseBillet/triggers.py` | `trigger_C` : mail demandé au passage à « payé », une seule fois (webhook rejoué) |
| `BaseBillet/services_commande.py` | Panier gratuit : mail demandé pour chaque réservation de ressource |
| `booking/views.py` | `admin_accept` : le mail « acceptée » ne part que pour une demande payante (ou le renvoi du lien) |
| `Administration/admin/resources.py` | Commentaire : le nouveau champ est du texte riche (éditeur WYSIWYG déjà en place) |
| `tests/pytest/test_mail_confirmation_booking.py` | Nouveau : texte de la ressource dans le mail, sans texte, direct gratuit, paiement (un seul mail), réservation posée par l'admin |
| `tests/pytest/test_booking_validation_manuelle.py` | Demande gratuite acceptée : attend le mail de confirmation ; test du mail « acceptée » gratuit retiré |

### Captures / Screenshots
![Le mail « Votre réservation est confirmée », avec le texte de la ressource](images/2026-12-16-mail-confirmation-reservation-ressource/02-mail-reservation-confirmee.jpg)
![Fiche d'une ressource : le champ Texte du mail de confirmation](images/2026-12-16-mail-confirmation-reservation-ressource/01-fiche-ressource-texte-du-mail.jpg)

### Documentation

Nouvelle section **Réservation de ressources** dans le guide des lieux, avec quatre pages : présentation du module (merci à Joris Rehm et à La Fabrique), mise en place d'une ressource (produit, calendrier, période d'ouverture, fiche et texte du mail), parcours de la personne qui réserve (créneaux, panier, mails, annulation) et gestion des réservations (validation des demandes, réservation posée par l'équipe, blocage).
/ New "Resource booking" section in the venue guide, four pages: module overview (thanks to Joris Rehm and La Fabrique), setting up a resource, the booker's journey, managing bookings.

Pages créées le 2026-12-16 sur EmDash : `reservation-de-ressources`, `creer-une-ressource-a-reserver`, `reserver-une-ressource-cote-public`, `gerer-les-reservations-de-ressources`. 15 captures, prises sur la base de dev (compte de démo Alex Durand `demo-ventes@example.com`, tarif « Résidence (sur demande) » ajouté à la salle de résidence pour montrer la validation manuelle).

---

## Comment tester (a la main) / Manual test

Avant de tester : relancer Celery (`rsc` dans byobu), sinon il garde l'ancien code des tâches. Les mails se lisent sur https://mailpit.tibillet.localhost.

### Test 1 — le texte de la ressource
1. Admin › **Réservation de ressources** › **Ressources** › ouvrir une ressource.
2. Écrire un texte dans **Texte du mail de confirmation**, enregistrer.
3. Réserver un créneau gratuit de cette ressource sur la page publique **Ressources**.
4. Le mail « Votre réservation est confirmée » contient le texte.

### Test 2 — réservation payée
1. Réserver un créneau payant, payer avec la carte de test `4242 4242 4242 4242`.
2. Un seul mail « Votre réservation est confirmée », avec la ligne **Montant payé**.

### Test 3 — demande à validation manuelle
1. Tarif payant à validation manuelle : l'admin accepte → mail « Votre demande de réservation est acceptée » (bouton « Payer ma réservation »). Après le paiement → mail « Votre réservation est confirmée ».
2. Tarif gratuit à validation manuelle : l'admin accepte → un seul mail, « Votre réservation est confirmée ».

### Test 4 — réservation posée par l'admin
1. Admin › **Réservations** › **+** : poser une réservation payée sur place pour une personne.
2. La personne reçoit « Votre réservation est confirmée ».

### Test automatique
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_mail_confirmation_booking.py tests/pytest/test_booking_validation_manuelle.py -q
```
