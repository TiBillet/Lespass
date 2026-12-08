"""
Tests de la validation d'un billet ou d'une réservation sans QR code, et du compteur.
/ Tests of ticket or reservation validation without QR code, and of the counter.

LOCALISATION : tests/pytest/test_scan_validation_depuis_la_liste.py

LES RÈGLES TESTÉES
- POST /scan/validate_ticket/ : scanne un billet par son uuid, depuis la liste de
  l'application. Même réponse que POST /scan/ticket/ (codes ticket_scanned,
  ticket_not_valid…, 406 wrong_event, 404 event_not_found).
- POST /scan/validate_reservation/ : scanne d'un coup les billets valides et pas encore
  scannés de la réservation. Les billets annulés, non payés ou déjà scannés ne bougent
  pas. Rien à scanner : success false, code nothing_to_validate.
- Chaque réponse de scan porte `reservation.remaining_count` : billets valides restant à
  scanner dans la réservation.
- Le scan passe par save() : le signal pre_save verse la récompense du tarif.
- POST /scan/event_stats/ : billets valides et billets scannés de l'événement.
/ validate_ticket, validate_reservation, remaining_count, scan reward, event_stats.
"""

from unittest import mock

import pytest
from django_tenants.utils import tenant_context

from BaseBillet.models import Ticket
from BaseBillet.views_scan import event_stats as vue_compteur_de_l_evenement
from BaseBillet.views_scan import ticket as vue_scan_du_billet
from BaseBillet.views_scan import (
    validate_reservation as vue_validation_de_la_reservation,
)
from BaseBillet.views_scan import validate_ticket as vue_validation_du_billet
from fabriques_panier import creer_evenement_avec_tarif
from test_scan_instruction_au_scan import (
    appeler_la_vue,
    creer_un_billet_valide_avec_instruction,
)

pytestmark = pytest.mark.django_db


def ajouter_un_billet_a_la_reservation(billet_existant, statut_du_billet):
    """
    Ajoute un billet de ce statut à la réservation d'un billet existant, au même tarif.
    À appeler dans un `tenant_context`.
    / Adds a ticket with this status to an existing ticket's reservation.
    """
    return Ticket.objects.create(
        reservation=billet_existant.reservation,
        pricesold=billet_existant.pricesold,
        status=statut_du_billet,
    )


def valider_le_billet(cle_en_clair, billet, uuid_de_l_evenement=None):
    """Appelle POST /scan/validate_ticket/. / Calls POST /scan/validate_ticket/."""
    if uuid_de_l_evenement is None:
        uuid_de_l_evenement = str(billet.reservation.event.uuid)
    return appeler_la_vue(
        vue_validation_du_billet,
        "/scan/validate_ticket/",
        {"ticket_uuid": str(billet.uuid), "event_uuid": uuid_de_l_evenement},
        cle_en_clair,
    )


def valider_la_reservation(cle_en_clair, billet):
    """Appelle POST /scan/validate_reservation/. / Calls POST /scan/validate_reservation/."""
    return appeler_la_vue(
        vue_validation_de_la_reservation,
        "/scan/validate_reservation/",
        {
            "ticket_uuid": str(billet.uuid),
            "event_uuid": str(billet.reservation.event.uuid),
        },
        cle_en_clair,
    )


# --------------------------------------------------------------------------
# POST /scan/validate_ticket/
# --------------------------------------------------------------------------


