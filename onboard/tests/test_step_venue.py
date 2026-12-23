"""
Tests de l'étape « Votre lieu » : nom, adresse web, adresse facultative.
/ Tests for the "Your venue" step: name, web address, optional address.

LOCALISATION: onboard/tests/test_step_venue.py

C'est la dernière étape de saisie : un POST valide lance la création du lieu.
La tâche Celery est patchée : un `.delay()` part sinon vers le vrai broker.
/ Last input step: a valid POST starts the creation. Celery task is patched.

PIEGE : `WaitingConfiguration` vit dans le schema `meta` -> `schema_context("meta")`.
/ PITFALL: `WaitingConfiguration` lives in the `meta` schema.
"""

import time
from unittest.mock import patch

import pytest
from django.test import Client
from django_tenants.utils import schema_context

from MetaBillet.models import WaitingConfiguration


pytestmark = pytest.mark.onboard

DEV_HOST = "tibillet.localhost"

# La vue importe la tâche au moment de l'appel : patcher le module suffit.
# / The view imports the task at call time.
CHEMIN_DE_LA_TACHE = "onboard.tasks.create_tenant_from_draft.delay"


def _saisie_du_lieu(**champs):
    """
    Une saisie valide, sans adresse. Les champs passés remplacent ou complètent.
    Le pays est toujours posté : le widget carte le pré-remplit à « France ».
    / A valid input without address. Country is always posted by the map widget.
    """
    suffixe = int(time.time() * 1000000)
    saisie = {
        "name": f"Lieu Test {suffixe}",
        "slug": f"lieu-test-{suffixe}",
        "dns_choice": "tibillet.localhost",
        "street_address": "",
        "postal_code": "",
        "address_locality": "",
        "address_country": "France",
        "place_latitude": "",
        "place_longitude": "",
    }
    saisie.update(champs)
    return saisie


def _create_wc_at(step, client, cleanup=None, organisation="Venue Test"):
    """
    Crée un WaitingConfiguration confirmé (email_confirmed=True) positionné sur
    `step`, fixe la session du client de test et connecte l'utilisateur.
    / Create a confirmed WaitingConfiguration at `step`, pin the test client's
    session and log the user in.
    """
    unique_email = f"venue-{int(time.time() * 1000000)}@example.com"
    with schema_context("meta"):
        wc = WaitingConfiguration.objects.create(
            organisation=organisation,
            email=unique_email,
            dns_choice="tibillet.localhost",
            email_confirmed=True,
            current_step=step,
            phone="",
        )
    if cleanup is not None:
        cleanup(wc)

    session = client.session
    session["onboard_wc_uuid"] = str(wc.uuid)
    session.save()

    from onboard.tests.helpers import login_test_user_for_email
    login_test_user_for_email(client, unique_email)
    return wc


def test_venue_get_renders_form(cleanup_waiting_configs):
    """GET /onboard/venue/ (brouillon confirmé) -> 200 + formulaire « Votre lieu »."""
    client = Client(HTTP_HOST=DEV_HOST)
    _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)
    resp = client.get("/onboard/venue/")
    assert resp.status_code == 200
    assert b"onboard-venue-form" in resp.content


def test_votre_lieu_sans_adresse_lance_la_creation(cleanup_waiting_configs):
    """Nom et adresse web suffisent : le brouillon passe à « launch »."""
    client = Client(HTTP_HOST=DEV_HOST)
    wc = _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)
    saisie = _saisie_du_lieu()

    with patch(CHEMIN_DE_LA_TACHE) as creation_du_lieu:
        resp = client.post("/onboard/venue/", data=saisie)

    assert resp.status_code == 302
    assert resp["Location"] == "/onboard/launch/"
    creation_du_lieu.assert_called_once_with(wc_uuid=str(wc.uuid))
    with schema_context("meta"):
        wc.refresh_from_db()
    assert wc.organisation == saisie["name"]
    assert wc.slug == saisie["slug"]
    assert wc.current_step == WaitingConfiguration.STEP_LAUNCH
    assert wc.street_address == ""
    assert wc.latitude is None


def test_votre_lieu_garde_l_adresse_et_le_point_de_la_carte(cleanup_waiting_configs):
    """Adresse complète + point sur la carte : tout est gardé."""
    client = Client(HTTP_HOST=DEV_HOST)
    wc = _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)

    with patch(CHEMIN_DE_LA_TACHE):
        resp = client.post("/onboard/venue/", data=_saisie_du_lieu(
            street_address="1 rue Test", postal_code="97400",
            address_locality="St Denis", address_country="Réunion",
            place_latitude="-20.88", place_longitude="55.45",
        ))

    assert resp.status_code == 302
    with schema_context("meta"):
        wc.refresh_from_db()
    assert wc.street_address == "1 rue Test"
    assert wc.postal_code == "97400"
    assert wc.address_locality == "St Denis"
    assert wc.address_country == "Réunion"
    assert float(wc.latitude) == pytest.approx(-20.88)
    assert float(wc.longitude) == pytest.approx(55.45)


