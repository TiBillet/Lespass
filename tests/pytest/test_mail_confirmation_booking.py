"""
Tests du mail « réservation confirmée » d'une ressource, et de son texte personnalisé.
/ Tests of the "booking confirmed" mail of a resource, and of its custom text.

LOCALISATION : tests/pytest/test_mail_confirmation_booking.py

RÈGLE MÉTIER TESTÉE
Quand une réservation de ressource devient confirmée (gratuite ou payée), la personne
reçoit un mail, une seule fois. Le mail contient le texte de la ressource
(`Resource.texte_du_mail_de_confirmation`), s'il y en a un.
/ When a resource booking becomes confirmed (free or paid), the person gets one mail,
carrying the resource text if any.

CODE PARCOURU / CODE EXERCISED
- booking/tasks.py — send_booking_confirmed_user ;
- booking/booking_engine.py — confirmer_booking_gratuit, creer_booking_par_admin ;
- BaseBillet/triggers.py — trigger_C (paiement Stripe reçu).

SIMULATIONS
Chaque test est marqué `django_db` : la transaction est annulée à la fin (tests/PIEGES.md
13.1). Les tâches Celery sont interceptées par `taches_celery_enregistrees()`, jamais
envoyées. Les tâches demandées en `transaction.on_commit` sont lancées par
`django_capture_on_commit_callbacks(execute=True)` (tests/PIEGES.md 13.14). Le mail
lui-même est simulé (`send_email_generique` patché) : on lit son contexte.
/ Rolled-back transaction per test. Celery tasks intercepted. The mail sender is patched.

Lancer / Run : make test ARGS="tests/pytest/test_mail_confirmation_booking.py"
"""

import datetime
from unittest.mock import patch

import pytest
from django_tenants.utils import tenant_context

from fabriques_panier import (
    creer_ressource_avec_tarif,
    creer_utilisateur,
    noms_des_taches,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db

TACHE_DE_CONFIRMATION = "send_booking_confirmed_user"


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les tâches activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Tasks activate the venue language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`. `tenant_context` (et non `schema_context`) : la tâche lit le
    domaine du lieu.
    / The `lespass` venue. tenant_context: the task reads the venue domain.
    """
    with tenant_context(tenant):
        yield tenant


def reserver_le_premier_creneau(location, personne):
    """
    Réserve le premier créneau d'une heure, comme la réservation directe du site.
    / Books the first one-hour slot, like the direct booking on the website.
    """
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import validate_new_booking

    _est_cree, booking, _checkout_url = validate_new_booking(
        resource=location.ressource,
        start_datetime=location.debut_du_creneau,
        slot_duration_minutes=60,
        slot_count=1,
        member=personne,
        price=location.tarif,
        external_payment_method=PaymentMethod.STRIPE_NOFED,
    )
    return booking


def contexte_du_mail_de_confirmation(booking):
    """
    Lance la tâche du mail pour de vrai, avec l'envoi simulé, et rend son contexte.
    / Runs the mail task for real, with a faked sender, and returns its context.
    """
    from booking.tasks import send_booking_confirmed_user

    with patch("BaseBillet.tasks.send_email_generique") as envoi_du_mail:
        send_booking_confirmed_user(str(booking.pk))
    return envoi_du_mail.call_args.kwargs["context"]


# ---------------------------------------------------------------------------
# Le contenu du mail / The mail content
# ---------------------------------------------------------------------------


def test_le_mail_de_confirmation_porte_le_texte_de_la_ressource(lieu):
    location = creer_ressource_avec_tarif(prix="0.00")
    location.ressource.texte_du_mail_de_confirmation = (
        "<p>Le code de la porte est 1234.</p>"
    )
    location.ressource.save()
    booking = reserver_le_premier_creneau(location, creer_utilisateur())

    contexte = contexte_du_mail_de_confirmation(booking)

    assert "Le code de la porte est 1234." in contexte["main_text_2"]


def test_sans_texte_de_ressource_le_mail_part_sans_texte_en_plus(lieu):
    location = creer_ressource_avec_tarif(prix="0.00")
    booking = reserver_le_premier_creneau(location, creer_utilisateur())

    contexte = contexte_du_mail_de_confirmation(booking)

    assert contexte["main_text_2"] is None


# ---------------------------------------------------------------------------
# Quand le mail part / When the mail is sent
# ---------------------------------------------------------------------------


def test_une_reservation_directe_gratuite_demande_le_mail_de_confirmation(
    lieu, django_capture_on_commit_callbacks
):
    location = creer_ressource_avec_tarif(prix="0.00")

    with taches_celery_enregistrees() as taches_demandees:
        with django_capture_on_commit_callbacks(execute=True):
            reserver_le_premier_creneau(location, creer_utilisateur())

    assert noms_des_taches(taches_demandees) == [TACHE_DE_CONFIRMATION]


def test_un_paiement_recu_demande_le_mail_de_confirmation_une_seule_fois(
    lieu, django_capture_on_commit_callbacks
):
    """
    Le paiement Stripe arrive deux fois (webhook rejoué) : un seul mail.
    / The Stripe payment arrives twice (replayed webhook): one mail only.
    """
    from BaseBillet.triggers import TRIGGER_LigneArticlePaid_ActionByCategorie
    from booking.models import Booking

    location = creer_ressource_avec_tarif(prix="12.00")
    booking = reserver_le_premier_creneau(location, creer_utilisateur())
    Booking.objects.filter(pk=booking.pk).update(status=Booking.WAITING_PAYMENT)
    ligne_du_creneau = booking.lignearticles.get()

    with taches_celery_enregistrees() as taches_demandees:
        with django_capture_on_commit_callbacks(execute=True):
            TRIGGER_LigneArticlePaid_ActionByCategorie(ligne_du_creneau)
            TRIGGER_LigneArticlePaid_ActionByCategorie(ligne_du_creneau)

    assert noms_des_taches(taches_demandees).count(TACHE_DE_CONFIRMATION) == 1


def test_une_reservation_posee_par_l_admin_demande_le_mail_de_confirmation(
    lieu, django_capture_on_commit_callbacks
):
    """
    L'admin pose une réservation payée en espèces : la personne reçoit quand même le
    mail. Elle n'est pas toujours en face de l'admin (téléphone, mail…).
    / The admin books on someone's behalf: the person still gets the mail.
    """
    from BaseBillet.models import PaymentMethod
    from booking.booking_engine import creer_booking_par_admin

    location = creer_ressource_avec_tarif(prix="12.00")
    debut_du_creneau = location.debut_du_creneau

    with taches_celery_enregistrees() as taches_demandees:
        with django_capture_on_commit_callbacks(execute=True):
            creer_booking_par_admin(
                resource=location.ressource,
                start_datetime=debut_du_creneau,
                end_datetime=debut_du_creneau + datetime.timedelta(hours=1),
                administrateur=creer_utilisateur(),
                member=creer_utilisateur(),
                price=location.tarif,
                payment_method=PaymentMethod.CASH,
            )

    assert TACHE_DE_CONFIRMATION in noms_des_taches(taches_demandees)
