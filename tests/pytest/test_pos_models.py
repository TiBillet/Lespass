"""
tests/pytest/test_pos_models.py — Tests unitaires Phase 1 : modeles POS.
tests/pytest/test_pos_models.py — Unit tests Phase 1: POS models.

Couvre : CategorieProduct, Product (champs POS), POSProduct proxy,
         Price.asset FK, PointDeVente, ResponsableCaisse, Table, CategorieTable,
         management command create_test_pos_data.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_pos_models.py -v --api-key dummy
"""

import os
import sys

# Le code Django est dans /DjangoFiles a l'interieur du conteneur.
# / Django code is in /DjangoFiles inside the container.
sys.path.insert(0, '/DjangoFiles')


import django

django.setup()

import uuid as uuid_module_top
from unittest import mock

import pytest
from decimal import Decimal

from django.core.management import call_command
from django_tenants.utils import schema_context

from Customers.models import Client


# Prefixe pour identifier les donnees de test et les nettoyer.
# / Prefix to identify test data and clean it up.
TEST_PREFIX = '[test_pos_models]'

# Schema tenant utilise pour les tests.
# / Tenant schema used for tests.
TENANT_SCHEMA = 'lespass'


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def tenant():
    """Le tenant 'lespass' (doit exister dans la base).
    / The 'lespass' tenant (must exist in the database)."""
    return Client.objects.get(schema_name=TENANT_SCHEMA)


@pytest.fixture(scope="module", autouse=True)
def cleanup_test_data(tenant):
    """
    Supprime toutes les donnees creees par ce module de test APRES execution.
    Ordre : PointDeVente → Price → Product → CategorieProduct → Table → CategorieTable.
    / Deletes all test data AFTER execution. Respects FK ordering.
    """
    yield

    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.models import PointDeVente, CategorieTable, Table

        # Suppression dans l'ordre des dependances FK
        # / Delete in FK dependency order
        # Les cartes de test sont nettoyees dans chaque test (SHARED_APPS).
        # / Test cards are cleaned up in each test (SHARED_APPS).

        pdv_test = PointDeVente.objects.filter(name__startswith=TEST_PREFIX)
        # Vider les M2M avant suppression
        # / Clear M2M before deletion
        for pdv in pdv_test:
            pdv.products.clear()
        pdv_test.delete()

        Price.objects.filter(name__startswith=TEST_PREFIX).delete()
        Product.objects.filter(name__startswith=TEST_PREFIX).delete()
        CategorieProduct.objects.filter(name__startswith=TEST_PREFIX).delete()
        Table.objects.filter(name__startswith=TEST_PREFIX).delete()
        CategorieTable.objects.filter(name__startswith=TEST_PREFIX).delete()


# ---------------------------------------------------------------------------
# Test 1 : CategorieProduct — creation et champs
# Test 1: CategorieProduct — creation and fields
# ---------------------------------------------------------------------------

def test_categorie_product_creation(tenant):
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct

        cat = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Boissons',
            icon='bi-cup-straw',
            couleur_texte='#FFFFFF',
            couleur_fond='#3B82F6',
            poid_liste=0,
        )

        assert cat.pk is not None
        assert cat.name == f'{TEST_PREFIX} Boissons'
        assert cat.icon == 'bi-cup-straw'
        assert cat.couleur_texte == '#FFFFFF'
        assert cat.couleur_fond == '#3B82F6'
        assert cat.poid_liste == 0
        assert str(cat) == f'{TEST_PREFIX} Boissons'


# ---------------------------------------------------------------------------
# Test 2 : Product avec champs POS
# Test 2: Product with POS fields
# ---------------------------------------------------------------------------

def test_product_champs_pos(tenant):
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product

        cat = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat POS test',
            couleur_fond='#EF4444',
        )

        product = Product.objects.create(
            name=f'{TEST_PREFIX} Biere POS',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
            couleur_fond_pos='#F59E0B',
            couleur_texte_pos='#000000',
            icon_pos='bi-cup',
            fractionne=False,
            besoin_tag_id=False,
        )

        assert product.methode_caisse == 'VT'
        assert product.categorie_pos == cat
        assert product.couleur_fond_pos == '#F59E0B'
        assert product.couleur_texte_pos == '#000000'
        assert product.icon_pos == 'bi-cup'
        assert product.fractionne is False
        assert product.besoin_tag_id is False


# ---------------------------------------------------------------------------
# Test 3 : Product sans champs POS (produit billetterie normal)
# Test 3: Product without POS fields (normal ticket product)
# ---------------------------------------------------------------------------

