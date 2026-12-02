"""
Formulaire d'ajout d'une réservation dans l'admin : réservation sur place ou blocage.
/ Admin add form for a booking: on-site booking or block.

LOCALISATION : tests/pytest/test_booking_admin_ajout_reservation.py

Code testé : Administration/admin/resources.py, BookingAddForm et BookingAdmin.
Le moteur appelé par le formulaire est testé à part :
booking/tests/test_booking_par_admin.py.

Chaque test poste le formulaire sur la page d'ajout, connecté comme admin du lieu
(fixture admin_client), dans une transaction annulée à la fin : une vente encaissée
ne se supprime pas (registre comptable).
/ Each test posts the form as a venue admin, inside a transaction rolled back at the end.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_booking_admin_ajout_reservation.py -v
"""
from uuid import uuid4

import pytest
from django.db import transaction
from django.urls import reverse
from django_tenants.utils import tenant_context

from booking.tests.fabriques import creer_salle_sans_creneau_avec_tarif_horaire


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """
    Une requête admin active la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / An admin request activates the venue language without resetting it.
    """
    from django.utils import translation

    yield
    translation.deactivate()


@pytest.fixture
def deux_salles(tenant):
    """
    Une salle avec son tarif, et une autre salle avec le sien.
    Tout est annulé à la fin du test (transaction.set_rollback).
    / A room with its rate, and another room with its own. Rolled back at the end.
    """
    with tenant_context(tenant):
        with transaction.atomic():
            salle, tarif = creer_salle_sans_creneau_avec_tarif_horaire(f"form {uuid4().hex[:8]}")
            _autre_salle, tarif_de_l_autre_salle = creer_salle_sans_creneau_avec_tarif_horaire(
                f"autre {uuid4().hex[:8]}"
            )
            yield {
                "salle": salle,
                "tarif": tarif,
                "tarif_de_l_autre_salle": tarif_de_l_autre_salle,
            }
            transaction.set_rollback(True)


def _donnees_du_formulaire(salle, **champs_en_plus):
    """
    Données d'une réservation de 10 h à 12 h, le 4 mars 2031, sur la salle donnée.
    / Form data for a booking from 10:00 to 12:00 on 2031-03-04 on the given room.
    """
    donnees = {
        "kind": "booking",
        "resource": salle.pk,
        "start_0": "2031-03-04", "start_1": "10:00:00",
        "end_0": "2031-03-04", "end_1": "12:00:00",
    }
    donnees.update(champs_en_plus)
    return donnees


def _poster_le_formulaire(admin_client, donnees):
    return admin_client.post(reverse("staff_admin:booking_booking_add"), donnees)


def test_la_page_d_ajout_s_affiche(deux_salles, admin_client):
    """
    La page d'ajout d'une réservation s'ouvre pour un admin du lieu.
    / The booking add page opens for a venue admin.
    """
    reponse = admin_client.get(reverse("staff_admin:booking_booking_add"))
    assert reponse.status_code == 200


def test_blocage_cree_par_le_formulaire(deux_salles, admin_client):
    """
    Un blocage posté par le formulaire crée un booking BLOCKED_BY_ADMIN sans vente.
    / A block posted by the form creates a BLOCKED_BY_ADMIN booking with no sale.
    """
    from booking.models import Booking

    donnees = _donnees_du_formulaire(deux_salles["salle"], kind="block", reason="Réparation")
    reponse = _poster_le_formulaire(admin_client, donnees)
    assert reponse.status_code == 302
    blocage = Booking.objects.get(resource=deux_salles["salle"])
    assert blocage.status == Booking.BLOCKED_BY_ADMIN
    assert blocage.lignearticles.count() == 0


def test_reservation_sur_place_creee_par_le_formulaire(deux_salles, admin_client):
    """
    Une réservation payée en espèces, postée par le formulaire, est créée payée : 20 €.
    / A cash booking posted by the form is created paid: 20 €.
    """
    from booking.models import Booking

    donnees = _donnees_du_formulaire(
        deux_salles["salle"],
        email=f"form-{uuid4().hex[:8]}@example.org",
        price=str(deux_salles["tarif"].pk),
        payment_method="CA",
    )
    reponse = _poster_le_formulaire(admin_client, donnees)
    assert reponse.status_code == 302
    reservation = Booking.objects.get(resource=deux_salles["salle"])
    assert reservation.status == Booking.PAID_BY_USER
    assert reservation.total_paid() == 20


def test_heure_saisie_comprise_comme_heure_du_lieu(deux_salles, admin_client):
    """
    10 h saisi dans le formulaire donne 10 h à l'heure du lieu. C'est TimezoneMiddleware
    (Customers/views.py) qui active le fuseau du lieu pour lire le formulaire.
    / 10:00 typed in the form means 10:00 in venue time (TimezoneMiddleware).
    """
    from BaseBillet.models import Configuration
    from booking.models import Booking

    donnees = _donnees_du_formulaire(deux_salles["salle"], kind="block")
    _poster_le_formulaire(admin_client, donnees)
    blocage = Booking.objects.get(resource=deux_salles["salle"])
    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    assert blocage.start_datetime.astimezone(fuseau_du_lieu).hour == 10


