"""
E2E — Remplacer sa carte en scannant la nouvelle (vrai Fedow, vrais clics).
/ E2E — Replace one's card by scanning the new one (real Fedow, real clicks).

LOCALISATION : tests/e2e/test_remplacer_sa_carte_par_le_qrcode.py
Code testé : BaseBillet/views.py, ScanQrCode.retrieve et ScanQrCode.remplacer.
Spec : TECH_DOC/SESSIONS/OTP/CHANTIER-07-qrcode-par-le-guichet.md, §3.3.

LE SCENARIO :
1. Une personne connectée lie une carte A par son QR code (bouton « Lier »).
2. Elle scanne une carte B vierge : la page propose « Remplacer » et affiche le
   numéro de la carte A. Elle clique.
3. Chez Fedow ET dans Lespass, la carte A est anonyme, la carte B porte son
   portefeuille. La caisse V2 ouvre son portefeuille avec la carte B.
/ 1. Link card A. 2. Scan blank card B, click "Replace". 3. A is anonymous, B holds the wallet.

PREREQUIS : serveur de dev et Fedow de dev.

Lancement / Run :
    make e2e ARGS="tests/e2e/test_remplacer_sa_carte_par_le_qrcode.py -v"
"""

import uuid as uuid_module

import pytest
from playwright.sync_api import expect

from tests.e2e.test_carte_liee_par_qrcode_fed_en_caisse import (
    _creer_une_carte_neuve_chez_l_ancien_fedow_seulement,
    _lier_la_carte_par_son_qrcode,
)
from tests.e2e.test_carte_perdue_recharge_fed import _etat_de_la_carte

# Familles de tests : `make e2e-visible <famille>` (liste : make help, ou pytest.ini).
# / Test families: `make e2e-visible <family>`.
pytestmark = [
    pytest.mark.qrcode,
    pytest.mark.monnaie,
]


def test_remplacer_sa_carte_desactive_l_ancienne_et_lie_la_nouvelle(
    page, login_as, django_shell
):
    email = f"e2e-remplacer-{uuid_module.uuid4().hex[:8]}@tibillet.test"

    # --- 1. La carte A, liée par son QR code / Card A, linked by QR code ---
    carte_a = _creer_une_carte_neuve_chez_l_ancien_fedow_seulement(django_shell)
    _lier_la_carte_par_son_qrcode(
        page, login_as, django_shell, carte_a["qrcode_uuid"], email
    )

    etat_de_la_carte_a = _etat_de_la_carte(django_shell, email, carte_a["tag"])
    assert etat_de_la_carte_a["porteur_local_est_lui"], (
        "La carte A n'est pas liée en local."
    )
    assert not etat_de_la_carte_a["anonyme_chez_fedow"], (
        "La carte A n'est pas liée chez Fedow."
    )

    # --- 2. Scan de la carte B vierge, puis « Remplacer » / Scan blank card B, then "Replace" ---
    carte_b = _creer_une_carte_neuve_chez_l_ancien_fedow_seulement(django_shell)
    page.goto(f"/qr/{carte_b['qrcode_uuid']}/")

    expect(page.locator('[data-testid="qrcode-cartes-actuelles"]')).to_contain_text(
        carte_a["tag"]
    )
    expect(page.locator('[data-testid="qrcode-bouton-lier"]')).to_have_count(0)
    page.locator('[data-testid="qrcode-bouton-remplacer"]').click()
    page.wait_for_url(lambda url: "/my_account" in url, timeout=30_000)

    # --- 3. Les deux registres / Both registries ---
    etat_de_la_carte_a = _etat_de_la_carte(django_shell, email, carte_a["tag"])
    assert etat_de_la_carte_a["anonyme_chez_fedow"], (
        "La carte A est encore liée chez Fedow."
    )
    assert not etat_de_la_carte_a["porteur_local_est_lui"], (
        "La carte A est encore liée en local."
    )
    assert not etat_de_la_carte_a["caisse_v2_ouvre_son_portefeuille"], (
        "La caisse V2 ouvre encore son portefeuille avec la carte A."
    )

    etat_de_la_carte_b = _etat_de_la_carte(django_shell, email, carte_b["tag"])
    assert not etat_de_la_carte_b["anonyme_chez_fedow"], (
        "La carte B n'est pas liée chez Fedow."
    )
    assert (
        etat_de_la_carte_b["wallet_fedow_de_la_carte"]
        == etat_de_la_carte_b["wallet_de_l_adherent"]
    )
    assert etat_de_la_carte_b["porteur_local_est_lui"], (
        "La carte B n'est pas liée en local."
    )
    assert etat_de_la_carte_b["caisse_v2_ouvre_son_portefeuille"], (
        "La caisse V2 n'ouvre pas son portefeuille avec la carte B."
    )