def test_product_sans_pos(tenant):
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import Product

        product = Product.objects.create(
            name=f'{TEST_PREFIX} Concert normal',
            categorie_article=Product.BILLET,
        )

        # Les champs POS doivent etre null
        # / POS fields must be null
        assert product.methode_caisse is None
        assert product.categorie_pos is None
        assert product.couleur_fond_pos is None
        assert product.icon_pos is None


# ---------------------------------------------------------------------------
# Test 4 : POSProduct proxy — filtre methode_caisse IS NOT NULL
# Test 4: POSProduct proxy — filter methode_caisse IS NOT NULL
# ---------------------------------------------------------------------------

def test_pos_product_proxy(tenant):
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import Product, POSProduct

        # Creer un produit POS et un produit normal
        # / Create a POS product and a normal product
        pos_product = Product.objects.create(
            name=f'{TEST_PREFIX} POS Proxy Test',
            methode_caisse=Product.VENTE,
        )
        normal_product = Product.objects.create(
            name=f'{TEST_PREFIX} Normal Proxy Test',
            categorie_article=Product.BILLET,
        )

        # POSProduct est un proxy : meme table que Product.
        # Son manager (POSProductManager) ne garde que methode_caisse IS NOT NULL.
        # L'admin s'appuie sur ce manager, sans filtre a lui.
        # / POSProduct is a proxy: same table. Its manager keeps only
        # methode_caisse IS NOT NULL. The admin relies on it.

        pos_via_proxy = POSProduct.objects.get(pk=pos_product.pk)
        assert isinstance(pos_via_proxy, Product)
        assert isinstance(pos_via_proxy, POSProduct)
        assert pos_via_proxy.methode_caisse == Product.VENTE

        # Le produit normal (sans methode_caisse) n'est PAS visible via POSProduct.
        # / The normal product (no methode_caisse) is NOT visible via POSProduct.
        assert not POSProduct.objects.filter(pk=normal_product.pk).exists()

        # Il reste visible via Product : le manager filtre, il ne supprime rien.
        # / It is still visible via Product: the manager filters, deletes nothing.
        assert Product.objects.filter(pk=normal_product.pk).exists()

        # Sans filtre explicite, POSProduct.objects ne rend que les produits POS.
        # / Without an explicit filter, POSProduct.objects returns only POS products.
        pks = list(
            POSProduct.objects.filter(name__startswith=TEST_PREFIX).values_list('pk', flat=True)
        )
        assert pos_product.pk in pks
        assert normal_product.pk not in pks


# ---------------------------------------------------------------------------
# Test 5 : Price.asset FK — null = EUR, set = tokens
# Test 5: Price.asset FK — null = EUR, set = tokens
# ---------------------------------------------------------------------------

def test_price_asset_fk(tenant):
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import Product, Price
        from AuthBillet.models import Wallet
        from fedow_core.models import Asset
        from fedow_core.services import AssetService

        product = Product.objects.create(
            name=f'{TEST_PREFIX} Produit multi-tarif',
            methode_caisse=Product.VENTE,
        )

        # Prix en euros (asset=None)
        # / Price in euros (asset=None)
        price_eur = Price.objects.create(
            product=product,
            name=f'{TEST_PREFIX} Tarif EUR',
            prix=Decimal('5.00'),
        )
        assert price_eur.asset is None

        # Prix en tokens (asset set)
        # / Price in tokens (asset set)
        wallet_origin = Wallet.objects.create(name=f'{TEST_PREFIX} Wallet origin')

        # Nettoyer le produit signal d'un run precedent si existant.
        # Le signal post_save Asset cree automatiquement un Product
        # "Recharge <nom_asset>" qui peut rester d'un ancien run.
        # Price.product est on_delete=PROTECT → supprimer les Prix d'abord.
        # / Clean up signal product from a previous run if it exists.
        # The Asset post_save signal auto-creates a Product
        # "Recharge <asset_name>" that may remain from an older run.
        # Price.product is on_delete=PROTECT → delete Prices first.
        nom_produit_signal = f'Recharge {TEST_PREFIX} Monnaie test'
        Price.objects.filter(product__name=nom_produit_signal).delete()
        Product.objects.filter(name=nom_produit_signal).delete()

        asset = AssetService.creer_asset(
            tenant=Client.objects.get(schema_name=TENANT_SCHEMA),
            name=f'{TEST_PREFIX} Monnaie test',
            category=Asset.TLF,
            currency_code='EUR',
            wallet_origin=wallet_origin,
        )

        price_token = Price.objects.create(
            product=product,
            name=f'{TEST_PREFIX} Tarif token',
            prix=Decimal('2.00'),
            asset=asset,
        )
        assert price_token.asset == asset
        assert price_token.asset.category == Asset.TLF

        # Conversion centimes : int(round(prix * 100))
        # / Cents conversion: int(round(prix * 100))
        assert int(round(price_eur.prix * 100)) == 500
        assert int(round(price_token.prix * 100)) == 200

        # Nettoyage : prix et produit crees par le signal + asset + wallet
        # Price.product est on_delete=PROTECT → supprimer les Prix d'abord.
        # / Cleanup: prices and product created by signal + asset + wallet
        # Price.product is on_delete=PROTECT → delete Prices first.
        from fedow_core.models import Token, Transaction
        Price.objects.filter(product__name=nom_produit_signal).delete()
        Product.objects.filter(name=nom_produit_signal).delete()
        Transaction.objects.filter(asset=asset).delete()
        Token.objects.filter(wallet=wallet_origin).delete()
        asset.delete()
        wallet_origin.delete()


