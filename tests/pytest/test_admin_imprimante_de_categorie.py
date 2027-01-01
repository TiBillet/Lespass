"""
tests/pytest/test_admin_imprimante_de_categorie.py
Admin d'une imprimante : ses commandes a preparer, sa tablette, son papier.
/ Printer admin: its preparation orders, its host tablet, its paper.

LOCALISATION : tests/pytest/test_admin_imprimante_de_categorie.py

CE QUI EST TESTE / WHAT IS TESTED
---------------------------------
La fiche d'une imprimante montre le bloc « Commandes à préparer ». Une ligne = une
categorie + un point de vente (laboutik.ImprimanteDeCategorie). Un couple deja pris par une
autre imprimante est refuse, avec le nom de cette imprimante.
Une imprimante integree exige sa tablette. Enregistrer la fiche verifie le papier.

Schema de test dedie. / Dedicated test schema.

Lancement / Run:
    make test impression
"""

import sys

# Le code Django vit dans /DjangoFiles. / Django code lives in /DjangoFiles.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import pytest  # noqa: E402
from django.db import connection  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import CategorieProduct, Configuration  # noqa: E402
from laboutik.models import (  # noqa: E402
    ImprimanteDeCategorie,
    PointDeVente,
    Printer,
    Terminal,
)

pytestmark = pytest.mark.impression

# Le prefixe du formset de l'inline : le related_name de ImprimanteDeCategorie.printer.
# / The inline formset prefix: the related_name of ImprimanteDeCategorie.printer.
PREFIXE_DE_L_INLINE = "categories_par_point_de_vente"


