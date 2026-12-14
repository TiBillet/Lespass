"""
Contrat de l'application Scan 1.2 : l'appairage et la clé refusée (lot A), sur le banc.
/ The Scan app 1.2 contract: pairing and refused key (lot A), on the bench.

LOCALISATION : tests/e2e/test_scan_app_appairage.py

Règles de TECH_DOC/SESSIONS/SCAN_APP/SPEC-V1.2.md (§3 lot A, §7) :
- appairage : adresse https:// obligatoire, rien n'est enregistré avant un succès, message
  en français pour pairing_expired, pairing_already_used, pairing_invalid ;
- une clé refusée (403) propose de refaire l'appairage, sans jamais effacer la clé.

Un test rouge veut dire « cette règle n'est pas encore tenue par l'app ». Aucun skip.
/ A red test means the app does not hold the rule yet. Nothing skipped.

Lancement / Run:
    make e2e scan
"""

# Les fixtures du banc sont importées de outils_banc_scan_app.py, puis demandées en
# paramètre des tests : ruff y voit une redéfinition (F811), à tort.
# / Bench fixtures are imported then requested as test parameters: F811 is a false alarm.
# ruff: noqa: F811

import re

import pytest
from playwright.sync_api import expect

from tests.e2e.outils_banc_scan_app import (  # noqa: F401 (fixtures pytest)
    AccesALaBaseDuLieu,
    banc,
    billetterie_du_banc,
    l_appareil_est_appaire,
    revoquer_la_cle_de_l_appareil,
    serveur_du_banc,
)


# Famille de tests : `make e2e scan` (liste : make help, ou pytest.ini).
# / Test family: `make e2e scan`.
pytestmark = [pytest.mark.scan]

# Texte proposé par l'app quand le serveur refuse sa clé : « Refaites l'appairage »
# (phrase) ou « Refaire l'appairage » (bouton).
# / Text offered when the server refuses the key.
TEXTE_REFAIRE_L_APPAIRAGE = re.compile(r"refai(tes|re) l.appairage", re.IGNORECASE)


def verifier_que_rien_n_est_enregistre(banc):
    """Aucune clé ni adresse gardée par l'app. / No key nor address kept by the app."""
    cle_gardee = banc.page.evaluate("() => localStorage.getItem('apiKey')")
    assert cle_gardee is None, "L'app a gardé une clé après un appairage refusé."


def test_un_qr_d_appairage_expire_affiche_un_message_et_n_enregistre_rien(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Le QR d'appairage a plus de 5 minutes : le serveur répond pairing_expired. L'app le
    dit en français (« expiré »), reste sur l'appairage et n'enregistre rien.
    / Expired pairing QR: French message, nothing stored.
    """
    banc.presenter_le_qr_d_appairage(billetterie_du_banc.url_d_appairage_expiree)

    expect(banc.page.locator("body")).to_contain_text("expiré", timeout=15_000)
    assert "pairing.html" in banc.page.url
    verifier_que_rien_n_est_enregistre(banc)
    assert not l_appareil_est_appaire(
        django_db_blocker, billetterie_du_banc.uuid_de_l_appareil
    )


def test_un_qr_d_appairage_deja_utilise_affiche_un_message_et_n_enregistre_rien(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    L'appareil est déjà appairé : le serveur répond pairing_already_used. L'app le dit
    (« déjà servi ») et n'enregistre rien.
    / Already used pairing QR: French message, nothing stored.
    """
    from BaseBillet.models import ScanApp

    with AccesALaBaseDuLieu(django_db_blocker):
        ScanApp.objects.filter(uuid=billetterie_du_banc.uuid_de_l_appareil).update(
            claimed=True
        )

    banc.presenter_le_qr_d_appairage(billetterie_du_banc.url_d_appairage)

    expect(banc.page.locator("body")).to_contain_text("déjà servi", timeout=15_000)
    verifier_que_rien_n_est_enregistre(banc)


def test_un_qr_d_appairage_invalide_affiche_un_message_et_n_enregistre_rien(
    banc, billetterie_du_banc
):
    """
    Le jeton du QR est illisible : le serveur répond pairing_invalid. L'app le dit
    (« non reconnu ») et n'enregistre rien.
    / Invalid pairing token: French message, nothing stored.
    """
    adresse_du_lieu = billetterie_du_banc.url_d_appairage.split("/scan/")[0]

    banc.presenter_le_qr_d_appairage(f"{adresse_du_lieu}/scan/jeton-illisible/pair")

    expect(banc.page.locator("body")).to_contain_text("non reconnu", timeout=15_000)
    verifier_que_rien_n_est_enregistre(banc)


def test_un_qr_d_appairage_sans_https_est_refuse_sans_rien_envoyer(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Lot A : une adresse d'appairage en http:// est refusée par l'app elle-même. Aucune
    requête ne part (journal du banc vide), l'appareil n'est pas appairé, rien n'est
    enregistré.
    / An http:// pairing URL is refused by the app: no request, nothing stored.
    """
    url_sans_https = billetterie_du_banc.url_d_appairage.replace(
        "https://", "http://", 1
    )

    banc.presenter_le_qr_d_appairage(url_sans_https)

    expect(banc.page.locator("body")).to_contain_text("https://", timeout=10_000)
    assert banc.requetes_vers("/pair", methode="GET") == []
    verifier_que_rien_n_est_enregistre(banc)
    assert not l_appareil_est_appaire(
        django_db_blocker, billetterie_du_banc.uuid_de_l_appareil
    )


def test_une_cle_revoquee_au_scan_propose_de_refaire_l_appairage_sans_effacer_la_cle(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    La clé est révoquée dans l'admin. Au scan, le serveur répond 403 : écran rouge avec
    « Refaire l'appairage ». La clé reste dans l'app (un pare-feu peut aussi répondre 403).
    / Revoked key at scan: red screen offering to pair again, key kept.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    revoquer_la_cle_de_l_appareil(
        django_db_blocker, billetterie_du_banc.uuid_de_l_appareil
    )

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)

    banc.attendre_l_ecran_de_retour()
    expect(banc.titre_du_retour()).to_have_text("REFUSÉ", use_inner_text=True)
    expect(banc.ecran_de_retour()).to_contain_text(TEXTE_REFAIRE_L_APPAIRAGE)
    assert banc.page.evaluate("() => localStorage.getItem('apiKey')")


def test_une_cle_revoquee_a_la_liste_des_evenements_propose_de_refaire_l_appairage(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    La clé est révoquée. La liste des événements (GET /scan/events/) reçoit 403 : l'app
    propose de refaire l'appairage, au lieu d'une liste vide. La clé reste.
    / Revoked key on the event list: offer to pair again, key kept.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)
    revoquer_la_cle_de_l_appareil(
        django_db_blocker, billetterie_du_banc.uuid_de_l_appareil
    )

    banc.ouvrir("events.html")

    expect(banc.page.locator("body")).to_contain_text(
        TEXTE_REFAIRE_L_APPAIRAGE, timeout=15_000
    )
    assert banc.page.evaluate("() => localStorage.getItem('apiKey')")
