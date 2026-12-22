"""
E2E — Lier une carte à une personne depuis sa fiche admin (vrai Fedow, vrais clics).
/ E2E — Link a card to a person from their admin page (real Fedow, real clicks).

LOCALISATION : tests/e2e/test_lier_une_carte_depuis_l_admin.py
Code testé :
- Administration/templates/admin/membership/wallet_info.html
- Administration/templates/admin/membership/lier_carte_confirmation.html
- Administration/templates/admin/widgets/card_number_qr_scan.html (script du champ,
  exécuté après une injection htmx)
- BaseBillet/views.py, MyAccount.admin_verifier_une_carte et admin_lier_une_carte
Spec : TECH_DOC/SESSIONS/QRCODECASHLESS/CHANTIER-05-lier-une-carte-depuis-l-admin.md

LE SCENARIO :
1. L'admin ouvre la tirelire d'une personne sans carte.
2. Il flashe le QR code d'une carte : le champ reçoit le numéro IMPRIMÉ, qui est
   différent du début de l'uuid du QR code.
3. Il appuie sur Entrée : la confirmation s'affiche, la fiche n'est pas enregistrée.
4. Il confirme : la carte s'affiche, Fedow et Lespass disent la même chose.

La caméra est simulée : la bibliothèque de lecture est remplacée par un faux module qui
« lit » le QR code dès son démarrage.
/ The camera is faked: the reader library is replaced by a module that reads at once.

PREREQUIS : serveur de dev et Fedow de dev.

Lancement / Run :
    make e2e ARGS="tests/e2e/test_lier_une_carte_depuis_l_admin.py -v"
"""

import uuid as uuid_module

import pytest
from playwright.sync_api import expect

from tests.e2e.test_carte_liee_par_qrcode_fed_en_caisse import (
    _creer_une_carte_neuve_chez_l_ancien_fedow_seulement,
)
from tests.e2e.test_carte_perdue_recharge_fed import _etat_de_la_carte

# Familles de tests : `make e2e-visible <famille>` (liste : make help, ou pytest.ini).
# / Test families: `make e2e-visible <family>`.
pytestmark = [
    pytest.mark.admin,
    pytest.mark.monnaie,
]


def _creer_une_personne_sans_carte(django_shell, email):
    """Une personne de ce lieu, sans carte. Renvoie son uuid. / A person, no card."""
    sortie = django_shell(
        "from django.db import connection\n"
        "from AuthBillet.utils import get_or_create_user\n"
        f"personne = get_or_create_user('{email}', send_mail=False)\n"
        "personne.client_achat.add(connection.tenant)\n"
        "print('PERSONNE=' + str(personne.pk))"
    )
    return sortie.split("PERSONNE=")[1].split()[0]


def test_flasher_verifier_puis_lier_une_carte_depuis_la_fiche(
    page, login_as_admin, django_shell
):
    email = f"e2e-lier-carte-{uuid_module.uuid4().hex[:8]}@tibillet.test"
    uuid_de_la_personne = _creer_une_personne_sans_carte(django_shell, email)

    # La carte est déjà copiée ici : le serveur connaît son numéro imprimé.
    # / The card is already copied here: the server knows its printed number.
    carte = _creer_une_carte_neuve_chez_l_ancien_fedow_seulement(django_shell)
    numero_imprime = carte["tag"]
    assert not carte["qrcode_uuid"].upper().startswith(numero_imprime)
    django_shell(
        "from QrcodeCashless.services import trouver_ou_rapatrier_la_carte\n"
        f"trouver_ou_rapatrier_la_carte('{numero_imprime}')"
    )

    faux_lecteur_de_qrcode = (
        "export default class QrScanner {"
        "  constructor(video, quandLu) { this.quandLu = quandLu; }"
        "  async start() {"
        f"    this.quandLu({{data: 'https://lespass.tibillet.localhost/qr/{carte['qrcode_uuid']}/'}});"
        "  }"
        "  stop() {}"
        "}"
    )
    page.route(
        "**/qr-scanner.min.js",
        lambda route: route.fulfill(
            content_type="text/javascript", body=faux_lecteur_de_qrcode
        ),
    )

    # --- 1. La tirelire, sans carte / The wallet, no card ---
    login_as_admin(page)
    adresse_de_la_fiche = f"/admin/AuthBillet/humanuser/{uuid_de_la_personne}/change/"
    page.goto(adresse_de_la_fiche)
    page.get_by_test_id("fiche-user-bouton-tirelire").click()
    champ_du_numero = page.locator("#lier-carte-numero")
    expect(champ_du_numero).to_be_visible(timeout=30_000)

    # --- 2. Flasher / Scan ---
    page.locator("#lier-carte-numero-qr-start").click()
    expect(champ_du_numero).to_have_value(numero_imprime)

    # --- 3. Entrée vérifie, sans enregistrer la fiche / Enter checks only ---
    champ_du_numero.press("Enter")
    confirmation = page.get_by_test_id("lier-carte-confirmation")
    expect(confirmation).to_contain_text(numero_imprime, timeout=30_000)
    expect(confirmation).to_contain_text(email)
    assert page.url.endswith(adresse_de_la_fiche)

    # --- 4. Confirmer / Confirm ---
    page.get_by_test_id("lier-carte-confirmer").click()
    expect(page.get_by_test_id("lier-carte-reussite")).to_be_visible(timeout=30_000)
    expect(page.get_by_test_id("lier-carte-avertissement")).to_have_count(0)
    expect(page.locator('[hx-post$="/admin_lost_my_card/"]')).to_be_visible()
    expect(champ_du_numero).to_have_count(0)

    etat = _etat_de_la_carte(django_shell, email, numero_imprime)
    assert not etat["anonyme_chez_fedow"]
    assert etat["wallet_fedow_de_la_carte"] == etat["wallet_de_l_adherent"]
    assert etat["porteur_local_est_lui"]
    assert etat["caisse_v2_ouvre_son_portefeuille"]
