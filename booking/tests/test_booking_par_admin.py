"""
Réservation posée par un administrateur : sur place (payée sans Stripe) ou blocage.
/ Booking placed by an admin: on site (paid without Stripe) or a block.

LOCALISATION : booking/tests/test_booking_par_admin.py

Code testé : booking/booking_engine.py, creer_booking_par_admin() et
verifier_que_l_admin_peut_poser_sur().
Le formulaire de l'admin est testé à part :
tests/pytest/test_booking_admin_ajout_reservation.py.

Chaque test tourne dans une transaction annulée à la fin (fixture salle_et_tarif) :
une vente encaissée ne peut pas être supprimée (registre comptable), on ne la crée
donc jamais pour de vrai.
/ Each test runs in a transaction rolled back at the end: a settled sale cannot be
deleted (accounting ledger).

Lancement / Run:
    docker exec lespass_django poetry run pytest booking/tests/test_booking_par_admin.py -v
"""
import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import transaction
from django_tenants.utils import tenant_context

from booking.tests.fabriques import creer_salle_sans_creneau_avec_tarif_horaire
from booking.tests.test_booking_engine import _aware, _get_test_user


def _deux_heures_dans_le_futur():
    """
    Rend le début et la fin d'une période de 2 h, loin dans le futur.
    / Returns the start and end of a 2-hour period, far in the future.
    """
    debut = _aware(2030, 1, 7, 14, 0)
    return debut, debut + datetime.timedelta(hours=2)


@pytest.fixture
def salle_et_tarif(tenant):
    """
    Une salle de capacité 1, sans créneau, avec un tarif de 10 €/h.
    Tout est annulé à la fin du test (transaction.set_rollback).
    / A room of capacity 1, no slot, 10 €/h rate. Rolled back at the end.
    """
    with tenant_context(tenant):
        with transaction.atomic():
            yield creer_salle_sans_creneau_avec_tarif_horaire(f"admin {uuid4().hex[:8]}")
            transaction.set_rollback(True)


def test_reservation_sur_place_hors_planning_payee_en_especes(tenant, salle_et_tarif):
    """
    Une réservation payée en espèces, sur une salle sans créneau, est créée payée :
    20 € pour 2 h à 10 €/h, une ligne validée, réglée en espèces.
    / A cash booking on a room with no slot is created paid: 20 € for 2 h at 10 €/h.
    """
    from BaseBillet.models import LigneArticle, PaymentMethod
    from booking.booking_engine import creer_booking_par_admin
    from booking.models import Booking

    salle, tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        booking = creer_booking_par_admin(
            resource=salle, start_datetime=debut, end_datetime=fin,
            administrateur=_get_test_user(), member=_get_test_user(),
            price=tarif, payment_method=PaymentMethod.CASH,
        )
        assert booking.status == Booking.PAID_BY_USER
        assert booking.slot_duration_minutes == 120
        assert booking.slot_count == 1
        assert booking.total_paid() == Decimal("20.00")
        ligne_du_creneau = booking.lignearticles.get()
        assert ligne_du_creneau.status == LigneArticle.VALID
        assert ligne_du_creneau.payment_method == PaymentMethod.CASH


def test_reservation_sur_place_avec_montant_saisi(tenant, salle_et_tarif):
    """
    Le montant saisi par l'admin remplace le calcul tarif × durée.
    / The amount typed by the admin replaces the rate × duration computation.
    """
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import creer_booking_par_admin

    salle, tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        booking = creer_booking_par_admin(
            resource=salle, start_datetime=debut, end_datetime=fin,
            administrateur=_get_test_user(), member=_get_test_user(),
            price=tarif, payment_method=PaymentMethod.CASH, montant_total=Decimal("15.00"),
        )
        assert booking.total_paid() == Decimal("15.00")


def test_reservation_offerte_a_un_compte_neuf_est_gratuite_et_confirmee(tenant, salle_et_tarif):
    """
    Une réservation « offerte » à une personne dont le compte vient d'être créé (donc
    inactif) est gratuite et confirmée (FREERES_USERACTIV) : aucun mail de validation
    ne part sur ce chemin, « vérification en attente » resterait affiché pour toujours.
    / An "offered" booking for a brand-new (inactive) account is free and confirmed.
    """
    from AuthBillet.utils import get_or_create_user
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import creer_booking_par_admin
    from booking.models import Booking

    salle, tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        personne_au_compte_neuf = get_or_create_user(
            f"offert-{uuid4().hex[:8]}@example.org", send_mail=False,
        )
        assert personne_au_compte_neuf.is_active is False
        booking = creer_booking_par_admin(
            resource=salle, start_datetime=debut, end_datetime=fin,
            administrateur=_get_test_user(), member=personne_au_compte_neuf,
            price=tarif, payment_method=PaymentMethod.FREE,
        )
        assert booking.status == Booking.FREERES_USERACTIV
        assert booking.total_paid() == 0


