"""
tests/pytest/test_admin_tables_definitives.py — Admin des tables definitives du restaurant.
/ Admin for the restaurant's permanent tables.

LOCALISATION : tests/pytest/test_admin_tables_definitives.py

CE QUI EST COUVERT / WHAT IS COVERED :
- La liste admin des tables ne montre que les tables definitives (ephemere=False).
  Les tables temporaires, creees en caisse, n'y sont pas.
- Une table creee depuis l'admin est definitive.
- Une table qui doit quelque chose (commande non payee) ne se supprime pas (page
  ou suppression groupee, refusees en 403) et ne s'archive pas. Un nom pris par une table
  temporaire est explique.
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
from BaseBillet.models import SaleOrigin
from BaseBillet.models_vente import Vente
from BaseBillet.services_vente import annuler_vente, ouvrir_vente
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
    Produits, categories de caisse et points de vente : « Gérer ».
    Tables et categories de tables : « Configurer ».
    Les cartes primaires n'ont plus de page : les responsables de caisse les
    remplacent (« Gérer »).
    / POS products, categories and points of sale in "Manage"; tables in "Configure".
    """
    assert CATEGORIE_DES_PAGES["BaseBillet.posproduct"] == "gerer"
    assert CATEGORIE_DES_PAGES["BaseBillet.categorieproduct"] == "gerer"
    assert CATEGORIE_DES_PAGES["laboutik.pointdevente"] == "gerer"
    assert CATEGORIE_DES_PAGES["laboutik.responsablecaisse"] == "gerer"
    assert "laboutik.carteprimaire" not in CATEGORIE_DES_PAGES
    assert CATEGORIE_DES_PAGES["laboutik.table"] == "configurer"
    assert CATEGORIE_DES_PAGES["laboutik.categorietable"] == "configurer"


# --------------------------------------------------------------------------
# Table qui doit quelque chose : ni suppression, ni archivage
# / Table that owes something: no deletion, no archiving
# --------------------------------------------------------------------------


def _creer_une_table_avec_une_commande_a_payer(tenant, nom_de_la_table):
    """Une table definitive et une addition en attente dessus : une Vente EN_ATTENTE
    qui porte la table (elle doit quelque chose).
    / A permanent table with a pending bill on it (it owes something)."""
    with tenant_context(tenant):
        table = Table.objects.create(name=nom_de_la_table, statut=Table.OCCUPEE)
        ouvrir_vente(
            origine=SaleOrigin.LABOUTIK, nature=Vente.Nature.VENTE, table=table
        )
    return table


def _supprimer_la_table_et_ses_commandes(tenant, table):
    with tenant_context(tenant):
        Vente.objects.filter(table=table).delete()
        Table.objects.filter(pk=table.pk).delete()


@pytest.mark.django_db
def test_une_table_qui_a_eu_une_vente_s_archive_mais_ne_se_supprime_pas(
    admin_client, tenant
):
    """
    Une table dont l'addition est terminee (vente annulee ici) ne doit plus rien :
    elle s'archive. Mais elle ne se supprime pas (403) : Vente.table est en PROTECT.
    / A table whose bill is over can be archived, never deleted.
    """
    table = _creer_une_table_avec_une_commande_a_payer(
        tenant, "Test admin table deja vendue"
    )
    with tenant_context(tenant):
        annuler_vente(Vente.objects.get(table=table))
    try:
        reponse_de_la_suppression = admin_client.post(
            f"{URL_DE_LA_LISTE_DES_TABLES}{table.pk}/delete/", data={"post": "yes"}
        )
        reponse_de_l_archivage = admin_client.post(
            f"{URL_DE_LA_LISTE_DES_TABLES}{table.pk}/change/",
            data={"name": table.name, "categorie": "", "poids": "0", "archive": "on"},
        )

        assert reponse_de_la_suppression.status_code == 403
        assert reponse_de_l_archivage.status_code == 302
        with tenant_context(tenant):
            table.refresh_from_db()
            assert table.archive is True
    finally:
        _supprimer_la_table_et_ses_commandes(tenant, table)