def test_valider_un_billet_valide_le_passe_en_scanne(tenant):
    """Un billet valide passe à « scanné » : ticket_scanned. / Valid ticket is scanned."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = valider_le_billet(cle_en_clair, billet)
        billet.refresh_from_db()

    assert reponse.status_code == 200
    assert reponse.data["success"] is True
    assert reponse.data["code"] == "ticket_scanned"
    assert reponse.data["ticket"]["state"] == "scanned"
    assert billet.status == Ticket.SCANNED
    assert billet.scanned_by_id is not None


def test_valider_un_billet_d_un_autre_evenement_repond_406(tenant):
    """Mauvais événement : 406 wrong_event, billet intact. / Wrong event: 406."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        autre_evenement = creer_evenement_avec_tarif().evenement
        reponse = valider_le_billet(
            cle_en_clair, billet, uuid_de_l_evenement=str(autre_evenement.uuid)
        )
        billet.refresh_from_db()

    assert reponse.status_code == 406
    assert reponse.data["error"] == "Event error"
    assert reponse.data["code"] == "wrong_event"
    assert billet.status == Ticket.NOT_SCANNED


def test_valider_un_billet_non_paye_est_refuse(tenant):
    """Billet non payé : success false, ticket_not_valid. / Unpaid ticket is refused."""
    with tenant_context(tenant):
        billet_valide, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        billet_non_paye = ajouter_un_billet_a_la_reservation(
            billet_valide, Ticket.CREATED
        )
        reponse = valider_le_billet(cle_en_clair, billet_non_paye)
        billet_non_paye.refresh_from_db()

    assert reponse.status_code == 200
    assert reponse.data["success"] is False
    assert reponse.data["code"] == "ticket_not_valid"
    assert billet_non_paye.status == Ticket.CREATED


def test_valider_avec_un_evenement_inconnu_repond_event_not_found(tenant):
    """Événement inconnu : 404 event_not_found. / Unknown event: 404 event_not_found."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = valider_le_billet(
            cle_en_clair,
            billet,
            uuid_de_l_evenement="00000000-0000-4000-8000-000000000000",
        )

    assert reponse.status_code == 404
    assert reponse.data["code"] == "event_not_found"


def test_le_scan_passe_par_save_et_verse_la_recompense(tenant):
    """
    Le scan déclenche le signal pre_save : la tâche de récompense du tarif est lancée.
    Un `Ticket.objects.update()` contournerait ce signal.
    / The scan goes through save(): the price's reward task is started.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        tarif = billet.pricesold.price
        tarif.reward_on_ticket_scanned = True
        tarif.save(update_fields=["reward_on_ticket_scanned"])

        with mock.patch(
            "BaseBillet.signals.refill_from_lespass_to_user_wallet_from_ticket_scanned"
        ) as tache_de_recompense:
            valider_le_billet(cle_en_clair, billet)

    tache_de_recompense.delay.assert_called_once_with(billet.pk)


# --------------------------------------------------------------------------
# reservation.remaining_count
# --------------------------------------------------------------------------


