"""
Tests de l'appairage des appareils par la landing.
/ Device pairing through the landing.

LOCALISATION : tests/pytest/test_landing_appairage.py
Code testé :
- TiBillet/urls_tenants.py : route `/api/discovery/claim/` ;
- discovery/views.py : `ClaimPinView`, réponse sur la racine et la landing seulement.
Spec : TECH_DOC/SESSIONS/LANDING_PUBLIQUE/SPEC.md, §3.6

Le lieu `lespass` joue la landing dans une transaction annulée à la fin du test.
Le terminal appairé appartient à un AUTRE lieu : la landing reçoit les PIN de tout le
réseau. / `lespass` plays the landing. The paired terminal belongs to ANOTHER venue.
"""

import pytest
from django.test import Client as ClientDeTest
from django_tenants.utils import tenant_context

from Customers.models import Client
from discovery.models import PairingDevice
from fabriques_panier import identifiant_unique

pytestmark = pytest.mark.django_db

ADRESSE_DE_L_APPAIRAGE = "/api/discovery/claim/"


@pytest.fixture(autouse=True)
def limite_des_essais_neutralisee(monkeypatch):
    """
    La limite d'essais compte dans le cache partagé, que la transaction n'annule pas.
    / The attempt limit counts in the shared cache, which is not rolled back.
    """
    from discovery.views import ClaimPinView

    monkeypatch.setattr(ClaimPinView, "throttle_classes", [])


@pytest.fixture
def lieu_lespass():
    return Client.objects.get(schema_name="lespass")


@pytest.fixture
def lespass_est_la_landing(lieu_lespass):
    lieu_lespass.categorie = Client.LANDING
    lieu_lespass.save()
    return lieu_lespass


@pytest.fixture
def lieu_du_terminal():
    return Client.objects.get(schema_name="festival")


@pytest.fixture
def code_pin(lieu_du_terminal):
    """Un terminal du festival, qui attend son appareil. / A terminal awaiting pairing."""
    from discovery.services import fabriquer_le_code_pin_d_appairage
    from laboutik.models import Terminal

    with tenant_context(lieu_du_terminal):
        terminal = Terminal.objects.create(name=f"Terminal {identifiant_unique()}")
        appareil = fabriquer_le_code_pin_d_appairage(terminal)
    return appareil.pin_code


def _envoyer_le_code_pin(tenant, code_pin):
    """Poste le PIN sur le domaine du tenant. / Posts the PIN to the tenant's domain."""
    navigateur = ClientDeTest(HTTP_HOST=tenant.get_primary_domain().domain)
    return navigateur.post(
        ADRESSE_DE_L_APPAIRAGE,
        data={"pin_code": str(code_pin)},
        content_type="application/json",
    )


def _verifier_l_appairage(reponse, code_pin, lieu_du_terminal):
    assert reponse.status_code == 200, reponse.content
    domaine_du_lieu = lieu_du_terminal.get_primary_domain().domain
    assert reponse.json()["server_url"] == f"https://{domaine_du_lieu}"
    assert reponse.json()["api_key"]
    assert not PairingDevice.objects.filter(pin_code=code_pin).exists()


def test_la_landing_appaire_le_terminal_d_un_autre_lieu(
    lespass_est_la_landing, lieu_du_terminal, code_pin
):
    reponse = _envoyer_le_code_pin(lespass_est_la_landing, code_pin)
    _verifier_l_appairage(reponse, code_pin, lieu_du_terminal)


def test_le_schema_public_appaire_toujours(lieu_du_terminal, code_pin):
    schema_public = Client.objects.get(categorie=Client.ROOT)
    reponse = _envoyer_le_code_pin(schema_public, code_pin)
    _verifier_l_appairage(reponse, code_pin, lieu_du_terminal)


def test_un_lieu_ordinaire_repond_404_et_ne_consomme_pas_le_pin(lieu_lespass, code_pin):
    """
    La route existe sur un lieu : le 404 vient de la vue, pas d'une route absente.
    / The route exists on a venue: the 404 comes from the view.
    """
    from django.urls import resolve

    route = resolve(ADRESSE_DE_L_APPAIRAGE, urlconf="TiBillet.urls_tenants")
    assert route.url_name == "discovery-claim"

    reponse = _envoyer_le_code_pin(lieu_lespass, code_pin)

    assert reponse.status_code == 404
    assert PairingDevice.objects.filter(
        pin_code=code_pin, claimed_at__isnull=True
    ).exists()
