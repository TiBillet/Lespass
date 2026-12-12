"""
tests/pytest/test_pos_views_data.py — Tests unitaires des fonctions de construction
de donnees articles/categories pour l'interface caisse.
/ Unit tests for article/category data construction functions for the POS interface.

LOCALISATION : tests/pytest/test_pos_views_data.py

Couvre :
  - _construire_donnees_articles : couleurs (override produit / fallback categorie),
    icones Material (stockees / vide), icone_type, fallback icone categorie, bt_groupement,
    prix en centimes, categorie_dict avec icone_type
  - _construire_donnees_categories : icones Material (stockees / repli), boutons
    deduits des articles affiches, ordre poid_liste, boutons de repli
    « Adhésions » / « Divers », recharge masquee sans bouton
  - LaboutikConfiguration.get_solo() : singleton, valeurs par defaut

Prerequis / Prerequisites:
  - Base de donnees avec le tenant 'lespass' existant
  - Pas de create_test_pos_data requis (donnees creees et nettoyees ici)

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_pos_views_data.py -v --api-key dummy
"""

import os
import sys

# Le code Django est dans /DjangoFiles a l'interieur du conteneur.
# / Django code is in /DjangoFiles inside the container.
sys.path.insert(0, '/DjangoFiles')


import django

django.setup()

import pytest
from decimal import Decimal

from django.utils import translation
from django_tenants.utils import schema_context

from Customers.models import Client


# Prefixe pour identifier les donnees de ce module et les nettoyer.
# / Prefix to identify this module's data and clean it up.
TEST_PREFIX = '[test_pos_views_data]'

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
    Supprime toutes les donnees creees par ce module APRES execution.
    Ordre FK : PointDeVente → Price → Product → CategorieProduct.
    / Deletes all data created by this module AFTER execution. FK order respected.
    """
    yield

    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.models import PointDeVente

        # Vider les M2M avant suppression des PointDeVente
        # / Clear M2M before deleting PointDeVente
        pdv_tests = PointDeVente.objects.filter(name__startswith=TEST_PREFIX)
        for pdv in pdv_tests:
            pdv.products.clear()
        pdv_tests.delete()

        Price.objects.filter(name__startswith=TEST_PREFIX).delete()
        Product.objects.filter(name__startswith=TEST_PREFIX).delete()
        CategorieProduct.objects.filter(name__startswith=TEST_PREFIX).delete()


# ---------------------------------------------------------------------------
# Fonctions utilitaires pour les tests
# Utility functions for tests
# ---------------------------------------------------------------------------

def creer_pdv_avec_produit(nom_prefix, product):
    """
    Cree un PointDeVente minimal et y ajoute le produit donne.
    Retourne le PDV cree.
    / Creates a minimal PointDeVente and adds the given product.
    Returns the created POS.
    """
    from laboutik.models import PointDeVente

    pdv = PointDeVente.objects.create(
        name=f'{TEST_PREFIX} PDV {nom_prefix}',
        comportement=PointDeVente.DIRECT,
    )
    pdv.products.add(product)
    return pdv


# ---------------------------------------------------------------------------
# Test 1 : Couleur — override produit prioritaire sur la categorie
# Test 1: Color — product override takes priority over category
# ---------------------------------------------------------------------------

def test_couleurs_override_produit(tenant):
    """
    Un produit avec couleur_fond_pos et couleur_texte_pos definis
    doit utiliser ces valeurs, pas celles de la categorie.
    / A product with defined couleur_fond_pos and couleur_texte_pos
    must use those values, not the category's.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.views import _construire_donnees_articles

        # Categorie avec ses propres couleurs — ne doivent PAS etre utilisees
        # / Category with its own colors — must NOT be used
        cat = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Override',
            couleur_fond='#AAAAAA',
            couleur_texte='#111111',
        )

        # Produit avec override couleur
        # / Product with color override
        product = Product.objects.create(
            name=f'{TEST_PREFIX} Override Couleur',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
            couleur_fond_pos='#F59E0B',
            couleur_texte_pos='#000000',
        )
        Price.objects.create(
            product=product,
            name=f'{TEST_PREFIX} Tarif Override',
            prix=Decimal('5.00'),
        )

        pdv = creer_pdv_avec_produit('Override Couleur', product)
        articles = _construire_donnees_articles(pdv)

        # Chercher notre article dans la liste retournee
        # / Find our article in the returned list
        article = next((a for a in articles if a['name'] == f'{TEST_PREFIX} Override Couleur'), None)
        assert article is not None, "L'article doit etre dans la liste retournee"

        # Couleurs produit utilisees, pas celles de la categorie
        # / Product colors used, not category ones
        assert article['couleur_backgr'] == '#F59E0B', (
            f"couleur_backgr attendu '#F59E0B', obtenu '{article['couleur_backgr']}'"
        )
        assert article['couleur_texte'] == '#000000', (
            f"couleur_texte attendu '#000000', obtenu '{article['couleur_texte']}'"
        )


