"""
Tests de l'explorer de la landing : `/federation/` y montre tout le réseau.
/ Landing explorer tests: `/federation/` shows the whole network there.

LOCALISATION : tests/pytest/test_landing_explorer.py
Code testé :
- BaseBillet/views.py : `FederationViewset.list`, branche landing ;
- TiBillet/urls_tenants.py : redirections `/explorer/` et `/recherche/` ;
- pages/models.py : `SLUGS_RESERVES`.
Spec : TECH_DOC/SESSIONS/LANDING_PUBLIQUE/SPEC.md, §3.4

Le lieu `lespass` joue la landing : on change sa catégorie dans une transaction annulée
à la fin du test. Le cache SEO est remplacé par un réseau de deux lieux.
/ `lespass` plays the landing in a rolled-back transaction. The SEO cache is faked.
"""

import json
import re
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.test import Client as ClientDeTest

from Customers.models import Client
from pages.models import valider_slug_non_reserve
from seo.models import SEOCache

pytestmark = pytest.mark.django_db

UUID_DU_LIEU_LOINTAIN = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def lieu_lespass():
    return Client.objects.get(schema_name="lespass")


@pytest.fixture
def navigateur(lieu_lespass):
    """Un visiteur anonyme sur lespass. / An anonymous visitor on lespass."""
    return ClientDeTest(HTTP_HOST=lieu_lespass.get_primary_domain().domain)


@pytest.fixture
def lespass_est_la_landing(lieu_lespass):
    # `.update()` : `Client.save()` refuse d'écrire depuis le schéma d'un autre lieu.
    # / `.update()`: `Client.save()` refuses to write from another venue's schema.
    Client.objects.filter(pk=lieu_lespass.pk).update(categorie=Client.LANDING)
    lieu_lespass.refresh_from_db()
    return lieu_lespass


@pytest.fixture(autouse=True)
def reseau_de_deux_lieux(lieu_lespass):
    """
    Un réseau avec lespass et un lieu lointain, qui n'est PAS son voisin.
    / A network with lespass and a remote venue that is NOT its neighbour.
    """
    lieux = [
        {
            "tenant_id": str(lieu_lespass.uuid),
            "name": "Lespass",
            "domain": lieu_lespass.get_primary_domain().domain,
        },
        {
            "tenant_id": UUID_DU_LIEU_LOINTAIN,
            "name": "Le Lieu Lointain",
            "domain": "lieu-lointain.example.org",
        },
    ]

    def faux_cache_seo(type_de_cache, *args, **kwargs):
        if type_de_cache == SEOCache.AGGREGATE_LIEUX:
            return {"lieux": lieux}
        return {}

    with patch("seo.views_common.get_seo_cache", side_effect=faux_cache_seo):
        yield


def _json_ld_du_reseau(page):
    """Le bloc JSON-LD qui décrit le réseau. / The network JSON-LD block."""
    blocs = re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', page, flags=re.DOTALL
    )
    for bloc in blocs:
        contenu = json.loads(bloc)
        if "subOrganization" in contenu:
            return contenu
    raise AssertionError("Aucun JSON-LD de réseau dans la page.")


def test_la_landing_montre_un_lieu_qui_n_est_pas_son_voisin(
    navigateur, lespass_est_la_landing
):
    reponse = navigateur.get("/federation/")
    page = reponse.content.decode()

    assert reponse.status_code == 200
    assert "Le Lieu Lointain" in page
    assert 'data-testid="federation-empty-state"' not in page


def test_un_lieu_ordinaire_ne_montre_pas_ce_lieu(navigateur):
    reponse = navigateur.get("/federation/")

    assert reponse.status_code == 200
    assert "Le Lieu Lointain" not in reponse.content.decode()


def test_le_json_ld_de_la_landing_n_est_membre_de_rien(
    navigateur, lespass_est_la_landing
):
    """La landing EST le réseau : elle ne peut pas être membre d'elle-même."""
    reseau = _json_ld_du_reseau(navigateur.get("/federation/").content.decode())

    noms_des_membres = [membre["name"] for membre in reseau["subOrganization"]]
    assert noms_des_membres == ["Le Lieu Lointain"]
    assert "memberOf" not in reseau


def test_l_explorer_de_la_landing_est_indexable(
    navigateur, lespass_est_la_landing, monkeypatch
):
    # En dev, DEBUG et TEST ferment toutes les pages aux moteurs.
    # / In dev, DEBUG and TEST close every page to search engines.
    for drapeau in ("DEBUG", "TEST", "DEMO"):
        monkeypatch.setenv(drapeau, "0")

    page = navigateur.get("/federation/").content.decode()

    assert '<meta name="robots" content="index, follow">' in page


def test_la_landing_ne_propose_pas_un_lien_vers_elle_meme(
    navigateur, lespass_est_la_landing
):
    page = navigateur.get("/federation/").content.decode()
    assert 'data-testid="reseau-lien-explorer-global"' not in page


@pytest.mark.parametrize("ancienne_adresse", ["/explorer/", "/recherche/"])
def test_les_anciennes_adresses_gardent_la_recherche(navigateur, ancienne_adresse):
    reponse = navigateur.get(ancienne_adresse + "?q=raffinerie&v=event")

    assert reponse.status_code == 301
    assert reponse["Location"] == "/federation/?q=raffinerie&v=event"


@pytest.mark.parametrize("slug", ["explorer", "recherche"])
def test_une_page_ne_peut_pas_prendre_ces_adresses(slug):
    with pytest.raises(ValidationError):
        valider_slug_non_reserve(slug)


def test_features_reste_libre_pour_la_page_des_fiches():
    valider_slug_non_reserve("features")