class TestAdminImprimanteDeCategorie(FastTenantTestCase):
    """La fiche d'une imprimante. / A printer's page."""

    @classmethod
    def get_test_schema_name(cls):
        return "test_admin_imprimante_categorie"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-admin-imprimante-categorie.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test admin imprimante categorie"

    def setUp(self):
        """Une categorie « Plats », deux points de vente, deux imprimantes.
        / One category, two points of sale, two printers."""
        connection.set_tenant(self.tenant)
        Configuration.get_solo().save()

        self.categorie_plats = CategorieProduct.objects.create(name="Plats imprimante")
        self.salle = PointDeVente.objects.create(name="Salle imprimante")
        self.terrasse = PointDeVente.objects.create(name="Terrasse imprimante")
        self.cuisine = Printer.objects.create(
            name="Cuisine imprimante", printer_type=Printer.MOCK
        )
        self.cuisine_terrasse = Printer.objects.create(
            name="Cuisine terrasse imprimante", printer_type=Printer.MOCK
        )

        self.admin_du_lieu, _cree = TibilletUser.objects.get_or_create(
            email="admin-imprimante-categorie@tibillet.localhost",
            defaults={
                "username": "admin-imprimante-categorie@tibillet.localhost",
                "is_staff": True,
                "is_active": True,
            },
        )
        self.admin_du_lieu.client_admin.add(self.tenant)
        self.navigateur = TenantClient(self.tenant)
        self.navigateur.force_login(self.admin_du_lieu)

    def _url_de_la_fiche(self, imprimante):
        return f"/admin/laboutik/printer/{imprimante.pk}/change/"

    def _enregistrer_la_fiche(self, imprimante, commandes=(), **champs):
        """
        POST de la fiche, avec une ligne par couple (categorie, point de vente).
        / The page POST, with one row per (category, point of sale).
        """
        donnees = {
            "name": imprimante.name,
            "printer_type": imprimante.printer_type,
            "dots_per_line": str(imprimante.dots_per_line),
            "copies_des_commandes": "1",
            "active": "on",
            f"{PREFIXE_DE_L_INLINE}-TOTAL_FORMS": str(len(commandes)),
            f"{PREFIXE_DE_L_INLINE}-INITIAL_FORMS": "0",
            f"{PREFIXE_DE_L_INLINE}-MIN_NUM_FORMS": "0",
            f"{PREFIXE_DE_L_INLINE}-MAX_NUM_FORMS": "1000",
        }
        for numero, (categorie, point_de_vente) in enumerate(commandes):
            debut = f"{PREFIXE_DE_L_INLINE}-{numero}"
            donnees[f"{debut}-categorie"] = str(categorie.pk)
            donnees[f"{debut}-point_de_vente"] = str(point_de_vente.pk)
            donnees[f"{debut}-printer"] = str(imprimante.pk)
        donnees.update(champs)
        return self.navigateur.post(self._url_de_la_fiche(imprimante), donnees)

    def test_la_fiche_montre_les_commandes_et_les_terminaux(self):
        """Le bloc des commandes, ses listes avec recherche, et les caisses en lecture seule.
        / The orders block, its searchable lists, and the registers, read-only."""
        Terminal.objects.create(name="Caisse du bar", printer=self.cuisine)
        reponse = self.navigateur.get(self._url_de_la_fiche(self.cuisine))

        contenu = reponse.content.decode()
        assert reponse.status_code == 200, contenu[:400]
        assert f'name="{PREFIXE_DE_L_INLINE}-TOTAL_FORMS"' in contenu
        assert 'data-model-name="imprimantedecategorie"' not in contenu
        for objet_propose in (self.categorie_plats, self.salle, self.terrasse):
            assert f'value="{objet_propose.pk}"' in contenu
        assert "Caisse du bar" in contenu

    def test_la_fiche_de_la_categorie_ne_montre_plus_les_imprimantes(self):
        """Ce reglage se fait a un seul endroit. / A single place for this setting."""
        reponse = self.navigateur.get(
            f"/admin/BaseBillet/categorieproduct/{self.categorie_plats.pk}/change/"
        )
        assert reponse.status_code == 200
        assert "imprimantes_par_point_de_vente" not in reponse.content.decode()

    def test_les_commandes_de_deux_points_de_vente_sont_enregistrees(self):
        """Plats de la salle et de la terrasse sur la cuisine : deux lignes en base.
        / Room and terrace dishes on the kitchen printer: two rows."""
        reponse = self._enregistrer_la_fiche(
            self.cuisine,
            [(self.categorie_plats, self.salle), (self.categorie_plats, self.terrasse)],
        )
        assert reponse.status_code == 302, reponse.content.decode()[:2000]
        points_de_vente = ImprimanteDeCategorie.objects.filter(
            printer=self.cuisine, categorie=self.categorie_plats
        ).values_list("point_de_vente_id", flat=True)
        assert set(points_de_vente) == {self.salle.pk, self.terrasse.pk}

    def test_une_categorie_deja_prise_donne_le_nom_de_l_autre_imprimante(self):
        """Les plats de la salle sortent deja ailleurs : refus clair, rien n'est ecrit.
        / Already printed elsewhere: clear refusal, nothing saved."""
        ImprimanteDeCategorie.objects.create(
            printer=self.cuisine_terrasse,
            categorie=self.categorie_plats,
            point_de_vente=self.salle,
        )
        reponse = self._enregistrer_la_fiche(
            self.cuisine, [(self.categorie_plats, self.salle)]
        )
        assert reponse.status_code == 200
        assert "Cuisine terrasse imprimante" in reponse.content.decode()
        assert not ImprimanteDeCategorie.objects.filter(printer=self.cuisine).exists()

    def test_une_imprimante_integree_exige_sa_tablette(self):
        """Sans tablette : refus. Avec : enregistree. Autre type : la tablette est videe.
        / No tablet: refused. With one: saved. Other type: the tablet is cleared."""
        tablette = Terminal.objects.create(
            name="V2s du bar", terminal_role=TibilletUser.ROLE_LABOUTIK
        )
        reponse = self._enregistrer_la_fiche(
            self.cuisine, printer_type=Printer.SUNMI_INNER
        )
        assert reponse.status_code == 200
        assert "host" in reponse.context["adminform"].form.errors

        reponse = self._enregistrer_la_fiche(
            self.cuisine, printer_type=Printer.SUNMI_INNER, host=str(tablette.pk)
        )
        assert reponse.status_code == 302
        self.cuisine.refresh_from_db()
        assert self.cuisine.host == tablette

        reponse = self._enregistrer_la_fiche(
            self.cuisine, printer_type=Printer.MOCK, host=str(tablette.pk)
        )
        assert reponse.status_code == 302
        self.cuisine.refresh_from_db()
        assert self.cuisine.host is None

    def test_l_avertissement_du_papier_disparait_apres_l_enregistrement(self):
        """Averti sur les terminaux et les imprimantes, jusqu'a l'enregistrement.
        / Warned on both lists until the page is saved."""
        self.cuisine.papier_a_verifier = True
        self.cuisine.save()
        lien = self._url_de_la_fiche(self.cuisine)
        listes = ("/admin/laboutik/terminal/", "/admin/laboutik/printer/")
        for liste in listes:
            messages = [str(m) for m in self.navigateur.get(liste).context["messages"]]
            assert any(lien in message for message in messages), (liste, messages)

        assert self._enregistrer_la_fiche(self.cuisine).status_code == 302
        self.cuisine.refresh_from_db()
        assert self.cuisine.papier_a_verifier is False
        for liste in listes:
            messages = [str(m) for m in self.navigateur.get(liste).context["messages"]]
            assert not any("papier" in message for message in messages), messages