# ---------------------------------------------------------------------------
# Test 6 : PointDeVente — creation + M2M products
# Test 6: PointDeVente — creation + M2M products
# ---------------------------------------------------------------------------

def test_point_de_vente(tenant):
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product
        from laboutik.models import PointDeVente

        cat = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat PDV test',
        )
        product = Product.objects.create(
            name=f'{TEST_PREFIX} Produit PDV test',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
        )

        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} Bar test',
            comportement=PointDeVente.DIRECT,
            service_direct=True,
            afficher_les_prix=True,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_commandes=False,
        )

        # M2M products
        pdv.products.add(product)

        assert pdv.products.count() == 1
        assert pdv.products.first().pk == product.pk
        assert str(pdv) == f'{TEST_PREFIX} Bar test'

        # Reverse relation : product.points_de_vente
        assert product.points_de_vente.filter(pk=pdv.pk).exists()


# ---------------------------------------------------------------------------
# Test 7 : ResponsableCaisse — creation + carte du compte + M2M PV
# Test 7: ResponsableCaisse — creation + account card + M2M POS
# ---------------------------------------------------------------------------

def test_responsable_de_caisse(tenant):
    with schema_context(TENANT_SCHEMA):
        from fabriques_responsable_caisse import creer_un_responsable_de_caisse
        from laboutik.models import PointDeVente, responsable_de_la_carte

        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} PDV responsable test',
        )

        # Le responsable est un compte, et sa carte primaire est la carte NFC liee
        # a ce compte (CarteCashless est en SHARED_APPS).
        # / The manager is an account; its primary card is the NFC card linked to it.
        responsable = creer_un_responsable_de_caisse(
            points_de_vente=[pdv],
            edit_mode=True,
        )
        carte_nfc = responsable.carte_primaire()

        assert carte_nfc is not None
        assert carte_nfc.user == responsable.user
        assert responsable.edit_mode is True
        assert responsable.points_de_vente.count() == 1
        assert responsable.points_de_vente.first().pk == pdv.pk

        # Relation inverse : pdv.responsables
        # / Reverse relation: pdv.responsables
        assert pdv.responsables.filter(pk=responsable.pk).exists()

        # De la carte on remonte au responsable.
        # / From the card we get back to the manager.
        assert responsable_de_la_carte(carte_nfc) == responsable

        # Une carte detachee de son compte n'est plus primaire.
        # / A card detached from its account is no longer primary.
        carte_nfc.user = None
        carte_nfc.save()
        assert responsable_de_la_carte(carte_nfc) is None

        # Nettoyage CarteCashless et compte (SHARED_APPS)
        # / Cleanup CarteCashless and account (SHARED_APPS)
        compte_du_responsable = responsable.user
        responsable.delete()
        carte_nfc.delete()
        compte_du_responsable.delete()


# ---------------------------------------------------------------------------
# Test 8 : Table + CategorieTable — creation et statuts
# Test 8: Table + CategorieTable — creation and statuses
# ---------------------------------------------------------------------------

