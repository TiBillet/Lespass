"""
Formulaire d'ajout d'une réservation dans l'admin (réservation sur place ou blocage).
/ Admin add form for a booking (on-site booking or block).

LOCALISATION : booking/tests/test_booking_admin_form.py

Code testé : Administration/admin/resources.py, BookingAddForm et BookingAdmin.
Chaque test poste le formulaire sur /admin/booking/booking/add/, dans une transaction
annulée à la fin (une vente réglée ne se supprime pas).
/ Each test posts the form inside a transaction rolled back at the end.

Lancement / Run:
    docker exec lespass_django poetry run pytest booking/tests/test_booking_admin_form.py -v
"""
from uuid import uuid4

import pytest
from django.db import transaction
from django.test import Client
from django_tenants.utils import tenant_context

from booking.tests.test_booking_par_admin import _creer_salle

URL_AJOUT = "/admin/booking/booking/add/"


@pytest.fixture
def contexte(tenant):
    """
    Une salle avec son tarif, une autre salle avec le sien, et un client admin connecté.
    / A room with its rate, another room with its own, and a logged-in admin client.
    """
    from AuthBillet.models import TibilletUser

    with tenant_context(tenant):
        with transaction.atomic():
            salle, tarif = _creer_salle(f"form {uuid4().hex[:8]}")
            autre_salle, autre_tarif = _creer_salle(f"autre {uuid4().hex[:8]}")
            administrateur = TibilletUser.objects.filter(is_superuser=True).first()
            client = Client(HTTP_HOST=tenant.get_primary_domain().domain)
            client.force_login(administrateur)
            yield {
                "client": client,
                "salle": salle,
                "tarif": tarif,
                "autre_tarif": autre_tarif,
            }
            transaction.set_rollback(True)


def _donnees(salle, **en_plus):
    donnees = {
        "kind": "booking",
        "resource": salle.pk,
        "start_0": "2031-03-04", "start_1": "10:00:00",
        "end_0": "2031-03-04", "end_1": "12:00:00",
    }
    donnees.update(en_plus)
    return donnees


def _poster(contexte, donnees):
    return contexte["client"].post(URL_AJOUT, donnees, secure=True)


def test_la_page_d_ajout_s_affiche(contexte):
    reponse = contexte["client"].get(URL_AJOUT, secure=True)
    assert reponse.status_code == 200


def test_blocage_cree_par_le_formulaire(contexte):
    from booking.models import Booking

    donnees = _donnees(contexte["salle"], kind="block", reason="Réparation")
    reponse = _poster(contexte, donnees)
    assert reponse.status_code == 302
    blocage = Booking.objects.get(resource=contexte["salle"])
    assert blocage.status == Booking.BLOCKED_BY_ADMIN
    assert blocage.lignearticles.count() == 0


def test_reservation_sur_place_creee_par_le_formulaire(contexte):
    from booking.models import Booking

    donnees = _donnees(
        contexte["salle"],
        email=f"form-{uuid4().hex[:8]}@example.org",
        price=str(contexte["tarif"].pk),
        payment_method="CA",
    )
    reponse = _poster(contexte, donnees)
    assert reponse.status_code == 302
    reservation = Booking.objects.get(resource=contexte["salle"])
    assert reservation.status == Booking.PAID_BY_USER
    assert reservation.total_paid() == 20


def test_heure_saisie_comprise_comme_heure_du_lieu(contexte):
    from booking.models import Booking
    from BaseBillet.models import Configuration

    donnees = _donnees(contexte["salle"], kind="block")
    _poster(contexte, donnees)
    blocage = Booking.objects.get(resource=contexte["salle"])
    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    assert blocage.start_datetime.astimezone(fuseau_du_lieu).hour == 10


def test_reservation_sans_email_refusee(contexte):
    from booking.models import Booking

    donnees = _donnees(
        contexte["salle"], price=str(contexte["tarif"].pk), payment_method="CA",
    )
    reponse = _poster(contexte, donnees)
    assert reponse.status_code == 200
    assert "email" in reponse.context["adminform"].form.errors
    assert Booking.objects.filter(resource=contexte["salle"]).count() == 0


def test_reservation_sans_moyen_de_paiement_refusee(contexte):
    donnees = _donnees(
        contexte["salle"], email="x@example.org", price=str(contexte["tarif"].pk),
    )
    reponse = _poster(contexte, donnees)
    assert reponse.status_code == 200
    assert "payment_method" in reponse.context["adminform"].form.errors


def test_tarif_d_une_autre_ressource_refuse(contexte):
    from booking.models import Booking

    donnees = _donnees(
        contexte["salle"],
        email="x@example.org",
        price=str(contexte["autre_tarif"].pk),
        payment_method="CA",
    )
    reponse = _poster(contexte, donnees)
    assert reponse.status_code == 200
    assert "price" in reponse.context["adminform"].form.errors
    assert Booking.objects.filter(resource=contexte["salle"]).count() == 0


def test_blocage_refuse_sur_une_periode_deja_reservee(contexte):
    from booking.models import Booking

    reservation = _donnees(
        contexte["salle"],
        email="x@example.org",
        price=str(contexte["tarif"].pk),
        payment_method="CA",
    )
    assert _poster(contexte, reservation).status_code == 302

    blocage = _donnees(contexte["salle"], kind="block")
    reponse = _poster(contexte, blocage)
    assert reponse.status_code == 200
    assert Booking.objects.filter(resource=contexte["salle"]).count() == 1


def test_fin_avant_debut_refusee_par_le_formulaire(contexte):
    donnees = _donnees(contexte["salle"], kind="block", end_1="09:00:00")
    reponse = _poster(contexte, donnees)
    assert reponse.status_code == 200