def test_couleurs_fallback_categorie(tenant):
    """
    Un produit SANS couleur propre doit heriter des couleurs de sa categorie.
    / A product WITHOUT own colors must inherit from its category.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.views import _construire_donnees_articles

        # Categorie avec couleurs — doivent etre utilisees en fallback
        # / Category with colors — must be used as fallback
        cat = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Fallback',
            couleur_fond='#7C3AED',
            couleur_texte='#FFFFFF',
        )

        # Produit SANS couleur propre (None ou chaine vide)
        # / Product WITHOUT own color (None or empty string)
        product = Product.objects.create(
            name=f'{TEST_PREFIX} Fallback Couleur',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
            couleur_fond_pos=None,
            couleur_texte_pos=None,
        )
        Price.objects.create(
            product=product,
            name=f'{TEST_PREFIX} Tarif Fallback',
            prix=Decimal('3.00'),
        )

        pdv = creer_pdv_avec_produit('Fallback Couleur', product)
        articles = _construire_donnees_articles(pdv)

        article = next((a for a in articles if a['name'] == f'{TEST_PREFIX} Fallback Couleur'), None)
        assert article is not None

        # Couleurs de la categorie utilisees
        # / Category colors used
        assert article['couleur_backgr'] == '#7C3AED', (
            f"couleur_backgr attendu '#7C3AED' (categorie), obtenu '{article['couleur_backgr']}'"
        )
        assert article['couleur_texte'] == '#FFFFFF', (
            f"couleur_texte attendu '#FFFFFF' (categorie), obtenu '{article['couleur_texte']}'"
        )


# ---------------------------------------------------------------------------
# Test 2 : Icones — detection du systeme (FontAwesome vs Material Symbols)
# Test 2: Icons — system detection (FontAwesome vs Material Symbols)
# ---------------------------------------------------------------------------

def test_icone_fontawesome(tenant):
    """
    Une icone Material stockee (ex: 'sports_bar', choisie dans le selecteur
    de l'admin) est passee telle quelle a la caisse, icone_type='ms'.
    / A stored Material icon is passed as-is to the POS.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.views import _construire_donnees_articles

        cat = CategorieProduct.objects.create(name=f'{TEST_PREFIX} Cat FA Icon')
        product = Product.objects.create(
            name=f'{TEST_PREFIX} Icone FA',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
            icon_pos='sports_bar',
        )
        Price.objects.create(product=product, name=f'{TEST_PREFIX} Tarif FA', prix=Decimal('4.00'))

        pdv = creer_pdv_avec_produit('Icone FA', product)
        articles = _construire_donnees_articles(pdv)

        article = next((a for a in articles if a['name'] == f'{TEST_PREFIX} Icone FA'), None)
        assert article is not None

        assert article['icone'] == 'sports_bar'
        assert article['icone_type'] == 'ms', (
            f"icone_type attendu 'ms', obtenu '{article['icone_type']}'"
        )


def test_icone_material_symbols(tenant):
    """
    Une icone Material Symbols sans prefixe 'fa' (ex: 'local_drink')
    doit donner icone_type='ms'.
    / A Material Symbols icon without 'fa' prefix (e.g. 'local_drink')
    must give icone_type='ms'.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.views import _construire_donnees_articles

        cat = CategorieProduct.objects.create(name=f'{TEST_PREFIX} Cat MS Icon')
        product = Product.objects.create(
            name=f'{TEST_PREFIX} Icone MS',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
            icon_pos='local_drink',
        )
        Price.objects.create(product=product, name=f'{TEST_PREFIX} Tarif MS', prix=Decimal('2.00'))

        pdv = creer_pdv_avec_produit('Icone MS', product)
        articles = _construire_donnees_articles(pdv)

        article = next((a for a in articles if a['name'] == f'{TEST_PREFIX} Icone MS'), None)
        assert article is not None

        assert article['icone'] == 'local_drink'
        assert article['icone_type'] == 'ms', (
            f"icone_type attendu 'ms', obtenu '{article['icone_type']}'"
        )


def test_icone_fallback_vers_categorie(tenant):
    """
    Un produit SANS icone propre (icon_pos vide) doit utiliser
    l'icone de sa categorie comme fallback.
    / A product WITHOUT its own icon (empty icon_pos) must use
    the category icon as fallback.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.views import _construire_donnees_articles

        # Categorie avec icone MS (le produit n'a pas d'icone propre)
        # / Category with MS icon (product has no own icon)
        cat = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Icon Fallback',
            icon='sports_bar',
        )
        product = Product.objects.create(
            name=f'{TEST_PREFIX} Icone Fallback Cat',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
            icon_pos='',
        )
        Price.objects.create(product=product, name=f'{TEST_PREFIX} Tarif Fallback Cat', prix=Decimal('5.00'))

        pdv = creer_pdv_avec_produit('Icone Fallback', product)
        articles = _construire_donnees_articles(pdv)

        article = next((a for a in articles if a['name'] == f'{TEST_PREFIX} Icone Fallback Cat'), None)
        assert article is not None

        # L'icone de la categorie est utilisee en fallback
        # / Category icon used as fallback
        assert article['icone'] == 'sports_bar'
        assert article['icone_type'] == 'ms', (
            f"icone_type attendu 'ms' (fallback categorie), obtenu '{article['icone_type']}'"
        )