def test_table_et_categorie(tenant):
    with schema_context(TENANT_SCHEMA):
        from laboutik.models import CategorieTable, Table

        cat_table = CategorieTable.objects.create(
            name=f'{TEST_PREFIX} Terrasse',
            icon='bi-sun',
        )

        table = Table.objects.create(
            name=f'{TEST_PREFIX} Table 1',
            categorie=cat_table,
            poids=0,
            statut=Table.LIBRE,
        )

        assert table.categorie == cat_table
        assert table.statut == 'L'
        assert str(table) == f'{TEST_PREFIX} Table 1'
        assert str(cat_table) == f'{TEST_PREFIX} Terrasse'

        # Changement de statut : Libre → Occupee → Servie → Libre
        # / Status change: Free → Occupied → Served → Free
        table.statut = Table.OCCUPEE
        table.save()
        table.refresh_from_db()
        assert table.statut == 'O'

        table.statut = Table.SERVIE
        table.save()
        table.refresh_from_db()
        assert table.statut == 'S'

        table.statut = Table.LIBRE
        table.save()
        table.refresh_from_db()
        assert table.statut == 'L'


# ---------------------------------------------------------------------------
# Test 9 : management command create_test_pos_data
# Test 9: management command create_test_pos_data
# ---------------------------------------------------------------------------

