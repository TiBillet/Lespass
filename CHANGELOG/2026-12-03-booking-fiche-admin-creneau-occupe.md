# Fiche admin d'une réservation : montant proposé et créneau occupé / Booking admin page: offered amount and busy slot

**Date :** 2026-12-03
**Migration :** Non

## Resume / Summary
**Quoi / What :** La fiche admin d'une réservation de ressource signale en haut de page (avertissements) les autres réservations de la même ressource sur le créneau (personne, e-mail, statut, horaire) et les événements du lieu au même moment (ceux qui bloquent la ressource sont marqués). Le panneau d'une demande à validation manuelle affiche le tarif et le montant ; pour un prix libre, le montant proposé par la personne, même à 0 €.
/ The resource booking admin page warns at the top about the resource's other bookings in the slot (person, email, status, time) and the venue's events at the same time. The manual validation panel shows the rate and amount; for a free price, the amount offered, even 0 €.

**Pourquoi / Why :** Avant de valider une demande, l'admin doit voir d'un coup d'œil ce qui occupe déjà le créneau et combien la personne propose de payer.
/ Before accepting a request, the admin needs a quick view of what already occupies the slot and how much the person offers.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/resources.py` | `BookingAdmin.changeform_view` : montant de la ligne dans le contexte, appel de `_avertir_si_le_creneau_est_occupe` en GET ; nouvelles méthodes `_horaire_lisible` et `_avertir_si_le_creneau_est_occupe` |
| `Administration/templates/admin/booking/actions_panel.html` | Ligne « Tarif … — montant proposé : X € » (`data-testid="booking-action-amount"`) |
| `tests/pytest/test_booking_validation_manuelle.py` | 3 tests : montant du prix libre, autres réservations, événements |

Nouvelles chaînes traduisibles (msgid FR) : 5. Workflow i18n à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

### Test 1 — montant d'une demande à prix libre
1. Une ressource avec un tarif à prix libre et à validation manuelle.
2. Côté public, réserver un créneau en proposant 20 € de l'heure.
3. Ouvrir la fiche de la réservation dans l'admin.
4. Le panneau « Demande de réservation » affiche « Tarif : … (prix libre) — montant proposé : 20,00 € ».
5. Refaire avec 0 € (si le minimum du tarif le permet) : la ligne affiche 0 €.

### Test 2 — autres réservations sur le créneau
1. Ressource de capacité 2. Deux personnes réservent le même créneau.
2. Ouvrir la fiche de l'une : un avertissement jaune en haut liste l'autre (nom, e-mail, statut, horaire), avec un lien vers sa fiche.
3. Un blocage admin sur le même créneau apparaît aussi, statut « Ressource bloquée par un administrateur ».
4. Une réservation annulée ou refusée n'apparaît pas.

### Test 3 — événements sur le créneau
1. Créer un événement qui chevauche le créneau d'une réservation, avec la ressource en « Ressource bloquée ».
2. Créer un autre événement au même moment, sans ressource bloquée.
3. Ouvrir la fiche de la réservation : un avertissement liste les deux, le premier marqué « bloque cette ressource ».
4. Une action bénévole au même moment n'apparaît pas.

### Test 4 — pas de doublon après enregistrement
1. Sur une fiche avec avertissements, cliquer « Enregistrer et continuer ».
2. Les avertissements ne sont affichés qu'une fois.

### Verifs DB / Playwright
- `docker exec lespass_django poetry run pytest tests/pytest/test_booking_validation_manuelle.py -k fiche_admin -v`