def test_icone_vide_produit_et_categorie(tenant):
    """
    Produit ET categorie sans icone → icone vide, icone_type vide.
    / Product AND category without icon → empty icone, empty icone_type.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.views import _construire_donnees_articles

        cat = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Sans Icone',
            icon='',
        )
        product = Product.objects.create(
            name=f'{TEST_PREFIX} Sans Icone',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
            icon_pos='',
        )
        Price.objects.create(product=product, name=f'{TEST_PREFIX} Tarif Sans Icone', prix=Decimal('1.00'))

        pdv = creer_pdv_avec_produit('Sans Icone', product)
        articles = _construire_donnees_articles(pdv)

        article = next((a for a in articles if a['name'] == f'{TEST_PREFIX} Sans Icone'), None)
        assert article is not None

        assert article['icone'] == '', "icone doit etre vide"
        assert article['icone_type'] == '', "icone_type doit etre vide"


# ---------------------------------------------------------------------------
# Test 3 : Prix en centimes
# Test 3: Prices in cents
# ---------------------------------------------------------------------------

def test_prix_en_centimes(tenant):
    """
    Le champ 'prix' dans article_dict doit etre en centimes (int),
    jamais en euros. Conversion : int(round(prix_euros * 100)).
    / The 'prix' field in article_dict must be in cents (int),
    never in euros. Conversion: int(round(prix_euros * 100)).
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.views import _construire_donnees_articles

        cat = CategorieProduct.objects.create(name=f'{TEST_PREFIX} Cat Prix')

        # Differents prix pour tester la conversion
        # / Different prices to test the conversion
        cas_de_test = [
            ('5.00', 500),
            ('12.50', 1250),
            ('1.50', 150),
            ('0.00', 0),
        ]

        for prix_eur_str, centimes_attendus in cas_de_test:
            prix_eur = Decimal(prix_eur_str)
            product = Product.objects.create(
                name=f'{TEST_PREFIX} Prix {prix_eur_str}',
                methode_caisse=Product.VENTE,
                categorie_pos=cat,
            )
            Price.objects.create(
                product=product,
                name=f'{TEST_PREFIX} Tarif {prix_eur_str}',
                prix=prix_eur,
            )

            pdv = creer_pdv_avec_produit(f'Prix {prix_eur_str}', product)
            articles = _construire_donnees_articles(pdv)

            article = next(
                (a for a in articles if a['name'] == f'{TEST_PREFIX} Prix {prix_eur_str}'), None
            )
            assert article is not None, f"Article '{prix_eur_str}' introuvable"
            assert article['prix'] == centimes_attendus, (
                f"Prix EUR {prix_eur_str} → attendu {centimes_attendus} centimes, "
                f"obtenu {article['prix']}"
            )


# ---------------------------------------------------------------------------
# Test 3b : PV Adhesion — un produit adhesion sans methode_caisse
# Test 3b: Membership POS — a membership product without methode_caisse
# ---------------------------------------------------------------------------

