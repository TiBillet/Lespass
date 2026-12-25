"""
Tests : l'API v1 ne permet plus d'écrire les évènements ni les produits.
/ Tests: the v1 API no longer writes events or products.

LOCALISATION : tests/pytest/test_api_v1_ecriture_events_products_supprimee.py

Code testé / Tested code :
- ApiBillet/views.py : EventsViewSet et ProductViewSet (lecture seule)
- ApiBillet/serializers.py : aucun téléchargement depuis une URL

Les lectures restent ouvertes sans clé : l'ancien LaBoutik lit
/api/products/<uuid>/ et l'app Scan peut lire /api/events/.
/ Reads stay open without a key: the old LaBoutik and the Scan app use them.

Run: docker exec lespass_django poetry run pytest \
        tests/pytest/test_api_v1_ecriture_events_products_supprimee.py -q
"""

import uuid

import pytest
from django_tenants.utils import tenant_context


UUID_INCONNU = uuid.uuid4()


@pytest.mark.parametrize(
    "methode_http, url",
    [
        ("post", "/api/events/"),
        ("put", f"/api/events/{UUID_INCONNU}/"),
        ("patch", f"/api/events/{UUID_INCONNU}/"),
        ("post", "/api/products/"),
    ],
)
def test_ecriture_refusee_meme_avec_une_cle_d_admin(
    api_client, auth_headers, methode_http, url
):
    # La clé est valide et a les droits : 405 prouve que la méthode n'existe pas.
    # Un 403 voudrait dire que la requête s'arrête au contrôle de la clé.
    # / The key is valid: 405 proves the method does not exist (403 = key check).
    envoyer_la_requete = getattr(api_client, methode_http)
    reponse = envoyer_la_requete(
        url, data="{}", content_type="application/json", **auth_headers
    )
    assert reponse.status_code == 405, reponse.content


@pytest.mark.parametrize("url", ["/api/events/", "/api/products/"])
def test_ecriture_refusee_sans_cle(api_client, url):
    reponse = api_client.post(url, data="{}", content_type="application/json")
    assert reponse.status_code == 403


@pytest.mark.parametrize("url", ["/api/events/", "/api/products/"])
def test_liste_lisible_sans_cle(api_client, url):
    reponse = api_client.get(url)
    assert reponse.status_code == 200


def test_fiche_d_un_produit_lisible_sans_cle(api_client, tenant):
    # Route appelée par l'ancien LaBoutik pour ses adhésions et ses badges.
    # / Route called by the old LaBoutik for memberships and badges.
    from BaseBillet.models import Product

    with tenant_context(tenant):
        produit = Product.objects.first()
    assert produit is not None, "La base de dev doit contenir un produit."

    reponse = api_client.get(f"/api/products/{produit.pk}/")
    assert reponse.status_code == 200
    assert reponse.json()["uuid"] == str(produit.pk)


def test_les_serializers_v1_ne_font_aucune_requete_sortante():
    # Le serveur ne contacte jamais une adresse donnée par un client (SSRF).
    # / The server never contacts an address given by a client (SSRF).
    from ApiBillet import serializers as serializers_api_v1

    assert not hasattr(serializers_api_v1, "requests")
    assert not hasattr(serializers_api_v1, "get_img_from_url")
