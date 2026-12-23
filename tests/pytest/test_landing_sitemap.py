"""
Tests des sitemaps et du robots.txt autour de la landing.
/ Sitemaps and robots.txt tests around the landing.

LOCALISATION : tests/pytest/test_landing_sitemap.py
Code testé :
- TiBillet/views_sitemap.py : `/sitemap.xml` et `/sitemap-root.xml` ;
- seo/tasks.py : `rebuild_seo_aggregates`, index sans la landing ;
- BaseBillet/sitemap.py : `StaticViewSitemap`, page `/federation/` ;
- seo/views_common.py : `robots_txt` du guichet de connexion.
Spec : TECH_DOC/SESSIONS/LANDING_PUBLIQUE/SPEC.md, §3.5

Le lieu `lespass` joue la landing dans une transaction annulée à la fin du test.
/ `lespass` plays the landing in a rolled-back transaction.
"""

from unittest.mock import patch

import pytest
from django.test import Client as ClientDeTest
from django.test import RequestFactory
from django_tenants.utils import tenant_context

from Customers.models import Client
from fabriques_panier import identifiant_unique

pytestmark = pytest.mark.django_db

INDEX_DU_RESEAU = {"tenants": [{"domain": "un-lieu.example"}]}


@pytest.fixture
def lieu_lespass():
    return Client.objects.get(schema_name="lespass")


@pytest.fixture
def domaine_de_lespass(lieu_lespass):
    return lieu_lespass.get_primary_domain().domain


@pytest.fixture
def navigateur(domaine_de_lespass):
    """Un robot anonyme sur lespass. / An anonymous crawler on lespass."""
    return ClientDeTest(HTTP_HOST=domaine_de_lespass)


@pytest.fixture
def lespass_est_la_landing(lieu_lespass):
    lieu_lespass.categorie = Client.LANDING
    lieu_lespass.save()
    return lieu_lespass


@pytest.fixture
def page_cms_publiee(lieu_lespass):
    """Une page publiée du CMS de lespass. / A published CMS page."""
    from pages.models import Page

    with tenant_context(lieu_lespass):
        return Page.objects.create(
            titre="Page du sitemap",
            slug=f"page-du-sitemap-{identifiant_unique()}",
            publie=True,
        )


# ---------------------------------------------------------------------------
# /sitemap.xml et /sitemap-root.xml
# ---------------------------------------------------------------------------
def test_le_sitemap_de_la_landing_est_l_index_du_reseau(
    navigateur, domaine_de_lespass, lespass_est_la_landing
):
    with patch("seo.views.get_seo_cache", return_value=INDEX_DU_RESEAU):
        contenu = navigateur.get("/sitemap.xml").content.decode()

    assert "<sitemapindex" in contenu
    assert "<loc>https://un-lieu.example/sitemap.xml</loc>" in contenu
    assert f"{domaine_de_lespass}/sitemap-root.xml</loc>" in contenu


def test_sitemap_root_de_la_landing_liste_ses_pages_cms(
    navigateur, lespass_est_la_landing, page_cms_publiee
):
    contenu = navigateur.get("/sitemap-root.xml").content.decode()

    assert "<urlset" in contenu
    assert f"{page_cms_publiee.get_absolute_url()}</loc>" in contenu


def test_le_sitemap_d_un_lieu_ordinaire_liste_ses_propres_pages(
    navigateur, page_cms_publiee
):
    contenu = navigateur.get("/sitemap.xml").content.decode()

    assert "<urlset" in contenu
    assert f"{page_cms_publiee.get_absolute_url()}</loc>" in contenu


def test_les_sections_du_sitemap_d_un_lieu_repondent_toujours(
    navigateur, page_cms_publiee
):
    contenu = navigateur.get("/sitemap.xml?section=pages").content.decode()
    assert f"{page_cms_publiee.get_absolute_url()}</loc>" in contenu


# ---------------------------------------------------------------------------
# L'index du réseau / The network index
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "categorie, attendu_dans_l_index",
    [(Client.LANDING, False), (Client.SALLE_SPECTACLE, True)],
    ids=["landing", "lieu-ordinaire"],
)
def test_l_index_du_reseau_ne_liste_pas_la_landing_elle_meme(
    lieu_lespass, domaine_de_lespass, categorie, attendu_dans_l_index
):
    from seo.models import SEOCache
    from seo.tasks import rebuild_seo_aggregates

    lieu_lespass.categorie = categorie
    lieu_lespass.save()

    # Un lieu vivant, avec un accueil rempli : seule sa catégorie peut l'exclure.
    # / A live venue with a filled home: only its category can exclude it.
    fragment = SEOCache.objects.get(
        cache_type=SEOCache.TENANT_SUMMARY, tenant=lieu_lespass
    )
    fragment.data = {
        **fragment.data,
        "domain": domaine_de_lespass,
        "event_count": 2,
        "accueil_sans_contenu": False,
    }
    fragment.save()

    with patch("seo.services.set_memcached_l1"):
        rebuild_seo_aggregates(force=True)

    index = SEOCache.objects.get(cache_type=SEOCache.SITEMAP_INDEX, tenant=None)
    carte = SEOCache.objects.get(cache_type=SEOCache.AGGREGATE_LIEUX, tenant=None)
    domaines_de_l_index = [lieu["domain"] for lieu in index.data["tenants"]]
    domaines_de_la_carte = [lieu["domain"] for lieu in carte.data["lieux"]]

    assert (domaine_de_lespass in domaines_de_l_index) is attendu_dans_l_index
    assert domaine_de_lespass in domaines_de_la_carte


# ---------------------------------------------------------------------------
# La page /federation/ dans le sitemap
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "categorie, attendu", [(Client.LANDING, True), (Client.SALLE_SPECTACLE, False)]
)
def test_sans_voisin_seule_la_landing_declare_sa_page_reseau(
    lieu_lespass, categorie, attendu
):
    from BaseBillet.models import Configuration, FederatedPlace
    from BaseBillet.sitemap import StaticViewSitemap

    lieu_lespass.categorie = categorie
    lieu_lespass.save()

    with tenant_context(lieu_lespass):
        FederatedPlace.objects.all().delete()
        # Le module coupé retire les deux autres sources : entrants et tags.
        # / Module off removes the two other sources: incoming and tags.
        Configuration.objects.update(module_federation=False)
        Configuration.clear_cache()
        try:
            pages_du_sitemap = StaticViewSitemap().items()
        finally:
            Configuration.clear_cache()

    assert ("federation-list" in pages_du_sitemap) is attendu


# ---------------------------------------------------------------------------
# robots.txt du schéma public / Public schema robots.txt
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "hote, ligne_attendue",
    [
        ("auth.tibillet.localhost", "Disallow: /"),
        ("tibillet.localhost", "Allow: /"),
    ],
    ids=["guichet", "racine"],
)
def test_seul_le_guichet_est_ferme_aux_moteurs(hote, ligne_attendue, monkeypatch):
    from seo.views_common import robots_txt

    # En dev, DEBUG et TEST ferment toutes les pages aux moteurs.
    # / In dev, DEBUG and TEST close every page to search engines.
    for drapeau in ("DEBUG", "TEST", "DEMO"):
        monkeypatch.setenv(drapeau, "0")

    reponse = robots_txt(RequestFactory().get("/robots.txt", HTTP_HOST=hote))

    assert ligne_attendue in reponse.content.decode().splitlines()
