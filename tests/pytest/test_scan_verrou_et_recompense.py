"""
Tests du verrou du scan et de la récompense versée au scan.
/ Tests of the scan row lock and of the scan reward.

LOCALISATION : tests/pytest/test_scan_verrou_et_recompense.py

LES RÈGLES TESTÉES
- Le scan (POST /scan/ticket/, /scan/validate_ticket/, /scan/validate_reservation/) lit
  le billet avec `SELECT ... FOR UPDATE OF "BaseBillet_ticket"` : deux appareils ne
  peuvent pas scanner le même billet en même temps. Le test lit le SQL envoyé à
  Postgres : deux connexions simultanées ne sont pas possibles dans ces tests.
- Chaque billet passé à « scanné » passe par save() : le signal pre_save lance une tâche
  de récompense par billet. Un billet annulé ou déjà scanné n'en lance aucune.
/ Scans lock the ticket row (FOR UPDATE OF); one reward task per newly scanned ticket.
"""

from unittest import mock

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django_tenants.utils import tenant_context

from BaseBillet.models import Ticket
from BaseBillet.views_scan import ticket as vue_scan_du_billet
from BaseBillet.views_scan import (
    validate_reservation as vue_validation_de_la_reservation,
)
from BaseBillet.views_scan import validate_ticket as vue_validation_du_billet
from test_scan_instruction_au_scan import (
    appeler_la_vue,
    creer_un_billet_valide_avec_instruction,
)

pytestmark = pytest.mark.django_db

VERROU_SUR_LA_TABLE_DES_BILLETS = 'FOR UPDATE OF "BaseBillet_ticket"'


def une_requete_verrouille_les_billets(requetes_capturees):
    """
    Vrai si une des requêtes capturées verrouille des lignes de la table des billets.
    / True if one captured query locks rows of the ticket table.
    """
    for requete in requetes_capturees.captured_queries:
        if VERROU_SUR_LA_TABLE_DES_BILLETS in requete["sql"]:
            return True
    return False


def test_le_scan_par_qrcode_verrouille_le_billet(tenant):
    """POST /scan/ticket/ lit le billet avec FOR UPDATE OF. / The QR scan locks the row."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        donnees_du_scan = {
            "qrcode_data": billet.qrcode(),
            "event_uuid": str(billet.reservation.event.uuid),
        }
        with CaptureQueriesContext(connection) as requetes_capturees:
            reponse = appeler_la_vue(
                vue_scan_du_billet, "/scan/ticket/", donnees_du_scan, cle_en_clair
            )

    assert reponse.data["code"] == "ticket_scanned"
    assert une_requete_verrouille_les_billets(requetes_capturees)


def test_la_validation_d_un_billet_verrouille_le_billet(tenant):
    """POST /scan/validate_ticket/ lit le billet avec FOR UPDATE OF. / Locks the row."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        donnees_de_la_validation = {
            "ticket_uuid": str(billet.uuid),
            "event_uuid": str(billet.reservation.event.uuid),
        }
        with CaptureQueriesContext(connection) as requetes_capturees:
            reponse = appeler_la_vue(
                vue_validation_du_billet,
                "/scan/validate_ticket/",
                donnees_de_la_validation,
                cle_en_clair,
            )

    assert reponse.data["code"] == "ticket_scanned"
    assert une_requete_verrouille_les_billets(requetes_capturees)


def test_la_validation_d_une_reservation_verrouille_les_billets(tenant):
    """POST /scan/validate_reservation/ lit les billets avec FOR UPDATE OF. / Locks rows."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        donnees_de_la_validation = {
            "ticket_uuid": str(billet.uuid),
            "event_uuid": str(billet.reservation.event.uuid),
        }
        with CaptureQueriesContext(connection) as requetes_capturees:
            reponse = appeler_la_vue(
                vue_validation_de_la_reservation,
                "/scan/validate_reservation/",
                donnees_de_la_validation,
                cle_en_clair,
            )

    assert reponse.data["code"] == "reservation_validated"
    assert une_requete_verrouille_les_billets(requetes_capturees)


def test_la_validation_d_une_reservation_verse_une_recompense_par_billet_scanne(tenant):
    """
    Réservation : 2 billets valides non scannés, 1 déjà scanné, 1 annulé, tous au tarif
    « récompense au scan ». La tâche de récompense part 2 fois, une par billet passé à
    « scanné ». Le billet déjà scanné et le billet annulé n'en lancent aucune.
    / Two newly scanned tickets: two reward tasks; none for scanned or cancelled ones.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        tarif = billet.pricesold.price
        tarif.reward_on_ticket_scanned = True
        tarif.save(update_fields=["reward_on_ticket_scanned"])

        deuxieme_billet_valide = Ticket.objects.create(
            reservation=billet.reservation,
            pricesold=billet.pricesold,
            status=Ticket.NOT_SCANNED,
        )
        Ticket.objects.create(
            reservation=billet.reservation,
            pricesold=billet.pricesold,
            status=Ticket.SCANNED,
        )
        Ticket.objects.create(
            reservation=billet.reservation,
            pricesold=billet.pricesold,
            status=Ticket.CANCELED,
        )

        with mock.patch(
            "BaseBillet.signals.refill_from_lespass_to_user_wallet_from_ticket_scanned"
        ) as tache_de_recompense:
            appeler_la_vue(
                vue_validation_de_la_reservation,
                "/scan/validate_reservation/",
                {
                    "ticket_uuid": str(billet.uuid),
                    "event_uuid": str(billet.reservation.event.uuid),
                },
                cle_en_clair,
            )

    billets_recompenses = set()
    for appel in tache_de_recompense.delay.call_args_list:
        billets_recompenses.add(appel.args[0])
    assert tache_de_recompense.delay.call_count == 2
    assert billets_recompenses == {billet.pk, deuxieme_billet_valide.pk}