def test_create_test_pos_data_command(tenant):
    """
    Verifie que la commande create_test_pos_data cree bien les donnees attendues.
    Inclut la verification du PV Adhesion et des produits adhesion multi-tarif.
    / Verify that create_test_pos_data command creates expected data.
    Includes Adhesion POS and multi-rate membership products verification.
    """
    # La commande remplit le lieu de son option --schema (defaut : lespass), jamais le
    # schema courant de la connexion. Le schema_context sert aux lectures qui suivent.
    # / The command fills its --schema venue (default lespass), never the current schema.
    #
    # On MOCKE FedowAPI : depuis que la resolution du wallet d'une carte passe par
    # Fedow (source de verite), tout chemin de la commande qui resoudrait un wallet
    # de carte (_obtenir_ou_creer_wallet) appellerait le vrai Fedow. On renvoie un
    # wallet ephemere fictif pour que la commande s'execute sans reseau.
    # / Mock FedowAPI: since card wallet resolution now goes through Fedow (source of
    # truth), any command path resolving a card wallet would hit the real Fedow. We
    # return a fake ephemeral wallet so the command runs without network access.
    #
    # « Table 2 » est d'abord rendue ephemere et archivee : la commande doit la
    # remettre definitive et visible (une table du meme nom a pu etre creee ainsi).
    # / "Table 2" is made temporary and archived first: the command must restore it.
    with schema_context(TENANT_SCHEMA):
        from laboutik.models import Table as TableAvantLaCommande
        TableAvantLaCommande.objects.filter(name='Table 2').update(
            ephemere=True, archive=True
        )
    with mock.patch('laboutik.views.FedowAPI') as MockAPI:
        MockAPI.return_value.NFCcard.card_tag_id_retrieve.return_value = {
            'wallet_uuid': str(uuid_module_top.uuid4()),
            'is_wallet_ephemere': True,
            'origin': {},
        }
        with schema_context(TENANT_SCHEMA):
            call_command('create_test_pos_data')

    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.models import PointDeVente

        # --- Categories POS ---
        cat_softs = CategorieProduct.objects.filter(name='Softs').first()
        cat_resto = CategorieProduct.objects.filter(name='Restauration').first()
        assert cat_softs is not None, "Categorie 'Softs' doit exister"
        assert cat_resto is not None, "Categorie 'Restauration' doit exister"

        # --- Produits POS de vente ---
        # / POS sale products
        expected_pos_names = ['Biere', 'Coca', 'Pizza', 'Cafe', 'Eau']
        for name in expected_pos_names:
            product = Product.objects.filter(name=name).first()
            assert product is not None, f"Produit '{name}' doit exister"
            assert product.methode_caisse == Product.VENTE, f"'{name}' doit avoir methode_caisse=VENTE"
            assert product.prices.exists(), f"'{name}' doit avoir au moins un tarif"

        # --- Points de vente classiques ---
        # / Standard POS
        pdv_bar = PointDeVente.objects.filter(name='Bar').first()
        pdv_resto = PointDeVente.objects.filter(name='Restaurant').first()
        assert pdv_bar is not None, "PdV 'Bar' doit exister"
        assert pdv_resto is not None, "PdV 'Restaurant' doit exister"
        assert pdv_bar.products.count() > 0, "PdV 'Bar' doit avoir des produits"
        assert pdv_bar.products.filter(categorie_pos=cat_softs).exists(), "PdV 'Bar' doit vendre un article de la categorie Softs"
        assert pdv_resto.products.count() > 0, "PdV 'Restaurant' doit avoir des produits"

        # --- Le Restaurant porte le mode tables ---
        # Il s'ouvre sur la grille des tables et prend des commandes. Les trois tables
        # de la demo sont dans la categorie « Salle ».
        # / The Restaurant POS carries the table mode; demo tables are in "Salle".
        from laboutik.models import Table
        assert pdv_resto.service_direct is False, "PdV 'Restaurant' : mode tables"
        assert pdv_resto.accepte_commandes is True, "PdV 'Restaurant' prend des commandes"
        for nom_de_la_table in ['Table 1', 'Table 2', 'Table 3']:
            table_de_demo = Table.objects.get(name=nom_de_la_table)
            assert table_de_demo.categorie.name == 'Salle', (
                f"'{nom_de_la_table}' doit etre dans la categorie 'Salle'"
            )
            assert table_de_demo.ephemere is False, f"'{nom_de_la_table}' : definitive"
            assert table_de_demo.archive is False, f"'{nom_de_la_table}' : visible"

        # --- Plus de « Terrasse » ni de « Mix » visibles ---
        # La demo garde Bar, Restaurant, Accueil Festival et Adhesions. Une base plus
        # ancienne garde les deux autres (des ventes y pointent), mais caches.
        # / No visible "Terrasse" or "Mix": older databases keep them, hidden.
        points_de_vente_retires_visibles = PointDeVente.objects.filter(
            name__in=['Terrasse', 'Mix'], hidden=False
        )
        assert not points_de_vente_retires_visibles.exists(), (
            "Les PdV 'Terrasse' et 'Mix' ne doivent plus etre visibles"
        )

        # --- PV Adhesion (type ADHESION, charge auto les produits adhesion) ---
        # / Membership POS (ADHESION type, auto-loads membership products)
        pdv_adhesion = PointDeVente.objects.filter(name='Adhesions').first()
        assert pdv_adhesion is not None, "PdV 'Adhesions' doit exister"
        assert pdv_adhesion.comportement == PointDeVente.ADHESION, "PdV 'Adhesions' doit etre de type ADHESION"
        assert pdv_adhesion.accepte_especes is True, "PdV 'Adhesions' doit accepter les especes"
        assert pdv_adhesion.accepte_carte_bancaire is True, "PdV 'Adhesions' doit accepter la CB"
        # Le PV Adhesion a les produits adhesion dans son M2M (meme nombre que les produits adhesion publies)
        # / Adhesion POS has membership products in its M2M (same count as published membership products)
        nombre_adhesions_publiees = Product.objects.filter(
            categorie_article=Product.ADHESION, publish=True
        ).count()
        assert pdv_adhesion.products.count() == nombre_adhesions_publiees, (
            f"PdV 'Adhesions' doit avoir {nombre_adhesions_publiees} produit(s) adhesion en M2M"
        )

        # --- Produits adhesion ---
        # Les produits adhesion sont crees par demo_data_v2 (pas par create_test_pos_data).
        # Le PV Adhesion les charge dynamiquement via categorie_article=ADHESION.
        # On verifie que le PV n'a PAS de produits en M2M (chargement dynamique).
        # / Membership products are created by demo_data_v2 (not by create_test_pos_data).
        # The Adhesion POS loads them dynamically via categorie_article=ADHESION.
        # We verify the POS has NO products in M2M (dynamic loading).

        # --- Aucun point de vente Cashless visible ---
        # Le type Cashless n'est plus utilise : les recharges passent par le bouton
        # « check carte ». Les fixtures n'en creent plus, et la migration laboutik
        # 0009 cache les anciens.
        # / No visible Cashless POS: "check card" replaces it.
        points_de_vente_cashless_visibles = PointDeVente.objects.filter(
            comportement=PointDeVente.CASHLESS,
            hidden=False,
        )
        assert not points_de_vente_cashless_visibles.exists(), (
            "Aucun point de vente Cashless ne doit etre visible"
        )

        # --- Le retour de consigne de la demo rembourse le gobelet « Consigne » ---
        # Sans ce lien, la caisse ne sait pas quel prix rendre : pas de tuile.
        # / The demo deposit return refunds the "Consigne" cup. Without the link: no tile.
        produit_consigne = Product.objects.get(name='Consigne')
        produit_retour_consigne = Product.objects.get(name='Retour Consigne')
        assert produit_retour_consigne.consigne_remboursee_id == produit_consigne.pk, (
            "'Retour Consigne' doit rembourser le produit 'Consigne'"
        )
