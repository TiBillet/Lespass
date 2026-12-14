"""
Tests de la pagination de la liste des billets et du champ `state`.
/ Tests of the ticket list paging and of the `state` field.

LOCALISATION : tests/pytest/test_scan_liste_pagination_et_etat.py

LES RÈGLES TESTÉES
- POST /scan/list_tickets/ trie par date de réservation, puis par uuid. Les billets d'une
  même réservation ont la même date : sans le second critère, la pagination pourrait
  montrer un billet deux fois et en oublier un autre.
- Chaque billet porte `state`, en mots fixes : not_scanned, scanned, canceled, not_valid
  (créé ou inactif). `status` reste un libellé traduit, pour l'affichage.
- Un événement inconnu répond 404 event_not_found, un uuid mal formé 400 invalid_uuid.
/ list_tickets uses uuid as tie-breaker; each ticket has a fixed-word `state`.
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


def creer_une_reservation_de_cinq_billets():
    """
    Crée une réservation de 5 billets valides (même date de réservation).
    À appeler dans un `tenant_context`. Rend (liste des billets, clé API en clair).
    / Creates one reservation with 5 valid tickets (same reservation date).
    """
    premier_billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
    billets_de_la_reservation = [premier_billet]
    for numero in range(4):
        billets_de_la_reservation.append(
            Ticket.objects.create(
                reservation=premier_billet.reservation,
                pricesold=premier_billet.pricesold,
                status=Ticket.NOT_SCANNED,
            )
        )
    return billets_de_la_reservation, cle_en_clair


def lire_la_page(cle_en_clair, uuid_de_l_evenement, numero_de_page):
    """Lit une page de 2 billets de la liste. / Reads one 2-ticket page of the list."""
    return appeler_la_vue(
        vue_liste_des_billets,
        "/scan/list_tickets/",
        {"event_uuid": uuid_de_l_evenement, "page": numero_de_page, "page_size": 2},
        cle_en_clair,
    )


def test_la_pagination_rend_chaque_billet_une_fois_dans_l_ordre_des_uuid(tenant):
    """
    5 billets de même date, pages de 2 : chaque billet apparaît une seule fois, et les
    billets de même date suivent l'ordre de leur uuid.
    / 5 same-date tickets in pages of 2: each appears once, in uuid order.
    """
    with tenant_context(tenant):
        billets, cle_en_clair = creer_une_reservation_de_cinq_billets()
        uuid_de_l_evenement = str(billets[0].reservation.event.uuid)
        uuids_lus_page_apres_page = []
        for numero_de_page in (1, 2, 3):
            reponse = lire_la_page(cle_en_clair, uuid_de_l_evenement, numero_de_page)
            for billet_de_la_page in reponse.data["results"]:
                uuids_lus_page_apres_page.append(billet_de_la_page["uuid"])

    uuids_attendus_dans_l_ordre = sorted(str(billet.uuid) for billet in billets)
    assert uuids_lus_page_apres_page == uuids_attendus_dans_l_ordre


def test_la_liste_d_un_evenement_inconnu_repond_event_not_found(tenant):
    """Événement inconnu : 404 event_not_found. / Unknown event: 404."""
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = lire_la_page(cle_en_clair, "00000000-0000-4000-8000-000000000000", 1)

    assert reponse.status_code == 404
    assert reponse.data["code"] == "event_not_found"


def test_la_liste_avec_un_uuid_mal_forme_repond_invalid_uuid(tenant):
    """
    event_uuid mal formé : 400 invalid_uuid, au format de l'API Scan (pas les erreurs
    brutes du validateur).
    / Malformed event_uuid: 400 invalid_uuid in the Scan API format.
    """
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = lire_la_page(cle_en_clair, "pas-un-uuid", 1)

    assert reponse.status_code == 400
    assert reponse.data["success"] is False
    assert reponse.data["code"] == "invalid_uuid"


def test_la_recherche_sans_texte_repond_missing_search(tenant):
    """
    Recherche faite seulement d'espaces : 400, texte existant « Search string is required ».
    / Whitespace-only search: 400 with the existing text.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = appeler_la_vue(
            vue_recherche_de_billets,
            "/scan/search_ticket/",
            {"event_uuid": str(billet.reservation.event.uuid), "search": "   "},
            cle_en_clair,
        )

    assert reponse.status_code == 400
    assert reponse.data["error"] == "Search string is required"
    assert reponse.data["code"] == "missing_search"


@pytest.mark.parametrize(
    "statut_du_billet, etat_attendu",
    [
        (Ticket.NOT_SCANNED, "not_scanned"),
        (Ticket.SCANNED, "scanned"),
        (Ticket.CANCELED, "canceled"),
        (Ticket.CREATED, "not_valid"),
        (Ticket.NOT_ACTIV, "not_valid"),
    ],
)
def test_chaque_billet_de_la_liste_porte_son_etat(
    tenant, statut_du_billet, etat_attendu
):
    """
    Le champ `state` de la liste correspond au statut du billet.
    / The list's `state` field matches the ticket status.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        billet.status = statut_du_billet
        billet.save(update_fields=["status"])
        reponse = lire_la_page(cle_en_clair, str(billet.reservation.event.uuid), 1)

    assert reponse.data["results"][0]["state"] == etat_attendu
