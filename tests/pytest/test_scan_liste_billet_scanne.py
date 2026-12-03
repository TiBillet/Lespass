"""
Tests du booléen `is_scanned` dans la liste de l'application Scan.
/ Tests of the `is_scanned` boolean in the Scan app list.

LOCALISATION : tests/pytest/test_scan_liste_billet_scanne.py

LA RÈGLE TESTÉE
La liste (POST /scan/list_tickets/) et la recherche (POST /scan/search_ticket/) de l'API
Scan renvoient `is_scanned`, vrai seulement pour un billet au statut `Ticket.SCANNED`.
L'application lit ce booléen : le libellé `status` est traduit dans la langue du lieu
(« Valide et non scanné »), elle ne peut pas le comparer de façon fiable.
/ The Scan list and search return `is_scanned`, true only for a scanned ticket.
"""

import pytest
from django_tenants.utils import tenant_context

from BaseBillet.models import Ticket
from BaseBillet.views_scan import list_tickets as vue_liste_des_billets
from BaseBillet.views_scan import search_ticket as vue_recherche_de_billets
from test_scan_instruction_au_scan import (
    appeler_la_vue,
    creer_un_billet_valide_avec_instruction,
)

pytestmark = pytest.mark.django_db


def lister_un_billet_avec_le_statut(statut_du_billet):
    """
    Crée un billet avec ce statut et rend la ligne de la liste qui le concerne.
    À appeler dans un `tenant_context`.
    / Creates a ticket with this status and returns its list row.
    """
    billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
    Ticket.objects.filter(pk=billet.pk).update(status=statut_du_billet)
    reponse = appeler_la_vue(
        vue_liste_des_billets,
        "/scan/list_tickets/",
        {"event_uuid": str(billet.reservation.event.uuid)},
        cle_en_clair,
    )
    return reponse.data["results"][0]


def test_un_billet_non_scanne_est_liste_non_scanne(tenant):
    """Billet valide pas encore scanné : faux. / Valid unscanned ticket: false."""
    with tenant_context(tenant):
        ligne_du_billet = lister_un_billet_avec_le_statut(Ticket.NOT_SCANNED)

    assert ligne_du_billet["is_scanned"] is False


def test_un_billet_scanne_est_liste_scanne(tenant):
    """Billet scanné : vrai. / Scanned ticket: true."""
    with tenant_context(tenant):
        ligne_du_billet = lister_un_billet_avec_le_statut(Ticket.SCANNED)

    assert ligne_du_billet["is_scanned"] is True


def test_un_billet_annule_est_liste_non_scanne(tenant):
    """Billet annulé : faux. / Cancelled ticket: false."""
    with tenant_context(tenant):
        ligne_du_billet = lister_un_billet_avec_le_statut(Ticket.CANCELED)

    assert ligne_du_billet["is_scanned"] is False


def test_la_recherche_renvoie_aussi_is_scanned(tenant):
    """La recherche renvoie le même booléen. / Search returns the same boolean."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = appeler_la_vue(
            vue_recherche_de_billets,
            "/scan/search_ticket/",
            {
                "event_uuid": str(billet.reservation.event.uuid),
                "search": billet.numero_uuid(),
            },
            cle_en_clair,
        )

    assert reponse.data["results"][0]["is_scanned"] is False
