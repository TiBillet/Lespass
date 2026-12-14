"""
Tests de l'instruction au scan d'un tarif (`Price.instruction_au_scan`).
/ Tests of a price's scan instruction.

LOCALISATION : tests/pytest/test_scan_instruction_au_scan.py

LA RÈGLE TESTÉE
Un tarif peut porter une instruction pour la personne qui scanne à l'entrée (exemple :
« Billet -12 ans »). L'API de l'application Scan la renvoie dans `ticket.scan_instruction`,
au scan (POST /scan/ticket/) et dans la liste des billets (POST /scan/list_tickets/).
Sans instruction, la clé vaut une chaîne vide. L'application affiche l'écran orange
seulement quand cette chaîne n'est pas vide.
/ The Scan API returns the price's instruction in `ticket.scan_instruction`, empty if none.
"""

import pytest
from django_tenants.utils import tenant_context
from rest_framework.test import APIRequestFactory

from BaseBillet.models import (
    PriceSold,
    ProductSold,
    Reservation,
    ScanApp,
    ScannerAPIKey,
    Ticket,
)
from BaseBillet.views_scan import list_tickets as vue_liste_des_billets
from BaseBillet.views_scan import ticket as vue_scan_du_billet
from fabriques_panier import (
    creer_evenement_avec_tarif,
    creer_utilisateur,
    identifiant_unique,
)

pytestmark = pytest.mark.django_db


def creer_un_billet_valide_avec_instruction(instruction_au_scan):
    """
    Crée un billet valide non scanné, dont le tarif porte cette instruction, et une clé
    d'application Scan. À appeler dans un `tenant_context`.
    Rend (billet, clé API en clair).
    / Creates a valid unscanned ticket whose price has this instruction, plus a Scan key.
    """
    evenement_et_tarif = creer_evenement_avec_tarif()
    tarif = evenement_et_tarif.tarif
    tarif.instruction_au_scan = instruction_au_scan
    tarif.save(update_fields=["instruction_au_scan"])

    produit_vendu = ProductSold.objects.create(
        product=evenement_et_tarif.produit, event=evenement_et_tarif.evenement
    )
    tarif_vendu = PriceSold.objects.create(
        productsold=produit_vendu, price=tarif, prix=tarif.prix
    )
    reservation = Reservation.objects.create(
        user_commande=creer_utilisateur(), event=evenement_et_tarif.evenement
    )
    billet = Ticket.objects.create(
        reservation=reservation, pricesold=tarif_vendu, status=Ticket.NOT_SCANNED
    )

    cle_api, cle_en_clair = ScannerAPIKey.objects.create_key(
        name=f"TEST_scan {identifiant_unique()}"
    )
    ScanApp.objects.create(name="TEST_scan", key=cle_api, claimed=True)
    return billet, cle_en_clair


def appeler_la_vue(vue, url, donnees, cle_en_clair):
    """Appelle une vue de l'API Scan avec la clé. / Calls a Scan API view with the key."""
    requete = APIRequestFactory().post(
        url, donnees, format="json", HTTP_AUTHORIZATION=f"Api-Key {cle_en_clair}"
    )
    return vue.as_view()(requete)


def test_le_scan_renvoie_l_instruction_du_tarif(tenant):
    """Le scan accepté renvoie l'instruction du tarif. / Accepted scan returns it."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("Billet -12 ans")
        reponse = appeler_la_vue(
            vue_scan_du_billet,
            "/scan/ticket/",
            {
                "qrcode_data": billet.qrcode(),
                "event_uuid": str(billet.reservation.event.uuid),
            },
            cle_en_clair,
        )

    assert reponse.data["success"] is True
    assert reponse.data["ticket"]["scan_instruction"] == "Billet -12 ans"


def test_sans_instruction_le_scan_renvoie_une_chaine_vide(tenant):
    """Un tarif sans instruction renvoie "". / A price without instruction returns ""."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = appeler_la_vue(
            vue_scan_du_billet,
            "/scan/ticket/",
            {
                "qrcode_data": billet.qrcode(),
                "event_uuid": str(billet.reservation.event.uuid),
            },
            cle_en_clair,
        )

    assert reponse.data["success"] is True
    assert reponse.data["ticket"]["scan_instruction"] == ""


def test_la_liste_des_billets_renvoie_l_instruction(tenant):
    """La liste de l'application renvoie aussi l'instruction. / The list returns it too."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("Billet -12 ans")
        reponse = appeler_la_vue(
            vue_liste_des_billets,
            "/scan/list_tickets/",
            {"event_uuid": str(billet.reservation.event.uuid)},
            cle_en_clair,
        )

    billets_de_la_liste = reponse.data["results"]
    assert len(billets_de_la_liste) == 1
    assert billets_de_la_liste[0]["scan_instruction"] == "Billet -12 ans"
