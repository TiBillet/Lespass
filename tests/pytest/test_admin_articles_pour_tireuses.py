"""
tests/pytest/test_admin_articles_pour_tireuses.py
Admin des articles pour tireuses connectées : catégorie, TVA, place dans le menu.
/ Admin of connected-tap items: category, VAT, place in the menu.

LOCALISATION : tests/pytest/test_admin_articles_pour_tireuses.py

CE QUI EST TESTE / WHAT IS TESTED
---------------------------------
1. Menu : la page est dans le module Caisse si la caisse est active, sinon dans
   Tireuses, avec les catégories de produits.
2. Fiche d'un article de tireuse : la catégorie est obligatoire, son compte comptable
   ne l'est pas.
3. Un article enregistré sans TVA prend celle de sa catégorie. Une TVA choisie reste.
4. Fiche d'une catégorie : l'aide de la TVA et le bouton sont sous le champ TVA.

Schema de test dedie. / Dedicated test schema.
"""

import sys

sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from decimal import Decimal  # noqa: E402
from unittest import mock  # noqa: E402

from django.contrib.messages import get_messages  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from Administration.admin import dashboard  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import (  # noqa: E402
    CategorieProduct,
    Configuration,
    Product,
    Tva,
)

LIEN_DES_ARTICLES_DE_TIREUSE = "/admin/BaseBillet/futproduct/"
LIEN_DES_ARTICLES_DE_CAISSE = "/admin/BaseBillet/posproduct/"
LIEN_DES_CATEGORIES = "/admin/BaseBillet/categorieproduct/"


