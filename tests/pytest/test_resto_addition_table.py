"""
tests/pytest/test_resto_addition_table.py — Addition d'une table du mode restaurant.
/ Restaurant mode table bill.

LOCALISATION : tests/pytest/test_resto_addition_table.py

CE QUI EST COUVERT / WHAT IS COVERED :
- « Ajouter a la table » (CommandeViewSet.ajouter_a_la_table) : une Vente EN_ATTENTE
  par table, des lignes O par envoi (un uuid d'envoi), table OCCUPEE. Rien n'est
  ecrit pour un article
  refuse (retour de consigne).
- Paiement d'une table (payer avec id_table) : l'addition + le panier en cours sont
  encaisses dans la vente de l'addition. Lignes V, table LIBRE.
- Ecran d'une table choisie : ecran restaurant, bandeau, bouton « Ajouter a la table ».
- Touches du bas : seulement les moyens acceptes par le point de vente, dans
  l'ordre des tuiles de paiement. Vider, « Ajouter a la table » et « Envoi prepa »
  sont des touches ; le ticket n'a plus de boutons en mode restaurant.
- « Envoi prepa » (CommandeViewSet.envoyer_en_preparation) : le panier est envoye,
  un ticket par envoi (les lignes qui partagent un uuid_transaction). Panier vide :
  rien a envoyer. Une ligne n'existe que si elle a ete envoyee : il n'y a pas
  d'article « a envoyer ».
- Stock : il est reserve par les lignes O de l'addition, une addition reste
  encaissable.
- Un panier a preparer, paye avec la table sans etre envoye, est refuse. Une
  categorie sans imprimante ne bloque pas.
- Prix fige a la commande, total annonce compare au total recalcule.
- Table a 0 €, suppression d'une table (temporaire seulement), reimpression, concurrence, alerte d'impression.
- Imprimante par categorie ET par point de vente (ImprimanteDeCategorie) : chaque
  envoi imprime selon le point de vente qui l'a saisi.

Lancement / Run:
    poetry run pytest tests/pytest/test_resto_addition_table.py -v
"""

import sys

sys.path.insert(0, "/DjangoFiles")

import django

django.setup()

import uuid as uuid_module
from decimal import Decimal
from unittest import mock

from django.db import connection
from django_tenants.test.cases import FastTenantTestCase
from django_tenants.test.client import TenantClient

from AuthBillet.models import TibilletUser
from fabriques_responsable_caisse import ouvrir_la_caisse_pour_ce_compte  # noqa: E402
from BaseBillet.models import (
    CategorieProduct,
    Configuration,
    LigneArticle,
    PaymentMethod,
    Price,
    Product,
)
from BaseBillet.models_vente import Reglement, Vente
from BaseBillet.services_vente import ajouter_reglement
from inventaire.models import Stock
from laboutik.models import (
    EnvoiEnPreparation,
    ImprimanteDeCategorie,
    PointDeVente,
    Printer,
    Table,
)
from laboutik.printing.base import identifiant_de_l_ecran  # noqa: E402
from laboutik.printing.tasks import imprimer_commande
from laboutik.services_table import (
    AdditionDejaReglee,
    AdditionModifiee,
    articles_panier_de_l_addition,
    cloturer_l_addition,
    noms_des_imprimantes_desactivees,
    reprendre_la_vente_de_l_addition,
    resume_de_l_addition,
    vente_de_l_addition_de_la_table,
)


