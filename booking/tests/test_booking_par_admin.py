"""
Réservation posée par un administrateur : sur place (payée sans Stripe) ou blocage.
/ Booking placed by an admin: on site (paid without Stripe) or a block.

LOCALISATION : booking/tests/test_booking_par_admin.py

Code testé : booking/booking_engine.py, creer_booking_par_admin() et
verifier_que_l_admin_peut_poser_sur().

Lancement / Run:
    docker exec lespass_django poetry run pytest booking/tests/test_booking_par_admin.py -v
"""
import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import transaction
from django_tenants.utils import tenant_context

from booking.tests.test_booking_engine import (
    TEST_PREFIX,
    _get_test_user,
    _make_calendar,
    _make_resource,
    _make_weekly_opening,
    _aware,
)


def _creer_salle(nom, capacity=1):
    """
    Salle SANS aucun créneau hebdomadaire : l'admin doit pouvoir réserver quand même.
    Le produit reçoit un tarif de 10 €/h.
    / Room with NO weekly slot: the admin must be able to book anyway. Price 10 €/h.
    """
    from BaseBillet.models import Price

    salle = _make_resource(nom, _make_calendar(nom), _make_weekly_opening(nom), capacity=capacity)
    tarif = Price.objects.create(
        product=salle.product, name="Tarif horaire", prix=Decimal("10.00"), publish=True,
    )
    return salle, tarif


def _deux_heures_dans_le_futur():
    debut = _aware(2030, 1, 7, 14, 0)
    return debut, debut + datetime.timedelta(hours=2)


@pytest.fixture
def salle_et_tarif(tenant):
    """
    Tout est créé dans une transaction annulée à la fin du test : une vente réglée ne
    peut pas être supprimée (registre comptable), donc on ne la crée jamais pour de vrai.
    / Everything is created in a transaction rolled back at the end: a settled sale
    cannot be deleted (accounting ledger).
    """
    with tenant_context(tenant):
        with transaction.atomic():
            yield _creer_salle(f"admin {uuid4().hex[:8]}")
            transaction.set_rollback(True)


def test_reservation_sur_place_hors_planning_payee_en_especes(tenant, salle_et_tarif):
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
        # 10 €/h pendant 2 h = 20 €, ligne validée, règlement en espèces.
        assert booking.total_paid() == Decimal("20.00")
        ligne = booking.lignearticles.get()
        assert ligne.status == LigneArticle.VALID
        assert ligne.payment_method == PaymentMethod.CASH


def test_reservation_sur_place_avec_montant_saisi(tenant, salle_et_tarif):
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


def test_reservation_offerte_est_gratuite(tenant, salle_et_tarif):
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import creer_booking_par_admin
    from booking.models import Booking

    salle, tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        booking = creer_booking_par_admin(
            resource=salle, start_datetime=debut, end_datetime=fin,
            administrateur=_get_test_user(), member=_get_test_user(),
            price=tarif, payment_method=PaymentMethod.FREE,
        )
        assert booking.status in (Booking.FREERES, Booking.FREERES_USERACTIV)


def test_blocage_occupe_la_ressource_sans_vente(tenant, salle_et_tarif):
    from booking.booking_engine import creer_booking_par_admin, verifier_que_l_admin_peut_poser_sur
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
        # La ressource est maintenant prise : une réservation est refusée.
        refus = verifier_que_l_admin_peut_poser_sur(salle, debut, fin, bloquer=False)
        assert refus is not None


def test_blocage_prend_toute_la_capacite(tenant):
    from booking.booking_engine import (
        Interval, compute_remaining_capacity, creer_booking_par_admin,
    )
    from booking.models import Booking

    with tenant_context(tenant):
        with transaction.atomic():
            salle, _tarif = _creer_salle(f"capacite {uuid4().hex[:8]}", capacity=3)
            debut, fin = _deux_heures_dans_le_futur()
            creer_booking_par_admin(
                resource=salle, start_datetime=debut, end_datetime=fin,
                administrateur=_get_test_user(), bloquer=True,
            )

            class _Creneau:
                interval = Interval(start=debut, end=debut + datetime.timedelta(hours=1))

            restant = compute_remaining_capacity(
                _Creneau(), salle.capacity, Booking.objects.filter(resource=salle),
            )
            assert restant == 0
            transaction.set_rollback(True)


def test_blocage_refuse_s_il_reste_une_reservation(tenant, salle_et_tarif):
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
    from booking.booking_engine import verifier_que_l_admin_peut_poser_sur

    salle, _tarif = salle_et_tarif
    debut, fin = _deux_heures_dans_le_futur()
    with tenant_context(tenant):
        assert verifier_que_l_admin_peut_poser_sur(salle, fin, debut, bloquer=False) is not None