class TestAdminArticlesPourTireuses(FastTenantTestCase):
    """Articles pour tireuses connectées dans l'admin. / Connected-tap items."""

    @classmethod
    def get_test_schema_name(cls):
        return "test_articles_tireuse"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-articles-tireuse.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test articles tireuse"

    def setUp(self):
        connection.set_tenant(self.tenant)
        Configuration.get_solo().save()

        self.tva_de_la_categorie, _cree = Tva.objects.get_or_create(
            tva_rate=Decimal("20.00")
        )
        self.tva_choisie, _cree = Tva.objects.get_or_create(tva_rate=Decimal("5.50"))
        # Pas de compte comptable : un lieu sans comptabilité ne doit pas être bloqué.
        # / No accounting code: a venue without accounting must not be blocked.
        self.categorie = CategorieProduct.objects.create(
            name="Tireuse alcool", tva=self.tva_de_la_categorie
        )

        administrateur, _cree = TibilletUser.objects.get_or_create(
            email="admin-articles-tireuse@tibillet.localhost",
            defaults={
                "username": "admin-articles-tireuse@tibillet.localhost",
                "is_staff": True,
                "is_active": True,
            },
        )
        administrateur.client_admin.add(self.tenant)
        self.navigateur = TenantClient(self.tenant)
        self.navigateur.force_login(administrateur)

    # --- Outils / Helpers ---

    def _liens_des_modules(self, caisse_active):
        """Les liens de chaque module du menu, {slug: [liens]}, tireuses actives.
        / Links of each menu module, taps on."""
        configuration = Configuration.get_solo()
        configuration.module_caisse = caisse_active
        configuration.module_tireuse = True
        liens_par_module = {}
        # En mémoire seulement : rien n'est enregistré.
        # / In memory only: nothing is saved.
        with mock.patch.object(Configuration, "get_solo", return_value=configuration):
            with mock.patch.object(
                dashboard, "lieu_en_moteur_legacy", return_value=False
            ):
                sections = dashboard._construire_sections_modules(
                    RequestFactory().get("/admin/")
                )
        for section in sections:
            # Une section sans identifiant n'est pas un module.
            # / A section without a slug is not a module.
            if "_slug" not in section:
                continue
            liens_par_module[section["_slug"]] = [
                str(page["link"]) for page in section["items"]
            ]
        return liens_par_module

    def _enregistrer(self, adresse, nom, categorie, tva, champs_en_plus):
        """Envoie une fiche article, comme le navigateur.
        / Posts an item page, as the browser does."""
        donnees = {
            "name": nom,
            "categorie_pos": str(categorie.pk) if categorie else "",
            "tva": str(tva.pk) if tva else "",
            "prix_achat": "0",
            "poids": "0",
            "publish": "on",
            "stock_unite": "CL",
            "_save": "Enregistrer",
        }
        for prefixe in ("prices", "caracteristiques_du_fut"):
            donnees[f"{prefixe}-TOTAL_FORMS"] = "0"
            donnees[f"{prefixe}-INITIAL_FORMS"] = "0"
            donnees[f"{prefixe}-MIN_NUM_FORMS"] = "0"
            donnees[f"{prefixe}-MAX_NUM_FORMS"] = "1000"
        donnees.update(champs_en_plus)
        return self.navigateur.post(adresse, donnees)

    def _enregistrer_un_article_de_tireuse(self, nom, categorie, tva=None):
        return self._enregistrer(
            f"{LIEN_DES_ARTICLES_DE_TIREUSE}add/",
            nom,
            categorie,
            tva,
            {"categorie_article": Product.FUT},
        )

    def _enregistrer_un_article_de_caisse(self, nom, categorie, tva=None):
        return self._enregistrer(
            f"{LIEN_DES_ARTICLES_DE_CAISSE}add/",
            nom,
            categorie,
            tva,
            {
                "categorie_article": Product.NONE,
                "methode_caisse": Product.VENTE,
                "stock_unite": "UN",
            },
        )

    # --- Menu ---

    def test_caisse_active_les_articles_de_tireuse_suivent_ceux_de_la_caisse(self):
        """La page est dans Caisse, juste après les articles de caisse, et nulle part
        ailleurs. / In the POS module, right after POS items, and only there."""
        liens = self._liens_des_modules(caisse_active=True)

        position_des_articles = liens["caisse"].index(LIEN_DES_ARTICLES_DE_CAISSE)
        assert liens["caisse"][position_des_articles + 1] == LIEN_DES_ARTICLES_DE_TIREUSE
        assert LIEN_DES_ARTICLES_DE_TIREUSE not in liens["tireuses"]
        assert LIEN_DES_CATEGORIES not in liens["tireuses"]

    def test_caisse_eteinte_articles_et_categories_sont_dans_tireuses(self):
        """Sans la caisse, un lieu garde le chemin vers ses articles et catégories.
        / Without the POS, items and categories are reachable from Taps."""
        liens = self._liens_des_modules(caisse_active=False)

        assert "caisse" not in liens
        assert LIEN_DES_ARTICLES_DE_TIREUSE in liens["tireuses"]
        assert LIEN_DES_CATEGORIES in liens["tireuses"]

    # --- Catégorie ---

    def test_un_article_de_tireuse_sans_categorie_est_refuse(self):
        """La catégorie est obligatoire. / The category is required."""
        reponse = self._enregistrer_un_article_de_tireuse("Sans catégorie", None)

        assert reponse.status_code == 200
        erreurs = reponse.context["adminform"].form.errors
        assert list(erreurs) == ["categorie_pos"], erreurs
        assert not Product.objects.filter(name="Sans catégorie").exists()

    def test_la_fiche_d_un_article_existant_sans_categorie_en_demande_une(self):
        """Un article de tireuse déjà en base sans catégorie : sa fiche s'ouvre, et
        l'enregistrement demande une catégorie.
        / An existing item without category opens, and saving requires one."""
        article = Product.objects.create(
            name="Ancienne blonde", categorie_article=Product.FUT
        )
        adresse = f"{LIEN_DES_ARTICLES_DE_TIREUSE}{article.pk}/change/"
        champs_en_plus = {"categorie_article": Product.FUT}

        assert self.navigateur.get(adresse).status_code == 200

        reponse = self._enregistrer(
            adresse, "Ancienne blonde", None, None, champs_en_plus
        )
        assert reponse.status_code == 200
        erreurs = reponse.context["adminform"].form.errors
        assert list(erreurs) == ["categorie_pos"], erreurs

        reponse = self._enregistrer(
            adresse, "Ancienne blonde", self.categorie, None, champs_en_plus
        )
        assert reponse.status_code == 302, reponse.context["adminform"].form.errors
        article.refresh_from_db()
        assert article.categorie_pos == self.categorie
        assert article.tva == self.tva_de_la_categorie

    def test_un_article_de_caisse_sans_categorie_reste_accepte(self):
        """La catégorie reste facultative en caisse. / Still optional for POS items."""
        reponse = self._enregistrer_un_article_de_caisse("Vente sans catégorie", None)

        assert reponse.status_code == 302, reponse.context["adminform"].form.errors
        article = Product.objects.get(name="Vente sans catégorie")
        assert article.tva is None

    # --- TVA ---

    def test_sans_tva_l_article_de_tireuse_prend_celle_de_la_categorie(self):
        """TVA vide : celle de la catégorie est écrite, et un message le dit.
        / Empty VAT: the category's is written, and a message says so."""
        reponse = self._enregistrer_un_article_de_tireuse("Blonde", self.categorie)

        assert reponse.status_code == 302, reponse.context["adminform"].form.errors
        article = Product.objects.get(name="Blonde")
        assert article.categorie_article == Product.FUT
        assert article.categorie_pos == self.categorie
        assert article.tva == self.tva_de_la_categorie
        textes = [str(message) for message in get_messages(reponse.wsgi_request)]
        assert any("Tireuse alcool" in texte and "20" in texte for texte in textes), textes

    def test_une_categorie_sans_tva_laisse_l_article_sans_tva(self):
        """Ni l'article ni la catégorie n'ont de TVA : rien n'est écrit, aucun message
        de reprise. / No VAT on either side: nothing written, no message."""
        categorie_sans_tva = CategorieProduct.objects.create(name="Tireuse sans TVA")
        reponse = self._enregistrer_un_article_de_tireuse("Eau", categorie_sans_tva)

        assert reponse.status_code == 302, reponse.context["adminform"].form.errors
        assert Product.objects.get(name="Eau").tva is None
        textes = [str(message) for message in get_messages(reponse.wsgi_request)]
        assert not any("reprise de la catégorie" in texte for texte in textes), textes

    def test_une_tva_choisie_sur_l_article_est_gardee(self):
        """La TVA choisie sur l'article passe avant celle de la catégorie.
        / The item's own VAT wins over the category's."""
        self._enregistrer_un_article_de_tireuse(
            "Limonade", self.categorie, tva=self.tva_choisie
        )

        assert Product.objects.get(name="Limonade").tva == self.tva_choisie

    def test_sans_tva_l_article_de_caisse_prend_celle_de_la_categorie(self):
        """Même règle pour un article de caisse. / Same rule for a POS item."""
        reponse = self._enregistrer_un_article_de_caisse("Pinte", self.categorie)

        assert reponse.status_code == 302, reponse.context["adminform"].form.errors
        assert Product.objects.get(name="Pinte").tva == self.tva_de_la_categorie

    # --- Fiche de la catégorie ---

    def test_la_fiche_de_la_categorie_explique_la_tva_et_porte_le_bouton(self):
        """Le bouton est dans le formulaire, après le champ TVA.
        / The button sits in the form, after the VAT field."""
        reponse = self.navigateur.get(f"{LIEN_DES_CATEGORIES}{self.categorie.pk}/change/")

        contenu = reponse.content.decode()
        assert reponse.status_code == 200
        assert contenu.count('data-testid="categorie-synchroniser-tva"') == 1
        position_du_champ = contenu.index('name="tva"')
        position_du_bouton = contenu.index('data-testid="categorie-synchroniser-tva"')
        position_du_champ_suivant = contenu.index('name="cashless"')
        assert position_du_champ < position_du_bouton < position_du_champ_suivant
        assert "ne change pas les articles déjà créés" in contenu

    def test_la_page_d_ajout_d_une_categorie_s_affiche_sans_bouton(self):
        """Une catégorie pas encore créée n'a pas d'article : pas de bouton.
        / A new category has no items: no button."""
        reponse = self.navigateur.get(f"{LIEN_DES_CATEGORIES}add/")

        assert reponse.status_code == 200
        assert 'data-testid="categorie-synchroniser-tva"' not in reponse.content.decode()