def test_blocage_cree_sans_vente_avec_son_motif(tenant, salle_et_tarif):
    """
    Un blocage a le statut BLOCKED_BY_ADMIN, aucune ligne de vente, et garde son motif.
    / A block has the BLOCKED_BY_ADMIN status, no sale line, and keeps its reason.
    """
    from booking.booking_engine import creer_booking_par_admin
    from booking.models import Booking

    salle, _tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        blocage = creer_booking_par_admin(
            resource=salle, start_datetime=debut, end_datetime=fin,
            administrateur=_get_test_user(), bloquer=True, motif="Réparation",
        )
        assert blocage.status == Booking.BLOCKED_BY_ADMIN
        assert blocage.lignearticles.count() == 0
        assert blocage.custom_form == {"Motif": "Réparation"}


def test_reservation_refusee_sur_une_periode_bloquee(tenant, salle_et_tarif):
    """
    Une fois la salle bloquée, l'admin ne peut plus y poser de réservation.
    / Once the room is blocked, the admin cannot place a booking on it.
    """
    from booking.booking_engine import creer_booking_par_admin, verifier_que_l_admin_peut_poser_sur

    salle, _tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        creer_booking_par_admin(
            resource=salle, start_datetime=debut, end_datetime=fin,
            administrateur=_get_test_user(), bloquer=True,
        )
        refus = verifier_que_l_admin_peut_poser_sur(salle, debut, fin, bloquer=False)
        assert refus is not None


def test_blocage_prend_toute_la_capacite(tenant):
    """
    Sur une salle de capacité 3, un seul blocage ramène la capacité restante à 0.
    / On a room of capacity 3, a single block brings the remaining capacity to 0.
    """
    from booking.booking_engine import (
        Interval, compute_remaining_capacity, creer_booking_par_admin,
    )
    from booking.models import Booking

    with tenant_context(tenant):
        with transaction.atomic():
            salle, _tarif = creer_salle_sans_creneau_avec_tarif_horaire(
                f"capacite {uuid4().hex[:8]}", capacity=3,
            )
            debut, fin = _deux_heures_dans_le_futur()
            creer_booking_par_admin(
                resource=salle, start_datetime=debut, end_datetime=fin,
                administrateur=_get_test_user(), bloquer=True,
            )

            # Un créneau d'une heure au début du blocage.
            # / A one-hour slot at the start of the block.
            class _Creneau:
                interval = Interval(start=debut, end=debut + datetime.timedelta(hours=1))

            capacite_restante = compute_remaining_capacity(
                _Creneau(), salle.capacity, Booking.objects.filter(resource=salle),
            )
            assert capacite_restante == 0
            transaction.set_rollback(True)


def test_blocage_refuse_s_il_reste_une_reservation(tenant, salle_et_tarif):
    """
    Un blocage est refusé tant qu'une réservation existe sur la période.
    / A block is refused while a booking exists over the period.
    """
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import creer_booking_par_admin

    salle, tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        creer_booking_par_admin(
            resource=salle, start_datetime=debut, end_datetime=fin,
            administrateur=_get_test_user(), member=_get_test_user(),
            price=tarif, payment_method=PaymentMethod.CASH,
        )
        with pytest.raises(ValueError):
            creer_booking_par_admin(
                resource=salle, start_datetime=debut, end_datetime=fin,
                administrateur=_get_test_user(), bloquer=True,
            )


def test_fin_avant_debut_refusee(tenant, salle_et_tarif):
    """
    Une période dont la fin précède le début est refusée.
    / A period whose end comes before its start is refused.
    """
    from booking.booking_engine import verifier_que_l_admin_peut_poser_sur

    salle, _tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        refus = verifier_que_l_admin_peut_poser_sur(salle, fin, debut, bloquer=False)
        assert refus is not None


def test_reservation_refusee_quand_la_salle_est_pleine(tenant, salle_et_tarif):
    """
    Sur une salle de capacité 1 déjà réservée, une deuxième réservation est refusée.
    / On a capacity-1 room already booked, a second booking is refused.
    """
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import creer_booking_par_admin, verifier_que_l_admin_peut_poser_sur

    salle, tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        creer_booking_par_admin(
            resource=salle, start_datetime=debut, end_datetime=fin,
            administrateur=_get_test_user(), member=_get_test_user(),
            price=tarif, payment_method=PaymentMethod.CASH,
        )
        refus = verifier_que_l_admin_peut_poser_sur(salle, debut, fin, bloquer=False)
        assert refus is not None