class TestRestoAdditionTable(FastTenantTestCase):
    """
    L'addition d'une table : envois, paiement, ecran.
    / A table bill: sends, payment, screen.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_resto_addition_table"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-resto-addition-table.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """Champ requis sur Client. / Required field on Client."""
        tenant.name = "Test Resto Addition Table"

    def setUp(self):
        """Un burger a 14 €, un cafe a 2 €, une salle sans service direct, Table 4.
        / A 14 € burger, a 2 € coffee, a table-service room, Table 4."""
        connection.set_tenant(self.tenant)

        configuration = Configuration.get_solo()
        configuration.module_caisse = True
        configuration.save()

        self.categorie = CategorieProduct.objects.create(name="Carte test addition")
        self.burger = Product.objects.create(
            name="Burger test addition",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_du_burger = Price.objects.create(
            product=self.burger, name="Assiette", prix=Decimal("14.00"), publish=True
        )
        self.cafe = Product.objects.create(
            name="Cafe test addition",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_du_cafe = Price.objects.create(
            product=self.cafe, name="Tasse", prix=Decimal("2.00"), publish=True
        )
        self.consigne = Product.objects.create(
            name="Retour gobelet test addition",
            methode_caisse=Product.RETOUR_CONSIGNE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_de_la_consigne = Price.objects.create(
            product=self.consigne, name="Gobelet", prix=Decimal("-1.00"), publish=True
        )

        self.point_de_vente = PointDeVente.objects.create(
            name="Salle test addition",
            comportement=PointDeVente.RESTAURANT,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.point_de_vente.products.add(self.burger, self.cafe, self.consigne)

        self.table = Table.objects.create(name="Table 4 test addition")

        self.caissier, _cree = TibilletUser.objects.get_or_create(
            email="caissier-resto-addition@tibillet.localhost",
            defaults={
                "username": "caissier-resto-addition@tibillet.localhost",
                "is_staff": True,
                "is_active": True,
            },
        )
        self.caissier.client_admin.add(self.tenant)
        self.client_http = TenantClient(self.tenant)
        self.client_http.force_login(self.caissier)
        # Ouvre la caisse avec ce compte comme responsable (session du client).
        # A appeler APRES la creation des points de vente du test.
        # / Opens the register with this account as manager (client session).
        ouvrir_la_caisse_pour_ce_compte(self.client_http, self.caissier)

    # ------------------------------------------------------------------ #
    #  Outils / Helpers
    # ------------------------------------------------------------------ #

    def _formulaire_d_addition(self, articles):
        """Les champs de #addition-form. articles = [(produit, prix, quantite)].
        / The #addition-form fields."""
        donnees = {
            "uuid_pv": str(self.point_de_vente.uuid),
            "id_table": str(self.table.uuid),
            "type_app": "unknown",
        }
        for produit, prix, quantite in articles:
            donnees[f"repid-{produit.uuid}--{prix.uuid}"] = str(quantite)
        return donnees

    def _ajouter_a_la_table(self, articles):
        """POST du bouton « Ajouter a la table ». / POST of the add-to-table button."""
        return self.client_http.post(
            "/laboutik/commande/ajouter_a_la_table/",
            data=self._formulaire_d_addition(articles),
        )

    def _brancher_la_cuisine(self):
        """Depuis la salle, la categorie du burger et du cafe imprime en cuisine.
        / From the room, the burger and coffee category prints in the kitchen."""
        self.imprimante = Printer.objects.create(
            name="Cuisine test addition", printer_type=Printer.MOCK, active=True
        )
        ImprimanteDeCategorie.objects.create(
            categorie=self.categorie,
            point_de_vente=self.point_de_vente,
            printer=self.imprimante,
        )

    def _creer_la_terrasse(self):
        """Un 2e point de vente, qui vend aussi le burger et le cafe.
        / A 2nd point of sale, also selling the burger and the coffee."""
        terrasse = PointDeVente.objects.create(
            name="Terrasse test addition",
            comportement=PointDeVente.RESTAURANT,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        terrasse.products.add(self.burger, self.cafe)
        # Rouvre la caisse : le responsable n'a acces qu'aux points de vente qui
        # existaient a l'ouverture. La terrasse est creee apres.
        # / Reopen the register: the manager only gets the POS that existed then.
        ouvrir_la_caisse_pour_ce_compte(self.client_http, self.caissier)
        return terrasse

    def _creer_une_boisson(self):
        """Une biere a 5 €, dans une categorie sans imprimante.
        / A 5 € beer, in a category without a printer."""
        categorie_du_bar = CategorieProduct.objects.create(name="Bar test addition")
        biere = Product.objects.create(
            name="Biere test addition",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=categorie_du_bar,
            publish=True,
        )
        prix_de_la_biere = Price.objects.create(
            product=biere, name="Pinte", prix=Decimal("5.00"), publish=True
        )
        self.point_de_vente.products.add(biere)
        return biere, prix_de_la_biere

    def _total_annonce(self):
        """Le total pose par moyens_paiement dans le formulaire.
        / The total put in the form by moyens_paiement."""
        return str(resume_de_l_addition(self.table)["total_centimes"])

    def _ajouter_sans_imprimer(self, articles):
        """« Ajouter a la table », la tache d'impression simulee.
        / "Add to table", the print task faked."""
        with mock.patch("laboutik.views.imprimer_commande"):
            reponse = self._ajouter_a_la_table(articles)
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])

    def _payer_en_especes(self, articles, somme_donnee_en_centimes):
        """POST payer() en especes, avec la table. / POST payer() in cash, with the table."""
        donnees = self._formulaire_d_addition(articles)
        donnees["moyen_paiement"] = "espece"
        donnees["total_attendu_addition"] = self._total_de_la_table_et_du_panier(articles)
        # Panier vide : le vrai #addition-form poste un total VIDE (addition.js ne
        # le remplit qu'au premier article). Le serveur ne le lit jamais.
        # / Empty cart: the real form posts an EMPTY total. The server never reads it.
        donnees["total"] = ""
        donnees["given_sum"] = str(somme_donnee_en_centimes)
        return self.client_http.post("/laboutik/paiement/payer/", data=donnees)

    def _total_de_la_table_et_du_panier(self, articles):
        """Le total annonce au caissier : addition + panier.
        / The total shown to the cashier: bill + cart."""
        total_du_panier = 0
        for _produit, prix, quantite in articles:
            total_du_panier += int(prix.prix * 100) * quantite
        return str(int(self._total_annonce()) + total_du_panier)

    def _ecran_de_la_table(self):
        """GET de l'ecran de la table choisie. / GET of the chosen table screen."""
        return self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {
                "uuid_pv": str(self.point_de_vente.uuid),
                "id_table": str(self.table.uuid),
            },
        )

    # ------------------------------------------------------------------ #
    #  Ajouter a la table / Add to table
    # ------------------------------------------------------------------ #

    def test_le_premier_envoi_ouvre_une_vente_en_attente(self):
        """
        1er envoi : une Vente EN_ATTENTE qui porte la table, et la ligne de l'envoi
        dans la vente (au statut O, avec l'uuid de l'envoi). La table passe Occupee.
        La reponse met a jour le bandeau.
        / First send: a pending sale holding the table and the send's line.
        """
        reponse = self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])

        self.assertEqual(reponse.status_code, 200)
        vente = Vente.objects.get(table=self.table)
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
        self.assertIsNone(vente.numero)
        ligne_de_l_envoi = LigneArticle.objects.get(vente=vente)
        self.assertIsNotNone(ligne_de_l_envoi.uuid_transaction)
        self.assertEqual(ligne_de_l_envoi.status, LigneArticle.CREATED)
        self.assertEqual(ligne_de_l_envoi.total_catalogue, 2800)
        self.assertEqual(ligne_de_l_envoi.qty, 2)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.OCCUPEE)

        html = reponse.content.decode()
        self.assertIn('id="addition-table"', html)
        self.assertIn('hx-swap-oob="true"', html)
        self.assertIn("28,00", html)

    def test_un_deuxieme_envoi_garde_la_meme_vente(self):
        """
        2e envoi : de nouvelles lignes, avec un 2e uuid d'envoi, dans la MEME vente.
        / Second send: new lines, a second send uuid, on the SAME sale.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        self._ajouter_a_la_table([(self.cafe, self.prix_du_cafe, 2)])

        vente = Vente.objects.get(table=self.table)
        lignes = LigneArticle.objects.filter(vente=vente)
        self.assertEqual(lignes.count(), 2)
        self.assertEqual(len({ligne.uuid_transaction for ligne in lignes}), 2)
        self.assertEqual(
            Vente.objects.filter(statut=Vente.Statut.EN_ATTENTE).count(), 1
        )

    def test_un_retour_de_consigne_est_refuse_sans_rien_ecrire(self):
        """
        Un article qui se regle au comptoir bloque tout l'envoi : 400, rien en base.
        / A counter-only article blocks the whole send: 400, nothing written.
        """
        reponse = self._ajouter_a_la_table(
            [
                (self.burger, self.prix_du_burger, 1),
                (self.consigne, self.prix_de_la_consigne, 1),
            ]
        )

        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(Vente.objects.exists())
        self.assertFalse(LigneArticle.objects.exists())
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)

    def test_un_panier_vide_est_refuse(self):
        """Panier vide : 400, rien en base. / Empty cart: 400, nothing written."""
        reponse = self._ajouter_a_la_table([])

        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(Vente.objects.exists())

    # ------------------------------------------------------------------ #
    #  Paiement de la table / Paying the table
    # ------------------------------------------------------------------ #

    def test_payer_la_table_encaisse_la_vente_de_l_addition(self):
        """
        Panier vide + table qui doit 28 € : les especes encaissent l'addition dans
        SA vente. Vente REGLEE numerotee, lignes validees, table Libre.
        / Empty cart + table owing 28 €: cash settles the bill's own sale.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        vente_de_l_addition = vente_de_l_addition_de_la_table(self.table)

        reponse = self._payer_en_especes([], somme_donnee_en_centimes=2800)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente_de_l_addition.refresh_from_db()
        self.assertEqual(vente_de_l_addition.statut, Vente.Statut.REGLEE)
        self.assertIsNotNone(vente_de_l_addition.numero)
        self.assertEqual(vente_de_l_addition.total_ttc, 2800)
        self.assertEqual(Vente.objects.count(), 1)
        self.assertEqual(
            LigneArticle.objects.get(vente=vente_de_l_addition).status,
            LigneArticle.VALID,
        )
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)
        # OK de l'ecran de succes : retour a la grille des tables (sans id_table).
        # / Success OK: back to the table grid.
        html = reponse.content.decode()
        self.assertIn(
            f"window.location = '/laboutik/caisse/point_de_vente/?uuid_pv={self.point_de_vente.uuid}",
            html,
        )

    def test_payer_la_table_encaisse_aussi_le_panier_en_cours(self):
        """
        Addition de 14 € + panier de 4 € : 18 € encaisses dans la vente de
        l'addition. Le paiement y ecrit les lignes du panier ; toutes passent en V.
        / 14 € bill + 4 € cart: 18 € in the bill's sale; the cart's lines join it.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente_de_l_addition = vente_de_l_addition_de_la_table(self.table)

        reponse = self._payer_en_especes(
            [(self.cafe, self.prix_du_cafe, 2)], somme_donnee_en_centimes=1800
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente_de_l_addition.refresh_from_db()
        self.assertEqual(vente_de_l_addition.statut, Vente.Statut.REGLEE)
        self.assertEqual(vente_de_l_addition.total_ttc, 1800)
        lignes = LigneArticle.objects.filter(vente=vente_de_l_addition)
        self.assertEqual(lignes.count(), 2)
        for ligne in lignes:
            self.assertEqual(ligne.status, LigneArticle.VALID)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)

    def test_les_moyens_de_paiement_affichent_le_total_de_l_addition(self):
        """
        Avec la table, moyens_paiement calcule sur addition + panier (14 + 2 €).
        / With the table, moyens_paiement totals bill + cart.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        donnees = self._formulaire_d_addition([(self.cafe, self.prix_du_cafe, 1)])
        reponse = self.client_http.post(
            "/laboutik/paiement/moyens_paiement/", data=donnees
        )

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.context["total"], 16.0)

    # ------------------------------------------------------------------ #
    #  Ecran de la table / Table screen
    # ------------------------------------------------------------------ #

    def test_l_ecran_de_la_table_garde_l_ecran_restaurant(self):
        """
        Table choisie : ecran restaurant, categories a gauche dans main comme le
        service direct, sans zones du bas ni grille. Bandeau de la table et bouton
        « Ajouter a la table ».
        / Chosen table: restaurant screen, no grid, banner and add-to-table button.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        reponse = self._ecran_de_la_table()
        html = reponse.content.decode()

        self.assertEqual(reponse.status_code, 200)
        self.assertTemplateUsed(reponse, "laboutik/views/common_user_interface.html")
        # Le CSS du mode restaurant prouve que c'est l'ecran restaurant.
        # / The restaurant CSS proves this is the restaurant screen.
        self.assertIn("css/restaurant_interface.css", reponse.content.decode())
        self.assertIn('data-testid="caisse-pv-interface"', html)
        self.assertIn('id="categories"', html)
        self.assertNotIn('id="win-bottom-left"', html)
        self.assertNotIn('id="win-bottom-right"', html)
        self.assertNotIn('data-testid="resto-tables-screen"', html)
        self.assertIn('data-testid="resto-addition-table"', html)
        self.assertIn('data-testid="resto-addition-table-envoye"', html)
        self.assertIn('data-addition-articles="1"', html)
        self.assertIn('data-testid="addition-ajouter-a-la-table"', html)
        self.assertNotIn('data-testid="addition-valider"', html)

    def test_une_table_inconnue_ramene_a_la_grille(self):
        """
        id_table inconnu : la grille des tables s'affiche, pas de bandeau.
        / Unknown id_table: the table grid shows, no banner.
        """
        reponse = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {
                "uuid_pv": str(self.point_de_vente.uuid),
                "id_table": "00000000-0000-0000-0000-000000000000",
            },
        )
        html = reponse.content.decode()

        self.assertEqual(reponse.status_code, 200)
        self.assertIn('data-testid="resto-tables-screen"', html)
        self.assertNotIn('data-testid="resto-addition-table"', html)
        # L'en-tete de la grille compte les tables par statut (plus de legende)
        # / The grid header counts tables per status (no legend any more)
        self.assertIn('data-testid="resto-tables-compte"', html)
        self.assertIn('data-testid="resto-table-add"', html)

    def test_les_touches_du_bas_sont_cachees(self):
        """
        Touches de paiement, Check carte, CB / Especes et Table : cachees.
        / Payment keys, card check, currency swap and Table keys are hidden.
        """
        html = self._ecran_de_la_table().content.decode()

        for touche_cachee in [
            "resto-touche-cashless",
            "resto-touche-especes",
            "resto-touche-cb",
            "resto-touche-cheque",
            "resto-touche-partager",
            "resto-touche-offrir",
            "resto-action-check-carte",
            "resto-action-echange",
            "resto-action-table",
        ]:
            self.assertNotIn(f'data-testid="{touche_cachee}"', html, touche_cachee)

    def test_les_boutons_de_la_table_sont_dans_le_ticket(self):
        """
        Avec une table, le bas du ticket montre Vider, Check carte et « Ajouter a la
        table ». « Envoi prepa » n'y est plus. Le total reste.
        / With a table, the ticket bottom shows Empty, card check and add to table.
        """
        html = self._ecran_de_la_table().content.decode()

        self.assertIn('data-testid="addition-total-affiche"', html)
        bas_du_ticket = html[html.index('class="addition-actions"') :]
        self.assertIn('data-testid="addition-vider"', bas_du_ticket)
        self.assertNotIn('data-testid="resto-touche-envoyer-prepa"', html)
        self.assertIn('data-testid="addition-ajouter-a-la-table"', bas_du_ticket)
        self.assertIn('data-testid="addition-check-carte"', bas_du_ticket)
        self.assertNotIn('data-testid="addition-valider"', html)

    def test_encaisser_la_table_apparait_quand_la_table_doit_de_l_argent(self):
        """
        Le bouton suit le chemin de VALIDER. Il apparait avec une addition.
        / The button follows the VALIDER path and shows once there is a bill.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        html = self._ecran_de_la_table().content.decode()

        position_testid = html.index('data-testid="resto-addition-table-encaisser"')
        balise = html[html.rfind("<button", 0, position_testid) : position_testid]
        self.assertIn('onclick="displayPaymentTypes()"', balise)
        self.assertIn('id="addition-table-encaisser"', balise)
        # Le bouton est le bouton principal du bas du ticket ; tout est envoye,
        # donc pas de ligne d'aide. / It is the ticket's primary button; all sent,
        # so no help line.
        bas_du_ticket = html[html.index('class="addition-actions"') :]
        self.assertIn('data-testid="resto-addition-table-encaisser"', bas_du_ticket)
        self.assertNotIn('data-testid="resto-addition-table-encaisser-aide"', html)

    def test_encaisser_la_table_absent_sans_addition(self):
        """Table sans addition : pas de bouton. / No bill: no button."""
        html = self._ecran_de_la_table().content.decode()

        self.assertNotIn('data-testid="resto-addition-table-encaisser"', html)

    def test_sans_table_ni_ajout_ni_envoi_prepa(self):
        """
        « Continuer sans table » : Vider et VALIDER du ticket, pas d'« Ajouter a
        la table » ni d'« Envoi prepa ».
        / Without a table: Empty and validate, no add-to-table nor send-to-prep.
        """
        html = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {"uuid_pv": str(self.point_de_vente.uuid)},
        ).content.decode()

        self.assertIn('data-testid="addition-vider"', html)
        self.assertIn('data-testid="addition-valider"', html)
        self.assertNotIn('data-testid="addition-ajouter-a-la-table"', html)
        self.assertNotIn('data-testid="resto-touche-envoyer-prepa"', html)

    def test_la_grille_propose_seulement_continuer_sans_table(self):
        """
        Sans table choisie, la grille s'affiche. Son pied de page n'a qu'un bouton :
        « Continuer sans table ». Il n'y a pas de bouton « Service direct ».
        / The grid footer only offers "continue without a table".
        """
        html = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {"uuid_pv": str(self.point_de_vente.uuid)},
        ).content.decode()

        self.assertIn('data-testid="resto-tables-screen"', html)
        self.assertIn('data-testid="resto-table-skip"', html)
        self.assertNotIn('data-testid="resto-table-service-direct"', html)

    def test_force_service_direct_est_ignore(self):
        """
        Le parametre force_service_direct=true ne change rien : un point de vente
        sans service direct garde l'ecran restaurant et sa grille des tables.
        / force_service_direct=true is ignored: restaurant screen and grid stay.
        """
        reponse = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {
                "uuid_pv": str(self.point_de_vente.uuid),
                "force_service_direct": "true",
            },
        )
        html = reponse.content.decode()

        self.assertEqual(reponse.status_code, 200)
        self.assertTemplateUsed(reponse, "laboutik/views/common_user_interface.html")
        # Le CSS du mode restaurant prouve que c'est l'ecran restaurant.
        # / The restaurant CSS proves this is the restaurant screen.
        self.assertIn("css/restaurant_interface.css", reponse.content.decode())
        self.assertIn('data-testid="resto-tables-screen"', html)

    # ------------------------------------------------------------------ #
    #  Envoi prepa / Send to preparation
    # ------------------------------------------------------------------ #

    def _envoyer_en_preparation(self, articles):
        """POST de la touche « Envoi prepa ». / POST of the send-to-prep key."""
        return self.client_http.post(
            "/laboutik/commande/envoyer_en_preparation/",
            data=self._formulaire_d_addition(articles),
        )

    def test_l_envoi_prepa_envoie_les_articles_et_imprime(self):
        """
        Deux envois : deux groupes de lignes O dans la meme vente, un ticket par envoi
        apres le commit, avec l'uuid_transaction de ses lignes.
        / Two sends: two groups of CREATED lines, one print per send after commit.
        """
        self._brancher_la_cuisine()

        with mock.patch("laboutik.views.imprimer_commande") as tache_d_impression:
            with self.captureOnCommitCallbacks(execute=True):
                self._envoyer_en_preparation([(self.burger, self.prix_du_burger, 1)])
            with self.captureOnCommitCallbacks(execute=True):
                self._envoyer_en_preparation([(self.cafe, self.prix_du_cafe, 1)])

        lignes = LigneArticle.objects.filter(vente__table=self.table)
        self.assertEqual(lignes.count(), 2)
        self.assertEqual(set(lignes.values_list("status", flat=True)), {LigneArticle.CREATED})
        uuids_des_envois = set(lignes.values_list("uuid_transaction", flat=True))
        self.assertEqual(len(uuids_des_envois), 2)
        uuids_imprimes = set()
        for appel in tache_d_impression.delay.call_args_list:
            uuids_imprimes.add(uuid_module.UUID(appel.args[0]))
        self.assertEqual(uuids_imprimes, uuids_des_envois)

    def test_l_envoi_prepa_ajoute_d_abord_le_panier(self):
        """
        Panier non vide : il devient une commande de la table, puis part en
        preparation. Un seul appui pour commander et envoyer.
        / Non-empty cart: added to the table first, then sent.
        """
        self._brancher_la_cuisine()
        with mock.patch("laboutik.views.imprimer_commande"):
            reponse = self._envoyer_en_preparation(
                [(self.burger, self.prix_du_burger, 2)]
            )

        self.assertEqual(reponse.status_code, 200)
        ligne = LigneArticle.objects.get(vente__table=self.table)
        self.assertEqual(ligne.qty, 2)
        self.assertEqual(ligne.status, LigneArticle.CREATED)
        self.assertEqual(ligne.vente.statut, Vente.Statut.EN_ATTENTE)

    def test_un_deuxieme_envoi_prepa_n_envoie_rien(self):
        """
        Panier vide : tout ce qui est sur l'addition est deja envoye. 400, aucune
        impression.
        / Empty cart: everything on the bill is already sent. 400, no print.
        """
        self._brancher_la_cuisine()
        self._ajouter_sans_imprimer([(self.burger, self.prix_du_burger, 1)])

        with mock.patch("laboutik.views.imprimer_commande") as tache_d_impression:
            with self.captureOnCommitCallbacks(execute=True):
                reponse = self._envoyer_en_preparation([])

        self.assertEqual(reponse.status_code, 400)
        tache_d_impression.delay.assert_not_called()

    def test_ajouter_a_la_table_envoie_en_preparation(self):
        """
        « Ajouter a la table » envoie le panier : une ligne O, son ticket imprime
        apres le commit, panier vide au retour.
        / Add to table sends the cart: one CREATED line, printed after commit.
        """
        self._brancher_la_cuisine()

        with mock.patch("laboutik.views.imprimer_commande") as tache_d_impression:
            with self.captureOnCommitCallbacks(execute=True):
                reponse = self._ajouter_a_la_table(
                    [(self.burger, self.prix_du_burger, 1)]
                )

        self.assertEqual(reponse.status_code, 200)
        ligne = LigneArticle.objects.get(vente__table=self.table)
        tache_d_impression.delay.assert_called_once_with(
            str(ligne.uuid_transaction), self.tenant.schema_name,
            terminal_uuid=None,
            ecran=identifiant_de_l_ecran(self.client_http.session),
        )
        self.assertIn("manageReset();", reponse.content.decode())

    def test_le_ticket_de_commande_sort_en_deux_copies_numerotees(self):
        """
        L'imprimante est reglee sur deux copies : deux tickets, avec le numero du jour et
        la personne qui a pris la commande. Une reimpression garde le meme numero.
        / Two copies: two tickets, with the daily number and who took the order.
        A reprint keeps the same number.
        """
        self._brancher_la_cuisine()
        self.imprimante.copies_des_commandes = 2
        self.imprimante.save()
        with mock.patch("laboutik.views.imprimer_commande"):
            self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        ligne = LigneArticle.objects.get(vente__table=self.table)
        envoi = EnvoiEnPreparation.objects.get(pk=ligne.uuid_transaction)
        envoi.operateur.first_name = "Camille"
        envoi.operateur.save()

        with mock.patch(
            "laboutik.printing.imprimer", return_value={"ok": True}
        ) as impression:
            for _impression_puis_reimpression in range(2):
                imprimer_commande.run(
                    str(ligne.uuid_transaction), self.tenant.schema_name
                )

        self.assertEqual(impression.call_count, 4)
        for appel in impression.call_args_list:
            ticket = appel.args[1]
            self.assertIn(str(envoi.numero_du_jour), ticket["header"]["numero"])
            self.assertIn("Camille", ticket["footer"][0])

    # ------------------------------------------------------------------ #
    #  Un 2e appui n'ajoute pas deux fois
    #  A second tap does not add twice
    # ------------------------------------------------------------------ #

    def _ajouter_a_la_table_avec_la_cle(self, articles, cle_de_l_envoi):
        """POST « Ajouter a la table » avec une cle d'envoi, impression simulee.
        / POST add-to-table with a send key, printing faked."""
        donnees = self._formulaire_d_addition(articles)
        donnees["cle_idempotence_envoi"] = str(cle_de_l_envoi)
        with mock.patch("laboutik.views.imprimer_commande"):
            return self.client_http.post(
                "/laboutik/commande/ajouter_a_la_table/", data=donnees
            )

    def test_deux_appuis_avec_la_meme_cle_n_ajoutent_qu_une_fois(self):
        """
        La reponse du 1er appui s'est perdue (wifi de la salle) : le caissier appuie
        de nouveau, avec la meme cle. Une seule ligne sur l'addition, et le 2e appui
        renvoie le bandeau de la table a jour.
        / Same key twice: one line on the bill; the second tap sends the banner back.
        """
        cle_de_l_envoi = uuid_module.uuid4()
        un_burger = [(self.burger, self.prix_du_burger, 1)]

        premier_appui = self._ajouter_a_la_table_avec_la_cle(un_burger, cle_de_l_envoi)
        deuxieme_appui = self._ajouter_a_la_table_avec_la_cle(un_burger, cle_de_l_envoi)

        self.assertEqual(premier_appui.status_code, 200, premier_appui.content.decode()[:500])
        self.assertEqual(deuxieme_appui.status_code, 200, deuxieme_appui.content.decode()[:500])
        lignes_de_la_table = LigneArticle.objects.filter(vente__table=self.table)
        self.assertEqual(lignes_de_la_table.count(), 1)
        self.assertEqual(lignes_de_la_table.get().uuid_transaction, cle_de_l_envoi)
        self.assertIn("manageReset();", deuxieme_appui.content.decode())

    def test_deux_paniers_avec_deux_cles_ajoutent_deux_envois(self):
        """Deux cles differentes = deux paniers : deux envois sur l'addition.
        / Two keys = two carts: two sends on the bill."""
        un_burger = [(self.burger, self.prix_du_burger, 1)]

        self._ajouter_a_la_table_avec_la_cle(un_burger, uuid_module.uuid4())
        self._ajouter_a_la_table_avec_la_cle(un_burger, uuid_module.uuid4())

        self.assertEqual(LigneArticle.objects.filter(vente__table=self.table).count(), 2)

    def test_un_ajout_reussi_renvoie_une_nouvelle_cle(self):
        """La reponse remplace le champ #addition-cle-envoi par une autre cle.
        / The success response replaces the key field with another key."""
        cle_de_l_envoi = uuid_module.uuid4()

        reponse = self._ajouter_a_la_table_avec_la_cle(
            [(self.burger, self.prix_du_burger, 1)], cle_de_l_envoi
        )

        contenu = reponse.content.decode()
        self.assertIn('id="addition-cle-envoi"', contenu)
        self.assertNotIn(str(cle_de_l_envoi), contenu)

    # ------------------------------------------------------------------ #
    #  Articles sans preparation / Articles without preparation
    # ------------------------------------------------------------------ #

    def test_les_boissons_sont_marquees_sans_preparation(self):
        """
        2 burgers (cuisine) + 3 bieres (sans imprimante) : deux lignes au bandeau,
        le burger parti en preparation, la biere « sans préparation ».
        / 2 burgers + 3 beers: the burger is sent, the beer has no preparation.
        """
        self._brancher_la_cuisine()
        biere, prix_de_la_biere = self._creer_une_boisson()

        self._ajouter_sans_imprimer(
            [(self.burger, self.prix_du_burger, 2), (biere, prix_de_la_biere, 3)]
        )

        lignes_du_bandeau = resume_de_l_addition(self.table)["lignes"]
        preparation_par_nom = {}
        for ligne in lignes_du_bandeau:
            preparation_par_nom[ligne["nom"]] = ligne["envoye_en_preparation"]
        self.assertEqual(
            preparation_par_nom, {self.burger.name: True, biere.name: False}
        )
        self.assertIn("sans préparation", self._ecran_de_la_table().content.decode())

    def test_des_boissons_seules_n_affichent_aucun_badge(self):
        """
        Que des boissons : l'encaissement reste possible.
        / Drinks only: the table can be paid.
        """
        biere, prix_de_la_biere = self._creer_une_boisson()

        self._ajouter_a_la_table([(biere, prix_de_la_biere, 2)])

        self.assertEqual(self._payer_en_especes([], 1000).status_code, 200)

    def test_l_envoi_prepa_d_un_panier_de_boissons_ajoute_sans_imprimer(self):
        """
        Panier de boissons + « Envoi prepa » : il est ajoute, le succes vide le
        panier, rien ne s'imprime. Un refus laisserait le panier et le doublerait.
        / Drinks cart: added, success empties the cart, nothing prints.
        """
        biere, prix_de_la_biere = self._creer_une_boisson()

        with mock.patch("laboutik.views.imprimer_commande") as tache_d_impression:
            with self.captureOnCommitCallbacks(execute=True):
                reponse = self._envoyer_en_preparation([(biere, prix_de_la_biere, 1)])

        self.assertEqual(reponse.status_code, 200)
        self.assertIn("manageReset();", reponse.content.decode())
        tache_d_impression.delay.assert_not_called()
        self.assertTrue(LigneArticle.objects.filter(vente__table=self.table).exists())

    def test_l_envoi_prepa_signale_une_imprimante_desactivee(self):
        """
        Imprimante desactivee : le serveur le voit tout de suite.
        / Disabled printer: the waiter is told right away.
        """
        self._brancher_la_cuisine()
        self.imprimante.active = False
        self.imprimante.save()

        with mock.patch("laboutik.views.imprimer_commande"):
            reponse = self._envoyer_en_preparation(
                [(self.burger, self.prix_du_burger, 1)]
            )

        self.assertIn("Cuisine test addition", reponse.content.decode())

    # ------------------------------------------------------------------ #
    #  Panier a preparer paye avec la table / Cart to prepare paid with the table
    # ------------------------------------------------------------------ #

    def test_un_panier_a_preparer_paye_avec_la_table_est_refuse(self):
        """
        Addition de boissons + burger au panier : le burger n'irait jamais en
        cuisine. Refus, rien n'est regle.
        / Drinks on the bill + a burger in the cart: refused, nothing settled.
        """
        self._brancher_la_cuisine()
        biere, prix_de_la_biere = self._creer_une_boisson()
        self._ajouter_a_la_table([(biere, prix_de_la_biere, 1)])

        reponse = self._payer_en_especes(
            [(self.burger, self.prix_du_burger, 1)], 1900
        )

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("envoyez-le", reponse.content.decode())
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.EN_ATTENTE)

    def test_un_panier_de_boissons_paye_avec_la_table_est_accepte(self):
        """Rien a preparer : le panier est encaisse. / Nothing to prepare: paid."""
        self._brancher_la_cuisine()
        biere, prix_de_la_biere = self._creer_une_boisson()
        self._ajouter_a_la_table([(biere, prix_de_la_biere, 1)])

        reponse = self._payer_en_especes([(biere, prix_de_la_biere, 1)], 1000)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    # ------------------------------------------------------------------ #
    #  Stock / Stock
    # ------------------------------------------------------------------ #

    def test_une_deuxieme_table_ne_depasse_pas_le_stock(self):
        """
        Stock de 2, table A commande 2 : table B est refusee, sans rien ecrire.
        / Stock of 2, table A orders 2: table B is refused, nothing written.
        """
        Stock.objects.create(
            product=self.burger, quantite=2, autoriser_vente_hors_stock=False
        )
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        self.table = Table.objects.create(name="Table 5 test addition")

        reponse = self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("0 en stock", reponse.content.decode())
        self.assertFalse(Vente.objects.filter(table=self.table).exists())

    def test_la_vente_directe_compte_les_tables_en_attente(self):
        """
        Stock 4, 3 envoyes en table (sortis du stock a l'envoi) : direct 2 refuse,
        direct 1 accepte, puis la table reste encaissable, sans bloquer.
        / Stock 4, 3 sent to a table (out of stock on send): direct 2 refused, direct
        1 ok, the table can be paid.
        """
        stock = Stock.objects.create(
            product=self.burger, quantite=4, autoriser_vente_hors_stock=False
        )
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 3)])

        def _vente_directe(quantite):
            donnees = self._formulaire_d_addition(
                [(self.burger, self.prix_du_burger, quantite)]
            )
            donnees["id_table"] = ""
            donnees["moyen_paiement"] = "espece"
            donnees["given_sum"] = str(1400 * quantite)
            return self.client_http.post("/laboutik/paiement/payer/", data=donnees)

        refus = _vente_directe(2)
        self.assertEqual(refus.status_code, 400)
        self.assertIn("1 en stock", refus.content.decode())

        self.assertEqual(_vente_directe(1).status_code, 200)

        self.assertEqual(self._payer_en_especes([], 4200).status_code, 200)
        stock.refresh_from_db()
        self.assertEqual(stock.quantite, 0)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)

    def test_une_addition_reste_encaissable_si_le_stock_a_disparu(self):
        """
        Le stock tombe a 0 apres la commande : la table se paie quand meme.
        / Stock drops to 0 after the order: the table is still paid.
        """
        stock = Stock.objects.create(
            product=self.burger, quantite=1, autoriser_vente_hors_stock=False
        )
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        stock.quantite = 0
        stock.save()

        self.assertEqual(self._payer_en_especes([], 1400).status_code, 200)

    # ------------------------------------------------------------------ #
    #  Montant / Amount
    # ------------------------------------------------------------------ #

    def test_le_prix_est_fige_a_la_commande(self):
        """
        Le tarif passe a 20 € apres la commande : la table paie 14 €.
        / The price rises after the order: the table pays the order price.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        self.prix_du_burger.prix = Decimal("20.00")
        self.prix_du_burger.save()

        reponse = self._payer_en_especes([], 1400)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        self.assertEqual(Vente.objects.get().total_ttc, 1400)

    def test_deux_prix_du_meme_tarif_donnent_deux_lignes(self):
        """
        Meme tarif commande avant et apres un changement : deux prix, deux lignes.
        / Same price ordered before and after a change: two lines.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        self.prix_du_burger.prix = Decimal("20.00")
        self.prix_du_burger.save()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        self.assertEqual(len(articles_panier_de_l_addition(self.table)), 2)
        self.assertEqual(resume_de_l_addition(self.table)["total_centimes"], 3400)

    def test_un_total_change_pendant_le_paiement_est_refuse(self):
        """
        L'ecran annonce 14 €, un autre terminal ajoute 14 € : le paiement est
        refuse, rien n'est regle.
        / Screen shows 14, another terminal adds 14: refused, nothing settled.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        total_annonce = self._total_annonce()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        donnees = self._formulaire_d_addition([])
        donnees["moyen_paiement"] = "carte_bancaire"
        donnees["total_attendu_addition"] = total_annonce
        reponse = self.client_http.post("/laboutik/paiement/payer/", data=donnees)

        self.assertEqual(reponse.status_code, 400)
        # Les montants sont ecrits a la francaise, comme le reste de la caisse.
        # / Amounts are written French style, like the rest of the register.
        self.assertIn("14,00\u00a0€ → 28,00\u00a0€", reponse.content.decode())
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.EN_ATTENTE)

    def test_un_paiement_sans_total_annonce_est_refuse(self):
        """Avec une addition, le champ est obligatoire. / The field is required."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        donnees = self._formulaire_d_addition([])
        donnees["moyen_paiement"] = "carte_bancaire"
        reponse = self.client_http.post("/laboutik/paiement/payer/", data=donnees)

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("encaissez le nouveau total", reponse.content.decode())

    def test_les_moyens_de_paiement_posent_le_total_annonce(self):
        """Le champ hors bande porte le total. / The out-of-band field holds the total."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        html = self.client_http.post(
            "/laboutik/paiement/moyens_paiement/",
            data=self._formulaire_d_addition([]),
        ).content.decode()

        self.assertRegex(html, r'name="total_attendu_addition"\s+value="1400"')

    # ------------------------------------------------------------------ #
    #  Table a 0 €, suppression / Zero bill, deletion
    # ------------------------------------------------------------------ #

    def _ajouter_un_article_gratuit(self):
        """Un cafe offert, a 0 €. / A free coffee, at 0 €."""
        prix_offert = Price.objects.create(
            product=self.cafe, name="Offert", prix=Decimal("0.00"), publish=True
        )
        self._ajouter_a_la_table([(self.cafe, prix_offert, 1)])

    def test_une_table_a_zero_euro_s_encaisse(self):
        """
        Addition a 0 € : le bouton est la, VALIDER gratuit aussi, la table se libere.
        / Zero bill: the button shows, free VALIDER too, the table is freed.
        """
        self._ajouter_un_article_gratuit()

        self.assertIn(
            'id="addition-table-encaisser"', self._ecran_de_la_table().content.decode()
        )
        moyens = self.client_http.post(
            "/laboutik/paiement/moyens_paiement/",
            data=self._formulaire_d_addition([]),
        ).content.decode()
        self.assertIn('data-testid="paiement-btn-gratuit"', moyens)

        donnees = self._formulaire_d_addition([])
        donnees["moyen_paiement"] = "gift"
        donnees["total_attendu_addition"] = "0"
        reponse = self.client_http.post("/laboutik/paiement/payer/", data=donnees)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)

    def _supprimer_la_table(self):
        return self.client_http.post(
            "/laboutik/commande/supprimer_table/",
            data=self._formulaire_d_addition([]),
        )

    def _rendre_la_table_temporaire(self):
        """
        Seule une table temporaire (creee en caisse) peut etre supprimee en caisse.
        La table du setUp est definitive (defaut du modele).
        / Only a temporary table can be deleted from the POS.
        """
        self.table.ephemere = True
        self.table.save(update_fields=["ephemere"])

    def test_supprimer_une_table_vide_l_archive(self):
        """
        Table vide : archivee, retour a la grille, absente de la grille.
        / Empty table: archived, back to the grid, not in the grid.
        """
        self._rendre_la_table_temporaire()
        reponse = self._supprimer_la_table()

        self.assertEqual(reponse.status_code, 204)
        self.assertIn("uuid_pv", reponse["HX-Redirect"])
        self.table.refresh_from_db()
        self.assertTrue(self.table.archive)
        grille = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {"uuid_pv": str(self.point_de_vente.uuid)},
        )
        self.assertNotIn(self.table.name, grille.content.decode())

    def test_supprimer_une_table_a_zero_euro_annule_son_addition(self):
        """
        Articles a 0 € : vente ANNULEE sans numero, ses lignes y restent au statut O.
        / Zero-priced articles: sale cancelled without a number.
        """
        self._rendre_la_table_temporaire()
        self._ajouter_un_article_gratuit()
        vente = Vente.objects.get()

        self.assertEqual(self._supprimer_la_table().status_code, 204)

        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.ANNULEE)
        self.assertIsNone(vente.numero)
        self.assertEqual(
            LigneArticle.objects.get(vente=vente).status, LigneArticle.CREATED
        )

    def test_supprimer_une_table_qui_doit_de_l_argent_est_refuse(self):
        """Il faut l'encaisser d'abord. / It must be paid first."""
        self._rendre_la_table_temporaire()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        reponse = self._supprimer_la_table()

        self.assertEqual(reponse.status_code, 400)
        self.table.refresh_from_db()
        self.assertFalse(self.table.archive)
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.EN_ATTENTE)

    def test_supprimer_une_table_definitive_est_refuse(self):
        """
        Table definitive (creee dans l'admin) : la caisse ne peut pas la supprimer.
        / Permanent table: the POS cannot delete it.
        """
        reponse = self._supprimer_la_table()

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("définitive", reponse.content.decode())
        self.table.refresh_from_db()
        self.assertFalse(self.table.archive)

    def test_le_bouton_supprimer_est_absent_pour_une_table_definitive(self):
        """
        Le bandeau d'une table definitive n'a pas de bouton « Supprimer la table ».
        Celui d'une table temporaire l'a.
        / A permanent table's banner has no delete button; a temporary one has it.
        """
        ecran_de_la_table_definitive = self._ecran_de_la_table().content.decode()
        self.assertNotIn(
            'data-testid="resto-addition-table-supprimer"',
            ecran_de_la_table_definitive,
        )

        self._rendre_la_table_temporaire()
        ecran_de_la_table_temporaire = self._ecran_de_la_table().content.decode()
        self.assertIn(
            'data-testid="resto-addition-table-supprimer"',
            ecran_de_la_table_temporaire,
        )

    # ------------------------------------------------------------------ #
    #  Concurrence / Concurrency
    # ------------------------------------------------------------------ #

    def test_la_cloture_epargne_l_envoi_d_une_autre_vente(self):
        """
        Un envoi arrive pendant le paiement ouvre une autre vente : elle reste a
        payer, et la table reste occupee.
        / A send arriving during the payment opens another sale: still due, the table
        stays occupied.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente_payee = Vente.objects.get()
        Vente.objects.filter(pk=vente_payee.pk).update(statut=Vente.Statut.REGLEE)

        self._ajouter_a_la_table([(self.cafe, self.prix_du_cafe, 1)])
        vente_arrivee_apres = Vente.objects.exclude(pk=vente_payee.pk).get()

        cloturer_l_addition(self.table)

        vente_arrivee_apres.refresh_from_db()
        self.assertEqual(vente_arrivee_apres.statut, Vente.Statut.EN_ATTENTE)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.OCCUPEE)

    def test_un_paiement_simultane_affiche_un_message(self):
        """
        Un autre terminal vient d'encaisser : message clair, pas d'erreur 500.
        / Another terminal has just paid: clear message, no 500.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        with mock.patch(
            "laboutik.views.reprendre_la_vente_de_l_addition",
            side_effect=AdditionDejaReglee("deja reglee"),
        ):
            reponse = self._payer_en_especes([], 1400)

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("vient d", reponse.content.decode())
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.EN_ATTENTE)

    def test_reprendre_une_vente_reglee_leve_addition_deja_reglee(self):
        """La vente relue sous verrou n'est plus en attente. / No longer pending."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = Vente.objects.get()
        Vente.objects.filter(pk=vente.pk).update(statut=Vente.Statut.REGLEE)

        with self.assertRaises(AdditionDejaReglee):
            reprendre_la_vente_de_l_addition(
                self.table, vente, 1400, idempotency_key="cle-test"
            )

    def test_reprendre_refuse_un_total_different_du_total_lu(self):
        """
        Une commande arrivee avant le verrou change le total : AdditionModifiee.
        / An order arriving before the lock changes the total: refused.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        vente = Vente.objects.get()

        with self.assertRaises(AdditionModifiee):
            reprendre_la_vente_de_l_addition(
                self.table, vente, 1400, idempotency_key="cle-test"
            )

    def test_une_commande_arrivee_avant_le_verrou_fait_refuser_le_paiement(self):
        """
        Le paiement a lu 14 €, le verrou relit 28 € : refus, rien n'est regle, rien
        n'est cloture.
        / The payment read 14, the lock reads 28: refused, nothing settled or closed.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])

        with mock.patch("laboutik.views._total_de_l_addition_lu", return_value=1400):
            reponse = self._payer_en_especes([], 2800)

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("L&#x27;addition a changé", reponse.content.decode())
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.EN_ATTENTE)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.OCCUPEE)

    # ------------------------------------------------------------------ #
    #  Impression / Printing
    # ------------------------------------------------------------------ #

    def _uuid_d_un_envoi_en_preparation(self):
        """Un burger envoye en cuisine ; rend l'uuid de cet envoi.
        / One burger sent to the kitchen; returns the send's uuid."""
        self._brancher_la_cuisine()
        with mock.patch("laboutik.views.imprimer_commande"):
            self._envoyer_en_preparation([(self.burger, self.prix_du_burger, 1)])
        return LigneArticle.objects.get(vente__table=self.table).uuid_transaction

    def test_reimprimer_relance_les_commandes_en_preparation(self):
        """Le panier n'est pas vide par la reponse. / The cart is not reset."""
        uuid_de_l_envoi = self._uuid_d_un_envoi_en_preparation()

        with mock.patch("laboutik.views.imprimer_commande") as tache_d_impression:
            reponse = self.client_http.post(
                "/laboutik/commande/reimprimer/",
                data=self._formulaire_d_addition([]),
            )

        self.assertEqual(reponse.status_code, 200)
        self.assertNotIn("manageReset();", reponse.content.decode())
        tache_d_impression.delay.assert_called_once_with(
            str(uuid_de_l_envoi), self.tenant.schema_name,
            terminal_uuid=None,
            ecran=identifiant_de_l_ecran(self.client_http.session),
        )

    def test_reimprimer_avec_un_broker_injoignable_affiche_un_message(self):
        """
        Le broker ne repond pas : message (400), pas d'erreur 500.
        / Unreachable broker: a message (400), no 500.
        """
        self._uuid_d_un_envoi_en_preparation()

        with mock.patch("laboutik.views.imprimer_commande") as tache_d_impression:
            tache_d_impression.delay.side_effect = ConnectionError("broker")
            reponse = self.client_http.post(
                "/laboutik/commande/reimprimer/",
                data=self._formulaire_d_addition([]),
            )

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("pas pu être envoyés", reponse.content.decode())

    def test_ajouter_a_la_table_avec_un_broker_injoignable_reste_un_succes(self):
        """
        Le broker ne repond pas au moment d'imprimer (apres le commit) : l'erreur est
        journalisee, l'envoi est enregistre et rien ne remonte.
        / Unreachable broker after commit: logged, the send is saved, nothing raised.
        """
        self._brancher_la_cuisine()

        with mock.patch("laboutik.views.imprimer_commande") as tache_d_impression:
            tache_d_impression.delay.side_effect = ConnectionError("broker")
            with self.captureOnCommitCallbacks(execute=True):
                reponse = self._ajouter_a_la_table(
                    [(self.burger, self.prix_du_burger, 1)]
                )

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(LigneArticle.objects.filter(vente__table=self.table).count(), 1)
        tache_d_impression.delay.assert_called_once()

    def test_reimprimer_sans_preparation_ne_fait_rien(self):
        """Rien en preparation : 400. / Nothing in preparation: 400."""
        reponse = self.client_http.post(
            "/laboutik/commande/reimprimer/",
            data=self._formulaire_d_addition([]),
        )

        self.assertEqual(reponse.status_code, 400)

    def test_un_echec_d_impression_relance_seulement_cette_imprimante(self):
        """
        Echec : nouvel essai, limite a l'imprimante en echec.
        / Failure: a new try, limited to the failing printer.
        """
        uuid_de_l_envoi = self._uuid_d_un_envoi_en_preparation()

        class Relance(Exception):
            pass

        with (
            mock.patch(
                "laboutik.printing.imprimer",
                return_value={"ok": False, "error": "injoignable"},
            ),
            mock.patch.object(
                imprimer_commande, "retry", side_effect=Relance()
            ) as nouvel_essai,
        ):
            with self.assertRaises(Relance):
                imprimer_commande.run(str(uuid_de_l_envoi), self.tenant.schema_name)

        arguments_du_nouvel_essai = nouvel_essai.call_args.kwargs["args"]
        self.assertEqual(arguments_du_nouvel_essai[2], [str(self.imprimante.pk)])

    def test_le_dernier_echec_d_impression_alerte_la_caisse_qui_a_commande(self):
        """
        Essais epuises : alerte WebSocket a la seule caisse qui a commande, avec la
        table et l'imprimante. Sans ecran (cle d'API) : personne a prevenir.
        / Tries exhausted: WebSocket alert, with the table and the printer.
        """
        uuid_de_l_envoi = self._uuid_d_un_envoi_en_preparation()

        with (
            mock.patch(
                "laboutik.printing.imprimer",
                return_value={"ok": False, "error": "injoignable"},
            ),
            mock.patch.object(
                imprimer_commande,
                "retry",
                side_effect=imprimer_commande.MaxRetriesExceededError(),
            ),
            mock.patch("laboutik.printing.alertes.broadcast_html") as alerte,
        ):
            imprimer_commande.run(str(uuid_de_l_envoi), self.tenant.schema_name)
            alerte.assert_not_called()
            imprimer_commande.run(
                str(uuid_de_l_envoi),
                self.tenant.schema_name,
                ecran="ecran-de-la-salle",
            )

        arguments = alerte.call_args.kwargs
        self.assertEqual(
            arguments["group_name"],
            f"laboutik-ecran-{self.tenant.schema_name}-ecran-de-la-salle",
        )
        self.assertEqual(arguments["context"]["nom_de_la_table"], self.table.name)
        self.assertIn(self.imprimante.name, arguments["context"]["noms_des_imprimantes"])

    def test_un_envoi_sans_ligne_n_imprime_rien_et_ne_relance_pas(self):
        """
        L'envoi n'a plus aucune ligne en base (uuid inconnu) : abandon, ni ticket, ni
        nouvel essai. / A send with no line left: abort, no ticket, no retry.
        """
        with (
            mock.patch("laboutik.printing.imprimer") as impression,
            mock.patch.object(imprimer_commande, "retry") as nouvel_essai,
        ):
            imprimer_commande.run(str(uuid_module.uuid4()), self.tenant.schema_name)

        impression.assert_not_called()
        nouvel_essai.assert_not_called()

    def test_une_impression_reussie_n_alerte_pas(self):
        """Tout va bien : ni relance, ni alerte. / All good: no retry, no alert."""
        uuid_de_l_envoi = self._uuid_d_un_envoi_en_preparation()

        with (
            mock.patch("laboutik.printing.imprimer", return_value={"ok": True}),
            mock.patch.object(imprimer_commande, "retry") as nouvel_essai,
            mock.patch("laboutik.printing.alertes.broadcast_html") as alerte,
        ):
            imprimer_commande.run(str(uuid_de_l_envoi), self.tenant.schema_name)

        nouvel_essai.assert_not_called()
        alerte.assert_not_called()

    # ------------------------------------------------------------------ #
    #  Imprimante par point de vente / Printer per point of sale
    # ------------------------------------------------------------------ #

    def test_la_commande_garde_le_point_de_vente_qui_l_a_saisie(self):
        """Les lignes de l'envoi notent le point de vente de la caisse : c'est lui qui
        choisit les imprimantes. / The send's lines record the till's point of sale."""
        self._ajouter_sans_imprimer([(self.burger, self.prix_du_burger, 1)])

        ligne = LigneArticle.objects.get(vente__table=self.table)
        self.assertEqual(ligne.point_de_vente, self.point_de_vente)

    def test_chaque_point_de_vente_imprime_sur_sa_propre_imprimante(self):
        """
        Meme categorie, deux points de vente, deux imprimantes : chaque envoi de la
        MEME table sort sur l'imprimante du point de vente qui l'a saisi.
        / Same category, two points of sale, two printers: each send of the same
        table prints on its own point of sale's printer.
        """
        self._brancher_la_cuisine()
        terrasse = self._creer_la_terrasse()
        imprimante_de_la_terrasse = Printer.objects.create(
            name="Cuisine terrasse test addition", printer_type=Printer.MOCK, active=True
        )
        ImprimanteDeCategorie.objects.create(
            categorie=self.categorie,
            point_de_vente=terrasse,
            printer=imprimante_de_la_terrasse,
        )

        # 1re commande depuis la salle, 2e depuis la terrasse, meme table.
        # / 1st order from the room, 2nd from the terrace, same table.
        with mock.patch("laboutik.views.imprimer_commande"):
            self._envoyer_en_preparation([(self.burger, self.prix_du_burger, 1)])
            salle = self.point_de_vente
            self.point_de_vente = terrasse
            self._envoyer_en_preparation([(self.cafe, self.prix_du_cafe, 1)])
            self.point_de_vente = salle

        ligne_de_la_salle = LigneArticle.objects.get(
            vente__table=self.table, point_de_vente=salle
        )
        ligne_de_la_terrasse = LigneArticle.objects.get(
            vente__table=self.table, point_de_vente=terrasse
        )

        noms_des_imprimantes_utilisees = {}
        for ligne_de_l_envoi in (ligne_de_la_salle, ligne_de_la_terrasse):
            with mock.patch(
                "laboutik.printing.imprimer", return_value={"ok": True}
            ) as impression:
                imprimer_commande.run(
                    str(ligne_de_l_envoi.uuid_transaction), self.tenant.schema_name
                )
            imprimantes_appelees = []
            for appel in impression.call_args_list:
                imprimantes_appelees.append(appel.args[0].name)
            noms_des_imprimantes_utilisees[ligne_de_l_envoi.point_de_vente_id] = (
                imprimantes_appelees
            )

        self.assertEqual(
            noms_des_imprimantes_utilisees[salle.pk], [self.imprimante.name]
        )
        self.assertEqual(
            noms_des_imprimantes_utilisees[terrasse.pk], [imprimante_de_la_terrasse.name]
        )

    def test_sans_imprimante_pour_ce_point_de_vente_rien_ne_part_en_preparation(self):
        """
        La cuisine est branchee pour la salle seulement. Depuis la terrasse, le burger
        est ajoute a la table sans preparation : aucun ticket, ligne « sans préparation ».
        / Kitchen set for the room only: from the terrace, nothing goes to preparation.
        """
        self._brancher_la_cuisine()
        terrasse = self._creer_la_terrasse()
        self.point_de_vente = terrasse

        with mock.patch("laboutik.views.imprimer_commande") as tache_d_impression:
            with self.captureOnCommitCallbacks(execute=True):
                reponse = self._envoyer_en_preparation(
                    [(self.burger, self.prix_du_burger, 1)]
                )

        self.assertEqual(reponse.status_code, 200)
        tache_d_impression.delay.assert_not_called()
        lignes_du_bandeau = resume_de_l_addition(self.table)["lignes"]
        self.assertEqual(len(lignes_du_bandeau), 1)
        self.assertFalse(lignes_du_bandeau[0]["envoye_en_preparation"])

    def test_une_imprimante_desactivee_d_un_autre_point_de_vente_n_est_pas_signalee(self):
        """
        L'imprimante de la terrasse est desactivee. Une commande de la salle ne passe
        pas par elle : elle n'est pas signalee au serveur de la salle.
        / The terrace's disabled printer is not reported for a room order.
        """
        self._brancher_la_cuisine()
        terrasse = self._creer_la_terrasse()
        imprimante_en_panne = Printer.objects.create(
            name="Terrasse en panne test addition", printer_type=Printer.MOCK, active=False
        )
        ImprimanteDeCategorie.objects.create(
            categorie=self.categorie, point_de_vente=terrasse, printer=imprimante_en_panne
        )
        self._ajouter_sans_imprimer([(self.burger, self.prix_du_burger, 1)])
        envoi_de_la_salle = LigneArticle.objects.get(
            vente__table=self.table
        ).uuid_transaction

        self.assertEqual(noms_des_imprimantes_desactivees([envoi_de_la_salle]), [])

        self.imprimante.active = False
        self.imprimante.save()
        self.assertEqual(
            noms_des_imprimantes_desactivees([envoi_de_la_salle]),
            [self.imprimante.name],
        )

    # ------------------------------------------------------------------ #
    #  Check carte / Card check
    # ------------------------------------------------------------------ #

    def test_check_carte_est_dans_le_ticket_du_mode_restaurant(self):
        """Le bouton est revenu dans #addition. / The button is back in #addition."""
        html = self._ecran_de_la_table().content.decode()

        self.assertIn('data-testid="addition-check-carte"', html)

    # ------------------------------------------------------------------ #
    #  Gardes du paiement de l'addition / Bill payment guards
    # ------------------------------------------------------------------ #

    def test_une_vente_incoherente_affiche_un_message_sans_erreur_500(self):
        """
        La ligne du burger (14 €) porte 4 € offerts sans reglement « offert » : le
        reglement de 14 € ne vaut plus le net des lignes (10 €), `encaisser_vente`
        leve EgaliteDeVenteRompue.
        Les especes renvoient un message (409), rien n'est regle.
        / The line's net total is wrong: cash returns 409, nothing is settled.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        LigneArticle.objects.filter(vente__table=self.table).update(
            part_offerte=400, total_ttc=1000, total_ht=1000, total_tva=0
        )

        reponse = self._payer_en_especes([], somme_donnee_en_centimes=1400)

        self.assertEqual(reponse.status_code, 409, reponse.content.decode()[:500])
        self.assertIn("incohérente", reponse.content.decode())
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.EN_ATTENTE)
        self.assertFalse(Reglement.objects.exists())

    def test_reprendre_refuse_une_vente_qui_a_deja_une_part_payee(self):
        """
        Une part de 5 € est deja reglee (partage) : payer toute l'addition ajouterait
        14 € en plus. AdditionModifiee, relu sous verrou.
        / A 5 € part is already paid: paying the whole bill is refused under lock.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = Vente.objects.get()
        ajouter_reglement(vente, moyen=PaymentMethod.CASH, montant=500)

        with self.assertRaises(AdditionModifiee):
            reprendre_la_vente_de_l_addition(
                self.table, vente, 1400, idempotency_key="cle-test"
            )

    # ------------------------------------------------------------------ #
    #  Cloture de l'addition apres paiement / Bill closure after payment
    # ------------------------------------------------------------------ #

    def test_le_panier_rejoint_la_vente_de_ce_paiement(self):
        """
        Une 1re addition (burger) a ete reglee par une autre requete. Une 2e addition
        (cafe) est payee avec un 2e cafe au panier.
        - la 2e addition ne compte que le cafe : 2 € + 2 € de panier = 4 € ;
        - la 1re vente garde sa seule ligne ;
        - le panier rejoint la vente de CE paiement ; la table est libre.
        / An older settled sale keeps its line; the cart joins the sale of THIS
        payment; the table is freed.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        ancienne_vente = Vente.objects.get()
        Vente.objects.filter(pk=ancienne_vente.pk).update(
            statut=Vente.Statut.REGLEE, idempotency_key="paiement-d-une-autre-requete"
        )
        self._ajouter_a_la_table([(self.cafe, self.prix_du_cafe, 1)])
        nouvelle_vente = Vente.objects.exclude(pk=ancienne_vente.pk).get()

        donnees = self._formulaire_d_addition([(self.cafe, self.prix_du_cafe, 1)])
        donnees["moyen_paiement"] = "espece"
        donnees["total_attendu_addition"] = "400"
        donnees["total"] = ""
        donnees["given_sum"] = "400"
        donnees["cle_idempotence_paiement"] = str(uuid_module.uuid4())
        reponse = self.client_http.post("/laboutik/paiement/payer/", data=donnees)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        nouvelle_vente.refresh_from_db()
        self.assertEqual(nouvelle_vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(nouvelle_vente.total_ttc, 400)
        self.assertEqual(LigneArticle.objects.filter(vente=ancienne_vente).count(), 1)
        lignes_de_la_nouvelle_vente = LigneArticle.objects.filter(vente=nouvelle_vente)
        self.assertEqual(lignes_de_la_nouvelle_vente.count(), 2)
        for ligne in lignes_de_la_nouvelle_vente:
            self.assertEqual(ligne.status, LigneArticle.VALID)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)

    def test_un_double_envoi_du_paiement_n_ecrit_le_panier_qu_une_fois(self):
        """
        Meme cle d'idempotence envoyee deux fois : le 2e envoi est « deja
        enregistre », la ligne du panier n'existe qu'une fois.
        / Same idempotency key twice: the 2nd is "already recorded", the cart line
        exists once.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        donnees = self._formulaire_d_addition([(self.cafe, self.prix_du_cafe, 1)])
        donnees["moyen_paiement"] = "espece"
        donnees["total_attendu_addition"] = "1600"
        donnees["total"] = ""
        donnees["given_sum"] = "1600"
        donnees["cle_idempotence_paiement"] = str(uuid_module.uuid4())

        premiere_reponse = self.client_http.post("/laboutik/paiement/payer/", data=donnees)
        deuxieme_reponse = self.client_http.post("/laboutik/paiement/payer/", data=donnees)

        self.assertEqual(premiere_reponse.status_code, 200)
        self.assertIn("déjà enregistré", deuxieme_reponse.content.decode())
        self.assertEqual(LigneArticle.objects.filter(vente__table=self.table).count(), 2)
        self.assertEqual(Reglement.objects.count(), 1)
