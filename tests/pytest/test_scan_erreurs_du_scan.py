"""
Tests des erreurs du scan par QR code (POST /scan/ticket/).
/ Tests of the QR code scan errors.

LOCALISATION : tests/pytest/test_scan_erreurs_du_scan.py

LA RÈGLE TESTÉE
Chaque erreur répond {"success": false, "error": "<texte>", "code": "<code>"}, jamais
une erreur 500 :
- 406 wrong_event : billet d'un autre événement. Le texte « Event error » ne change pas
  (l'application 1.1.2 le teste) et `ticket_event` donne le nom de l'autre événement ;
- 400 invalid_signature : QR code signé par une autre clé, ou signature pas en base64 ;
- 400 invalid_qrcode : QR code mal formé ;
- 400 invalid_uuid : uuid de l'événement ou du billet mal formé ;
- 400 missing_event_uuid : événement absent ;
- 404 ticket_not_found : billet inconnu.
Un refus de scan (déjà scanné) répond 200 avec un `code` et garde son message exact.
/ Every scan error has a stable code and never answers 500.
"""

import pytest
from django_tenants.utils import tenant_context

from BaseBillet.models import Ticket
from BaseBillet.views_scan import check_ticket as vue_verification_du_billet
from BaseBillet.views_scan import ticket as vue_scan_du_billet
from fabriques_panier import creer_evenement_avec_tarif
from fedow_connect.utils import data_to_b64, sign_message
from test_scan_instruction_au_scan import (
    appeler_la_vue,
    creer_un_billet_valide_avec_instruction,
)

pytestmark = pytest.mark.django_db


def scanner_avec_ces_donnees(cle_en_clair, donnees):
    """Appelle POST /scan/ticket/ avec ces données. / Calls POST /scan/ticket/."""
    return appeler_la_vue(vue_scan_du_billet, "/scan/ticket/", donnees, cle_en_clair)


def test_un_billet_d_un_autre_evenement_repond_406_event_error(tenant):
    """
    Billet scanné sur le mauvais événement : 406, texte « Event error », code
    wrong_event, et le nom de l'événement du billet. Le billet reste non scanné.
    / Ticket of another event: 406, "Event error", wrong_event, ticket_event.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        autre_evenement = creer_evenement_avec_tarif().evenement
        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": billet.qrcode(),
                "event_uuid": str(autre_evenement.uuid),
            },
        )
        billet.refresh_from_db()
        nom_de_l_evenement_du_billet = billet.reservation.event.name

    assert reponse.status_code == 406
    assert reponse.data["success"] is False
    assert reponse.data["error"] == "Event error"
    assert reponse.data["code"] == "wrong_event"
    assert reponse.data["ticket_event"]["name"] == nom_de_l_evenement_du_billet
    assert billet.status == Ticket.NOT_SCANNED


def test_un_qrcode_signe_par_une_autre_cle_repond_invalid_signature(tenant):
    """
    QR code au bon uuid, signé par la clé d'un autre événement : 400 invalid_signature.
    Le billet reste non scanné.
    / QR code signed by another event's key: 400 invalid_signature.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        autre_evenement = creer_evenement_avec_tarif().evenement
        donnees_du_qrcode = data_to_b64({"uuid": str(billet.uuid)})
        signature_d_une_autre_cle = sign_message(
            donnees_du_qrcode, autre_evenement.get_private_key()
        ).decode("utf-8")
        qrcode_falsifie = (
            f"{donnees_du_qrcode.decode('utf8')}:{signature_d_une_autre_cle}"
        )

        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": qrcode_falsifie,
                "event_uuid": str(billet.reservation.event.uuid),
            },
        )
        billet.refresh_from_db()

    assert reponse.status_code == 400
    assert reponse.data["code"] == "invalid_signature"
    assert billet.status == Ticket.NOT_SCANNED


def test_une_signature_qui_n_est_pas_du_base64_repond_invalid_signature(tenant):
    """
    Signature au mauvais format base64 : 400 invalid_signature, pas 500.
    / A signature that is not base64: 400 invalid_signature, not 500.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        donnees_du_qrcode = billet.qrcode().split(":")[0]
        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": f"{donnees_du_qrcode}:abc",
                "event_uuid": str(billet.reservation.event.uuid),
            },
        )

    assert reponse.status_code == 400
    assert reponse.data["code"] == "invalid_signature"


def test_un_qrcode_sans_separateur_repond_invalid_qrcode(tenant):
    """QR code sans « : » : 400 invalid_qrcode. / QR code without ":": invalid_qrcode."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": "nimportequoi",
                "event_uuid": str(billet.reservation.event.uuid),
            },
        )

    assert reponse.status_code == 400
    assert reponse.data["success"] is False
    assert reponse.data["error"] == "Invalid QR code format"
    assert reponse.data["code"] == "invalid_qrcode"


