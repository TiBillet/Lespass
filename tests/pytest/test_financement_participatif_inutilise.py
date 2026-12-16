"""
Tests de la migration `BaseBillet 0255_financement_participatif_inutilise`.
/ Tests of the BaseBillet 0255 data migration.

LOCALISATION : tests/pytest/test_financement_participatif_inutilise.py

Un lieu sans budget contributif (aucun projet `crowds.Initiative`, aucun
`crowds.GlobalFunding`) voit son module « Financement participatif » éteint et sa
catégorie « Financement participatif » supprimée si elle est vide. Un lieu qui a un
budget contributif garde tout.
/ A venue without contributive budget gets its module off and its empty category
deleted. A venue with a contributive budget keeps everything.

SCHÉMA DÉDIÉ : le lieu de test n'a aucune donnée `crowds`. Chaque test tourne dans une
transaction annulée à la fin (`FastTenantTestCase` hérite de `TestCase`).
/ Dedicated schema without crowds data; each test is rolled back.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_financement_participatif_inutilise.py -q
"""

import importlib
import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

from django.db import connection  # noqa: E402
from django.db.migrations.loader import MigrationLoader  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from BaseBillet.models import CategorieProduct, Configuration, Product  # noqa: E402
from crowds.models import Initiative  # noqa: E402
from laboutik.plan_comptable_par_defaut import (  # noqa: E402
    NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF,
)

NOM_DE_LA_MIGRATION = "0255_financement_participatif_inutilise"
NOM_DE_LA_FONCTION = "eteindre_le_financement_participatif_inutilise"


def _lancer_la_migration():
    """
    Appelle la fonction `RunPython` de la migration comme le ferait `migrate_schemas` :
    avec des modèles historiques (ceux de l'état final), et un vrai
    `schema_editor` du lieu courant.
    / Calls the migration's RunPython function as migrate_schemas would.
    """
    module_de_la_migration = importlib.import_module(
        f"BaseBillet.migrations.{NOM_DE_LA_MIGRATION}"
    )
    fonction_de_la_migration = getattr(module_de_la_migration, NOM_DE_LA_FONCTION)

    # Les modeles sont ceux de l'etat FINAL des migrations, pas ceux d'avant 0255.
    # La base du test a toutes les migrations appliquees. Une migration posee apres
    # 0255 (BaseBillet 0258 retire CategorieProduct.printer) rendrait les modeles
    # d'avant 0255 faux : ils liraient une colonne qui n'existe plus.
    # / Final migration state: the test database has every migration applied.
    chargeur_des_migrations = MigrationLoader(connection)
    etat_final_des_migrations = chargeur_des_migrations.project_state()
    with connection.schema_editor() as editeur_de_schema:
        fonction_de_la_migration(etat_final_des_migrations.apps, editeur_de_schema)


def _allumer_le_module():
    """
    Allume le module en base, sans passer par le cache du singleton.
    `get_solo()` peut renvoyer la ligne d'un test précédent depuis son cache, alors
    que le rollback l'a effacée de la base : la ligne est donc créée ici si elle manque.
    / Switches the module on in the database, bypassing the singleton cache.
    """
    configuration_du_lieu, configuration_creee = Configuration.objects.get_or_create(
        pk=Configuration.singleton_instance_id
    )
    configuration_du_lieu.module_crowdfunding = True
    configuration_du_lieu.save()


def _le_module_est_allume():
    """Lu en base, pas dans le cache. / Read from the database, not the cache."""
    return Configuration.objects.values_list("module_crowdfunding", flat=True).get()


def _nombre_de_categories_du_financement_participatif():
    return CategorieProduct.objects.filter(
        name=NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF
    ).count()


class TestFinancementParticipatifInutilise(FastTenantTestCase):
    """Le module et la catégorie du financement participatif, éteints là où ils ne
    servent pas.
    / The crowdfunding module and category, turned off where unused."""

    @classmethod
    def get_test_schema_name(cls):
        return "test_financement_participatif_inutilise"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-financement-participatif-inutilise.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test financement participatif inutilise"

    def setUp(self):
        # La transaction du test precedent a ete annulee : on se replace sur le lieu.
        # / Back on the venue after the previous rolled-back test.
        connection.set_tenant(self.tenant)

    def test_sans_budget_contributif_le_module_est_eteint_et_la_categorie_vide_supprimee(
        self,
    ):
        """Aucun projet : le module allumé est éteint, la catégorie vide est
        supprimée. La rejouer ne change rien.
        / No project: module turned off, empty category deleted; replay is a no-op."""
        _allumer_le_module()
        CategorieProduct.objects.create(name=NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF)

        _lancer_la_migration()
        _lancer_la_migration()

        assert _le_module_est_allume() is False
        assert _nombre_de_categories_du_financement_participatif() == 0

    def test_avec_un_projet_le_module_et_la_categorie_sont_gardes(self):
        """Un projet existe : le module reste allumé et la catégorie reste.
        / A project exists: module stays on, category stays."""
        _allumer_le_module()
        CategorieProduct.objects.create(name=NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF)
        Initiative.objects.create(name="Projet de test du financement participatif")

        _lancer_la_migration()

        assert _le_module_est_allume() is True
        assert _nombre_de_categories_du_financement_participatif() == 1

    def test_une_categorie_qui_contient_un_produit_est_gardee(self):
        """Sans projet, mais un produit est rangé dans la catégorie : le module est
        éteint, la catégorie est gardée (la supprimer viderait celle du produit).
        / No project, but a product is in the category: module off, category kept."""
        _allumer_le_module()
        categorie_avec_un_produit = CategorieProduct.objects.create(
            name=NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF
        )
        produit_range = Product.objects.create(
            name="Produit rangé dans le financement participatif",
            categorie_pos=categorie_avec_un_produit,
            publish=False,
        )

        _lancer_la_migration()

        produit_range.refresh_from_db()
        assert _le_module_est_allume() is False
        assert produit_range.categorie_pos_id == categorie_avec_un_produit.uuid
