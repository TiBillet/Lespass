"""
tests/pytest/test_stock_unite_saisie_pos.py
Panneau stock du POS (mode édition) : saisie en g ou kg, en cl ou L.
/ POS stock panel (long press): input in g or kg, in cl or L.

Couvre / Covers:
- _convertir_quantite_saisie_en_unite_de_base : kg → g, L → cl, virgule,
  unité de base inchangée, saisie trop précise ou illisible refusée
- article_panel_stock.html : les boutons d'unité n'apparaissent que pour un
  stock en grammes ou en centilitres, et l'unité choisie reste cochée

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_stock_unite_saisie_pos.py -v

LOCALISATION : tests/pytest/test_stock_unite_saisie_pos.py
"""

import sys

# Le code Django est dans /DjangoFiles a l'interieur du conteneur.
# / Django code is in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django

django.setup()

import re

import pytest
from django.template.loader import render_to_string
from django_tenants.utils import tenant_context

from Customers.models import Client
from laboutik.serializers import SaisieQuantiteStockSerializer
from laboutik.views import _build_stock_context


# Prefixe pour identifier les donnees de ce module et les nettoyer.
# / Prefix to identify this module's data and clean it up.
TEST_PREFIX = "[test_stock_unite_saisie_pos]"

TENANT_SCHEMA = "lespass"


def _convertir(quantite, unite_du_stock, unite_choisie):
    """
    Passe la saisie dans le serializer. Renvoie la quantité en unité de base,
    ou les erreurs du serializer (dict) si la saisie est refusée.
    / Runs the input through the serializer: base quantity, or the errors.
    """
    serializer = SaisieQuantiteStockSerializer(
        data={"quantite": quantite, "unite_choisie": unite_choisie},
        context={"unite_du_stock": unite_du_stock},
    )
    if not serializer.is_valid():
        return serializer.errors
    return serializer.validated_data["quantite_en_unite_de_base"]


# --------------------------------------------------------------------------- #
#  Conversion de la saisie / Input conversion                                 #
# --------------------------------------------------------------------------- #


def test_un_virgule_cinq_kg_donne_1500_grammes():
    """1.5 kg sur un stock en grammes devient 1500.
    / 1.5 kg on a gram stock becomes 1500."""
    assert _convertir("1.5", "GR", "kg") == 1500


def test_zero_virgule_33_litre_donne_33_centilitres():
    """0.33 L sur un stock en centilitres devient 33.
    / 0.33 L on a centilitre stock becomes 33."""
    assert _convertir("0.33", "CL", "L") == 33


def test_la_virgule_francaise_est_acceptee():
    """Une virgule vaut un point : « 2,5 » kg devient 2500.
    / A comma counts as a dot: "2,5" kg becomes 2500."""
    assert _convertir("2,5", "GR", "kg") == 2500


def test_unite_de_base_renvoie_le_texte_tel_quel():
    """En grammes, rien n'est converti : le serializer de mouvement valide ensuite.
    / In grams, nothing is converted: the movement serializer validates afterwards."""
    assert _convertir("250", "GR", "g") == "250"


def test_stock_en_pieces_ignore_l_unite():
    """Un stock en pièces n'a pas de choix d'unité : la saisie reste telle quelle.
    / A stock in pieces has no unit choice: input is kept."""
    assert _convertir("3", "UN", "kg") == "3"


def test_unite_absente_vaut_unite_de_base():
    """Sans unité postée, la saisie est en g.
    / Without a posted unit, input is in grams."""
    assert _convertir("250", "GR", "") == "250"


def test_unite_inconnue_pour_ce_stock_est_refusee():
    """« kg » sur un stock en centilitres est refusé.
    / "kg" on a centilitre stock is refused."""
    assert "unite_choisie" in _convertir("1", "CL", "kg")


def test_saisie_trop_precise_est_refusee():
    """0.3335 L ferait 33,35 cl : le stock se compte en cl entiers.
    / 0.3335 L would be 33.35 cl: stock is counted in whole cl."""
    assert "quantite" in _convertir("0.3335", "CL", "L")


def test_saisie_illisible_est_refusee():
    """Un texte qui n'est pas un nombre est refusé en kg.
    / Non-numeric text is refused in kg."""
    assert "quantite" in _convertir("abc", "GR", "kg")


# --------------------------------------------------------------------------- #
#  Rendu du panneau / Panel rendering                                         #
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def tenant():
    """Le tenant 'lespass' (doit exister dans la base).
    / The 'lespass' tenant (must exist in the database)."""
    return Client.objects.get(schema_name=TENANT_SCHEMA)


@pytest.fixture(scope="module", autouse=True)
def cleanup_test_data(tenant):
    """
    Supprime les donnees de ce module APRES execution.
    Ordre FK : MouvementStock → Stock → Product.
    / Deletes this module's data AFTER execution. FK order respected.
    """
    yield

    with tenant_context(tenant):
        from BaseBillet.models import Product
        from inventaire.models import MouvementStock, Stock

        MouvementStock.objects.filter(
            stock__product__name__startswith=TEST_PREFIX
        ).delete()
        Stock.objects.filter(product__name__startswith=TEST_PREFIX).delete()
        Product.objects.filter(name__startswith=TEST_PREFIX).delete()


def _rendre_panneau_stock(nom, unite, unite_choisie=None):
    """Cree un produit et son stock, puis rend le panneau stock en HTML.
    / Creates a product and its stock, then renders the stock panel as HTML."""
    from BaseBillet.models import Product
    from inventaire.models import Stock

    produit = Product.objects.create(
        name=f"{TEST_PREFIX} {nom}",
        methode_caisse=Product.VENTE,
        publish=True,
    )
    stock = Stock.objects.create(product=produit, quantite=0, unite=unite)
    context = _build_stock_context(produit, stock, unite_choisie=unite_choisie)
    return render_to_string("laboutik/partial/article_panel_stock.html", context)


def test_stock_en_grammes_affiche_les_boutons_g_et_kg(tenant):
    """Stock en grammes : deux boutons g et kg, g coché par défaut.
    / Gram stock: g and kg buttons, g checked by default."""
    with tenant_context(tenant):
        html = _rendre_panneau_stock("Farine", "GR")

    assert 'data-testid="stock-unite-g"' in html
    assert 'data-testid="stock-unite-kg"' in html
    assert re.search(r'value="g"\s+checked', html)
    assert not re.search(r'value="kg"\s+checked', html)


def test_stock_en_centilitres_garde_le_litre_coche(tenant):
    """Après une action en L, le bouton L reste coché.
    / After an action in L, the L button stays checked."""
    with tenant_context(tenant):
        html = _rendre_panneau_stock("Sirop", "CL", unite_choisie="L")

    assert 'data-testid="stock-unite-cl"' in html
    assert re.search(r'value="L"\s+checked', html)
    assert not re.search(r'value="cl"\s+checked', html)


def test_stock_en_pieces_n_affiche_pas_de_boutons(tenant):
    """Stock en pièces : pas de choix d'unité.
    / Stock in pieces: no unit choice."""
    with tenant_context(tenant):
        html = _rendre_panneau_stock("Biere", "UN")

    assert 'data-testid="stock-unite-toggle"' not in html