def test_produit_adhesion_sans_methode_caisse_ne_plante_pas(tenant):
    """
    Un produit adhesion n'a pas de methode_caisse (None).
    La construction des articles ne doit pas planter dessus.
    / A membership product has no methode_caisse (None).
    Building the articles must not crash on it.

    Regression : METHODES_RECHARGE_GRATUITES etait devenu la chaine "RC"
    (virgule oubliee en commentant RECHARGE_TEMPS). Le test
    « None in "RC" » levait un TypeError : les PV Adhesion et Mix
    renvoyaient une erreur 500.
    / Regression: the constant became the string "RC" (missing comma),
    so "None in 'RC'" raised TypeError and the POS page crashed (500).
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import Product, Price
        from laboutik.views import _construire_donnees_articles

        produit_adhesion = Product.objects.create(
            name=f'{TEST_PREFIX} Adhesion sans methode',
            categorie_article=Product.ADHESION,
            methode_caisse=None,
        )
        Price.objects.create(
            product=produit_adhesion,
            name=f'{TEST_PREFIX} Tarif Adhesion',
            prix=Decimal('10.00'),
        )

        pdv = creer_pdv_avec_produit('Adhesion', produit_adhesion)
        articles = _construire_donnees_articles(pdv)

        article = next(
            (a for a in articles if a['name'] == f'{TEST_PREFIX} Adhesion sans methode'),
            None,
        )
        assert article is not None, "L'adhesion doit etre dans la liste des articles"
        assert article['est_adhesion'] is True
        assert article['est_recharge_gratuite'] is False
        assert article['bt_groupement']['groupe'] == 'groupe_AD'


def test_methodes_recharge_gratuites_est_un_tuple():
    """
    Les constantes de methodes doivent rester des tuples, pas des chaines.
    Sinon « in » cherche un morceau de texte : None plante, et un code
    comme "R" ou "C" serait pris pour une recharge gratuite.
    / Method constants must stay tuples, not strings: otherwise "in"
    does a substring search.
    """
    from laboutik.views import (
        METHODES_RECHARGE,
        METHODES_RECHARGE_GRATUITES,
        METHODES_RECHARGE_PAYANTES,
    )

    assert isinstance(METHODES_RECHARGE, tuple)
    assert isinstance(METHODES_RECHARGE_GRATUITES, tuple)
    assert isinstance(METHODES_RECHARGE_PAYANTES, tuple)


# ---------------------------------------------------------------------------
# Test 4 : bt_groupement — groupement automatique par methode_caisse
# Test 4: bt_groupement — automatic grouping by methode_caisse
# ---------------------------------------------------------------------------

def test_bt_groupement_par_methode_caisse(tenant):
    """
    Le groupement est calcule automatiquement depuis methode_caisse.
    Plus de champ groupe_pos : groupe_VT pour VENTE, groupe_RE pour RECHARGE_EUROS.
    / Grouping is computed automatically from methode_caisse.
    No more groupe_pos field: groupe_VT for VENTE, groupe_RE for RECHARGE_EUROS.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.models import PointDeVente
        from laboutik.views import _construire_donnees_articles

        cat = CategorieProduct.objects.create(name=f'{TEST_PREFIX} Cat Groupement')

        product_vente = Product.objects.create(
            name=f'{TEST_PREFIX} Groupement VENTE',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
        )
        Price.objects.create(product=product_vente, name=f'{TEST_PREFIX} Tarif VT', prix=Decimal('5.00'))

        # Un produit de recharge a besoin d'un Asset lie (sinon _construire_donnees_articles le skip).
        # On reutilise un asset TLF existant du tenant pour eviter les conflits de signal.
        # Si aucun n'existe, on en cree un (le signal creera aussi un Product).
        # / A top-up product needs a linked Asset (otherwise _construire_donnees_articles skips it).
        # Reuse an existing TLF asset from the tenant to avoid signal conflicts.
        # If none exists, create one (the signal will also create a Product).
        #
        # archive=False INDISPENSABLE : la caisse masque un produit de recharge dont l'asset
        # est archive. Des tests E2E laissent en base des assets archives mais encore actifs
        # (tests/e2e/test_federation_asset_fedow_core.py) : sans ce filtre, .first() peut
        # tomber dessus et l'article de recharge disparait.
        # / archive=False is REQUIRED: the POS hides top-ups whose asset is archived, and E2E
        # tests leave archived-but-active assets in the dev DB.
        from AuthBillet.models import Wallet
        from fedow_core.models import Asset
        from fedow_core.services import AssetService

        tenant_client = Client.objects.get(schema_name=TENANT_SCHEMA)
        asset_recharge = Asset.objects.filter(
            tenant_origin=tenant_client,
            category=Asset.TLF,
            active=True,
            archive=False,
        ).first()
        wallet_groupement_cree = None
        if asset_recharge is None:
            wallet_groupement_cree = Wallet.objects.create(name=f'{TEST_PREFIX} Wallet Groupement')
            asset_recharge = AssetService.creer_asset(
                tenant=tenant_client,
                name=f'{TEST_PREFIX} Asset Groupement',
                category=Asset.TLF,
                currency_code='EUR',
                wallet_origin=wallet_groupement_cree,
            )

        product_recharge = Product.objects.create(
            name=f'{TEST_PREFIX} Groupement RECHARGE',
            methode_caisse=Product.RECHARGE_EUROS,
            categorie_pos=cat,
            asset=asset_recharge,
        )
        Price.objects.create(product=product_recharge, name=f'{TEST_PREFIX} Tarif RE', prix=Decimal('10.00'))

        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} PDV Groupement',
            comportement=PointDeVente.DIRECT,
        )
        pdv.products.add(product_vente, product_recharge)

        # Caissier en « mode recharge » : sans lui, la tuile de recharge n'est pas construite.
        # / Cashier in top-up mode: without it, the top-up tile is not built.
        articles = _construire_donnees_articles(pdv, afficher_les_recharges=True)

        art_vente = next((a for a in articles if 'VENTE' in a['name']), None)
        art_recharge = next((a for a in articles if 'RECHARGE' in a['name']), None)

        assert art_vente is not None
        assert art_recharge is not None

        # Groupement auto par methode_caisse (groupe_pos n'existe plus)
        # / Auto grouping by methode_caisse (groupe_pos no longer exists)
        assert art_vente['bt_groupement']['groupe'] == 'groupe_VT', (
            f"groupe attendu 'groupe_VT', obtenu '{art_vente['bt_groupement']['groupe']}'"
        )
        assert art_recharge['bt_groupement']['groupe'] == 'groupe_RE', (
            f"groupe attendu 'groupe_RE', obtenu '{art_recharge['bt_groupement']['groupe']}'"
        )

        # Les produits de test sont nettoyes par le cleanup_test_data autouse.
        # Nettoyer le wallet cree localement si on en a cree un.
        # / Test products are cleaned by the autouse cleanup_test_data.
        # Clean up locally created wallet if we created one.
        if wallet_groupement_cree:
            from fedow_core.models import Token, Transaction
            Transaction.objects.filter(asset=asset_recharge).delete()
            Token.objects.filter(wallet=wallet_groupement_cree).delete()
            # Ne pas supprimer l'asset ni son Product signal si des PriceSold existent
            # / Don't delete the asset or its signal Product if PriceSold exist
            try:
                Price.objects.filter(product__asset=asset_recharge).delete()
                Product.objects.filter(asset=asset_recharge).delete()
                asset_recharge.delete()
            except Exception:
                pass
            wallet_groupement_cree.delete()


