"""
Tests du prix affiché sur la carte d'une ressource (liste /booking/).
/ Tests of the price shown on a resource card (/booking/ list).

LOCALISATION : tests/pytest/test_booking_carte_prix.py

Code testé : booking/views.py, libelle_prix_de_la_carte_d_une_ressource.
Le prix est horaire en base. La carte affiche le prix d'un créneau quand toutes les
ouvertures ont la même durée, sinon le prix horaire avec « / h ».
/ The DB price is hourly. The card shows the per-slot price when every opening has
the same duration, otherwise the hourly price with "/ h".

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_booking_carte_prix.py -v
"""

import datetime

import pytest
from django.utils import translation
from django_tenants.utils import tenant_context

from fabriques_panier import ajouter_un_tarif, client_connecte, creer_ressource_avec_tarif

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les signaux activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Signals activate the venue language without resetting it."""
    yield
    translation.deactivate()


def _libelle_de_la_carte_en_francais(ressource):
    from booking.views import libelle_prix_de_la_carte_d_une_ressource

    with translation.override("fr"):
        return libelle_prix_de_la_carte_d_une_ressource(ressource)


def test_la_carte_affiche_la_fourchette_par_creneau_de_trois_heures(tenant):
    # 15 et 20 €/h, créneaux de 180 minutes : 45 et 60 € le créneau.
    # / 15 and 20 €/h, 180-minute slots: 45 and 60 € per slot.
    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="15.00", duree_du_creneau_en_minutes=180)
        ajouter_un_tarif(location.produit, prix="20.00", nom="Soutien")

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "De 45 à 60 € / créneau"


def test_la_carte_arrondit_le_creneau_comme_le_formulaire(tenant):
    # 10 €/h pour 40 minutes : 6,666… arrondi à 6,67 €, comme le formulaire.
    # / 10 €/h for 40 minutes: rounded to 6.67 €, like the booking form.
    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="10.00", duree_du_creneau_en_minutes=40)

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "6,67 € / créneau"


def test_la_carte_affiche_le_minimum_du_prix_libre_par_creneau(tenant):
    # Prix libre dès 5 €/h, créneaux de 180 minutes : dès 15 € le créneau.
    # / Open price from 5 €/h, 180-minute slots: from 15 € per slot.
    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(
            prix="5.00", prix_libre=True, duree_du_creneau_en_minutes=180,
        )

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "Prix libre dès 15 € / créneau"


def test_la_carte_d_un_tarif_fixe_et_d_un_prix_libre_affiche_les_deux(tenant):
    # 20 €/h fixe + prix libre dès 15 €/h, créneaux de 180 minutes : le tarif fixe
    # (60 € le créneau) reste visible, suivi de « ou prix libre ».
    # / Fixed + open price: the fixed price stays visible, then "ou prix libre".
    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="20.00", duree_du_creneau_en_minutes=180)
        ajouter_un_tarif(location.produit, prix="15.00", nom="Soutien", free_price=True)

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "60 € / créneau, ou prix libre"


def test_la_carte_de_plusieurs_tarifs_fixes_et_d_un_prix_libre_affiche_la_fourchette(tenant):
    # 15 et 20 €/h fixes + prix libre, créneaux de 180 minutes : 45 à 60 € le créneau.
    # / Several fixed prices + open price: range of the fixed prices, then "ou prix libre".
    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="15.00", duree_du_creneau_en_minutes=180)
        ajouter_un_tarif(location.produit, prix="20.00", nom="Plein tarif")
        ajouter_un_tarif(location.produit, prix="5.00", nom="Soutien", free_price=True)

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "De 45 à 60 € / créneau, ou prix libre"


def test_la_carte_d_un_tarif_fixe_et_d_un_prix_libre_en_horaire(tenant):
    # Durées mélangées (60 et 180 minutes) : prix horaire, avec « ou prix libre ».
    # / Mixed durations: hourly price, then "ou prix libre".
    from booking.models import OpeningEntry

    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="20.00", duree_du_creneau_en_minutes=60)
        ajouter_un_tarif(location.produit, prix="15.00", nom="Soutien", free_price=True)
        OpeningEntry.objects.create(
            weekly_opening=location.ressource.weekly_opening,
            weekday=0,
            start_time=datetime.time(20, 0),
            slot_duration_minutes=180,
            slot_count=1,
        )

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "20 € / h, ou prix libre"


def test_un_tarif_fixe_gratuit_ne_compte_pas_a_cote_d_un_prix_libre(tenant):
    # Tarif fixe à 0 € + prix libre dès 5 €/h : pas de « Gratuit, ou prix libre ».
    # La règle commune s'applique : le plus bas des montants vaut 0, donc « Prix libre ».
    # / A free fixed price next to an open price: common rule, "Prix libre".
    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="0.00", duree_du_creneau_en_minutes=180)
        ajouter_un_tarif(location.produit, prix="5.00", nom="Soutien", free_price=True)

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "Prix libre"


def test_la_carte_affiche_le_prix_horaire_quand_les_durees_sont_melangees(tenant):
    # Une ouverture de 60 minutes et une de 180 : pas de créneau unique, prix à l'heure.
    # / Mixed slot durations: no single slot, hourly price.
    from booking.models import OpeningEntry

    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="15.00", duree_du_creneau_en_minutes=60)
        OpeningEntry.objects.create(
            weekly_opening=location.ressource.weekly_opening,
            weekday=0,
            start_time=datetime.time(20, 0),
            slot_duration_minutes=180,
            slot_count=1,
        )

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "15 € / h"


def test_la_carte_gratuite_n_a_pas_d_unite(tenant):
    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="0.00", duree_du_creneau_en_minutes=180)

        libelle = _libelle_de_la_carte_en_francais(location.ressource)

    assert libelle == "Gratuit"


def test_la_page_booking_affiche_le_prix_par_creneau_sur_la_carte(tenant):
    # Deux ressources : la liste ne redirige pas vers une ressource unique.
    # / Two resources: the list does not redirect to a single resource.
    with tenant_context(tenant):
        location = creer_ressource_avec_tarif(prix="15.00", duree_du_creneau_en_minutes=180)
        creer_ressource_avec_tarif(prix="10.00")

        with translation.override("fr"):
            reponse = client_connecte().get("/booking/", HTTP_ACCEPT_LANGUAGE="fr")

    assert reponse.status_code == 200
    contenu = reponse.content.decode()
    assert f'data-testid="ressource-card-prix-{location.ressource.pk}">45 € / créneau<' in contenu
