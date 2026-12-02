# Réservation d'une ressource par un administrateur / Resource booking by an admin

**Date :** 2026-12-02
**Migration :** Oui (`migrate_schemas --executor=multiprocessing`) — `booking.0011` (nouveau statut)

## Resume / Summary

**Quoi / What :** Admin > Réservations > Ajouter permet maintenant à un administrateur de
créer deux sortes de réservations sur une ressource partagée.
/ Admin > Bookings > Add now lets an admin create two kinds of booking on a shared resource.

1. **Réservation sur place** : une personne présente au lieu demande une ressource et paie
   sur place (espèces, CB, chèque… ou « offert »). L'admin saisit l'e-mail, le tarif, le moyen
   de paiement et, si besoin, le montant total (défaut : tarif horaire × durée). Même écriture
   comptable que la billetterie de l'admin. Pas de Stripe, pas de mail.
   / On-site booking: paid on site, same accounting as the admin ticket form. No Stripe, no mail.
2. **Blocage** : la ressource est indisponible (réparation, travaux). Nouveau statut
   `Booking.BLOCKED_BY_ADMIN`. Il prend toute la capacité sur sa période, sans vente. Le motif
   est rangé dans les réponses du formulaire. On le lève en passant le statut à « Cancelled ».
   / Block: new status taking the whole capacity over its period, no sale.

Début et fin sont libres, à l'heure du lieu : le planning hebdomadaire et les fermetures ne
s'appliquent pas à l'admin. La capacité reste respectée.
/ Start and end are free, in venue time: weekly schedule and closures do not apply to the admin.
Capacity is still enforced.

**Pourquoi / Why :** Demandes des lieux : réserver pour quelqu'un au comptoir, et bloquer une
ressource en travaux.

**Limite connue / Known limit :** une réservation admin et une réservation publique simultanées
sur la même ressource (quelques ms) peuvent sur-réserver d'une place. Voir
`TECH_DOC/SESSIONS/BOOKING/CHANTIER-02-prix-par-creneau.md`.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `booking/models.py` | Statut `BLOCKED_BY_ADMIN` |
| `booking/migrations/0011_booking_statut_bloque.py` | Migration du statut |
| `booking/booking_engine.py` | `creer_booking_par_admin`, `verifier_que_l_admin_peut_poser_sur`, un blocage prend toute la capacité |
| `Administration/admin/resources.py` | `BookingAddForm`, ajout autorisé, champs conditionnels |
| `Administration/static/admin/js/booking_price_by_resource.js` | Ne propose que les tarifs de la ressource choisie |
| `locale/fr`, `locale/en` | Traductions |
| `booking/tests/test_booking_par_admin.py`, `booking/tests/test_booking_admin_form.py` | Tests |

---
