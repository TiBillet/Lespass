"""
tests/pytest/test_lignes_des_la_commande.py — Les lignes d'une table sont ecrites a la commande.
/ A table's sale lines are written when ordered.

LOCALISATION : tests/pytest/test_lignes_des_la_commande.py

CE QUI EST COUVERT / WHAT IS COVERED :
- « Ajouter et envoyer » ecrit les LigneArticle de la commande dans la vente EN_ATTENTE
  de l'addition (uuid_transaction = uuid de la commande) et sort le stock.
- Le paiement de la table n'ecrit pas ces lignes une 2e fois : seulement celles du
  panier en cours.
- Une table se paie en especes, CB ou cheque : cashless et OFFRIR sont refuses.
- La cloture avec une table non encaissee : alerte, puis cloture forcee.

Lancement / Run:
    poetry run pytest tests/pytest/test_lignes_des_la_commande.py -v
"""

import sys

sys.path.insert(0, "/DjangoFiles")

import django

django.setup()

import uuid as uuid_module
from decimal import Decimal

from django.db import connection
from django_tenants.test.cases import FastTenantTestCase
from django_tenants.test.client import TenantClient

from AuthBillet.models import TibilletUser
from BaseBillet.models import (
    CategorieProduct,
    Configuration,
    LigneArticle,
    Price,
    Product,
)
from BaseBillet.models_vente import Reglement, Vente
from comptabilite.models import ClotureCaisse
from inventaire.models import Stock
from laboutik.models import CommandeSauvegarde, PointDeVente, Table
from laboutik.services_table import vente_de_l_addition_de_la_table


