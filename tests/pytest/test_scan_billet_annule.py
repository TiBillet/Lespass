"""
Tests du scan d'un billet par l'application Scan (POST /scan/ticket/).
/ Tests of ticket scanning by the Scan app.

LOCALISATION : tests/pytest/test_scan_billet_annule.py

LA RÈGLE TESTÉE
Seul un billet valide et pas encore scanné (`Ticket.NOT_SCANNED`) peut entrer : il passe
en « scanné ». Un billet annulé, ou en attente de paiement, est refusé (`success: False`)
et garde son statut. Avant la correction, il passait en « scanné » et entrait.
/ Only a valid, unscanned ticket may enter; cancelled or unpaid tickets are refused.
"""

import pytest
from django_tenants.utils import tenant_context
from rest_framework.test import APIRequestFactory

from BaseBillet.models import Reservation, ScanApp, ScannerAPIKey, Ticket
from BaseBillet.views_scan import ticket as vue_scan_du_billet
from fabriques_panier import creer_evenement_avec_tarif, creer_utilisateur, identifiant_unique

pytestmark = pytest.mark.django_db


def scanner_un_billet_avec_le_statut(tenant, statut_du_billet):
    """
    Crée un billet avec ce statut, le scanne par la vue, et rend (réponse, billet relu).
    / Creates a ticket with this status, scans it, returns (response, reloaded ticket).
    """
    with tenant_context(tenant):
        evenement = creer_evenement_avec_tarif().evenement
        reservation = Reservation.objects.create(
            user_commande=creer_utilisateur(), event=evenement
        )
        billet = Ticket.objects.create(reservation=reservation, status=statut_du_billet)

        cle_api, cle_en_clair = ScannerAPIKey.objects.create_key(
            name=f"TEST_scan {identifiant_unique()}"
        )
        ScanApp.objects.create(name="TEST_scan", key=cle_api, claimed=True)

        requete = APIRequestFactory().post(
            "/scan/ticket/",
            {"qrcode_data": billet.qrcode(), "event_uuid": str(evenement.uuid)},
            format="json",
            HTTP_AUTHORIZATION=f"Api-Key {cle_en_clair}",
        )
        reponse = vue_scan_du_billet.as_view()(requete)
        billet.refresh_from_db()
        return reponse, billet


def test_un_billet_valide_est_accepte_et_passe_en_scanne(tenant):
    """Un billet valide non scanné entre. / A valid unscanned ticket enters."""
    reponse, billet = scanner_un_billet_avec_le_statut(tenant, Ticket.NOT_SCANNED)

    assert reponse.data["success"] is True
    assert billet.status == Ticket.SCANNED


def test_un_billet_annule_est_refuse_et_reste_annule(tenant):
    """Un billet annulé est refusé et reste annulé. / A cancelled ticket is refused."""
    reponse, billet = scanner_un_billet_avec_le_statut(tenant, Ticket.CANCELED)

    assert reponse.data["success"] is False
    assert reponse.data["message"] == "Ticket canceled"
    assert billet.status == Ticket.CANCELED
    assert billet.scanned_by is None


def test_un_billet_en_attente_de_paiement_est_refuse(tenant):
    """Un billet pas encore payé est refusé. / An unpaid ticket is refused."""
    reponse, billet = scanner_un_billet_avec_le_statut(tenant, Ticket.CREATED)

    assert reponse.data["success"] is False
    assert reponse.data["message"] == "Ticket not valid"
    assert billet.status == Ticket.CREATED


def test_un_billet_deja_scanne_est_refuse(tenant):
    """Un billet déjà scanné garde son message dédié. / Already-scanned keeps its message."""
    reponse, billet = scanner_un_billet_avec_le_statut(tenant, Ticket.SCANNED)

    assert reponse.data["success"] is False
    assert reponse.data["message"] == "Ticket already scanned"