def test_un_qrcode_qui_n_est_pas_du_json_repond_invalid_qrcode(tenant):
    """Données du QR pas en JSON : 400 invalid_qrcode. / Non-JSON QR data: invalid_qrcode."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": "Y2VjaSBuJ2VzdCBwYXMgZHUganNvbg==:signature",
                "event_uuid": str(billet.reservation.event.uuid),
            },
        )

    assert reponse.status_code == 400
    assert reponse.data["code"] == "invalid_qrcode"


def test_un_uuid_de_billet_mal_forme_dans_le_qrcode_repond_invalid_uuid(tenant):
    """
    QR code dont l'uuid n'est pas un uuid : 400 invalid_uuid (et non 500).
    / QR code with a malformed ticket uuid: 400 invalid_uuid, not 500.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        donnees_au_mauvais_uuid = data_to_b64({"uuid": "pas-un-uuid"}).decode("utf8")
        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": f"{donnees_au_mauvais_uuid}:signature",
                "event_uuid": str(billet.reservation.event.uuid),
            },
        )

    assert reponse.status_code == 400
    assert reponse.data["code"] == "invalid_uuid"


def test_un_uuid_d_evenement_mal_forme_repond_invalid_uuid(tenant):
    """event_uuid mal formé : 400 invalid_uuid. / Malformed event_uuid: invalid_uuid."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": billet.qrcode(),
                "event_uuid": "pas-un-uuid",
            },
        )

    assert reponse.status_code == 400
    assert reponse.data["error"] == "Invalid event uuid"
    assert reponse.data["code"] == "invalid_uuid"


def test_sans_evenement_le_scan_repond_missing_event_uuid(tenant):
    """
    Sans event_uuid : 400, texte existant « Event uuid is required ».
    / Without event_uuid: 400 with the existing text.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = scanner_avec_ces_donnees(
            cle_en_clair, {"qrcode_data": billet.qrcode()}
        )

    assert reponse.status_code == 400
    assert reponse.data["error"] == "Event uuid is required"
    assert reponse.data["code"] == "missing_event_uuid"


def test_un_billet_inconnu_repond_404_ticket_not_found(tenant):
    """Billet absent de ce lieu : 404 ticket_not_found. / Unknown ticket: 404."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        qrcode_du_billet = billet.qrcode()
        uuid_de_l_evenement = str(billet.reservation.event.uuid)
        billet.delete()
        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": qrcode_du_billet,
                "event_uuid": uuid_de_l_evenement,
            },
        )

    assert reponse.status_code == 404
    assert reponse.data["code"] == "ticket_not_found"


def test_un_billet_deja_scanne_garde_son_message_et_porte_un_code(tenant):
    """
    Deuxième scan du même billet : 200, success false, message exact
    « Ticket already scanned » et code ticket_already_scanned.
    / Second scan: exact "Ticket already scanned" message and its code.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        donnees_du_scan = {
            "qrcode_data": billet.qrcode(),
            "event_uuid": str(billet.reservation.event.uuid),
        }
        premiere_reponse = scanner_avec_ces_donnees(cle_en_clair, donnees_du_scan)
        deuxieme_reponse = scanner_avec_ces_donnees(cle_en_clair, donnees_du_scan)

    assert premiere_reponse.data["code"] == "ticket_scanned"
    assert deuxieme_reponse.status_code == 200
    assert deuxieme_reponse.data["success"] is False
    assert deuxieme_reponse.data["message"] == "Ticket already scanned"
    assert deuxieme_reponse.data["code"] == "ticket_already_scanned"


def test_un_qrcode_forge_sur_un_autre_evenement_repond_invalid_signature(tenant):
    """
    QR code forgé, scanné sur un autre événement que celui du billet : la signature est
    vérifiée d'abord, la réponse est 400 invalid_signature. Le 406 et `ticket_event`
    (qui donneraient le nom de l'événement du billet) ne sont pas renvoyés.
    / Forged QR on another event: 400 invalid_signature, never the 406 with ticket_event.
    """
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        autre_evenement = creer_evenement_avec_tarif().evenement
        donnees_du_qrcode = data_to_b64({"uuid": str(billet.uuid)})
        signature_d_une_autre_cle = sign_message(
            donnees_du_qrcode, autre_evenement.get_private_key()
        ).decode("utf-8")
        qrcode_falsifie = (
            f"{donnees_du_qrcode.decode('utf8')}:{signature_d_une_autre_cle}"
        )

        reponse = scanner_avec_ces_donnees(
            cle_en_clair,
            {
                "qrcode_data": qrcode_falsifie,
                "event_uuid": str(autre_evenement.uuid),
            },
        )

    assert reponse.status_code == 400
    assert reponse.data["code"] == "invalid_signature"
    assert "ticket_event" not in reponse.data


def test_la_verification_sans_qrcode_garde_son_statut_406(tenant):
    """
    POST /scan/check_ticket/ sans QR code : 406 (statut historique), code missing_qrcode.
    / check_ticket without QR code: historical 406, missing_qrcode.
    """
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = appeler_la_vue(
            vue_verification_du_billet, "/scan/check_ticket/", {}, cle_en_clair
        )

    assert reponse.status_code == 406
    assert reponse.data["code"] == "missing_qrcode"


def test_la_verification_avec_un_qrcode_qui_n_est_pas_du_texte_repond_400(tenant):
    """
    POST /scan/check_ticket/ avec un QR code qui n'est pas du texte (un objet JSON) :
    400 invalid_qrcode. Seul le QR code absent garde le 406.
    / check_ticket with a non-text QR code: 400 invalid_qrcode.
    """
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = appeler_la_vue(
            vue_verification_du_billet,
            "/scan/check_ticket/",
            {"qrcode_data": {"pas": "du texte"}},
            cle_en_clair,
        )

    assert reponse.status_code == 400
    assert reponse.data["code"] == "invalid_qrcode"
