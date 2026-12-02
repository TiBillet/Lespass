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
| `booking/tests/test_booking_par_admin.py` | Tests du moteur |
| `tests/pytest/test_booking_admin_ajout_reservation.py` | Tests du formulaire d'ajout de l'admin |
| `booking/tests/fabriques.py` | `creer_salle_sans_creneau_avec_tarif_horaire` (salle sans créneau, 10 €/h) |

---

## Comment tester (a la main) / Manual test

Prérequis : `migrate_schemas` lancé (`booking.0011`), module « Réservation de ressources »
actif, une ressource avec un tarif horaire (exemple : 10 €/h), capacité 1.

### Test 1 — réservation sur place, payée en espèces
1. Admin > Réservations > Ajouter.
2. Type « Réservation pour une personne », choisir la ressource.
3. Vérifier que la liste « Tarif » ne propose que les tarifs de cette ressource.
4. Début demain 10:00, fin demain 12:00 (même hors des créneaux habituels).
5. Email d'une personne, le tarif, moyen de paiement « Espèces ». Laisser le montant vide.
6. Enregistrer. Attendu : la réservation apparaît avec le statut « Paid by user »,
   total payé 20 €. Aucun mail n'est envoyé.
7. Admin > Ventes : une vente d'origine admin, réglée en espèces, de 20 €.

### Test 2 — blocage de la ressource
1. Ajouter, type « Blocage de la ressource », la même ressource, après-demain 9:00 à 18:00,
   motif « Réparation ».
2. Attendu : statut « Ressource bloquée par un administrateur », le motif s'affiche sous
   la fiche, aucune vente.
3. Côté public (/booking/), les créneaux de cette période sont complets.
4. Le compte de l'admin (Mon compte > Mes réservations) n'affiche PAS ce blocage.
5. Lever le blocage : passer le statut à « Cancelled ». Les créneaux redeviennent libres.

### Test 3 — refus
1. Blocage sur la période du test 1 : refusé (« Il y a déjà 1 réservation(s)… »).
2. Réservation sur une période bloquée : refusée (« déjà complète ou bloquée »).
3. Fin avant le début : refusée.
4. Tarif à prix libre sans montant : erreur sur « Montant total payé ».

### Verifs automatiques
```bash
docker exec lespass_django poetry run pytest booking/tests/test_booking_par_admin.py \
  tests/pytest/test_booking_admin_ajout_reservation.py -v
```
