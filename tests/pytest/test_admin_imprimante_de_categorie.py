"""
tests/pytest/test_admin_imprimante_de_categorie.py
Admin d'une categorie de caisse : imprimantes de preparation par point de vente.
/ POS category admin: preparation printers per point of sale.

LOCALISATION : tests/pytest/test_admin_imprimante_de_categorie.py

CE QUI EST TESTE / WHAT IS TESTED
---------------------------------
La fiche d'une categorie montre l'inline « Imprimantes de préparation ». Une ligne
= un point de vente + une imprimante (laboutik.ImprimanteDeCategorie). On peut en
enregistrer une par point de vente, et pas deux pour le meme point de vente.

Schema de test dedie. / Dedicated test schema.

Lancement / Run:
    poetry run pytest tests/pytest/test_admin_imprimante_de_categorie.py -v
"""

import sys

# Le code Django vit dans /DjangoFiles. / Django code lives in /DjangoFiles.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import CategorieProduct, Configuration  # noqa: E402
from laboutik.models import ImprimanteDeCategorie, PointDeVente, Printer  # noqa: E402

# Le prefixe du formset de l'inline : le related_name de ImprimanteDeCategorie.categorie.
# / The inline formset prefix: the related_name of ImprimanteDeCategorie.categorie.
PREFIXE_DE_L_INLINE = "imprimantes_par_point_de_vente"


class TestAdminImprimanteDeCategorie(FastTenantTestCase):
    """Inline « Imprimantes de préparation » de la fiche d'une categorie.
    / "Preparation printers" inline of a category page."""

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

    def _url_de_la_fiche(self):
        return f"/admin/BaseBillet/categorieproduct/{self.categorie_plats.pk}/change/"

    def _donnees_de_la_fiche(self, lignes_d_imprimante):
        """
        Le POST de la fiche categorie, avec les lignes de l'inline.
        / The category page POST, with the inline rows.

        :param lignes_d_imprimante: liste de (point_de_vente, imprimante)
        """
        donnees = {
            "name": self.categorie_plats.name,
            "poid_liste": "0",
            "couleur_fond": "",
            "icon": "",
            "tva": "",
            "compte_comptable": "",
            f"{PREFIXE_DE_L_INLINE}-TOTAL_FORMS": str(len(lignes_d_imprimante)),
            f"{PREFIXE_DE_L_INLINE}-INITIAL_FORMS": "0",
            f"{PREFIXE_DE_L_INLINE}-MIN_NUM_FORMS": "0",
            f"{PREFIXE_DE_L_INLINE}-MAX_NUM_FORMS": "1000",
        }
        numero_de_ligne = 0
        for point_de_vente, imprimante in lignes_d_imprimante:
            prefixe_de_la_ligne = f"{PREFIXE_DE_L_INLINE}-{numero_de_ligne}"
            donnees[f"{prefixe_de_la_ligne}-point_de_vente"] = str(point_de_vente.pk)
            donnees[f"{prefixe_de_la_ligne}-printer"] = str(imprimante.pk)
            donnees[f"{prefixe_de_la_ligne}-categorie"] = str(self.categorie_plats.pk)
            numero_de_ligne += 1
        return donnees

    def test_la_fiche_de_la_categorie_montre_l_inline_des_imprimantes(self):
        """La fiche affiche le formset des imprimantes de preparation.
        / The page shows the preparation printers formset."""
        reponse = self.navigateur.get(self._url_de_la_fiche())

        contenu = reponse.content.decode()
        assert reponse.status_code == 200, contenu[:400]
        assert f'name="{PREFIXE_DE_L_INLINE}-TOTAL_FORMS"' in contenu

    def test_les_listes_de_l_inline_ont_une_recherche_sans_appel_serveur(self):
        """
        Point de vente et imprimante : widget Select2 (recherche dans le navigateur).
        Toutes les options sont deja dans la page ; l'inline n'appelle pas /admin/autocomplete/.
        / Select2 widgets with every option in the page, no autocomplete endpoint.
        """
        reponse = self.navigateur.get(self._url_de_la_fiche())

        contenu = reponse.content.decode()
        assert reponse.status_code == 200, contenu[:400]
        assert contenu.count("unfold-admin-autocomplete") >= 2
        # Le champ « compte comptable » de la categorie garde son autocompletion
        # serveur : on ne regarde que les champs de l'inline.
        # / Only the inline fields must not use the server autocomplete.
        assert 'data-model-name="imprimantedecategorie"' not in contenu
        for objet_propose in (
            self.salle,
            self.terrasse,
            self.cuisine,
            self.cuisine_terrasse,
        ):
            assert f'value="{objet_propose.pk}"' in contenu

    def test_une_imprimante_par_point_de_vente_est_enregistree(self):
        """Salle → cuisine, terrasse → cuisine terrasse : deux lignes en base.
        / Room → kitchen, terrace → terrace kitchen: two rows saved."""
        reponse = self.navigateur.post(
            self._url_de_la_fiche(),
            self._donnees_de_la_fiche(
                [(self.salle, self.cuisine), (self.terrasse, self.cuisine_terrasse)]
            ),
        )

        assert reponse.status_code == 302, reponse.content.decode()[:2000]
        imprimante_par_point_de_vente = {}
        for ligne in ImprimanteDeCategorie.objects.filter(
            categorie=self.categorie_plats
        ):
            imprimante_par_point_de_vente[ligne.point_de_vente_id] = ligne.printer_id
        assert imprimante_par_point_de_vente == {
            self.salle.pk: self.cuisine.pk,
            self.terrasse.pk: self.cuisine_terrasse.pk,
        }

    def test_deux_imprimantes_pour_le_meme_point_de_vente_sont_refusees(self):
        """Deux lignes pour la salle : le formulaire est refuse, rien n'est ecrit.
        / Two rows for the same point of sale: refused, nothing saved."""
        reponse = self.navigateur.post(
            self._url_de_la_fiche(),
            self._donnees_de_la_fiche(
                [(self.salle, self.cuisine), (self.salle, self.cuisine_terrasse)]
            ),
        )

        assert reponse.status_code == 200
        assert not ImprimanteDeCategorie.objects.filter(
            categorie=self.categorie_plats
        ).exists()
