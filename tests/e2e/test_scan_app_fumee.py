"""
Tests de fumée de l'application Scan, sur le banc de test navigateur.
/ Smoke tests of the Scan app, on the browser test bench.

LOCALISATION : tests/e2e/test_scan_app_fumee.py

Ces tests vérifient que le banc fonctionne de bout en bout avec l'app telle qu'elle est :
le faux QRScanner présente un QR, le faux plugin HTTP passe par le relais, le vrai
Lespass de dev répond, et la base change.
/ These tests check the bench works end to end with the app as it is.

Le banc : scan-app/banc/ (README.md). Les outils : tests/e2e/outils_banc_scan_app.py.

Lancement / Run:
    make e2e scan
    docker exec lespass_django poetry run pytest tests/e2e/test_scan_app_fumee.py -q
"""

# Les fixtures du banc sont importées de outils_banc_scan_app.py, puis demandées en
# paramètre des tests : ruff y voit une redéfinition (F811), à tort.
# / Bench fixtures are imported then requested as test parameters: F811 is a false alarm.
# ruff: noqa: F811

import pytest
from playwright.sync_api import expect

from tests.e2e.outils_banc_scan_app import (  # noqa: F401 (fixtures pytest)
    STATUT_SCANNE,
    attendre_le_statut_du_billet,
    banc,
    billetterie_du_banc,
    l_appareil_est_appaire,
    serveur_du_banc,
)


# Famille de tests : `make e2e scan` (liste : make help, ou pytest.ini).
# / Test family: `make e2e scan`.
pytestmark = [pytest.mark.scan]


def test_l_appairage_par_le_qr_enregistre_la_cle_et_ouvre_les_evenements(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Le portier scanne le QR d'appairage de l'admin : l'app garde la clé, l'appareil
    est marqué appairé en base, et la liste des événements s'ouvre.
    / Scanning the admin's pairing QR stores the key, claims the device, opens events.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)

    cle_gardee_par_l_app = banc.page.evaluate("() => localStorage.getItem('apiKey')")
    assert cle_gardee_par_l_app, "L'app n'a pas gardé la clé API après l'appairage."
    assert l_appareil_est_appaire(
        django_db_blocker, billetterie_du_banc.uuid_de_l_appareil
    )


def test_la_liste_des_evenements_montre_l_evenement_de_test(banc, billetterie_du_banc):
    """
    Après l'appairage, l'événement créé pour le test est dans la liste.
    / After pairing, the test event is listed.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)

    ligne_de_l_evenement = banc.page.locator(
        "#events-list li", has_text=billetterie_du_banc.nom_de_l_evenement
    )
    expect(ligne_de_l_evenement).to_be_visible(timeout=15_000)


def test_valider_un_billet_depuis_la_liste_le_passe_en_scanne_en_base(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Dans la liste des billets, le portier cherche un nom et touche « Valider » :
    le billet passe en « scanné » en base, scanné par cet appareil.
    / From the ticket list, search a name and tap « Valider »: the ticket is scanned.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)
    banc.choisir_l_evenement(billetterie_du_banc.nom_de_l_evenement)
    banc.ouvrir_la_liste_des_billets()

    banc.page.locator("#search").fill("Bruno")
    ligne_du_billet = banc.page.locator(
        "#reservation-list li", has_text=billetterie_du_banc.nom_de_famille
    ).filter(has_text="Bruno")
    banc.valider_le_billet_de_la_ligne(ligne_du_billet)

    statut_en_base = attendre_le_statut_du_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_2, STATUT_SCANNE
    )
    assert statut_en_base == STATUT_SCANNE


def test_scanner_un_billet_valide_le_passe_en_scanne_en_base(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Le portier choisit l'événement, lance le scan et présente un billet valide :
    le billet passe en « scanné » en base.
    / Scanning a valid ticket marks it scanned in the DB.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)
    banc.choisir_l_evenement(billetterie_du_banc.nom_de_l_evenement)
    banc.demarrer_le_scan()

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)

    statut_en_base = attendre_le_statut_du_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_1, STATUT_SCANNE
    )
    assert statut_en_base == STATUT_SCANNE, (
        f"Billet pas scanné en base. Fenêtres de l'app : {banc.messages_des_fenetres}"
    )
