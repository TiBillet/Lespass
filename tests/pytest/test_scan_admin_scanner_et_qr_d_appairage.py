"""
Tests de l'admin liés à l'application Scan : scan d'un billet sans page précédente, et
QR code d'appairage.
/ Admin tests for the Scan app: ticket scan without referer, pairing QR code.

LOCALISATION : tests/pytest/test_scan_admin_scanner_et_qr_d_appairage.py

LES RÈGLES TESTÉES
- TicketAdmin.scanner, ouvert sans en-tête Referer, scanne le billet et revient à la
  liste des billets (pas d'erreur 500).
- Le QR code d'appairage (ScanAppAdmin.pairing_code) affiche dessous sa durée de
  validité : 5 minutes.
/ Admin scanner without Referer goes back to the ticket list; pairing QR shows 5 minutes.
"""

import pytest
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory
from django.urls import reverse
from django.utils import translation
from django_tenants.utils import tenant_context

from Administration.admin_tenant import staff_admin_site
from BaseBillet.models import ScanApp, Ticket
from fabriques_panier import creer_utilisateur
from test_scan_instruction_au_scan import creer_un_billet_valide_avec_instruction

pytestmark = pytest.mark.django_db


def test_scanner_depuis_l_admin_sans_referer_revient_a_la_liste(tenant):
    """
    Sans en-tête Referer : le billet est scanné, puis redirection vers la liste.
    / Without Referer: the ticket is scanned, then redirect to the ticket list.
    """
    with tenant_context(tenant):
        billet, _cle_en_clair = creer_un_billet_valide_avec_instruction("")
        requete_sans_referer = RequestFactory().get("/admin/")
        requete_sans_referer.user = creer_utilisateur()
        requete_sans_referer.session = {}
        requete_sans_referer._messages = FallbackStorage(requete_sans_referer)

        admin_des_billets = staff_admin_site._registry[Ticket]
        reponse = admin_des_billets.scanner(requete_sans_referer, billet.pk)
        billet.refresh_from_db()
        url_de_la_liste_des_billets = reverse(
            "staff_admin:BaseBillet_ticket_changelist"
        )

    assert reponse.status_code == 302
    assert reponse.url == url_de_la_liste_des_billets
    assert billet.status == Ticket.SCANNED


def test_le_qr_d_appairage_affiche_sa_duree_de_validite(tenant):
    """
    Sous le QR code d'appairage : « QR valable 5 minutes ». Le texte est lu en
    français, la langue source du message.
    / Under the pairing QR code: "valid 5 minutes" (read in French, the source language).
    """
    with tenant_context(tenant), translation.override("fr"):
        appareil = ScanApp.objects.create(name="TEST_qr_appairage")
        admin_des_appareils = staff_admin_site._registry[ScanApp]
        rendu_du_qr = str(admin_des_appareils.pairing_code(appareil))

    assert "<svg" in rendu_du_qr
    assert "QR valable 5 minutes" in rendu_du_qr