# ---------------------------------------------------------------------------
# Test 5 : categorie_dict — contient icone_type pour le badge haut-gauche
# Test 5: categorie_dict — contains icone_type for the top-left badge
# ---------------------------------------------------------------------------

def test_categorie_dict_contient_icone_type(tenant):
    """
    article_dict['categorie'] doit contenir 'icone_type' pour que le template
    puisse afficher le badge d'icone de categorie en haut a gauche de la tuile.
    / article_dict['categorie'] must contain 'icone_type' so the template
    can display the category icon badge at the top-left of the tile.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product, Price
        from laboutik.views import _construire_donnees_articles

        # Categorie avec icone MS (wine_bar)
        # / Category with MS icon (wine_bar)
        cat = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Badge Icone',
            icon='wine_bar',
            couleur_fond='#7C3AED',
            couleur_texte='#FFFFFF',
        )
        product = Product.objects.create(
            name=f'{TEST_PREFIX} Produit Badge Icone',
            methode_caisse=Product.VENTE,
            categorie_pos=cat,
        )
        Price.objects.create(product=product, name=f'{TEST_PREFIX} Tarif Badge', prix=Decimal('5.00'))

        pdv = creer_pdv_avec_produit('Badge Icone', product)
        articles = _construire_donnees_articles(pdv)

        article = next((a for a in articles if a['name'] == f'{TEST_PREFIX} Produit Badge Icone'), None)
        assert article is not None

        categorie = article['categorie']

        # La cle 'icone_type' doit etre presente pour le template articles.html
        # / Key 'icone_type' must be present for the articles.html template
        assert 'icone_type' in categorie, (
            "categorie_dict doit contenir 'icone_type' pour le badge haut-gauche de la tuile"
        )
        assert categorie['icone_type'] == 'ms', (
            f"'wine_bar' doit donner icone_type='ms', obtenu '{categorie['icone_type']}'"
        )
        assert categorie['icon'] == 'wine_bar'

        # Verifier aussi la cle 'couleur_backgr' (requise dans le template)
        # / Also check 'couleur_backgr' key (required in template)
        assert 'couleur_backgr' in categorie, "categorie_dict doit contenir 'couleur_backgr'"


# ---------------------------------------------------------------------------
# Test 6 : _construire_donnees_categories — boutons deduits des articles
# Test 6: _construire_donnees_categories — buttons derived from articles
# ---------------------------------------------------------------------------

def creer_article_de_caisse(nom, categorie_article=None, categorie_pos=None):
    """
    Cree un produit vendable a la caisse (un tarif a 2 €), avec ou sans categorie.
    / Creates a POS-sellable product (one 2 € price), with or without category.
    """
    from BaseBillet.models import Price, Product

    if categorie_article == Product.ADHESION:
        methode_caisse = None
    else:
        methode_caisse = Product.VENTE
        categorie_article = Product.NONE

    produit = Product.objects.create(
        name=f'{TEST_PREFIX} {nom}',
        categorie_article=categorie_article,
        methode_caisse=methode_caisse,
        categorie_pos=categorie_pos,
    )
    Price.objects.create(
        product=produit,
        name=f'{TEST_PREFIX} Tarif {nom}',
        prix=Decimal('2.00'),
    )
    return produit


def boutons_du_point_de_vente(pdv):
    """
    Construit les articles puis les boutons, comme la vue de la caisse.
    / Builds articles then buttons, like the POS view.
    """
    from laboutik.views import (
        _construire_donnees_articles,
        _construire_donnees_categories,
    )

    articles = _construire_donnees_articles(pdv)
    return _construire_donnees_categories(pdv, articles)


def test_construire_donnees_categories_icone_type(tenant):
    """
    _construire_donnees_categories : la caisse n'affiche que du Material Symbols.
    - Icone Material stockee ('sports_bar', 'local_bar') → inchangee, icone_type 'ms'
    - Pas d'icone → icone de repli 'apps' (grille), 'ms'
    / Only Material Symbols: stored names unchanged, empty → 'apps'.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct
        from laboutik.models import PointDeVente

        cat_fa = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Liste Stockee',
            icon='sports_bar',
        )
        cat_ms = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Liste MS',
            icon='local_bar',
        )
        cat_vide = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Liste Vide',
            icon='',
        )

        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} PDV Categories Liste',
            comportement=PointDeVente.DIRECT,
        )
        pdv.products.add(
            creer_article_de_caisse('Article Stockee', categorie_pos=cat_fa),
            creer_article_de_caisse('Article MS', categorie_pos=cat_ms),
            creer_article_de_caisse('Article Vide', categorie_pos=cat_vide),
        )

        categories = boutons_du_point_de_vente(pdv)

        # Trouver chaque categorie dans la liste retournee
        # / Find each category in the returned list
        dict_fa = next((c for c in categories if 'Liste Stockee' in c['name']), None)
        dict_ms = next((c for c in categories if 'Liste MS' in c['name']), None)
        dict_vide = next((c for c in categories if 'Liste Vide' in c['name']), None)

        assert dict_fa is not None, "Categorie stockee introuvable"
        assert dict_ms is not None, "Categorie MS introuvable"
        assert dict_vide is not None, "Categorie Vide introuvable"

        # Icone Material stockee : passee telle quelle
        # / Stored Material icon: passed as-is
        assert dict_fa['icone_type'] == 'ms', (
            f"'sports_bar' → icone_type='ms' attendu, obtenu '{dict_fa['icone_type']}'"
        )
        assert dict_fa['icon'] == 'sports_bar'

        # Icone Material Symbols : pas de prefixe 'fa'
        # / Material Symbols icon: no 'fa' prefix
        assert dict_ms['icone_type'] == 'ms', (
            f"'local_bar' → icone_type='ms' attendu, obtenu '{dict_ms['icone_type']}'"
        )
        assert dict_ms['icon'] == 'local_bar'

        # Categorie sans icone : repli Material 'apps' (grille)
        # / Category without icon: Material fallback 'apps' (grid)
        assert dict_vide['icone_type'] == 'ms', (
            f"Categorie vide → icone_type='ms' attendu (repli), obtenu '{dict_vide['icone_type']}'"
        )
        assert dict_vide['icon'] == 'apps', (
            f"Categorie vide → icon='apps' attendu (repli), obtenu '{dict_vide['icon']}'"
        )


