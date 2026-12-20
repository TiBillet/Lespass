"""
tests/pytest/test_cloture_garder_ou_abandonner.py — Le bouton de cloture : garder ou
abandonner les additions ouvertes.
/ The closure button: keep or give up the open bills.

LOCALISATION : tests/pytest/test_cloture_garder_ou_abandonner.py

CE QUI EST COUVERT / WHAT IS COVERED :
- Un partage d'addition en cours ne bloque plus la cloture : l'alerte s'affiche.
- « garder » : la J est creee, additions, parts payees et ventes en pause restent ;
  les tables sans addition se liberent.
- « abandonner » : comportement de l'ancien « Tout cloturer quand meme ». « 1 » (ancienne
  valeur d'une page ouverte avant le deploiement) vaut « abandonner ».
- Une valeur inconnue est refusee par le serializer (400).
- L'alerte liste les additions partagees du comptoir (sans table, avec une part payee).
- « garder » sans rien a cloturer : « Aucune vente a cloturer », aucun effet.
- « garder » deux fois (double appui) : une seule J.
- Sans aucune vente reglee : l'ecran Ventes propose la cloture tant qu'une addition
  ou une vente en pause reste ouverte ; « abandonner » libere la table sans J.

Lancement / Run:
    poetry run pytest tests/pytest/test_cloture_garder_ou_abandonner.py -v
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
from fabriques_responsable_caisse import ouvrir_la_caisse_pour_ce_compte  # noqa: E402
from BaseBillet.models import CategorieProduct, Configuration, Price, Product
from BaseBillet.models_vente import Reglement, Vente
from comptabilite.models import ClotureCaisse
from inventaire.models import MouvementStock, Stock
from inventaire.models import TypeMouvement
from laboutik.models import PointDeVente, Table
from laboutik.services_table import vente_de_l_addition_de_la_table
from laboutik.services_ventes_en_pause import ventes_en_pause_du_lieu


class TestClotureGarderOuAbandonner(FastTenantTestCase):
    """
    L'alerte de cloture propose deux choix : garder ou abandonner.
    / The closure alert offers two choices: keep or give up.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_cloture_garder_ou_abandonner"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-cloture-garder-ou-abandonner.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """Champ requis sur Client. / Required field on Client."""
        tenant.name = "Test Cloture Garder Ou Abandonner"

    def setUp(self):
        """Un burger a 14 €, un cafe a 2 €, une salle, un comptoir, Table 9 et Table 10.
        / A 14 € burger, a 2 € coffee, a room, a counter, Table 9 and Table 10."""
        connection.set_tenant(self.tenant)

        configuration = Configuration.get_solo()
        configuration.module_caisse = True
        configuration.save()

        self.categorie = CategorieProduct.objects.create(name="Carte test garder")
        self.burger = Product.objects.create(
            name="Burger test garder",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_du_burger = Price.objects.create(
            product=self.burger, name="Assiette", prix=Decimal("14.00"), publish=True
        )
        self.cafe = Product.objects.create(
            name="Cafe test garder",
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
            name="Salle test garder",
            comportement=PointDeVente.DIRECT,
            service_direct=False,
            accepte_commandes=True,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.salle.products.add(self.burger, self.cafe)
        self.comptoir = PointDeVente.objects.create(
            name="Comptoir test garder",
            comportement=PointDeVente.DIRECT,
            service_direct=True,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.comptoir.products.add(self.burger, self.cafe)
        self.table = Table.objects.create(name="Table 9 test garder")
        self.table_sans_addition = Table.objects.create(
            name="Table 10 test garder", statut=Table.OCCUPEE
        )

        self.caissier, _caissier_cree = TibilletUser.objects.get_or_create(
            email="caissier-garder@tibillet.localhost",
            defaults={
                "username": "caissier-garder@tibillet.localhost",
                "is_staff": True,
                "is_active": True,
            },
        )
        self.caissier.client_admin.add(self.tenant)
        self.client_http = TenantClient(self.tenant)
        self.client_http.force_login(self.caissier)
        # A appeler APRES la creation des points de vente du test.
        # / Call AFTER the test's points of sale are created.
        ouvrir_la_caisse_pour_ce_compte(self.client_http, self.caissier)

    # ------------------------------------------------------------------ #
    #  Outils / Helpers
    # ------------------------------------------------------------------ #

    def _vendre_au_comptoir(self):
        """Une vente reglee au comptoir : sans elle, la cloture n'a rien a clore.
        / A settled counter sale: without it, the closure has nothing to close."""
        reponse = self.client_http.post(
            "/laboutik/paiement/payer/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                "id_table": "",
                "type_app": "unknown",
                "moyen_paiement": "espece",
                "given_sum": "",
                f"repid-{self.cafe.uuid}--{self.prix_du_cafe.uuid}": "1",
            },
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    def _ajouter_une_addition_a_la_table(self):
        """2 burgers (28 €) sur la Table 9. / 2 burgers (28 €) on Table 9."""
        reponse = self.client_http.post(
            "/laboutik/commande/ajouter_a_la_table/",
            data={
                "uuid_pv": str(self.salle.uuid),
                "id_table": str(self.table.uuid),
                "type_app": "unknown",
                f"repid-{self.burger.uuid}--{self.prix_du_burger.uuid}": "2",
            },
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        return vente_de_l_addition_de_la_table(self.table)

    def _payer_une_part_de_la_table(self):
        """Une part de 10 € en especes sur l'addition de la Table 9 (28 €).
        / A 10 € cash part on Table 9's bill (28 €)."""
        reponse = self.client_http.post(
            "/laboutik/partage/payer_une_part/",
            data={
                "uuid_pv": str(self.salle.uuid),
                "id_table": str(self.table.uuid),
                "reste_annonce_centimes": "2800",
                "cle_idempotence_paiement": str(uuid_module.uuid4()),
                "facon": "montant",
                "moyen": "espece",
                "montant_centimes": "1000",
            },
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    def _commencer_un_partage_au_comptoir(self):
        """Une 1re part de 1,00 € en especes sur 2 cafes (4,00 €) au comptoir : une
        addition sans table, avec une part payee.
        / A first 1.00 € cash part on 2 coffees at the counter: no table, a paid part."""
        reponse = self.client_http.post(
            "/laboutik/partage/payer_une_part/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                "type_app": "unknown",
                "id_table": "",
                "uuid_addition": "",
                "reste_annonce_centimes": "400",
                "cle_idempotence_paiement": str(uuid_module.uuid4()),
                "facon": "montant",
                "moyen": "espece",
                "montant_centimes": "100",
                f"repid-{self.cafe.uuid}--{self.prix_du_cafe.uuid}": "2",
            },
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        return (
            Vente.objects.filter(
                statut=Vente.Statut.EN_ATTENTE, reglements__isnull=False
            )
            .distinct()
            .get()
        )

    def _mettre_une_vente_en_pause(self):
        """Un cafe en pause au comptoir. / One coffee paused at the counter."""
        reponse = self.client_http.post(
            "/laboutik/pause/mettre_en_pause/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                "id_table": "",
                "type_app": "unknown",
                f"repid-{self.cafe.uuid}--{self.prix_du_cafe.uuid}": "1",
            },
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    def _cloturer(self, forcer=None):
        donnees = {"uuid_pv": str(self.salle.uuid)}
        if forcer is not None:
            donnees["forcer"] = forcer
        return self.client_http.post("/laboutik/caisse/cloturer/", data=donnees)

    # ------------------------------------------------------------------ #
    #  Plus de refus pendant un partage / No more refusal during a sharing
    # ------------------------------------------------------------------ #

    def test_cloture_pendant_un_partage_n_est_plus_refusee(self):
        """Une part est payee sur une table : l'alerte s'affiche avec les deux choix,
        rien n'est cloture. / A part is paid: the alert shows both choices."""
        self._vendre_au_comptoir()
        self._ajouter_une_addition_a_la_table()
        self._payer_une_part_de_la_table()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer()

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertNotIn("en cours de partage", html)
        self.assertIn('data-testid="cloture-garder"', html)
        self.assertIn('data-testid="cloture-abandonner"', html)
        self.assertIn("déjà reçu", html)
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant)

    # ------------------------------------------------------------------ #
    #  Garder / Keep
    # ------------------------------------------------------------------ #

    def test_garder_cree_la_j_et_garde_additions_pauses_tables(self):
        """« garder » : une J de plus ; l'addition, sa part payee et la pause restent ;
        la table occupee par l'addition reste occupee, l'autre se libere.
        / "garder": one more J; bill, paid part and pause stay; the table with a bill
        stays occupied, the other one is freed."""
        self._vendre_au_comptoir()
        vente = self._ajouter_une_addition_a_la_table()
        self._payer_une_part_de_la_table()
        self._mettre_une_vente_en_pause()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer="garder")

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant + 1)
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
        self.assertEqual(Reglement.objects.filter(vente=vente).count(), 1)
        self.assertTrue(ventes_en_pause_du_lieu().exists())
        self.table.refresh_from_db()
        self.assertNotEqual(self.table.statut, Table.LIBRE)
        self.table_sans_addition.refresh_from_db()
        self.assertEqual(self.table_sans_addition.statut, Table.LIBRE)

    def test_garder_sans_rien_a_cloturer_repond_aucune_vente(self):
        """Ni vente reglee ni part recue : 400 « Aucune vente à clôturer », l'addition
        reste, aucune J. / Nothing to close: 400, the bill stays, no J."""
        vente = self._ajouter_une_addition_a_la_table()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer="garder")

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("Aucune vente à clôturer", reponse.content.decode())
        self.assertEqual(reponse["HX-Retarget"], "#messages")
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant)

    def test_garder_deux_fois_ne_cree_qu_une_j(self):
        """Double appui : la 2e requete ne trouve plus rien a cloturer.
        / Double tap: the second request finds nothing left to close."""
        self._vendre_au_comptoir()
        self._ajouter_une_addition_a_la_table()
        self._payer_une_part_de_la_table()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        premiere_reponse = self._cloturer(forcer="garder")
        deuxieme_reponse = self._cloturer(forcer="garder")

        self.assertEqual(premiere_reponse.status_code, 200)
        self.assertEqual(deuxieme_reponse.status_code, 400)
        self.assertIn("Aucune vente à clôturer", deuxieme_reponse.content.decode())
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant + 1)

    # ------------------------------------------------------------------ #
    #  Abandonner / Give up
    # ------------------------------------------------------------------ #

    def test_abandonner_comportement_actuel(self):
        """« abandonner » : addition annulee, pause supprimee, table libre, J creee.
        / "abandonner": bill cancelled, pause deleted, table free, J created."""
        self._vendre_au_comptoir()
        vente = self._ajouter_une_addition_a_la_table()
        self._mettre_une_vente_en_pause()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer="abandonner")

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.ANNULEE)
        self.assertFalse(ventes_en_pause_du_lieu().exists())
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant + 1)
        # Les 2 burgers servis sans etre payes sortent du stock en perte.
        # / The 2 burgers served unpaid leave the stock as a loss.
        mouvement = MouvementStock.objects.get(stock=self.stock_du_burger)
        self.assertEqual(mouvement.type_mouvement, TypeMouvement.PE)
        self.assertEqual(mouvement.quantite, -2)
        self.assertIn(self.table.name, mouvement.motif)
        self.stock_du_burger.refresh_from_db()
        self.assertEqual(self.stock_du_burger.quantite, 8)

    def test_abandonner_la_j_ne_liste_pas_les_additions_qu_elle_abandonne(self):
        """« abandonner » : l'abandon a lieu AVANT la J. Le bloc « Additions ouvertes »
        de la J ne liste donc pas la Table 9 (sa vente est annulee), et la table est libre.
        Avec « garder », la meme addition est listee.
        / "abandonner" runs BEFORE the J: its open-bills block does not list Table 9.
        With "garder", the same bill is listed."""
        self._vendre_au_comptoir()
        vente = self._ajouter_une_addition_a_la_table()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer="abandonner")

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant + 1)
        la_j = ClotureCaisse.objects.order_by("-numero_sequentiel").first()
        additions_listees = la_j.rapport_json["additions_ouvertes"]
        self.assertEqual(additions_listees["nombre"], 0, additions_listees)
        tables_listees = [ligne["table"] for ligne in additions_listees["additions"]]
        self.assertNotIn(self.table.name, tables_listees)
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.ANNULEE)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)

    def test_garder_la_j_liste_l_addition_gardee(self):
        """« garder » : l'addition reste ouverte, la J la liste. Temoin du test
        precedent. / "garder": the bill stays open, the J lists it."""
        self._vendre_au_comptoir()
        self._ajouter_une_addition_a_la_table()

        self._cloturer(forcer="garder")

        la_j = ClotureCaisse.objects.order_by("-numero_sequentiel").first()
        additions_listees = la_j.rapport_json["additions_ouvertes"]
        tables_listees = [ligne["table"] for ligne in additions_listees["additions"]]
        self.assertEqual(tables_listees, [self.table.name])

    def test_forcer_1_vaut_abandonner(self):
        """L'ancienne valeur « 1 » abandonne comme « abandonner ».
        / The legacy "1" value gives up like "abandonner"."""
        self._vendre_au_comptoir()
        vente = self._ajouter_une_addition_a_la_table()

        reponse = self._cloturer(forcer="1")

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.ANNULEE)

    def test_forcer_inconnu_400(self):
        """Une valeur inconnue est refusee par le serializer, rien n'est cloture.
        / An unknown value is refused by the serializer, nothing is closed."""
        self._vendre_au_comptoir()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer="peut-etre")

        self.assertEqual(reponse.status_code, 400)
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant)

    # ------------------------------------------------------------------ #
    #  L'alerte / The alert
    # ------------------------------------------------------------------ #

    def test_alerte_liste_les_additions_partagees_du_comptoir(self):
        """Une addition du comptoir avec une part payee (sans table) est dans l'alerte,
        avec son reste et ce qui est deja recu.
        / A counter bill with a paid part (no table) is listed with remainder and
        amount already received."""
        self._vendre_au_comptoir()
        self._commencer_un_partage_au_comptoir()

        reponse = self._cloturer()

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertIn('data-testid="cloture-additions-du-comptoir"', html)
        self.assertIn("déjà reçu", html)
        self.assertIn('data-testid="cloture-garder"', html)

    # ------------------------------------------------------------------ #
    #  Sans aucune vente reglee / With no settled sale
    # ------------------------------------------------------------------ #

    def _ecran_ventes(self):
        """L'ecran Ventes de la salle, tel que la caisse le demande.
        / The room's Sales screen, as the register asks for it."""
        reponse = self.client_http.get(
            f"/laboutik/caisse/recap-en-cours/?uuid_pv={self.salle.uuid}"
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        return reponse.content.decode()

    def test_ecran_ventes_sans_vente_propose_la_cloture_si_une_table_est_ouverte(self):
        """Aucune vente reglee, mais une addition de table sans part : l'ecran dit
        « Aucune vente depuis la dernière clôture » ET propose « Clôturer toutes les
        caisses », avec sa confirmation. Sinon la table ne pourrait jamais etre
        abandonnee.
        / No settled sale but an open table bill: the closure button and its
        confirmation are offered, so the table can be given up."""
        self._ajouter_une_addition_a_la_table()

        html = self._ecran_ventes()

        self.assertIn('data-testid="recap-aucune-vente"', html)
        self.assertIn('data-testid="recap-ventes-ouvertes-sans-vente"', html)
        self.assertIn('data-testid="btn-cloture-caisse"', html)
        self.assertIn('data-testid="cloture-confirmation"', html)

    def test_ecran_ventes_sans_vente_propose_la_cloture_si_une_vente_est_en_pause(self):
        """Aucune vente reglee, une vente en pause : la cloture est proposee (elle
        permet de supprimer la pause). / A paused sale: the closure is offered."""
        self._mettre_une_vente_en_pause()

        html = self._ecran_ventes()

        self.assertIn('data-testid="recap-aucune-vente"', html)
        self.assertIn('data-testid="btn-cloture-caisse"', html)

    def test_ecran_ventes_sans_vente_ne_propose_pas_la_cloture_pour_une_table_deja_payee_en_partie(
        self,
    ):
        """Une table gardee hier avec une part payee (marquee par la J), aucune vente
        depuis : rien ne peut etre abandonne (une addition avec une part ne l'est
        jamais). L'ecran Ventes ne propose donc pas la cloture.
        / A table kept with a paid part (flagged by the J), no sale since: nothing can
        be given up, so the closure is not offered."""
        self._vendre_au_comptoir()
        vente = self._ajouter_une_addition_a_la_table()
        self._payer_une_part_de_la_table()
        reponse_de_la_j = self._cloturer(forcer="garder")
        self.assertEqual(reponse_de_la_j.status_code, 200)
        self.assertTrue(
            Reglement.objects.filter(
                vente=vente, cloture_de_l_avance__isnull=False
            ).exists()
        )

        html = self._ecran_ventes()

        self.assertIn('data-testid="recap-aucune-vente"', html)
        self.assertNotIn('data-testid="btn-cloture-caisse"', html)
        self.assertNotIn('data-testid="cloture-confirmation"', html)

    def test_ecran_ventes_sans_vente_ni_addition_ne_propose_pas_la_cloture(self):
        """Rien d'ouvert et aucune vente : pas de bouton de cloture, rien a clore.
        / Nothing open and no sale: no closure button."""
        html = self._ecran_ventes()

        self.assertIn('data-testid="recap-aucune-vente"', html)
        self.assertNotIn('data-testid="recap-ventes-ouvertes-sans-vente"', html)
        self.assertNotIn('data-testid="btn-cloture-caisse"', html)
        self.assertNotIn('data-testid="cloture-confirmation"', html)

    def test_abandonner_sans_aucune_vente_libere_la_table_sans_creer_de_j(self):
        """Aucune vente reglee, une addition de table sans part : « abandonner »
        annule la vente, libere la table, sort le stock en perte, et ne cree aucune
        J (il n'y a rien a clore). Le message le dit.
        / No settled sale: "abandonner" cancels the bill, frees the table, books the
        stock loss and creates no J."""
        vente = self._ajouter_une_addition_a_la_table()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer="abandonner")

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertIn("ont été abandonnées", html)
        # Le message remplace l'alerte dans #messages : l'ecran Ventes reste dessous.
        # / The message replaces the alert in #messages; the Sales screen stays.
        self.assertEqual(reponse["HX-Retarget"], "#messages")
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.ANNULEE)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant)
        mouvement = MouvementStock.objects.get(stock=self.stock_du_burger)
        self.assertEqual(mouvement.type_mouvement, TypeMouvement.PE)
        self.assertEqual(mouvement.quantite, -2)