@pytest.mark.django_db
def test_une_table_qui_doit_quelque_chose_ne_se_supprime_pas(admin_client, tenant):
    """
    La page de suppression est refusee (403) : la table et sa commande restent.
    / The delete page is refused (403): the table and its order remain.
    """
    table = _creer_une_table_avec_une_commande_a_payer(tenant, "Test admin table due")
    try:
        reponse = admin_client.post(
            f"{URL_DE_LA_LISTE_DES_TABLES}{table.pk}/delete/", data={"post": "yes"}
        )

        assert reponse.status_code == 403
        with tenant_context(tenant):
            assert Table.objects.filter(pk=table.pk).exists()
    finally:
        _supprimer_la_table_et_ses_commandes(tenant, table)


@pytest.mark.django_db
def test_la_suppression_groupee_est_refusee_avec_une_table_qui_doit_quelque_chose(
    admin_client, tenant
):
    """
    « Supprimer la selection » avec une table due : Django refuse tout, les deux
    tables restent. Sa vente la protege (Vente.table en PROTECT) : Django rend la
    page qui liste les objets proteges (200), au lieu de supprimer.
    / Bulk delete with a table that owes: refused, both tables remain. Django renders
    the protected objects page.
    """
    table_due = _creer_une_table_avec_une_commande_a_payer(
        tenant, "Test admin table due groupee"
    )
    with tenant_context(tenant):
        table_libre = Table.objects.create(name="Test admin table libre groupee")
    try:
        reponse = admin_client.post(
            URL_DE_LA_LISTE_DES_TABLES,
            data={
                "action": "delete_selected",
                "_selected_action": [str(table_due.pk), str(table_libre.pk)],
                "post": "yes",
            },
        )

        assert reponse.status_code == 200
        with tenant_context(tenant):
            assert Table.objects.filter(pk=table_due.pk).exists()
            assert Table.objects.filter(pk=table_libre.pk).exists()
    finally:
        _supprimer_la_table_et_ses_commandes(tenant, table_due)
        with tenant_context(tenant):
            Table.objects.filter(pk=table_libre.pk).delete()


@pytest.mark.django_db
def test_une_table_qui_doit_quelque_chose_ne_s_archive_pas(admin_client, tenant):
    """
    Cocher « archive » sur une table due : le formulaire revient en erreur, la
    table n'est pas archivee.
    / Archiving a table that owes: the form comes back with an error.
    """
    table = _creer_une_table_avec_une_commande_a_payer(
        tenant, "Test admin table due archive"
    )
    try:
        reponse = admin_client.post(
            f"{URL_DE_LA_LISTE_DES_TABLES}{table.pk}/change/",
            data={
                "name": table.name,
                "categorie": "",
                "poids": "0",
                "archive": "on",
            },
        )

        assert reponse.status_code == 200
        assert "addition non encaissée" in reponse.content.decode()
        with tenant_context(tenant):
            table.refresh_from_db()
            assert table.archive is False
    finally:
        _supprimer_la_table_et_ses_commandes(tenant, table)


@pytest.mark.django_db
def test_un_nom_pris_par_une_table_temporaire_est_explique(admin_client, tenant):
    """
    Le nom est deja pris par une table temporaire (cachee de la liste) : le
    message le dit, aucune table definitive n'est creee.
    / The name is taken by a hidden temporary table: the message says so.
    """
    nom_de_la_table = "Test admin table nom temporaire"
    with tenant_context(tenant):
        table_temporaire = Table.objects.create(name=nom_de_la_table, ephemere=True)
    try:
        reponse = admin_client.post(
            URL_D_AJOUT_D_UNE_TABLE,
            data={"name": nom_de_la_table, "categorie": "", "poids": "0"},
        )

        assert reponse.status_code == 200
        assert "table temporaire" in reponse.content.decode()
        with tenant_context(tenant):
            assert Table.objects.filter(name=nom_de_la_table).count() == 1
    finally:
        with tenant_context(tenant):
            table_temporaire.delete()
