"""
tests/pytest/test_admin_tables_definitives.py — Admin des tables definitives du restaurant.
/ Admin for the restaurant's permanent tables.

LOCALISATION : tests/pytest/test_admin_tables_definitives.py

CE QUI EST COUVERT / WHAT IS COVERED :
- La liste admin des tables ne montre que les tables definitives (ephemere=False).
  Les tables temporaires, creees en caisse, n'y sont pas.
- Une table creee depuis l'admin est definitive.
- Rangement des pages du module Caisse : produits et categories de caisse dans
  « Gérer » ; points de vente, cartes primaires et tables dans « Configurer ».

Ces tests tournent sur la base de dev (tenant lespass) : chaque table creee est
supprimee a la fin du test.
/ These tests run on the dev DB (lespass tenant): every table is deleted afterwards.

Lancement / Run:
    poetry run pytest tests/pytest/test_admin_tables_definitives.py -v
"""

import pytest
from django_tenants.utils import tenant_context

from Administration.admin.dashboard import CATEGORIE_DES_PAGES
from laboutik.models import Table

URL_DE_LA_LISTE_DES_TABLES = "/admin/laboutik/table/"
URL_D_AJOUT_D_UNE_TABLE = "/admin/laboutik/table/add/"


@pytest.mark.django_db
def test_la_liste_admin_ne_montre_que_les_tables_definitives(admin_client, tenant):
    """
    Une table definitive est listee, une table temporaire ne l'est pas.
    / A permanent table is listed, a temporary one is not.
    """
    with tenant_context(tenant):
        table_definitive = Table.objects.create(name="Test admin table définitive")
        table_temporaire = Table.objects.create(
            name="Test admin table temporaire", ephemere=True
        )
    try:
        reponse = admin_client.get(URL_DE_LA_LISTE_DES_TABLES)
        html = reponse.content.decode()

        assert reponse.status_code == 200
        assert "Test admin table définitive" in html
        assert "Test admin table temporaire" not in html
    finally:
        with tenant_context(tenant):
            table_definitive.delete()
            table_temporaire.delete()


@pytest.mark.django_db
def test_une_table_creee_dans_l_admin_est_definitive(admin_client, tenant):
    """
    Le formulaire d'ajout cree une table definitive (ephemere=False).
    / The add form creates a permanent table.
    """
    nom_de_la_table = "Test admin table créée"
    try:
        reponse = admin_client.post(
            URL_D_AJOUT_D_UNE_TABLE,
            data={"name": nom_de_la_table, "categorie": "", "poids": "0"},
        )
        assert reponse.status_code == 302, reponse.content.decode()[:500]

        with tenant_context(tenant):
            table_creee = Table.objects.get(name=nom_de_la_table)
            assert table_creee.ephemere is False
    finally:
        with tenant_context(tenant):
            Table.objects.filter(name=nom_de_la_table).delete()


def test_les_pages_de_la_caisse_sont_rangees_dans_gerer_et_configurer():
    """
    Produits et categories de caisse : « Gérer ».
    Points de vente, cartes primaires, tables : « Configurer ».
    / POS products and categories in "Manage"; the rest in "Configure".
    """
    assert CATEGORIE_DES_PAGES["BaseBillet.posproduct"] == "gerer"
    assert CATEGORIE_DES_PAGES["BaseBillet.categorieproduct"] == "gerer"
    assert CATEGORIE_DES_PAGES["laboutik.pointdevente"] == "configurer"
    assert CATEGORIE_DES_PAGES["laboutik.carteprimaire"] == "configurer"
    assert CATEGORIE_DES_PAGES["laboutik.table"] == "configurer"
    assert CATEGORIE_DES_PAGES["laboutik.categorietable"] == "configurer"