def _salle_de_deux_places_reservee_de_14h_a_15h_puis_de_15h_a_16h():
    """
    Salle de 2 places : une personne de 14 h à 15 h, une autre de 15 h à 16 h.
    Il reste donc toujours une place libre entre 14 h et 16 h.
    Appeler dans un tenant_context et une transaction annulée.
    / 2-place room booked 14-15 and 15-16: one place is always free from 14 to 16.
    """
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import creer_booking_par_admin

    salle, tarif = creer_salle_sans_creneau_avec_tarif_horaire(
        f"deux places {uuid4().hex[:8]}", capacity=2,
    )
    debut, fin = _deux_heures_dans_le_futur()
    milieu = debut + datetime.timedelta(hours=1)
    creer_booking_par_admin(
        resource=salle, start_datetime=debut, end_datetime=milieu,
        administrateur=_get_test_user(), member=_get_test_user(),
        price=tarif, payment_method=PaymentMethod.CASH,
    )
    creer_booking_par_admin(
        resource=salle, start_datetime=milieu, end_datetime=fin,
        administrateur=_get_test_user(), member=_get_test_user(),
        price=tarif, payment_method=PaymentMethod.CASH,
    )
    return salle, tarif


def test_reservation_acceptee_si_les_reservations_ne_se_chevauchent_pas(tenant):
    """
    Salle de 2 places, réservée de 14 h à 15 h puis de 15 h à 16 h : une seule place
    est prise à la fois. L'admin peut donc poser 14 h - 16 h.
    / 2-place room booked 14-15 then 15-16: only one place is taken at a time, so
    the admin can place 14-16.
    """
    from booking.booking_engine import verifier_que_l_admin_peut_poser_sur

    with tenant_context(tenant):
        with transaction.atomic():
            salle, _tarif = _salle_de_deux_places_reservee_de_14h_a_15h_puis_de_15h_a_16h()
            debut, fin = _deux_heures_dans_le_futur()
            refus = verifier_que_l_admin_peut_poser_sur(salle, debut, fin, bloquer=False)
            assert refus is None
            transaction.set_rollback(True)


def test_reservation_refusee_si_deux_reservations_se_chevauchent(tenant):
    """
    Salle de 2 places : après 14 h - 15 h, 15 h - 16 h et une 3e réservation 14 h - 16 h,
    les deux places sont prises en même temps. Une 4e réservation est refusée.
    / 2-place room: with 14-15, 15-16 and a third booking 14-16, both places are taken
    at the same time. A fourth booking is refused.
    """
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import creer_booking_par_admin, verifier_que_l_admin_peut_poser_sur

    with tenant_context(tenant):
        with transaction.atomic():
            salle, tarif = _salle_de_deux_places_reservee_de_14h_a_15h_puis_de_15h_a_16h()
            debut, fin = _deux_heures_dans_le_futur()
            creer_booking_par_admin(
                resource=salle, start_datetime=debut, end_datetime=fin,
                administrateur=_get_test_user(), member=_get_test_user(),
                price=tarif, payment_method=PaymentMethod.CASH,
            )
            refus = verifier_que_l_admin_peut_poser_sur(salle, debut, fin, bloquer=False)
            assert refus is not None
            transaction.set_rollback(True)


def test_reservation_refusee_pendant_un_evenement_qui_occupe_la_salle(tenant, salle_et_tarif):
    """
    Un événement qui occupe la salle (Event.ressource_bloquee) empêche l'admin d'y
    poser une réservation sur la même période.
    / An event occupying the room prevents the admin from booking it at the same time.
    """
    from BaseBillet.models import Event
    from booking.booking_engine import verifier_que_l_admin_peut_poser_sur

    salle, _tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        Event.objects.create(
            name=f"concert {uuid4().hex[:8]}",
            datetime=debut,
            end_datetime=debut + datetime.timedelta(minutes=30),
            ressource_bloquee=salle,
        )
        refus = verifier_que_l_admin_peut_poser_sur(salle, debut, fin, bloquer=False)
        assert refus is not None


def test_blocage_accepte_pendant_un_evenement_qui_occupe_la_salle(tenant, salle_et_tarif):
    """
    Bloquer une salle pendant un événement est accepté : elle est déjà indisponible.
    / Blocking a room during an event is accepted: it is already unavailable.
    """
    from BaseBillet.models import Event
    from booking.booking_engine import verifier_que_l_admin_peut_poser_sur

    salle, _tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        Event.objects.create(
            name=f"concert {uuid4().hex[:8]}",
            datetime=debut,
            end_datetime=debut + datetime.timedelta(minutes=30),
            ressource_bloquee=salle,
        )
        refus = verifier_que_l_admin_peut_poser_sur(salle, debut, fin, bloquer=True)
        assert refus is None
