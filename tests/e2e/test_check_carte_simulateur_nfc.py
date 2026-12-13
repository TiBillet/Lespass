"""
tests/e2e/test_check_carte_simulateur_nfc.py
Bouton « check carte » : le lecteur NFC demarre, et la carte scannee s'affiche.
/ "Check card" button: the NFC reader starts, and the scanned card shows.

LOCALISATION : tests/e2e/test_check_carte_simulateur_nfc.py

Le check carte remplace le point de vente Cashless : recharges et vidage de carte
se font depuis la fiche de la carte, sur tous les points de vente.
/ "Check card" replaces the Cashless POS: top-ups and card emptying happen from the
  card sheet, on every POS.

BUG A NE PAS REVOIR / BUG NOT TO SEE AGAIN
------------------------------------------
Quand une reponse htmx contient aussi un champ hors bande (hx-swap-oob),
htmx declenche 'htmx:afterSwap' d'abord sur ce champ : l'ecouteur de
cotton/V2/read_nfc.html se retirait sans avoir trouve le lecteur.
initNfc() n'etait jamais appele : pas de bouton simulateur, pas de lecture.
Ce test verifie que le lecteur demarre (bouton du simulateur present) et qu'il
lit une carte jusqu'au bout.
/ An out-of-band field fired 'htmx:afterSwap' first and the reader's listener
  removed itself: initNfc() never ran. This test checks the reader starts and reads.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/e2e/test_check_carte_simulateur_nfc.py -v -s
"""

import pytest
from playwright.sync_api import expect


# Familles de tests : `make e2e-visible <famille>` (liste : make help, ou pytest.ini).
# / Test families: `make e2e-visible <family>` (list: make help, or pytest.ini).
pytestmark = [pytest.mark.caisse]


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


def test_check_carte_demarre_le_simulateur_nfc_et_affiche_la_carte(
    page, pos_page, tag_de_la_carte_client_de_demo
):
    # Ouvre le PV « Bar » (donnees de create_test_pos_data)
    # / Open the "Bar" POS (create_test_pos_data seed)
    pos_page(page, "Bar")

    page.locator('[data-testid="addition-check-carte"]').click()

    # L'attente de carte s'affiche, et le lecteur a demarre :
    # en mode demo, nfc.js ajoute le bouton du simulateur.
    # / Card wait shows and the reader started: demo mode adds the simulator toggle.
    expect(page.locator('[data-testid="nfc-attente"]')).to_be_visible()
    expect(page.locator(".nfc-container .nfc-toggle-simu")).to_have_count(1)

    # Le simulateur lit la carte : la fiche de la carte s'affiche.
    # / The simulator reads the card: the card sheet shows.
    page.locator(".nfc-toggle-simu .touch").click()
    saisie_du_tag = page.locator("#nfc-simu-manual-input")
    saisie_du_tag.fill(tag_de_la_carte_client_de_demo)
    saisie_du_tag.press("Enter")

    expect(page.locator('[data-testid="retour-carte"]')).to_be_visible()
    expect(page.locator('[data-testid="retour-carte-erreur"]')).to_have_count(0)