class TestLignesDesLaCommande(FastTenantTestCase):
    """
    Une addition de table dont la facture se construit a chaque envoi.
    / A table bill whose invoice builds up with each send.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_lignes_des_la_commande"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-lignes-des-la-commande.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """Champ requis sur Client. / Required field on Client."""
        tenant.name = "Test Lignes Des La Commande"

    def setUp(self):
        """Un burger a 14 € (stock 10), un cafe a 2 €, une salle, un comptoir, Table 9.
        / A 14 € burger (stock 10), a 2 € coffee, a room, a counter, Table 9."""
        connection.set_tenant(self.tenant)

        configuration = Configuration.get_solo()
        configuration.module_caisse = True
        configuration.save()

        self.categorie = CategorieProduct.objects.create(name="Carte test lignes")
        self.burger = Product.objects.create(
            name="Burger test lignes",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_du_burger = Price.objects.create(
            product=self.burger, name="Assiette", prix=Decimal("14.00"), publish=True
        )
        self.cafe = Product.objects.create(
            name="Cafe test lignes",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_du_cafe = Price.objects.create(
            product=self.cafe, name="Tasse", prix=Decimal("2.00"), publish=True
        )
        self.stock_du_burger = Stock.objects.create(
            product=self.burger, quantite=10, autoriser_vente_hors_stock=False
        )

        self.salle = PointDeVente.objects.create(
            name="Salle test lignes",
            comportement=PointDeVente.DIRECT,
            service_direct=False,
            accepte_commandes=True,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.salle.products.add(self.burger, self.cafe)
        self.comptoir = PointDeVente.objects.create(
            name="Comptoir test lignes",
            comportement=PointDeVente.DIRECT,
            service_direct=True,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.comptoir.products.add(self.burger, self.cafe)
        self.table = Table.objects.create(name="Table 9 test lignes")

        self.caissier, _caissier_cree = TibilletUser.objects.get_or_create(
            email="caissier-lignes@tibillet.localhost",
            defaults={
                "username": "caissier-lignes@tibillet.localhost",
                "is_staff": True,
                "is_active": True,
            },
        )
        self.caissier.client_admin.add(self.tenant)
        self.client_http = TenantClient(self.tenant)
        self.client_http.force_login(self.caissier)

    # ------------------------------------------------------------------ #
    #  Outils / Helpers
    # ------------------------------------------------------------------ #

    def _formulaire(self, articles, avec_table=True):
        """Les champs de #addition-form. articles = [(produit, prix, quantite)].
        / The #addition-form fields."""
        donnees = {
            "uuid_pv": str(self.salle.uuid if avec_table else self.comptoir.uuid),
            "id_table": str(self.table.uuid) if avec_table else "",
            "tag_id_cm": "",
            "type_app": "unknown",
        }
        for produit, prix, quantite in articles:
            donnees[f"repid-{produit.uuid}--{prix.uuid}"] = str(quantite)
        return donnees

    def _ajouter_a_la_table(self, articles):
        """« Ajouter et envoyer ». / Add-to-table POST."""
        reponse = self.client_http.post(
            "/laboutik/commande/ajouter_a_la_table/", data=self._formulaire(articles)
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    def _payer_la_table(self, moyen, panier, total_attendu):
        """payer() avec la table, un moyen et un panier en cours.
        / payer() with the table, a method and a current cart."""
        donnees = self._formulaire(panier)
        donnees["moyen_paiement"] = moyen
        donnees["total"] = ""
        donnees["given_sum"] = ""
        donnees["total_attendu_addition"] = str(total_attendu)
        donnees["cle_idempotence_paiement"] = str(uuid_module.uuid4())
        return self.client_http.post("/laboutik/paiement/payer/", data=donnees)

    def _vendre_au_comptoir(self):
        """Une vente reglee au comptoir : sans elle, la cloture n'a rien a clore.
        / A settled counter sale: without it, the closure has nothing to close."""
        donnees = self._formulaire(
            [(self.cafe, self.prix_du_cafe, 1)], avec_table=False
        )
        donnees["moyen_paiement"] = "espece"
        donnees["given_sum"] = ""
        reponse = self.client_http.post("/laboutik/paiement/payer/", data=donnees)
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    def _cloturer(self, forcer=False):
        donnees = {"uuid_pv": str(self.salle.uuid)}
        if forcer:
            donnees["forcer"] = "1"
        return self.client_http.post("/laboutik/caisse/cloturer/", data=donnees)

    # ------------------------------------------------------------------ #
    #  « Ajouter et envoyer » / "Add and send"
    # ------------------------------------------------------------------ #

    def test_ajouter_a_la_table_ecrit_les_lignes_dans_la_vente(self):
        """2 burgers et 1 cafe : 2 lignes dans la vente en attente, avec l'uuid de
        la commande. / 2 burgers and 1 coffee: 2 lines on the pending sale."""
        self._ajouter_a_la_table(
            [(self.burger, self.prix_du_burger, 2), (self.cafe, self.prix_du_cafe, 1)]
        )

        commande = CommandeSauvegarde.objects.get(table=self.table)
        self.assertEqual(commande.vente.statut, Vente.Statut.EN_ATTENTE)
        lignes = LigneArticle.objects.filter(vente=commande.vente)
        self.assertEqual(lignes.count(), 2)
        for ligne in lignes:
            self.assertEqual(ligne.uuid_transaction, commande.uuid)
        total_des_lignes = 0
        for ligne in lignes:
            total_des_lignes += ligne.total_catalogue
        self.assertEqual(total_des_lignes, 3000)

    def test_ajouter_a_la_table_sort_le_stock(self):
        """2 burgers envoyes : le stock passe de 10 a 8 tout de suite.
        / 2 burgers sent: stock goes from 10 to 8 right away."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])

        self.stock_du_burger.refresh_from_db()
        self.assertEqual(self.stock_du_burger.quantite, 8)

    # ------------------------------------------------------------------ #
    #  Paiement / Payment
    # ------------------------------------------------------------------ #

    def test_payer_la_table_n_ecrit_pas_de_ligne_en_double(self):
        """2 burgers en table, puis paiement en CB avec 1 cafe en cours : la vente a
        2 lignes (burgers + cafe), ses reglements valent ses lignes, le stock du burger
        n'a baisse qu'une fois.
        / Paying the table writes only the current cart's line; no duplicate."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        vente = vente_de_l_addition_de_la_table(self.table)

        reponse = self._payer_la_table(
            "carte_bancaire", [(self.cafe, self.prix_du_cafe, 1)], 3000
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(LigneArticle.objects.filter(vente=vente).count(), 2)
        somme_des_lignes = 0
        for ligne in LigneArticle.objects.filter(vente=vente):
            somme_des_lignes += ligne.total_catalogue
        somme_des_reglements = 0
        for reglement in Reglement.objects.filter(vente=vente):
            somme_des_reglements += reglement.montant
        self.assertEqual(somme_des_lignes, 3000)
        self.assertEqual(somme_des_reglements, 3000)
        self.stock_du_burger.refresh_from_db()
        self.assertEqual(self.stock_du_burger.quantite, 8)

    def test_une_table_ne_se_paie_pas_en_cashless(self):
        """Un POST force en cashless est refuse, sans rien ecrire.
        / A forced cashless POST is refused, nothing written."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        reponse = self._payer_la_table("nfc", [], 1400)

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("espèces, CB ou chèque", reponse.content.decode())
        self.assertFalse(Reglement.objects.exists())

    def test_une_table_ne_s_offre_pas(self):
        """OFFRIR (gift) est refuse sur une addition non gratuite.
        / GIFT is refused on a non-free bill."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        reponse = self._payer_la_table("gift", [], 1400)

        self.assertEqual(reponse.status_code, 400)
        vente = vente_de_l_addition_de_la_table(self.table)
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)

    def test_l_ecran_des_moyens_d_une_table_n_a_pas_de_cashless(self):
        """La tuile cashless n'est pas proposee pour une table.
        / The cashless tile is not offered for a table."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        reponse = self.client_http.post(
            "/laboutik/paiement/moyens_paiement/", data=self._formulaire([])
        )

        html = reponse.content.decode()
        self.assertNotIn('data-testid="paiement-btn-cashless"', html)
        self.assertNotIn('data-testid="paiement-btn-offrir"', html)
        self.assertIn('data-testid="paiement-btn-cb"', html)

    # ------------------------------------------------------------------ #
    #  Cloture / Closure
    # ------------------------------------------------------------------ #

    def test_cloture_avec_une_table_ouverte_affiche_l_alerte(self):
        """Une table non encaissee : l'alerte s'affiche, rien n'est cloture.
        / An unpaid table: the alert shows, nothing is closed."""
        self._vendre_au_comptoir()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer()

        self.assertEqual(reponse.status_code, 200)
        self.assertIn('data-testid="cloture-tables-ouvertes"', reponse.content.decode())
        self.assertEqual(reponse["HX-Retarget"], "#messages")
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant)
        vente = vente_de_l_addition_de_la_table(self.table)
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)

    def test_cloture_forcee_abandonne_l_addition(self):
        """« Tout clôturer quand même » : vente annulee, table libre, Z fait.
        / Forced closure: sale cancelled, table free, closure done."""
        self._vendre_au_comptoir()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = vente_de_l_addition_de_la_table(self.table)
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer=True)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.ANNULEE)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)
        commande = CommandeSauvegarde.objects.get(table=self.table)
        self.assertEqual(commande.statut, CommandeSauvegarde.CANCEL)
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant + 1)

    def test_cloture_forcee_refusee_pendant_un_partage(self):
        """Une part deja payee : meme forcee, la cloture est refusee.
        / A part already paid: even forced, the closure is refused."""
        self._vendre_au_comptoir()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        self.client_http.post(
            "/laboutik/partage/payer_une_part/",
            data={
                "uuid_pv": str(self.salle.uuid),
                "id_table": str(self.table.uuid),
                "tag_id_cm": "",
                "reste_annonce_centimes": "2800",
                "cle_idempotence_paiement": str(uuid_module.uuid4()),
                "facon": "montant",
                "moyen": "espece",
                "montant_centimes": "1000",
            },
        )

        reponse = self._cloturer(forcer=True)

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("en cours de partage", reponse.content.decode())
        vente = vente_de_l_addition_de_la_table(self.table)
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