def test_reservation_sans_email_refusee(deux_salles, admin_client):
    """
    Une réservation sans email est refusée : erreur sur le champ, aucun booking créé.
    / A booking without email is refused: field error, no booking created.
    """
    from booking.models import Booking

    donnees = _donnees_du_formulaire(
        deux_salles["salle"], price=str(deux_salles["tarif"].pk), payment_method="CA",
    )
    reponse = _poster_le_formulaire(admin_client, donnees)
    assert reponse.status_code == 200
    assert "email" in reponse.context["adminform"].form.errors
    assert Booking.objects.filter(resource=deux_salles["salle"]).count() == 0


def test_reservation_sans_moyen_de_paiement_refusee(deux_salles, admin_client):
    """
    Une réservation sans moyen de paiement est refusée : erreur sur le champ, aucun
    booking créé.
    / A booking without payment method is refused: field error, no booking created.
    """
    from booking.models import Booking

    donnees = _donnees_du_formulaire(
        deux_salles["salle"], email="x@example.org", price=str(deux_salles["tarif"].pk),
    )
    reponse = _poster_le_formulaire(admin_client, donnees)
    assert reponse.status_code == 200
    assert "payment_method" in reponse.context["adminform"].form.errors
    assert Booking.objects.filter(resource=deux_salles["salle"]).count() == 0


def test_tarif_d_une_autre_ressource_refuse(deux_salles, admin_client):
    """
    Le tarif d'une autre salle est refusé, même posté à la main (le JS ne protège pas).
    / Another room's rate is refused, even when posted by hand (JS is no protection).
    """
    from booking.models import Booking

    donnees = _donnees_du_formulaire(
        deux_salles["salle"],
        email="x@example.org",
        price=str(deux_salles["tarif_de_l_autre_salle"].pk),
        payment_method="CA",
    )
    reponse = _poster_le_formulaire(admin_client, donnees)
    assert reponse.status_code == 200
    assert "price" in reponse.context["adminform"].form.errors
    assert Booking.objects.filter(resource=deux_salles["salle"]).count() == 0


def test_blocage_refuse_sur_une_periode_deja_reservee(deux_salles, admin_client):
    """
    Un blocage est refusé sur une période qui a déjà une réservation.
    / A block is refused over a period that already has a booking.
    """
    from booking.models import Booking

    reservation = _donnees_du_formulaire(
        deux_salles["salle"],
        email="x@example.org",
        price=str(deux_salles["tarif"].pk),
        payment_method="CA",
    )
    assert _poster_le_formulaire(admin_client, reservation).status_code == 302

    blocage = _donnees_du_formulaire(deux_salles["salle"], kind="block")
    reponse = _poster_le_formulaire(admin_client, blocage)
    assert reponse.status_code == 200
    assert Booking.objects.filter(resource=deux_salles["salle"]).count() == 1


def test_fin_avant_debut_refusee_par_le_formulaire(deux_salles, admin_client):
    """
    Une fin avant le début est refusée par une erreur générale du formulaire, et aucun
    booking n'est créé.
    / An end before the start is refused by a form-wide error, and no booking is created.
    """
    from booking.models import Booking

    donnees = _donnees_du_formulaire(deux_salles["salle"], kind="block", end_1="09:00:00")
    reponse = _poster_le_formulaire(admin_client, donnees)
    assert reponse.status_code == 200
    assert reponse.context["adminform"].form.non_field_errors()
    assert Booking.objects.filter(resource=deux_salles["salle"]).count() == 0


def test_adresse_marquee_en_erreur_refusee(deux_salles, admin_client):
    """
    Une adresse marquée en erreur (un ancien mail n'a pas été distribué) est refusée
    par une erreur sur le champ email, sans plantage, et aucun booking n'est créé.
    / An address flagged as failing is refused with a field error, no crash, no booking.
    """
    from AuthBillet.models import TibilletUser
    from booking.models import Booking

    adresse_en_erreur = f"rebond-{uuid4().hex[:8]}@example.org"
    TibilletUser.objects.create(
        email=adresse_en_erreur,
        username=adresse_en_erreur,
        espece=TibilletUser.TYPE_HUM,
        email_error=True,
    )
    donnees = _donnees_du_formulaire(
        deux_salles["salle"],
        email=adresse_en_erreur,
        price=str(deux_salles["tarif"].pk),
        payment_method="CA",
    )
    reponse = _poster_le_formulaire(admin_client, donnees)
    assert reponse.status_code == 200
    assert "email" in reponse.context["adminform"].form.errors
    assert Booking.objects.filter(resource=deux_salles["salle"]).count() == 0