def test_un_bouton_par_categorie_des_articles_et_rien_d_autre(tenant):
    """
    Chaque categorie d'article a son bouton. Une categorie sans article dans ce
    point de vente n'en a pas, meme si elle existe dans le lieu.
    / Each article category gets a button; a category with no article here gets none.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct
        from laboutik.models import PointDeVente

        categorie_vendue_ici = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat vendue ici',
        )
        categorie_vendue_ailleurs = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat vendue ailleurs',
        )
        creer_article_de_caisse('Article ailleurs', categorie_pos=categorie_vendue_ailleurs)

        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} PDV Boutons deduits',
            comportement=PointDeVente.DIRECT,
        )
        pdv.products.add(
            creer_article_de_caisse('Article ici 1', categorie_pos=categorie_vendue_ici),
            creer_article_de_caisse('Article ici 2', categorie_pos=categorie_vendue_ici),
        )

        identifiants_des_boutons = [c['id'] for c in boutons_du_point_de_vente(pdv)]

    assert identifiants_des_boutons == [str(categorie_vendue_ici.uuid)]


def test_les_boutons_suivent_le_poids_de_la_categorie(tenant):
    """
    Les boutons sont tries par poid_liste de la categorie, pas par ordre des articles.
    / Buttons are sorted by the category poid_liste, not by article order.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct
        from laboutik.models import PointDeVente

        categorie_en_second = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat en second', poid_liste=20,
        )
        categorie_en_premier = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat en premier', poid_liste=10,
        )

        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} PDV Ordre des boutons',
            comportement=PointDeVente.DIRECT,
        )
        pdv.products.add(
            creer_article_de_caisse('A article second', categorie_pos=categorie_en_second),
            creer_article_de_caisse('B article premier', categorie_pos=categorie_en_premier),
        )

        identifiants_des_boutons = [c['id'] for c in boutons_du_point_de_vente(pdv)]

    assert identifiants_des_boutons == [
        str(categorie_en_premier.uuid),
        str(categorie_en_second.uuid),
    ]


