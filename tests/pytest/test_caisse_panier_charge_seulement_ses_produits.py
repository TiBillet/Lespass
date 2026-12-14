"""
tests/pytest/test_caisse_panier_charge_seulement_ses_produits.py

La caisse ne charge que les produits du panier, pas tout le point de vente.
/ The POS only loads the cart's products, not the whole point of sale.

LOCALISATION : tests/pytest/test_caisse_panier_charge_seulement_ses_produits.py

CE QUI EST TESTÉ / WHAT IS TESTED
---------------------------------
`_extraire_articles_du_panier` (`laboutik/views.py`) tourne deux fois par vente
(`moyens_paiement`, puis `payer`). Elle charge depuis la base seulement les produits
dont l'identifiant est dans le panier :
1. un autre produit du même point de vente n'est jamais lu (ni lui, ni ses tarifs) ;
2. un identifiant qui n'est pas un UUID est ignoré, sans erreur 500 (le filtre SQL
   `uuid__in` le refuserait) ;
3. un produit d'un AUTRE point de vente reste refusé.
/ Only the cart's products are loaded; a non-UUID id is skipped without a 500; a
product from another point of sale is still refused.

Pièges (tests/PIEGES.md) : tenant_context, jamais schema_context (9.1). Tout est
annulé par la transaction `django_db` (base de dev partagée).

Lancement / Run:
    docker exec lespass_django poetry run pytest \
        tests/pytest/test_caisse_panier_charge_seulement_ses_produits.py -v
"""

import uuid
from decimal import Decimal

import pytest
from django.db import connection
from django.http import QueryDict
from django.test.utils import CaptureQueriesContext
from django_tenants.utils import tenant_context

from Customers.models import Client

pytestmark = pytest.mark.django_db

PREFIXE = "TEST_panier_ses_produits"


@pytest.fixture
def lieu():
    return Client.objects.get(schema_name="lespass")


def creer_un_produit_de_vente(nom):
    """
    Un produit vendu en caisse, avec un tarif de 3 € en euros.
    / A POS product with one 3 € price.
    """
    from BaseBillet.models import Price, Product

    produit = Product.objects.create(
        name=f"{PREFIXE} {nom} {uuid.uuid4().hex[:8]}",
        categorie_article=Product.NONE,
        methode_caisse=Product.VENTE,
        publish=True,
    )
    tarif = Price.objects.create(
        product=produit,
        name=f"{PREFIXE} Tarif",
        prix=Decimal("3.00"),
        publish=True,
        order=1,
    )
    return produit, tarif


def creer_un_point_de_vente(nom, produits):
    from laboutik.models import PointDeVente

    point_de_vente = PointDeVente.objects.create(
        name=f"{PREFIXE} {nom} {uuid.uuid4().hex[:8]}",
        comportement=PointDeVente.DIRECT,
        accepte_especes=True,
        poid_liste=9999,
    )
    for produit in produits:
        point_de_vente.products.add(produit)
    return point_de_vente


def test_seuls_les_produits_du_panier_sont_lus_en_base(lieu):
    """
    Un point de vente a deux produits, le panier n'en contient qu'un : l'autre produit
    n'apparaît dans AUCUNE requête SQL (ni le produit, ni le préchargement de ses tarifs).
    / The other product of the point of sale appears in no SQL query at all.
    """
    from laboutik.views import _extraire_articles_du_panier

    with tenant_context(lieu):
        biere, tarif_biere = creer_un_produit_de_vente("Biere")
        autre_produit_du_pv, _tarif = creer_un_produit_de_vente("Autre")
        point_de_vente = creer_un_point_de_vente("PV", [biere, autre_produit_du_pv])

        donnees_post = QueryDict(mutable=True)
        donnees_post[f"repid-{biere.uuid}--{tarif_biere.uuid}"] = "1"

        with CaptureQueriesContext(connection) as requetes_capturees:
            articles = _extraire_articles_du_panier(donnees_post, point_de_vente)

    assert [article["product"].pk for article in articles] == [biere.pk]

    # PostgreSQL reçoit l'UUID avec ou sans tirets selon la requête : on cherche les deux.
    # / The UUID may appear with or without dashes: look for both.
    tout_le_sql = " ".join(requete["sql"] for requete in requetes_capturees.captured_queries)
    assert str(autre_produit_du_pv.uuid) not in tout_le_sql
    assert autre_produit_du_pv.uuid.hex not in tout_le_sql


def test_un_identifiant_qui_n_est_pas_un_uuid_est_ignore_sans_erreur(lieu):
    """
    Un panier forgé avec un identifiant faux : il est ignoré, le vrai produit est vendu.
    / A forged cart with a bad id: it is skipped, the real product is kept.

    Sans le contrôle préalable, `uuid__in` lèverait une ValidationError (erreur 500).
    """
    from laboutik.views import _extraire_articles_du_panier

    with tenant_context(lieu):
        biere, tarif_biere = creer_un_produit_de_vente("Biere")
        point_de_vente = creer_un_point_de_vente("PV", [biere])

        donnees_post = QueryDict(mutable=True)
        donnees_post["repid-pas-un-uuid"] = "1"
        donnees_post[f"repid-{biere.uuid}--{tarif_biere.uuid}"] = "2"

        articles = _extraire_articles_du_panier(donnees_post, point_de_vente)

    assert len(articles) == 1
    assert articles[0]["product"].pk == biere.pk
    assert articles[0]["quantite"] == 2


def test_un_produit_d_un_autre_point_de_vente_reste_refuse(lieu):
    """
    Le produit d'un autre point de vente, glissé dans le panier, n'est pas vendu ici.
    / A product from another point of sale is not sold here.
    """
    from laboutik.views import _extraire_articles_du_panier

    with tenant_context(lieu):
        biere, _tarif_biere = creer_un_produit_de_vente("Biere")
        produit_d_ailleurs, tarif_d_ailleurs = creer_un_produit_de_vente("Ailleurs")
        point_de_vente = creer_un_point_de_vente("PV", [biere])
        creer_un_point_de_vente("Autre PV", [produit_d_ailleurs])

        donnees_post = QueryDict(mutable=True)
        donnees_post[f"repid-{produit_d_ailleurs.uuid}--{tarif_d_ailleurs.uuid}"] = "1"

        articles = _extraire_articles_du_panier(donnees_post, point_de_vente)

    assert articles == []
