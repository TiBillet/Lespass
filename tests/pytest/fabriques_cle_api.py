"""
Fabrique de clés de l'API v2 pour les tests.
/ API v2 key factory for tests.

LOCALISATION : tests/pytest/fabriques_cle_api.py

Ce module n'est pas un fichier de tests (pas de préfixe test_) : pytest ne le collecte pas.
Les fichiers de tests l'importent : `from fabriques_cle_api import ...`.
/ Not a test file (no test_ prefix): pytest does not collect it. Test files import it.
"""

from django_tenants.utils import tenant_context
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from BaseBillet.models import ExternalApiKey
from fabriques_panier import identifiant_unique


def client_avec_une_cle_api(tenant, **champs_de_la_cle):
    """
    Un client de l'API du lieu, avec une clé neuve. La clé a seulement les droits donnés :
    `client_avec_une_cle_api(tenant, webhook=True, membership=True)`.
    / An API client with a new key, which only has the given rights.
    """
    nom_de_la_cle = f"test-{identifiant_unique()}"
    with tenant_context(tenant):
        cle_technique, cle_en_clair = APIKey.objects.create_key(name=nom_de_la_cle)
        ExternalApiKey.objects.create(
            name=nom_de_la_cle, key=cle_technique, **champs_de_la_cle
        )

    client = APIClient(HTTP_HOST="lespass.tibillet.localhost")
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {cle_en_clair}")
    return client
