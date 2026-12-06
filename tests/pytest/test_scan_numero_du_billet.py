"""
Tests du numéro du billet dans la liste de l'application Scan.
/ Tests of the ticket number in the Scan app list.

LOCALISATION : tests/pytest/test_scan_numero_du_billet.py

LA RÈGLE TESTÉE
La liste (POST /scan/list_tickets/) et la recherche (POST /scan/search_ticket/) de l'API
Scan renvoient `number` : les 8 premiers caractères de l'UUID du billet, en majuscules
(`Ticket.numero_uuid`). C'est le début du numéro imprimé sur le billet PDF.
/ The Scan list and search return `number`, the start of the number printed on the PDF.
"""

import pytest
from django_tenants.utils import tenant_context

from BaseBillet.views_scan import list_tickets as vue_liste_des_billets
from BaseBillet.views_scan import search_ticket as vue_recherche_de_billets
from test_scan_instruction_au_scan import (
    appeler_la_vue,
    creer_un_billet_valide_avec_instruction,
)

pytestmark = pytest.mark.django_db


def test_la_liste_renvoie_le_numero_du_billet(tenant):
    """La liste renvoie le numéro du billet. / The list returns the ticket number."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = appeler_la_vue(
            vue_liste_des_billets,
            "/scan/list_tickets/",
            {"event_uuid": str(billet.reservation.event.uuid)},
            cle_en_clair,
        )

    numero_attendu = str(billet.uuid).split("-")[0].upper()
    assert reponse.data["results"][0]["number"] == numero_attendu


def test_la_recherche_par_numero_renvoie_le_billet(tenant):
    """
    Chercher le numéro affiché retrouve le billet, et la réponse porte ce numéro.
    / Searching the displayed number finds the ticket, with its number.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        numero_affiche = billet.numero_uuid().upper()
        reponse = appeler_la_vue(
            vue_recherche_de_billets,
            "/scan/search_ticket/",
            {
                "event_uuid": str(billet.reservation.event.uuid),
                "search": numero_affiche,
            },
            cle_en_clair,
        )

    billets_trouves = reponse.data["results"]
    assert len(billets_trouves) == 1
    assert billets_trouves[0]["number"] == numero_affiche
