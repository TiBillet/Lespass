"""
tests/e2e/test_check_carte_recharge_cumul.py
Check carte : les appuis « +5 » s'additionnent dans le navigateur, sans appel réseau.
/ Card check: "+5" taps add up in the browser, with no network call.

LOCALISATION : tests/e2e/test_check_carte_recharge_cumul.py

Code testé : rechargeAjouterMontant() et rechargeEffacerCumul(), dans
laboutik/templates/laboutik/partial/hx_card_recharge.html.
Le test s'arrête à l'écran de confirmation : aucun paiement, rien n'est crédité.
/ Stops at the confirmation screen: no payment, nothing is credited.

Lancement / Run:
    make e2e ARGS="tests/e2e/test_check_carte_recharge_cumul.py"
"""

import re

import pytest
from playwright.sync_api import expect


# Familles de tests : `make e2e-visible <famille>` (liste : make help, ou pytest.ini).
# / Test families: `make e2e-visible <family>` (list: make help, or pytest.ini).
pytestmark = [pytest.mark.caisse, pytest.mark.monnaie]

URL_DE_LA_ZONE_DE_RECHARGE = "/laboutik/paiement/recharge_carte/"
NOM_DE_LA_MONNAIE_RECHARGEE = "Monnaie locale"
NOM_DE_LA_MONNAIE_OFFERTE = "Cadeau"


@pytest.fixture(scope="module")
def tag_de_la_carte_client_de_demo(django_shell):
    """Le tag de la carte client 1 de create_test_pos_data, lu dans les settings.
    / The tag of create_test_pos_data's client card 1, read from the settings."""
    sortie = django_shell(
        "from django.conf import settings\n"
        "print('TAG=' + getattr(settings, 'DEMO_TAGID_CLIENT1', '52BE6543').upper().strip())"
    )
    for ligne in sortie.splitlines():
        if ligne.startswith("TAG="):
            return ligne[len("TAG=") :]
    pytest.fail(f"Tag de la carte client de demo introuvable : {sortie}")


def _ouvrir_la_zone_de_recharge(page, pos_page, tag_de_la_carte, nom_de_la_monnaie):
    """Check carte, scan simulé de la carte, puis choix de la monnaie.
    / Card check, simulated card scan, then currency choice."""
    pos_page(page, "Bar")
    page.locator('[data-testid="addition-check-carte"]').click()
    page.locator(".nfc-toggle-simu .touch").click()
    saisie_du_tag = page.locator("#nfc-simu-manual-input")
    saisie_du_tag.fill(tag_de_la_carte)
    saisie_du_tag.press("Enter")
    page.locator(
        '[data-testid^="recharge-produit-"]', has_text=nom_de_la_monnaie
    ).click()


def test_les_appuis_de_recharge_s_additionnent_sans_appel_reseau(
    page, pos_page, tag_de_la_carte_client_de_demo
):
    """
    Trois « +5 » rapides donnent 15 € sans appel, « Effacer » remet à zéro,
    « Recharger » confirme le bon montant, « Annuler » retrouve le cumul.
    / Three quick "+5" give 15 € with no call, "Clear" resets, "Top up" confirms
    the right amount, "Cancel" brings the sum back.
    """
    appels_de_la_zone_de_recharge = []

    def noter_les_appels_de_recharge(requete):
        if URL_DE_LA_ZONE_DE_RECHARGE in requete.url:
            appels_de_la_zone_de_recharge.append(requete.url)

    page.on("request", noter_les_appels_de_recharge)

    # 1. Check carte, puis choix de la monnaie
    # / 1. Card check, then currency choice
    _ouvrir_la_zone_de_recharge(
        page, pos_page, tag_de_la_carte_client_de_demo, NOM_DE_LA_MONNAIE_RECHARGEE
    )

    bouton_plus_5 = page.locator(
        '[data-testid^="recharge-montant-"]', has_text=re.compile(r"^\s*\+5\s")
    )
    cumul = page.locator('[data-testid="recharge-cumul"]')
    bouton_recharger = page.locator('[data-testid="recharge-btn-cumul"]')
    bouton_effacer = page.locator('[data-testid="recharge-btn-effacer"]')
    expect(bouton_plus_5).to_be_visible()
    expect(bouton_recharger).to_be_disabled()
    expect(bouton_effacer).to_be_hidden()

    # 2. Trois appuis rapides, un « Effacer », puis trois appuis : aucun appel réseau
    # / 2. Three quick taps, a "Clear", then three taps: no network call
    appels_de_la_zone_de_recharge.clear()
    for _numero_de_l_appui in range(3):
        bouton_plus_5.click()
    expect(cumul).to_have_text(re.compile(r"·\s15,00\s€"))
    expect(bouton_recharger).to_be_enabled()

    bouton_effacer.click()
    expect(cumul).to_have_text(re.compile(r"·\s0,00\s€"))
    expect(bouton_recharger).to_be_disabled()
    expect(bouton_effacer).to_be_hidden()

    for _numero_de_l_appui in range(3):
        bouton_plus_5.click()
    expect(cumul).to_have_text(re.compile(r"·\s15,00\s€"))
    assert appels_de_la_zone_de_recharge == []

    # 3. « Recharger » : un seul appel, le serveur confirme 15 €
    # / 3. "Top up": a single call, the server confirms 15 €
    bouton_recharger.click()
    confirmation = page.locator('[data-testid="recharge-confirmation"]')
    expect(confirmation).to_contain_text(re.compile(r"\+\s15,00\s€"))
    assert len(appels_de_la_zone_de_recharge) == 1

    # 4. « Annuler » retrouve le cumul, et on peut encore ajouter
    # / 4. "Cancel" brings the sum back, and taps still add up
    page.locator('[data-testid="recharge-btn-annuler"]').click()
    expect(cumul).to_have_text(re.compile(r"·\s15,00\s€"))
    expect(bouton_effacer).to_be_visible()
    bouton_plus_5.click()
    expect(cumul).to_have_text(re.compile(r"·\s20,00\s€"))


def test_le_cumul_d_une_monnaie_offerte_s_affiche_sans_symbole_euro(
    page, pos_page, tag_de_la_carte_client_de_demo
):
    """
    Monnaie cadeau : deux « +5 » affichent « 10 », sans « ,00 » ni « € ».
    / Gift currency: two "+5" show "10", without ",00" or "€".
    """
    _ouvrir_la_zone_de_recharge(
        page, pos_page, tag_de_la_carte_client_de_demo, NOM_DE_LA_MONNAIE_OFFERTE
    )
    bouton_plus_5 = page.locator(
        '[data-testid^="recharge-montant-"]', has_text=re.compile(r"^\s*\+5\s*$")
    )
    bouton_plus_5.click()
    bouton_plus_5.click()

    cumul = page.locator('[data-testid="recharge-cumul"]')
    expect(cumul).to_have_text(re.compile(r"^\s*·\s10\s*$"))
