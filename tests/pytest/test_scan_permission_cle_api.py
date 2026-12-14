"""
Tests de la permission HasScanApi des routes de l'application Scan.
/ Tests of the HasScanApi permission of the Scan app routes.

LOCALISATION : tests/pytest/test_scan_permission_cle_api.py

LA RÈGLE TESTÉE
Les routes /scan/* demandent l'en-tête `Authorization: Api-Key <clé>`, avec la clé reçue
à l'appairage. Tout refus répond 403 (jamais 500) : en-tête absent, clé inconnue, clé
révoquée, appareil archivé dans l'admin. L'application Scan propose alors de refaire
l'appairage.
/ Every refusal of HasScanApi answers 403: no header, unknown, revoked, archived device.
"""

import pytest
from django_tenants.utils import tenant_context
from rest_framework.test import APIRequestFactory

from BaseBillet.models import ScanApp, ScannerAPIKey
from BaseBillet.views_scan import event_stats as vue_compteur_de_l_evenement
from fabriques_panier import creer_evenement_avec_tarif, identifiant_unique

pytestmark = pytest.mark.django_db


def appeler_le_compteur_avec_l_en_tete(tenant, en_tete_authorization):
    """
    Appelle POST /scan/event_stats/ avec cet en-tête Authorization (ou sans en-tête si
    None). Rend la réponse.
    / Calls POST /scan/event_stats/ with this Authorization header (or none).
    """
    with tenant_context(tenant):
        evenement = creer_evenement_avec_tarif().evenement
        en_tetes = {}
        if en_tete_authorization is not None:
            en_tetes["HTTP_AUTHORIZATION"] = en_tete_authorization
        requete = APIRequestFactory().post(
            "/scan/event_stats/",
            {"event_uuid": str(evenement.uuid)},
            format="json",
            **en_tetes,
        )
        return vue_compteur_de_l_evenement.as_view()(requete)


def creer_une_cle_d_appareil(archive=False, revoquee=False):
    """
    Crée une clé API et son appareil Scan. Rend la clé en clair.
    À appeler dans un `tenant_context`.
    / Creates an API key and its Scan device. Returns the plain key.
    """
    cle_api, cle_en_clair = ScannerAPIKey.objects.create_key(
        name=f"TEST_scan {identifiant_unique()}"
    )
    ScanApp.objects.create(name="TEST_scan", key=cle_api, claimed=True, archive=archive)
    if revoquee:
        cle_api.revoked = True
        cle_api.save()
    return cle_en_clair


def test_une_cle_valide_ouvre_la_route(tenant):
    """Témoin : une clé valide passe (200). / Control: a valid key passes."""
    with tenant_context(tenant):
        cle_en_clair = creer_une_cle_d_appareil()
    reponse = appeler_le_compteur_avec_l_en_tete(tenant, f"Api-Key {cle_en_clair}")

    assert reponse.status_code == 200


def test_sans_en_tete_la_route_repond_403(tenant):
    """Sans en-tête Authorization : 403. / No Authorization header: 403."""
    reponse = appeler_le_compteur_avec_l_en_tete(tenant, None)

    assert reponse.status_code == 403
    assert "detail" in reponse.data


def test_une_cle_inconnue_repond_403_et_non_500(tenant):
    """Une clé inconnue du lieu : 403. / An unknown key: 403, not 500."""
    reponse = appeler_le_compteur_avec_l_en_tete(tenant, "Api-Key inconnue.cleinventee")

    assert reponse.status_code == 403
    assert "detail" in reponse.data


def test_une_cle_revoquee_repond_403(tenant):
    """Une clé révoquée : 403. / A revoked key: 403."""
    with tenant_context(tenant):
        cle_en_clair = creer_une_cle_d_appareil(revoquee=True)
    reponse = appeler_le_compteur_avec_l_en_tete(tenant, f"Api-Key {cle_en_clair}")

    assert reponse.status_code == 403


def test_la_cle_d_un_appareil_archive_repond_403(tenant):
    """Un appareil archivé dans l'admin : 403. / An archived device: 403."""
    with tenant_context(tenant):
        cle_en_clair = creer_une_cle_d_appareil(archive=True)
    reponse = appeler_le_compteur_avec_l_en_tete(tenant, f"Api-Key {cle_en_clair}")

    assert reponse.status_code == 403
    assert str(reponse.data["detail"]) == "App is archived."