def test_articles_sans_categorie_boutons_adhesions_puis_divers(tenant):
    """
    Sans categorie, une adhesion va sous « Adhésions », un autre article sous « Divers ».
    Ces deux boutons viennent apres les vraies categories.
    / Without category: memberships under "Adhésions", others under "Divers",
    after the real categories.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Product
        from laboutik.models import PointDeVente

        vraie_categorie = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat vraie', poid_liste=999,
        )

        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} PDV Sans categorie',
            comportement=PointDeVente.DIRECT,
        )
        pdv.products.add(
            creer_article_de_caisse('Article sans cat'),
            creer_article_de_caisse('Adhesion sans cat', categorie_article=Product.ADHESION),
            creer_article_de_caisse('Article cat vraie', categorie_pos=vraie_categorie),
        )

        boutons = boutons_du_point_de_vente(pdv)
        identifiants_des_boutons = [c['id'] for c in boutons]

        # Les noms sont traduits : on les lit en francais, quelle que soit la langue active.
        # / Names are translated: read them in French, whatever the active language.
        with translation.override('fr'):
            noms_des_boutons = [str(c['name']) for c in boutons]

    assert identifiants_des_boutons == [str(vraie_categorie.uuid), 'adhesions', 'default']
    assert noms_des_boutons[1:] == ['Adhésions', 'Divers']


def test_pas_de_bouton_de_repli_quand_tout_est_categorise(tenant):
    """
    Si tous les articles ont une categorie, ni « Adhésions » ni « Divers ».
    / If every article has a category: no fallback button.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct
        from laboutik.models import PointDeVente

        categorie = CategorieProduct.objects.create(name=f'{TEST_PREFIX} Cat seule')
        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} PDV Tout categorise',
            comportement=PointDeVente.DIRECT,
        )
        pdv.products.add(creer_article_de_caisse('Article categorise', categorie_pos=categorie))

        identifiants_des_boutons = [c['id'] for c in boutons_du_point_de_vente(pdv)]

    assert 'adhesions' not in identifiants_des_boutons
    assert 'default' not in identifiants_des_boutons


def test_une_recharge_masquee_ne_cree_pas_de_bouton(tenant):
    """
    Les boutons viennent des articles AFFICHES, pas du M2M products.
    Sans « mode recharge », la tuile de recharge n'est pas construite :
    sa categorie n'a pas de bouton. Avec le mode recharge, le bouton existe.
    / Buttons come from DISPLAYED articles: a hidden top-up tile adds no button.
    """
    with schema_context(TENANT_SCHEMA):
        from BaseBillet.models import CategorieProduct, Price, Product
        from fedow_core.models import Asset
        from laboutik.models import PointDeVente
        from laboutik.views import (
            _construire_donnees_articles,
            _construire_donnees_categories,
        )

        # Une recharge a besoin d'un Asset actif et non archive, sinon la caisse la masque.
        # / A top-up needs an active, non-archived Asset, otherwise the POS hides it.
        tenant_client = Client.objects.get(schema_name=TENANT_SCHEMA)
        asset_recharge = Asset.objects.filter(
            tenant_origin=tenant_client,
            category=Asset.TLF,
            active=True,
            archive=False,
        ).first()
        assert asset_recharge is not None, (
            "Le lieu de dev doit avoir une monnaie locale (Asset TLF) active et non archivee"
        )

        categorie_des_ventes = CategorieProduct.objects.create(name=f'{TEST_PREFIX} Cat Ventes')
        categorie_des_recharges = CategorieProduct.objects.create(
            name=f'{TEST_PREFIX} Cat Recharges'
        )
        produit_recharge = Product.objects.create(
            name=f'{TEST_PREFIX} Recharge masquee',
            methode_caisse=Product.RECHARGE_EUROS,
            categorie_pos=categorie_des_recharges,
            asset=asset_recharge,
        )
        Price.objects.create(
            product=produit_recharge,
            name=f'{TEST_PREFIX} Tarif Recharge masquee',
            prix=Decimal('10.00'),
        )

        pdv = PointDeVente.objects.create(
            name=f'{TEST_PREFIX} PDV Recharge masquee',
            comportement=PointDeVente.CASHLESS,
        )
        pdv.products.add(
            creer_article_de_caisse('Vente visible', categorie_pos=categorie_des_ventes),
            produit_recharge,
        )

        # Caissier sans « mode recharge » / Cashier without top-up mode
        articles_sans_recharge = _construire_donnees_articles(pdv, afficher_les_recharges=False)
        boutons_sans_recharge = _construire_donnees_categories(pdv, articles_sans_recharge)

        # Caissier en « mode recharge » / Cashier in top-up mode
        articles_avec_recharge = _construire_donnees_articles(pdv, afficher_les_recharges=True)
        boutons_avec_recharge = _construire_donnees_categories(pdv, articles_avec_recharge)

    assert [c['id'] for c in boutons_sans_recharge] == [str(categorie_des_ventes.uuid)]
    assert str(categorie_des_recharges.uuid) in [c['id'] for c in boutons_avec_recharge]