def test_le_scan_renvoie_le_nombre_de_billets_restant_a_scanner(tenant):
    """
    Réservation de 3 billets valides : après le scan d'un billet, il en reste 2.
    Un billet annulé n'est pas compté.
    / 3 valid tickets, one scanned: remaining_count is 2. Cancelled ones don't count.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        ajouter_un_billet_a_la_reservation(billet, Ticket.NOT_SCANNED)
        ajouter_un_billet_a_la_reservation(billet, Ticket.NOT_SCANNED)
        ajouter_un_billet_a_la_reservation(billet, Ticket.CANCELED)
        reponse = appeler_la_vue(
            vue_scan_du_billet,
            "/scan/ticket/",
            {
                "qrcode_data": billet.qrcode(),
                "event_uuid": str(billet.reservation.event.uuid),
            },
            cle_en_clair,
        )

    assert reponse.data["reservation"]["tickets_count"] == 4
    assert reponse.data["reservation"]["remaining_count"] == 2


# --------------------------------------------------------------------------
# POST /scan/validate_reservation/
# --------------------------------------------------------------------------


def test_valider_la_reservation_scanne_seulement_les_billets_valides_non_scannes(
    tenant,
):
    """
    Réservation : 2 billets valides non scannés, 1 déjà scanné, 1 annulé, 1 non payé.
    Seuls les 2 premiers passent à « scanné ». Les autres gardent leur statut.
    / Only the valid, unscanned tickets are scanned; others keep their status.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        deuxieme_billet_valide = ajouter_un_billet_a_la_reservation(
            billet, Ticket.NOT_SCANNED
        )
        billet_deja_scanne = ajouter_un_billet_a_la_reservation(billet, Ticket.SCANNED)
        billet_annule = ajouter_un_billet_a_la_reservation(billet, Ticket.CANCELED)
        billet_non_paye = ajouter_un_billet_a_la_reservation(billet, Ticket.CREATED)

        reponse = valider_la_reservation(cle_en_clair, billet)

        for billet_a_relire in (
            billet,
            deuxieme_billet_valide,
            billet_deja_scanne,
            billet_annule,
            billet_non_paye,
        ):
            billet_a_relire.refresh_from_db()

    assert reponse.status_code == 200
    assert reponse.data["success"] is True
    assert reponse.data["code"] == "reservation_validated"
    assert reponse.data["validated_count"] == 2
    uuids_renvoyes = sorted(bloc["uuid"] for bloc in reponse.data["tickets"])
    assert uuids_renvoyes == sorted(
        [str(billet.uuid), str(deuxieme_billet_valide.uuid)]
    )
    assert reponse.data["reservation"]["remaining_count"] == 0
    assert billet.status == Ticket.SCANNED
    assert deuxieme_billet_valide.status == Ticket.SCANNED
    assert billet_deja_scanne.scanned_by_id is None
    assert billet_annule.status == Ticket.CANCELED
    assert billet_non_paye.status == Ticket.CREATED


def test_valider_une_reservation_deja_scannee_repond_nothing_to_validate(tenant):
    """
    Tous les billets déjà scannés : success false, nothing_to_validate, 0 billet.
    / Nothing left to scan: success false, nothing_to_validate.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        valider_le_billet(cle_en_clair, billet)
        reponse = valider_la_reservation(cle_en_clair, billet)

    assert reponse.status_code == 200
    assert reponse.data["success"] is False
    assert reponse.data["code"] == "nothing_to_validate"
    assert reponse.data["validated_count"] == 0
    assert reponse.data["tickets"] == []


# --------------------------------------------------------------------------
# POST /scan/event_stats/
# --------------------------------------------------------------------------


def test_le_compteur_compte_les_billets_valides_et_scannes(tenant):
    """
    Événement : 2 non scannés, 1 scanné, 1 annulé, 1 non payé.
    Billets valides = 3 (non scannés + scannés), billets scannés = 1.
    / 2 unscanned + 1 scanned + 1 cancelled + 1 unpaid: 3 valid, 1 scanned.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        ajouter_un_billet_a_la_reservation(billet, Ticket.NOT_SCANNED)
        ajouter_un_billet_a_la_reservation(billet, Ticket.SCANNED)
        ajouter_un_billet_a_la_reservation(billet, Ticket.CANCELED)
        ajouter_un_billet_a_la_reservation(billet, Ticket.CREATED)
        reponse = appeler_la_vue(
            vue_compteur_de_l_evenement,
            "/scan/event_stats/",
            {"event_uuid": str(billet.reservation.event.uuid)},
            cle_en_clair,
        )

    assert reponse.status_code == 200
    assert reponse.data["valid_tickets"] == 3
    assert reponse.data["scanned_tickets"] == 1


def test_le_compteur_d_un_evenement_inconnu_repond_event_not_found(tenant):
    """Événement inconnu : 404 event_not_found. / Unknown event: 404."""
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = appeler_la_vue(
            vue_compteur_de_l_evenement,
            "/scan/event_stats/",
            {"event_uuid": "00000000-0000-4000-8000-000000000000"},
            cle_en_clair,
        )

    assert reponse.status_code == 404
    assert reponse.data["code"] == "event_not_found"
