"""
Tests du suivi « quand et par qui » d'un billet scanné.
/ Tests of the "when and by whom" tracking of a scanned ticket.

LOCALISATION : tests/pytest/test_scan_quand_et_par_qui.py

LA RÈGLE TESTÉE
Un billet scanné garde l'heure du scan (`Ticket.scanned_at`) et son auteur :
- scan par l'application Scan (POST /scan/ticket/) : l'appareil (`scanned_by`) ;
- scan depuis l'admin (TicketAdmin.scanner) : le compte connecté (`scanned_by_user`).
L'API Scan renvoie `scanned_at` et `scanned_by_name`. Dé-scanner un billet depuis l'admin
efface les trois champs. L'admin affiche « date — auteur » pour un billet scanné.
/ A scanned ticket keeps the scan time and who scanned it; unscanning clears them.
"""

import pytest
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory
from django.utils import timezone, translation
from django_tenants.utils import tenant_context

from Administration.admin_tenant import description_du_scan_du_billet, staff_admin_site
from BaseBillet.models import Ticket
from BaseBillet.views_scan import list_tickets as vue_liste_des_billets
from BaseBillet.views_scan import ticket as vue_scan_du_billet
from fabriques_panier import creer_utilisateur
from test_scan_instruction_au_scan import (
    appeler_la_vue,
    creer_un_billet_valide_avec_instruction,
)

pytestmark = pytest.mark.django_db


def l_admin_des_billets():
    """Le TicketAdmin enregistré sur le site admin. / The registered TicketAdmin."""
    return staff_admin_site._registry[Ticket]


def requete_admin_de(utilisateur):
    """
    Requête GET de l'admin, avec un compte, une page précédente et les messages.
    / Admin GET request with a user, a referer and message storage.
    """
    requete = RequestFactory().get("/admin/", HTTP_REFERER="/admin/")
    requete.user = utilisateur
    requete.session = {}
    requete._messages = FallbackStorage(requete)
    return requete


def scanner_avec_l_application(billet, cle_en_clair):
    """Scanne le billet avec l'application Scan. / Scans the ticket with the Scan app."""
    return appeler_la_vue(
        vue_scan_du_billet,
        "/scan/ticket/",
        {
            "qrcode_data": billet.qrcode(),
            "event_uuid": str(billet.reservation.event.uuid),
        },
        cle_en_clair,
    )


def test_le_scan_par_l_application_garde_l_heure_et_l_appareil(tenant):
    """Scan par l'app : heure et appareil gardés. / App scan keeps time and device."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = scanner_avec_l_application(billet, cle_en_clair)
        billet.refresh_from_db()
        # Lu dans le tenant_context : l'appareil vit dans le schéma du lieu.
        # / Read inside tenant_context: the device lives in the venue schema.
        nom_de_l_appareil = billet.scanned_by.name

    assert reponse.data["success"] is True
    assert billet.scanned_at is not None
    assert nom_de_l_appareil == "TEST_scan"
    assert billet.scanned_by_user is None
    assert reponse.data["ticket"]["scanned_by_name"] == "TEST_scan"
    assert reponse.data["ticket"]["scanned_at"] == billet.scanned_at


def test_la_liste_renvoie_quand_et_par_qui(tenant):
    """La liste renvoie l'heure et l'appareil. / The list returns time and device."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        scanner_avec_l_application(billet, cle_en_clair)
        reponse = appeler_la_vue(
            vue_liste_des_billets,
            "/scan/list_tickets/",
            {"event_uuid": str(billet.reservation.event.uuid)},
            cle_en_clair,
        )
        billet.refresh_from_db()

    ligne_du_billet = reponse.data["results"][0]
    assert ligne_du_billet["scanned_by_name"] == "TEST_scan"
    assert ligne_du_billet["scanned_at"] == billet.scanned_at


def test_un_billet_non_scanne_n_a_ni_heure_ni_auteur(tenant):
    """Billet pas scanné : deux clés vides. / Unscanned ticket: both keys empty."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        reponse = appeler_la_vue(
            vue_liste_des_billets,
            "/scan/list_tickets/",
            {"event_uuid": str(billet.reservation.event.uuid)},
            cle_en_clair,
        )

    ligne_du_billet = reponse.data["results"][0]
    assert ligne_du_billet["scanned_by_name"] is None
    assert ligne_du_billet["scanned_at"] is None


def test_le_scan_depuis_l_admin_garde_l_heure_et_le_compte(tenant):
    """Scan admin : heure et compte gardés. / Admin scan keeps time and account."""
    with tenant_context(tenant):
        billet, _cle_en_clair = creer_un_billet_valide_avec_instruction("")
        compte_admin = creer_utilisateur()
        l_admin_des_billets().scanner(requete_admin_de(compte_admin), billet.pk)
        billet.refresh_from_db()

    assert billet.status == Ticket.SCANNED
    assert billet.scanned_at is not None
    assert billet.scanned_by is None
    assert billet.scanned_by_user == compte_admin
    assert billet.nom_de_qui_a_scanne() == compte_admin.email


def test_de_scanner_depuis_l_admin_efface_quand_et_par_qui(tenant):
    """Dé-scan admin : heure et auteur effacés. / Admin unscan clears time and author."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        scanner_avec_l_application(billet, cle_en_clair)
        compte_admin = creer_utilisateur()
        l_admin_des_billets().action_unscan_selected(
            requete_admin_de(compte_admin), Ticket.objects.filter(pk=billet.pk)
        )
        billet.refresh_from_db()

    assert billet.status == Ticket.NOT_SCANNED
    assert billet.scanned_at is None
    assert billet.scanned_by is None
    assert billet.scanned_by_user is None


def test_l_admin_affiche_la_date_et_l_auteur_du_scan(tenant):
    """L'admin affiche « date — appareil ». / The admin shows "date — device"."""
    with tenant_context(tenant):
        billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        scanner_avec_l_application(billet, cle_en_clair)
        billet.refresh_from_db()
        texte_affiche = description_du_scan_du_billet(billet)
        heure_locale_attendue = timezone.localtime(billet.scanned_at).strftime(
            "%d/%m/%Y %H:%M"
        )

    assert texte_affiche == f"{heure_locale_attendue} — TEST_scan"


def test_un_billet_scanne_avant_le_suivi_reste_lisible(tenant):
    """
    Billet scanné avant le suivi (ni heure ni auteur) : texte explicite, pas de plantage.
    / Ticket scanned before tracking: explicit text, no crash.
    """
    with tenant_context(tenant):
        billet, _cle_en_clair = creer_un_billet_valide_avec_instruction("")
        Ticket.objects.filter(pk=billet.pk).update(status=Ticket.SCANNED)
        billet.refresh_from_db()
        # Traduit hors requête : sans override, le texte prendrait la langue laissée
        # active par le test d'avant (souvent l'anglais d'un client de test).
        # / Translated outside a request: pin the language.
        with translation.override("fr"):
            texte_affiche = str(description_du_scan_du_billet(billet))

    assert texte_affiche == "Scanné (heure et auteur inconnus)"
