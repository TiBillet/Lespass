"""
Le menu sous le nom du lieu, en haut à gauche de l'admin : « Ouvrir la caisse ».
/ The menu under the venue name, top left of the admin: "Open the POS".

LOCALISATION : tests/pytest/test_admin_menu_du_lieu.py

Code testé / Tested code : Administration/admin/dashboard.py, menu_du_lieu()

Lancer / Run : make test ARGS="tests/pytest/test_admin_menu_du_lieu.py"
"""

from unittest.mock import patch

import pytest
from django.test import Client as HttpClient
from django.urls import reverse
from django_tenants.utils import tenant_context

from Administration.admin import dashboard
from AuthBillet.models import TibilletUser
from BaseBillet.models import Configuration
from Customers.models import Client

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="session")
def django_db_setup():
    # Réutilise la base de dev (pas de création de base de test).
    # / Reuse the dev database.
    pass


def lire_les_liens_du_menu(module_caisse_actif, lieu_legacy):
    """
    Règle le lieu, puis rend les liens du menu dans l'ordre affiché.
    / Sets the venue up, then returns the menu links in display order.
    """
    lieu = Client.objects.get(schema_name="lespass")
    with tenant_context(lieu):
        configuration = Configuration.get_solo()
        configuration.module_caisse = module_caisse_actif
        with (
            patch.object(dashboard, "lieu_en_moteur_legacy", return_value=lieu_legacy),
            patch.object(dashboard.Configuration, "get_solo", return_value=configuration),
        ):
            entrees_du_menu = dashboard.menu_du_lieu(request=None)

    liens = []
    for entree in entrees_du_menu:
        liens.append(entree["link"])
    return liens


def test_la_caisse_est_juste_sous_voir_mon_site_quand_le_module_est_actif():
    liens = lire_les_liens_du_menu(module_caisse_actif=True, lieu_legacy=False)
    assert liens[0] == "/"
    assert liens[1] == "/laboutik/caisse/"


def test_pas_de_caisse_quand_le_module_est_eteint():
    liens = lire_les_liens_du_menu(module_caisse_actif=False, lieu_legacy=False)
    assert "/laboutik/caisse/" not in liens
    assert len(liens) == 3


def test_pas_de_caisse_pour_un_lieu_legacy():
    # La caisse V2 répond 403 à un lieu legacy, même si le module est actif.
    # / The V2 POS answers 403 to a legacy venue, even with the module on.
    liens = lire_les_liens_du_menu(module_caisse_actif=True, lieu_legacy=True)
    assert "/laboutik/caisse/" not in liens


def test_le_lien_affiche_dans_l_admin_s_ouvre_dans_un_nouvel_onglet():
    """Le vrai rendu Unfold porte target="_blank". / Real Unfold rendering."""
    lieu = Client.objects.get(schema_name="lespass")
    with tenant_context(lieu):
        administrateur = TibilletUser.objects.filter(is_superuser=True).first()
        configuration = Configuration.get_solo()
        configuration.module_caisse = True
        configuration.save(update_fields=["module_caisse"])
        adresse = reverse("staff_admin:index")

    navigateur = HttpClient(HTTP_HOST=lieu.domains.first().domain)
    navigateur.force_login(administrateur)
    with patch.object(dashboard, "lieu_en_moteur_legacy", return_value=False):
        contenu = navigateur.get(adresse).content.decode()

    assert contenu.count('data-testid="menu-lieu-ouvrir-la-caisse"') >= 1
    position = contenu.index('data-testid="menu-lieu-ouvrir-la-caisse"')
    debut_de_la_balise = contenu.rindex("<a ", 0, position)
    balise = contenu[debut_de_la_balise : contenu.index(">", position)]
    assert 'href="/laboutik/caisse/"' in balise
    assert 'target="_blank"' in balise
