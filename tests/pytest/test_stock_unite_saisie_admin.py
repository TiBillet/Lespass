"""
Saisie g/kg et cl/L dans le panneau d'opérations de stock de l'admin.
/ g/kg and cl/L input in the admin stock operations panel.

LOCALISATION : tests/pytest/test_stock_unite_saisie_admin.py

Le panneau (Administration/templates/admin/inventaire/stock_actions_partial.html)
est le même sur la fiche Stock et sur la fiche produit. Pour un stock au poids ou au
volume, le champ quantité propose g/kg ou cl/L ; le serveur convertit en unité de base
(inventaire/views.py, _convertir_la_quantite_saisie) avant d'enregistrer la réception,
l'ajustement ou la reprise du suivi. Un stock à l'unité n'a pas de choix.
/ Same panel on the Stock and product pages. The server converts kg to g, L to cl.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_stock_unite_saisie_admin.py -q
"""

import re
import uuid
from decimal import Decimal

import pytest
from django_tenants.utils import tenant_context

pytestmark = pytest.mark.django_db

PREFIXE_NOM_PRODUIT = "TEST saisie unite admin"


def _produit_avec_stock(quantite=0, unite="UN", actif=True):
    """
    Crée un produit de caisse, son tarif et son stock. À appeler dans un tenant_context.
    / Creates a POS product, its price and its stock (inside a tenant_context).

    :return: (produit, stock)
    """
    from BaseBillet.models import Price, Product
    from inventaire.models import Stock

    produit = Product.objects.create(
        name=f"{PREFIXE_NOM_PRODUIT} {uuid.uuid4().hex[:8]}",
        methode_caisse=Product.VENTE,
        publish=True,
    )
    Price.objects.create(product=produit, name="Tarif", prix=Decimal("3.00"))
    stock = Stock.objects.create(
        product=produit,
        quantite=quantite,
        unite=unite,
        autoriser_vente_hors_stock=True,
        actif=actif,
    )
    return produit, stock


def _poster_une_operation(admin_client, stock, type_mouvement, quantite, unite_choisie):
    return admin_client.post(
        f"/admin/inventaire/stock/{stock.pk}/action/",
        data={
            "type_mouvement": type_mouvement,
            "quantite": quantite,
            "motif": "",
            "unite_choisie": unite_choisie,
        },
    )


def test_une_reception_en_kilos_ajoute_des_grammes(tenant, admin_client):
    """Réception de 1,5 kg sur un stock au poids : +1500 g, kg reste coché.
    / Receiving 1.5 kg on a weight stock adds 1500 g, kg stays checked."""
    with tenant_context(tenant):
        _produit, stock = _produit_avec_stock(quantite=200, unite="GR")

    reponse = _poster_une_operation(admin_client, stock, "RE", "1,5", "kg")

    contenu = reponse.content.decode()
    assert 'data-testid="stock-action-success"' in contenu
    assert re.search(r'value="kg"[^>]*checked', contenu)
    with tenant_context(tenant):
        stock.refresh_from_db()
        assert stock.quantite == 1700


def test_un_ajustement_en_litres_donne_des_centilitres(tenant, admin_client):
    """Ajustement à 0,33 L sur un stock au volume : stock réel 33 cl.
    / Adjusting to 0.33 L on a volume stock gives 33 cl."""
    with tenant_context(tenant):
        _produit, stock = _produit_avec_stock(quantite=500, unite="CL")

    _poster_une_operation(admin_client, stock, "AJ", "0.33", "L")

    with tenant_context(tenant):
        stock.refresh_from_db()
        assert stock.quantite == 33


def test_une_unite_qui_ne_va_pas_avec_le_stock_est_refusee(tenant, admin_client):
    """kg sur un stock au volume : refusé, quantité inchangée.
    / kg on a volume stock is refused, quantity unchanged."""
    with tenant_context(tenant):
        _produit, stock = _produit_avec_stock(quantite=500, unite="CL")

    reponse = _poster_une_operation(admin_client, stock, "RE", "2", "kg")

    assert "Unité inconnue." in reponse.content.decode()
    with tenant_context(tenant):
        stock.refresh_from_db()
        assert stock.quantite == 500


def test_reprendre_le_suivi_en_kilos(tenant, admin_client):
    """Reprise du suivi avec 2 kg sur un stock au poids désactivé : suivi, 2000 g.
    / Resuming with 2 kg: tracked at 2000 g."""
    with tenant_context(tenant):
        _produit, stock = _produit_avec_stock(quantite=50, unite="GR", actif=False)

    admin_client.post(
        f"/admin/inventaire/stock/{stock.pk}/reprendre-suivi/",
        data={"quantite_comptee": "2", "unite_choisie": "kg"},
    )

    with tenant_context(tenant):
        stock.refresh_from_db()
        assert stock.actif is True
        assert stock.quantite == 2000


def test_un_stock_a_l_unite_n_a_pas_de_choix_d_unite(tenant, admin_client):
    """Stock à l'unité : pas de choix g/kg dans le panneau, réception de 3 = +3.
    / Unit stock: no unit choice, receiving 3 adds 3."""
    with tenant_context(tenant):
        _produit, stock = _produit_avec_stock(quantite=4, unite="UN")

    reponse = _poster_une_operation(admin_client, stock, "RE", "3", "")

    assert 'data-testid="stock-action-unite"' not in reponse.content.decode()
    with tenant_context(tenant):
        stock.refresh_from_db()
        assert stock.quantite == 7


def test_la_fiche_stock_et_la_fiche_produit_proposent_g_et_kg(tenant, admin_client):
    """À l'ouverture des deux fiches, un stock au poids propose g et kg, g coché.
    / On opening both pages, a weight stock offers g and kg, g checked."""
    with tenant_context(tenant):
        produit, stock = _produit_avec_stock(quantite=1250, unite="GR")

    fiche_stock = admin_client.get(f"/admin/inventaire/stock/{stock.pk}/change/")
    fiche_produit = admin_client.get(
        f"/admin/BaseBillet/posproduct/{produit.pk}/change/"
    )

    for reponse in (fiche_stock, fiche_produit):
        contenu = reponse.content.decode()
        assert 'data-testid="stock-action-unite-kg"' in contenu
        assert 'data-testid="stock-actuel-quantite">1250 g<' in contenu
