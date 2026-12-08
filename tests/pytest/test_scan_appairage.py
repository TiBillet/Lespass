"""
Tests de l'appairage d'un appareil Scan (GET /scan/<jeton>/pair/).
/ Tests of the Scan device pairing.

LOCALISATION : tests/pytest/test_scan_appairage.py

LA RÈGLE TESTÉE
L'admin affiche un QR code d'appairage (ScanAppAdmin.pairing_code). Il contient un jeton :
l'uuid de l'appareil, signé et horodaté. Le jeton vaut 5 minutes et sert une seule fois.
Chaque refus répond 400 avec {"success": false, "error", "code"} :
- pairing_expired : jeton de plus de 5 minutes ;
- pairing_already_used : appareil déjà appairé ;
- pairing_invalid : jeton illisible ou signature fausse.
/ The pairing token lasts 5 minutes and is single-use; each refusal has a stable code.
"""

import time
from unittest import mock

import pytest
from django.core.signing import TimestampSigner
from django.utils.http import urlsafe_base64_encode
from django_tenants.utils import tenant_context
from rest_framework.test import APIRequestFactory

from BaseBillet.models import ScanApp
from BaseBillet.views_scan import Pair as vue_appairage

pytestmark = pytest.mark.django_db


def jeton_d_appairage_signe_il_y_a(appareil, secondes_ecoulees):
    """
    Fabrique le jeton d'appairage comme l'admin, signé il y a `secondes_ecoulees`.
    / Builds the pairing token like the admin does, signed `secondes_ecoulees` ago.
    """
    heure_de_la_signature = time.time() - secondes_ecoulees
    with mock.patch(
        "django.core.signing.time.time", return_value=heure_de_la_signature
    ):
        contenu_signe = TimestampSigner().sign(f"{appareil.uuid}")
    return urlsafe_base64_encode(contenu_signe.encode("utf8"))


def appairer_avec_le_jeton(jeton):
    """Appelle la vue d'appairage avec ce jeton. / Calls the pairing view with this token."""
    requete = APIRequestFactory().get(f"/scan/{jeton}/pair/")
    return vue_appairage.as_view()(requete, pk=jeton)


def test_un_jeton_recent_appaire_l_appareil(tenant):
    """Témoin : un jeton d'une minute appaire l'appareil. / Control: a fresh token pairs."""
    with tenant_context(tenant):
        appareil = ScanApp.objects.create(name="TEST_appairage")
        jeton = jeton_d_appairage_signe_il_y_a(appareil, secondes_ecoulees=60)
        reponse = appairer_avec_le_jeton(jeton)
        appareil.refresh_from_db()

    assert reponse.status_code == 200
    assert reponse.data["success"] is True
    assert reponse.data["device_uuid"] == str(appareil.uuid)
    assert appareil.claimed is True


def test_un_jeton_de_plus_de_5_minutes_est_expire(tenant):
    """Un jeton de 6 minutes est refusé : pairing_expired. / A 6-minute token is expired."""
    with tenant_context(tenant):
        appareil = ScanApp.objects.create(name="TEST_appairage")
        jeton = jeton_d_appairage_signe_il_y_a(appareil, secondes_ecoulees=360)
        reponse = appairer_avec_le_jeton(jeton)
        appareil.refresh_from_db()

    assert reponse.status_code == 400
    assert reponse.data["success"] is False
    assert reponse.data["code"] == "pairing_expired"
    assert reponse.data["error"]
    assert appareil.claimed is False


def test_un_appareil_deja_appaire_refuse_le_jeton(tenant):
    """Un appareil déjà appairé : pairing_already_used. / Already paired device."""
    with tenant_context(tenant):
        appareil = ScanApp.objects.create(name="TEST_appairage", claimed=True)
        jeton = jeton_d_appairage_signe_il_y_a(appareil, secondes_ecoulees=10)
        reponse = appairer_avec_le_jeton(jeton)

    assert reponse.status_code == 400
    assert reponse.data["code"] == "pairing_already_used"


def test_un_jeton_a_la_signature_fausse_est_invalide(tenant):
    """Un jeton signé par un autre secret : pairing_invalid. / Forged token is invalid."""
    with tenant_context(tenant):
        appareil = ScanApp.objects.create(name="TEST_appairage")
        contenu_signe_faux = TimestampSigner(key="un-autre-secret").sign(
            f"{appareil.uuid}"
        )
        jeton_faux = urlsafe_base64_encode(contenu_signe_faux.encode("utf8"))
        reponse = appairer_avec_le_jeton(jeton_faux)
        appareil.refresh_from_db()

    assert reponse.status_code == 400
    assert reponse.data["code"] == "pairing_invalid"
    assert appareil.claimed is False


def test_un_jeton_illisible_est_invalide(tenant):
    """Un jeton qui n'est pas du base64 : pairing_invalid. / Unreadable token is invalid."""
    with tenant_context(tenant):
        reponse = appairer_avec_le_jeton("pas-du-base64!")

    assert reponse.status_code == 400
    assert reponse.data["code"] == "pairing_invalid"


def test_un_texte_signe_qui_n_est_pas_un_uuid_est_invalide(tenant):
    """
    Le même secret signe d'autres textes ailleurs (onboard) : un jeton bien signé mais
    qui ne contient pas un uuid répond pairing_invalid, pas 500.
    / A validly signed non-uuid text answers pairing_invalid, not 500.
    """
    with tenant_context(tenant):
        contenu_signe = TimestampSigner().sign("pas-un-uuid")
        jeton = urlsafe_base64_encode(contenu_signe.encode("utf8"))
        reponse = appairer_avec_le_jeton(jeton)

    assert reponse.status_code == 400
    assert reponse.data["code"] == "pairing_invalid"


def test_un_appareil_archive_n_est_pas_appaire(tenant):
    """
    Un appareil archivé dans l'admin : pairing_invalid, aucune clé créée.
    / An archived device: pairing_invalid, no key created.
    """
    with tenant_context(tenant):
        appareil = ScanApp.objects.create(name="TEST_appairage", archive=True)
        jeton = jeton_d_appairage_signe_il_y_a(appareil, secondes_ecoulees=10)
        reponse = appairer_avec_le_jeton(jeton)
        appareil.refresh_from_db()

    assert reponse.status_code == 400
    assert reponse.data["code"] == "pairing_invalid"
    assert appareil.claimed is False
    assert appareil.key_id is None
