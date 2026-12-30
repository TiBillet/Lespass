"""
Tests de la route qui teste une clé API : GET /api/user/keytest/.
/ Tests of the API key check route.

LOCALISATION : tests/pytest/test_cle_api_keytest.py

Code testé / Tested code : AuthBillet/views.py (test_api_key)

Un outil externe (n8n, par exemple) appelle cette route quand on enregistre la clé. Elle
distingue une clé inconnue (403) d'une clé valide à qui il manque un droit (200, avec la
liste des droits).
/ Tells an unknown key (403) from a valid key that lacks a right (200, with its rights).

Lancer / Run : make test ARGS="tests/pytest/test_cle_api_keytest.py"
"""

import pytest
from django_tenants.utils import tenant_context
from rest_framework.test import APIClient

from BaseBillet.models import Configuration
from fabriques_cle_api import client_avec_une_cle_api

pytestmark = pytest.mark.django_db

ROUTE = "/api/user/keytest/"


def test_une_cle_sans_aucun_droit_est_reconnue(tenant):
    reponse = client_avec_une_cle_api(tenant).get(ROUTE)

    assert reponse.status_code == 200, reponse.content
    with tenant_context(tenant):
        nom_du_lieu = Configuration.get_solo().organisation
    assert nom_du_lieu
    assert reponse.json()["organisation"] == nom_du_lieu
    assert not any(reponse.json()["auth"].values())


def test_les_droits_de_la_cle_sont_donnes(tenant):
    reponse = client_avec_une_cle_api(tenant, webhook=True, membership=True).get(ROUTE)

    droits = reponse.json()["auth"]
    assert droits["webhook"] is True
    assert droits["membership"] is True
    assert droits["reservation"] is False


def test_une_cle_inconnue_est_refusee():
    client = APIClient(HTTP_HOST="lespass.tibillet.localhost")
    reponse = client.get(ROUTE, HTTP_AUTHORIZATION="Api-Key inconnue.inconnue")
    assert reponse.status_code == 403


@pytest.mark.parametrize(
    "ip_de_la_cle, la_cle_marche_depuis_cette_adresse",
    [
        (None, True),
        ("203.0.113.7", True),
        ("198.51.100.1", False),
    ],
)
def test_ip_valid_dit_si_la_cle_marche_depuis_cette_adresse(
    tenant, ip_de_la_cle, la_cle_marche_depuis_cette_adresse
):
    client = client_avec_une_cle_api(tenant, ip=ip_de_la_cle)

    reponse = client.get(ROUTE, HTTP_X_REAL_IP="203.0.113.7")

    assert reponse.json()["ip_request"] == "203.0.113.7"
    assert reponse.json()["ip_valid"] is la_cle_marche_depuis_cette_adresse