def test_votre_lieu_garde_une_adresse_sans_point_sur_la_carte(cleanup_waiting_configs):
    """Une adresse tapée à la main n'est jamais perdue, même sans coordonnées."""
    client = Client(HTTP_HOST=DEV_HOST)
    wc = _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)

    with patch(CHEMIN_DE_LA_TACHE):
        resp = client.post("/onboard/venue/", data=_saisie_du_lieu(
            street_address="1 rue Test", postal_code="97400", address_locality="St Denis",
        ))

    assert resp.status_code == 302
    with schema_context("meta"):
        wc.refresh_from_db()
    assert wc.street_address == "1 rue Test"
    assert wc.latitude is None


def test_votre_lieu_vider_l_adresse_retire_aussi_le_point(cleanup_waiting_configs):
    """Un point posé par erreur est ignoré si rue, code postal et ville sont vides."""
    client = Client(HTTP_HOST=DEV_HOST)
    wc = _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)

    with patch(CHEMIN_DE_LA_TACHE):
        resp = client.post("/onboard/venue/", data=_saisie_du_lieu(
            place_latitude="-20.88", place_longitude="55.45",
        ))

    assert resp.status_code == 302
    with schema_context("meta"):
        wc.refresh_from_db()
    assert wc.latitude is None
    assert wc.longitude is None


def test_votre_lieu_refuse_une_adresse_incomplete(cleanup_waiting_configs):
    """Une ville seule : 422, la saisie est rendue, et rien n'est lancé."""
    client = Client(HTTP_HOST=DEV_HOST)
    wc = _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)

    with patch(CHEMIN_DE_LA_TACHE) as creation_du_lieu:
        resp = client.post("/onboard/venue/", data=_saisie_du_lieu(
            address_locality="Ville Seule",
        ))

    assert resp.status_code == 422
    assert "onboard-venue-address-error" in resp.content.decode()
    assert "Ville Seule" in resp.content.decode()
    creation_du_lieu.assert_not_called()
    with schema_context("meta"):
        wc.refresh_from_db()
    assert wc.current_step == WaitingConfiguration.STEP_VENUE


def test_votre_lieu_refuse_une_latitude_impossible(cleanup_waiting_configs):
    client = Client(HTTP_HOST=DEV_HOST)
    _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)

    with patch(CHEMIN_DE_LA_TACHE) as creation_du_lieu:
        resp = client.post("/onboard/venue/", data=_saisie_du_lieu(
            street_address="1 rue Test", postal_code="97400", address_locality="St Denis",
            place_latitude="-200", place_longitude="55.45",
        ))

    assert resp.status_code == 422
    creation_du_lieu.assert_not_called()


@pytest.mark.parametrize("etape_retiree", [
    WaitingConfiguration.STEP_PLACE,
    WaitingConfiguration.STEP_DESCRIPTIONS,
    WaitingConfiguration.STEP_EVENTS,
])
def test_un_brouillon_sur_une_etape_retiree_reprend_a_votre_lieu(
    etape_retiree, cleanup_waiting_configs,
):
    client = Client(HTTP_HOST=DEV_HOST)
    _create_wc_at(etape_retiree, client, cleanup=cleanup_waiting_configs)

    resp = client.get("/onboard/")

    assert resp.status_code == 302
    assert resp["Location"] == "/onboard/venue/"


def test_votre_lieu_sans_connexion_renvoie_a_l_identite(cleanup_waiting_configs):
    """Un brouillon confirmé en session ne suffit pas : il faut être connecté."""
    client = Client(HTTP_HOST=DEV_HOST)
    wc = _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)
    client.logout()
    session = client.session
    session["onboard_wc_uuid"] = str(wc.uuid)
    session.save()

    resp = client.get("/onboard/venue/")

    assert resp.status_code == 302
    assert resp["Location"] == "/onboard/identity/"


def test_venue_post_existing_name_returns_422(cleanup_waiting_configs):
    """Nom déjà pris par un tenant existant (LESPASS) -> 422 sur `name`."""
    client = Client(HTTP_HOST=DEV_HOST)
    _create_wc_at(WaitingConfiguration.STEP_VENUE, client, cleanup=cleanup_waiting_configs)
    resp = client.post("/onboard/venue/", data={
        "name": "LESPASS",  # casse différente du tenant `lespass`
        "slug": f"lespass-x-{int(time.time() * 1000)}",
        "dns_choice": "tibillet.localhost",
    })
    assert resp.status_code == 422
    assert b"name" in resp.content


def test_venue_serializer_rejects_existing_domain():
    """
    Domaine déjà pris -> 422 sur `slug`. Le suffixe est le choix de l'utilisateur
    (dérivé de l'environnement) : en test, `DOMAIN` vaut 'tibillet.localhost', donc
    le slug 'lespass' donne le domaine existant 'lespass.tibillet.localhost'.
    / Existing domain -> 422 on `slug`. The suffix is the user's choice (env-
    derived): in tests `DOMAIN` is 'tibillet.localhost', so slug 'lespass' yields
    the existing 'lespass.tibillet.localhost'.
    """
    from onboard.serializers import OnboardVenueSerializer

    serializer = OnboardVenueSerializer(data={
        "name": f"Nom Unique {int(time.time() * 1000)}",  # nom libre -> on isole le check slug
        "slug": "lespass",
        "dns_choice": "tibillet.localhost",
    })
    assert not serializer.is_valid()
    assert "slug" in serializer.errors
