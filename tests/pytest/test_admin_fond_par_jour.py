"""
Fond par jour dans les listes de l'admin : événements et réservations de ressources.
/ One background per day in admin lists: events and resource bookings.

LOCALISATION : tests/pytest/test_admin_fond_par_jour.py

Code testé / Tested code :
- Administration/admin/mixins.py : FondParJourMixin
- Administration/admin_tenant.py : EventAdmin.display_datetime_with_weekday
- Administration/admin/resources.py : BookingAdmin.creneau_reserve

Lancer / Run : make test ARGS="tests/pytest/test_admin_fond_par_jour.py"
"""

import re
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from django.urls import reverse
from django.utils import timezone, translation
from django_tenants.utils import tenant_context

from fabriques_panier import creer_ressource_avec_tarif, creer_utilisateur

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les signaux activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Signals activate the venue language without resetting it."""
    yield
    translation.deactivate()


@pytest.fixture(autouse=True)
def _fuseau_de_paris():
    """Un fuseau différent d'UTC : sinon, le jour affiché et le jour en base seraient
    toujours les mêmes.
    / A non-UTC timezone, so that displayed day and stored day can differ."""
    with timezone.override("Europe/Paris"):
        yield


def a_l_heure_affichee(annee, mois, jour, heure, minute=0):
    """Une date écrite dans le fuseau actif. / A datetime in the active timezone."""
    return timezone.make_aware(datetime(annee, mois, jour, heure, minute))


def fonds_affiches(reponse):
    """Les fonds des lignes, de haut en bas. / Row backgrounds, top to bottom.

    « <span » est nécessaire : le CSS de la page contient aussi data-fond-du-jour.
    / "<span" is required: the page CSS also contains data-fond-du-jour."""
    assert reponse.status_code == 200
    return re.findall(r'<span[^>]*data-fond-du-jour="([^"]*)"', reponse.content.decode())


def creer_trois_evenements(prefixe):
    """Deux événements le lundi 5 mars 2035, un le mercredi 7. Le second du lundi est à
    0 h 30 : en UTC, il tombe la veille.
    / Two events on Monday, one on Wednesday. One is at 00:30: the day before in UTC."""
    from BaseBillet.models import Event

    Event.objects.create(
        name=f"{prefixe} B", datetime=a_l_heure_affichee(2035, 3, 5, 0, 30)
    )
    Event.objects.create(
        name=f"{prefixe} C", datetime=a_l_heure_affichee(2035, 3, 5, 20)
    )
    Event.objects.create(
        name=f"{prefixe} A", datetime=a_l_heure_affichee(2035, 3, 7, 20)
    )


def test_les_evenements_du_meme_jour_ont_le_meme_fond(tenant, admin_client):
    prefixe = f"Fond {uuid4()}"
    with tenant_context(tenant):
        creer_trois_evenements(prefixe)

    reponse = admin_client.get(
        reverse("staff_admin:BaseBillet_event_changelist"), {"q": prefixe}
    )

    assert fonds_affiches(reponse) == ["pastel_1", "pastel_1", "seul"]


def test_deux_journees_chargees_qui_se_suivent_ont_deux_pastels(tenant, admin_client):
    from BaseBillet.models import Event

    prefixe = f"Fond {uuid4()}"
    with tenant_context(tenant):
        for jour in (5, 6):
            for heure in (10, 20):
                Event.objects.create(
                    name=f"{prefixe} {jour} {heure}",
                    datetime=a_l_heure_affichee(2035, 3, jour, heure),
                )

    reponse = admin_client.get(
        reverse("staff_admin:BaseBillet_event_changelist"), {"q": prefixe}
    )

    assert fonds_affiches(reponse) == ["pastel_1", "pastel_1", "pastel_2", "pastel_2"]


def test_pas_de_fond_par_jour_quand_la_liste_est_triee_par_nom(tenant, admin_client):
    prefixe = f"Fond {uuid4()}"
    with tenant_context(tenant):
        creer_trois_evenements(prefixe)

    # Colonne 0 = « name » : cette liste n'a pas de colonne de cases à cocher.
    # / Column 0 is "name": this list has no checkbox column.
    reponse = admin_client.get(
        reverse("staff_admin:BaseBillet_event_changelist"), {"q": prefixe, "o": "0"}
    )

    assert fonds_affiches(reponse) == ["", "", ""]


def test_les_reservations_sont_triees_par_creneau_avec_un_fond_par_jour(
    tenant, admin_client
):
    from booking.models import Booking

    with tenant_context(tenant):
        ressource = creer_ressource_avec_tarif().ressource
        personne = creer_utilisateur()
        # Créées dans le désordre : l'ordre de la liste vient du créneau.
        # / Created out of order: the list order comes from the slot.
        for debut in (
            a_l_heure_affichee(2035, 3, 5, 10),
            a_l_heure_affichee(2035, 3, 7, 10),
            a_l_heure_affichee(2035, 3, 5, 14),
        ):
            Booking.objects.create(
                resource=ressource,
                user=personne,
                start_datetime=debut,
                slot_duration_minutes=60,
                slot_count=1,
                end_datetime=debut + timedelta(hours=1),
                status=Booking.FREERES_USERACTIV,
            )

    # Le filtre de dates isole les réservations de ce test.
    # / The date filter isolates this test's bookings.
    reponse = admin_client.get(
        reverse("staff_admin:booking_booking_changelist"),
        {"start_datetime__gte": "2035-03-05", "start_datetime__lt": "2035-03-08"},
    )

    debuts_affiches = [
        timezone.localtime(reservation.start_datetime).strftime("%d %H")
        for reservation in reponse.context["cl"].result_list
        if reservation.resource_id == ressource.pk
    ]
    assert debuts_affiches == ["07 10", "05 14", "05 10"]
    assert fonds_affiches(reponse) == ["seul", "pastel_1", "pastel_1"]
