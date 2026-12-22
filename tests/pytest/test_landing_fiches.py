"""
Tests des anciennes adresses des fiches de fonctionnalités.
/ Former feature page addresses tests.

LOCALISATION : tests/pytest/test_landing_fiches.py
Code testé : TiBillet/urls_tenants.py, redirection `/features/<slug>/`.
Spec : TECH_DOC/SESSIONS/LANDING_PUBLIQUE/SPEC.md, §3.3

Les pages créées ici vivent sur `lespass`, dans une transaction annulée à la fin.
/ Pages are created on `lespass`, in a rolled-back transaction.
"""

import pytest
from django.test import Client as ClientDeTest
from django_tenants.utils import tenant_context

from Customers.models import Client
from fabriques_panier import identifiant_unique
from pages.models import valider_slug_non_reserve
from seo.features import FEATURE_DETAILS

pytestmark = pytest.mark.django_db


@pytest.fixture
def lieu_lespass():
    return Client.objects.get(schema_name="lespass")


@pytest.fixture
def navigateur(lieu_lespass):
    return ClientDeTest(HTTP_HOST=lieu_lespass.get_primary_domain().domain)


@pytest.fixture
def module_pages_actif(lieu_lespass):
    from BaseBillet.models import Configuration

    with tenant_context(lieu_lespass):
        assert Configuration.get_solo().module_pages, "Le module pages est coupé."


def test_l_ancienne_adresse_d_une_fiche_arrive_sur_la_page_du_cms(
    navigateur, lieu_lespass, module_pages_actif
):
    from pages.models import Page

    slug = f"fiche-{identifiant_unique()}"
    with tenant_context(lieu_lespass):
        Page.objects.create(titre=f"Titre {slug}", slug=slug, publie=True)

    reponse = navigateur.get(f"/features/{slug}/?utm_source=lettre", follow=True)

    # Une seule redirection, permanente, qui garde la fin de l'adresse.
    # / A single permanent redirect that keeps the query string.
    assert reponse.redirect_chain == [(f"/{slug}/?utm_source=lettre", 301)]
    assert reponse.status_code == 200
    assert f"Titre {slug}" in reponse.content.decode()


def test_la_page_index_des_fiches_n_est_pas_redirigee(
    navigateur, lieu_lespass, module_pages_actif
):
    from pages.models import Page

    with tenant_context(lieu_lespass):
        Page.objects.get_or_create(
            slug="features", defaults={"titre": "Fonctionnalités", "publie": True}
        )

    assert navigateur.get("/features/").status_code == 200


@pytest.mark.parametrize("slug", sorted(FEATURE_DETAILS))
def test_le_slug_de_chaque_fiche_actuelle_est_libre_dans_le_cms(slug):
    """Sinon, la page de même slug ne pourrait pas être créée à la bascule."""
    valider_slug_non_reserve(slug)