# ---------------------------------------------------------------------------
# Test 7 : LaboutikConfiguration — singleton et valeurs par defaut
# Test 7: LaboutikConfiguration — singleton and default values
# ---------------------------------------------------------------------------

def test_laboutik_configuration_singleton(tenant):
    """
    LaboutikConfiguration.get_solo() doit toujours retourner la meme instance.
    La valeur par defaut de taille_police_articles est un int.
    / LaboutikConfiguration.get_solo() must always return the same instance.
    The default value of taille_police_articles is an int.
    """
    with schema_context(TENANT_SCHEMA):
        from laboutik.models import LaboutikConfiguration

        # Deux appels successifs doivent retourner le meme pk
        # / Two successive calls must return the same pk
        config_1 = LaboutikConfiguration.get_solo()
        config_2 = LaboutikConfiguration.get_solo()

        assert config_1.pk == config_2.pk, (
            "get_solo() doit retourner le meme singleton a chaque appel"
        )

        # taille_police_articles doit etre un int
        # / taille_police_articles must be an int
        assert isinstance(config_1.taille_police_articles, int), (
            "taille_police_articles doit etre un int"
        )

        # Verification du __str__
        # / __str__ check
        assert str(config_1) == "LaBoutik Configuration", (
            f"__str__ attendu 'LaBoutik Configuration', obtenu '{str(config_1)}'"
        )


# ---------------------------------------------------------------------------
# Test 8 : Donnees de test create_test_pos_data — couleurs et icones presentes
# Test 8: Test data create_test_pos_data — colors and icons present
# ---------------------------------------------------------------------------

def test_donnees_test_pos_couleurs_et_icones(tenant):
    """
    Apres create_test_pos_data, les produits ont des couleurs et des icones connues.
    Ce test relance la commande pour s'assurer que les donnees sont dans l'etat attendu
    (evite les faux echecs dus a une modification manuelle via l'admin).
    Les articles des fixtures n'ont pas de couleur propre : ils prennent celle de
    leur categorie. Biere est dans « Alcools » : fond #7C3AED, texte #FFFFFF.
    Coca est dans « Softs » : fond #0891B2, texte #FFFFFF.
    Biere : icone sports_bar. Coca : icone local_drink (Material).
    / After create_test_pos_data, products have known colors and icons.
    This test re-runs the command to ensure data is in the expected state.
    Fixture articles have no own color: they use their category's.
    Biere is in "Alcools" (#7C3AED), Coca in "Softs" (#0891B2), white text.
    """
    from django.core.management import call_command

    # Relancer create_test_pos_data pour remettre les donnees dans l'etat connu
    # / Re-run create_test_pos_data to reset data to the known state
    with schema_context(TENANT_SCHEMA):
        call_command('create_test_pos_data')

    with schema_context(TENANT_SCHEMA):
        from laboutik.models import PointDeVente
        from laboutik.views import _construire_donnees_articles

        pdv_bar = PointDeVente.objects.filter(name='Bar').first()
        if pdv_bar is None:
            pytest.fail("PDV 'Bar' introuvable apres create_test_pos_data")

        articles = _construire_donnees_articles(pdv_bar)

        # --- Biere ---
        biere = next((a for a in articles if a['name'] == 'Biere'), None)
        if biere is not None:
            assert biere['couleur_backgr'] == '#7C3AED', (
                f"Biere : fond attendu '#7C3AED', obtenu '{biere['couleur_backgr']}'"
            )
            assert biere['couleur_texte'] == '#FFFFFF', (
                f"Biere : texte attendu '#FFFFFF', obtenu '{biere['couleur_texte']}'"
            )
            assert biere['icone'] == 'sports_bar'
            assert biere['icone_type'] == 'ms'
            # Prix : 5.00 EUR = 500 centimes
            assert biere['prix'] == 500, f"Biere : prix attendu 500 centimes, obtenu {biere['prix']}"

        # --- Coca ---
        coca = next((a for a in articles if a['name'] == 'Coca'), None)
        if coca is not None:
            assert coca['couleur_backgr'] == '#0891B2', (
                f"Coca : fond attendu '#0891B2', obtenu '{coca['couleur_backgr']}'"
            )
            assert coca['couleur_texte'] == '#FFFFFF', (
                f"Coca : texte attendu '#FFFFFF', obtenu '{coca['couleur_texte']}'"
            )
            assert coca['icone'] == 'local_drink'
            assert coca['icone_type'] == 'ms'
            # Prix : 3.00 EUR = 300 centimes
            assert coca['prix'] == 300, f"Coca : prix attendu 300 centimes, obtenu {coca['prix']}"
