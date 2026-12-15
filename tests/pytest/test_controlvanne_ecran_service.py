# ruff: noqa: F811
# F811 : les paramètres des tests portent le nom des fixtures importées de
# test_controlvanne_billing.py — c'est ainsi que pytest les injecte.
# / Test parameters are named after imported fixtures: that is how pytest injects them.
"""
Écran de la tireuse : liste de prix, boîte Départ / Servi / Reste, « Santé ».
/ Tap screen: price list, start / served / left box, "Cheers".

LOCALISATION : tests/pytest/test_controlvanne_ecran_service.py

Le rendu en direct (WebSocket, états, animation) est du JS et du CSS : il se
vérifie dans un navigateur. Ici, on vérifie seulement ce que le serveur rend.
/ Live rendering is JS/CSS (browser). Here we only check the server rendering.

Les fixtures « tireuse » viennent de test_controlvanne_billing.py (fût à 5 €/L).
Elles sont importées PAR LEUR NOM, sinon pytest recollecterait ses tests.
/ Fixtures imported by name from test_controlvanne_billing.py (keg at 5 €/L).
"""

from decimal import Decimal

from django.template.loader import render_to_string
from django_tenants.utils import tenant_context

from test_controlvanne_billing import tireuse_billing  # noqa: F401 (fixture pytest)


def test_prix_d_une_pinte_vaut_deux_demis(tireuse_billing, tenant):
    """50 cl = deux verres de 25 cl = la moitié du prix au litre."""
    with tenant_context(tenant):
        assert tireuse_billing.prix_litre == Decimal("5.00")
        assert tireuse_billing.prix_pinte_50cl == Decimal("2.50")
        assert tireuse_billing.prix_pinte_50cl == 2 * tireuse_billing.prix_verre_25cl


def test_ecran_de_la_tireuse_rend_la_nouvelle_mise_en_page(tireuse_billing, tenant):
    """
    L'écran d'une tireuse contient la liste de prix, la boîte de compte et
    « Santé ». Le verre et l'ancien écran de bilan n'existent plus.
    / The tap screen has the price list, the account box and "Cheers".
    """
    with tenant_context(tenant):
        html = render_to_string(
            "controlvanne/partial/tireuse_ecran.html", {"bec": tireuse_billing}
        )

    for identifiant in (
        "tireuse-liste-prix",
        "tireuse-solde-depart",
        "tireuse-servi-cl",
        "tireuse-servi-prix",
        "tireuse-reste",
        "tireuse-reste-offert",
        "tireuse-sante",
    ):
        assert f'data-testid="{identifiant}"' in html, identifiant

    # Liste de prix : 25 cl, 50 cl et 1 L, avec les prix du fût à 5 €/L
    # / Price list: 25 cl, 50 cl and 1 L at 5 €/L
    assert ">1,25&nbsp;€<" in html
    assert ">2,50&nbsp;€<" in html
    assert ">5&nbsp;€<" in html

    assert "tireuse-etape-fin" not in html
    assert "serve__glass" not in html
