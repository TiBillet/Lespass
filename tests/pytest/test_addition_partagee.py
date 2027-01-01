"""
tests/pytest/test_addition_partagee.py — Partager une addition entre plusieurs personnes.
/ Sharing a bill between several people.

LOCALISATION : tests/pytest/test_addition_partagee.py

CE QUI EST COUVERT / WHAT IS COVERED :
- L'ecran de partage (PartageViewSet.ouvrir) : page pleine, refus.
- Une part « articles », « montant » ou « le reste » (payer_une_part) : un reglement
  sur la vente EN_ATTENTE de l'addition, les lignes des articles payes, les refus
  (part trop grande, article deja paye, reste modifie, moyen non accepte).
- La derniere part : la vente est encaissee, la table liberee.
- Le service direct : la 1re part cree l'addition sans table ; la caisse rouvre son
  partage seulement avec ?partage=<uuid> (bouton Reprendre de l'ecran Ventes).
- Le bon de preparation : au comptoir, la 1re part l'envoie ; les suivantes, non.
- Les gardes : payer() refuse une addition en cours de partage ; la cloture la liste dans son alerte.
- La tuile « Partager » de l'ecran des moyens de paiement.

Lancement / Run:
    poetry run pytest tests/pytest/test_addition_partagee.py -v
"""

import sys

sys.path.insert(0, "/DjangoFiles")

import django

django.setup()

import logging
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
from BaseBillet.models_vente import PartDesArticles, Reglement, Vente
from BaseBillet.services_vente import EgaliteDeVenteRompue
from laboutik.models import (
    EnvoiEnPreparation,
    ImprimanteDeCategorie,
    PointDeVente,
    Printer,
    ResponsableCaisse,
    Table,
)
from laboutik.printing.tasks import imprimer_commande
from laboutik.services_addition_partagee import (
    articles_du_partage_de_la_vente,
    cle_d_article,
)
from laboutik.services_table import (
    resume_de_l_addition,
    vente_de_l_addition_de_la_table,
)
from tests.pytest.test_impression_scenarios import TicketsSortis


class TestAdditionPartagee(FastTenantTestCase):
    """
    Une addition, plusieurs parts.
    / One bill, several parts.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_addition_partagee"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-addition-partagee.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """Champ requis sur Client. / Required field on Client."""
        tenant.name = "Test Addition Partagee"

    def setUp(self):
        """Un burger a 14 €, un cafe a 2 €, une salle et Table 7. Pas d'imprimante :
        rien n'attend d'envoi en preparation.
        / A 14 € burger, a 2 € coffee, a room and Table 7. No printer."""
        connection.set_tenant(self.tenant)

        configuration = Configuration.get_solo()
        configuration.module_caisse = True
        configuration.save()

        self.categorie = CategorieProduct.objects.create(name="Carte test partage")
        self.burger = Product.objects.create(
            name="Burger test partage",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_du_burger = Price.objects.create(
            product=self.burger, name="Assiette", prix=Decimal("14.00"), publish=True
        )
        self.cafe = Product.objects.create(
            name="Cafe test partage",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_du_cafe = Price.objects.create(
            product=self.cafe, name="Tasse", prix=Decimal("2.00"), publish=True
        )
        self.consigne = Product.objects.create(
            name="Retour gobelet test partage",
            methode_caisse=Product.RETOUR_CONSIGNE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_de_la_consigne = Price.objects.create(
            product=self.consigne, name="Gobelet", prix=Decimal("-1.00"), publish=True
        )

        self.salle = PointDeVente.objects.create(
            name="Salle test partage",
            comportement=PointDeVente.RESTAURANT,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.salle.products.add(self.burger, self.cafe, self.consigne)
        self.comptoir = PointDeVente.objects.create(
            name="Comptoir test partage",
            comportement=PointDeVente.DIRECT,
            service_direct=True,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.comptoir.products.add(self.burger, self.cafe, self.consigne)
        self.table = Table.objects.create(name="Table 7 test partage")

        self.caissier, _caissier_cree = TibilletUser.objects.get_or_create(
            email="caissier-partage@tibillet.localhost",
            defaults={
                "username": "caissier-partage@tibillet.localhost",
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

        self.cle_du_burger = cle_d_article(self.prix_du_burger.uuid, 1400)
        self.cle_du_cafe = cle_d_article(self.prix_du_cafe.uuid, 200)

    # ------------------------------------------------------------------ #
    #  Outils / Helpers
    # ------------------------------------------------------------------ #

    def _ajouter_a_la_table(self, articles):
        """« Ajouter a la table » avec articles = [(produit, prix, quantite)].
        / Add-to-table POST."""
        donnees = {
            "uuid_pv": str(self.salle.uuid),
            "id_table": str(self.table.uuid),
            "type_app": "unknown",
        }
        for produit, prix, quantite in articles:
            donnees[f"repid-{produit.uuid}--{prix.uuid}"] = str(quantite)
        reponse = self.client_http.post(
            "/laboutik/commande/ajouter_a_la_table/", data=donnees
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    def _table_a_34_euros(self):
        """2 burgers et 3 cafes sur la table : 34 €. / 2 burgers, 3 coffees: 34 €."""
        self._ajouter_a_la_table(
            [(self.burger, self.prix_du_burger, 2), (self.cafe, self.prix_du_cafe, 3)]
        )

    def _payer_une_part(
        self,
        facon,
        moyen,
        reste_annonce,
        montant=0,
        quantites=None,
        cle=None,
        avec_table=True,
        uuid_addition="",
        panier=None,
    ):
        """POST d'une part (#partage-form). / POST of one part."""
        donnees = {
            "uuid_pv": str(self.salle.uuid if avec_table else self.comptoir.uuid),
            "type_app": "unknown",
            "id_table": str(self.table.uuid) if avec_table else "",
            "uuid_addition": uuid_addition,
            "reste_annonce_centimes": str(reste_annonce),
            "cle_idempotence_paiement": str(cle or uuid_module.uuid4()),
            "facon": facon,
            "moyen": moyen,
            "montant_centimes": str(montant),
        }
        for cle_d_un_article, quantite in (quantites or {}).items():
            donnees[f"quantite_{cle_d_un_article}"] = str(quantite)
        for produit, prix, quantite in panier or []:
            donnees[f"repid-{produit.uuid}--{prix.uuid}"] = str(quantite)
        return self.client_http.post("/laboutik/partage/payer_une_part/", data=donnees)

    def _vente_de_la_table(self):
        return vente_de_l_addition_de_la_table(self.table)

    # ------------------------------------------------------------------ #
    #  Ouvrir / Open
    # ------------------------------------------------------------------ #

    def test_ouvrir_affiche_la_page_pleine_avec_le_reste(self):
        """L'ecran de partage d'une table montre ses articles et son reste.
        / The table's sharing screen shows its articles and remainder."""
        self._table_a_34_euros()

        reponse = self.client_http.post(
            "/laboutik/partage/ouvrir/",
            data={"uuid_pv": str(self.salle.uuid), "id_table": str(self.table.uuid)},
        )

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertIn('data-testid="partage-addition"', html)
        self.assertIn('data-reste-centimes="3400"', html)
        self.assertIn("Burger test partage", html)
        self.assertNotIn("card-modal", html)

    def test_ouvrir_nomme_chaque_stepper_par_son_article(self):
        """Le lecteur d'ecran entend le nom de l'article sur chaque stepper : le
        groupe porte « Quantité de Burger test partage dans cette part ».
        / Each stepper group is named after its article for screen readers."""
        self._table_a_34_euros()

        reponse = self.client_http.post(
            "/laboutik/partage/ouvrir/",
            data={"uuid_pv": str(self.salle.uuid), "id_table": str(self.table.uuid)},
        )

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertIn(
            'aria-label="Quantité de Burger test partage dans cette part"', html
        )
        self.assertNotIn('aria-label="Quantité de  dans cette part"', html)

    def test_ouvrir_les_trois_facons_sont_un_groupe_de_boutons_presses(self):
        """« Articles », « Montant », « Le reste » : un groupe de boutons a choix
        unique (role="group", aria-pressed), pas des onglets sans panneau. A
        l'ouverture d'une table, « Articles » est choisi.
        / The three modes are a group of pressed buttons; "Articles" is chosen."""
        self._table_a_34_euros()

        reponse = self.client_http.post(
            "/laboutik/partage/ouvrir/",
            data={"uuid_pv": str(self.salle.uuid), "id_table": str(self.table.uuid)},
        )

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertIn(
            'role="group" aria-label="Comment payer cette part" '
            'data-testid="partage-facons"',
            html,
        )
        self.assertNotIn('role="tablist"', html)
        self.assertNotIn('role="tab"', html)
        self.assertIn(
            'data-facon="articles" aria-pressed="true" '
            'data-testid="partage-facon-articles"',
            html,
        )
        self.assertIn(
            'data-facon="montant" aria-pressed="false" '
            'data-testid="partage-facon-montant"',
            html,
        )
        self.assertIn(
            'data-facon="reste" aria-pressed="false" '
            'data-testid="partage-facon-reste"',
            html,
        )

    def test_ouvrir_refuse_une_table_avec_un_panier_en_cours(self):
        """On partage l'addition, pas un panier a moitie commande.
        / The bill is shared, not a half-ordered cart."""
        self._table_a_34_euros()

        reponse = self.client_http.post(
            "/laboutik/partage/ouvrir/",
            data={
                "uuid_pv": str(self.salle.uuid),
                "id_table": str(self.table.uuid),
                f"repid-{self.cafe.uuid}--{self.prix_du_cafe.uuid}": "1",
            },
        )

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("abord le panier à la table", reponse.content.decode())

    def test_ouvrir_refuse_un_retour_de_consigne(self):
        """Un retour de consigne ne se partage pas. / A deposit return is not shared."""
        reponse = self.client_http.post(
            "/laboutik/partage/ouvrir/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                f"repid-{self.consigne.uuid}--{self.prix_de_la_consigne.uuid}": "1",
            },
        )

        self.assertEqual(reponse.status_code, 400)

    # ------------------------------------------------------------------ #
    #  Une part / One part
    # ------------------------------------------------------------------ #

    def test_part_par_articles_ecrit_un_reglement_sans_nouvelle_ligne(self):
        """1 burger en CB : un reglement de 14 €, la vente reste en attente. Les lignes
        existent depuis « Ajouter et envoyer » : la part n'en ecrit aucune.
        / 1 burger by card: a 14 € payment, no new line (written at order time)."""
        self._table_a_34_euros()
        vente = self._vente_de_la_table()
        nombre_de_lignes_avant = LigneArticle.objects.filter(vente=vente).count()
        cle_de_la_part = uuid_module.uuid4()

        reponse = self._payer_une_part(
            "articles",
            "carte_bancaire",
            3400,
            quantites={self.cle_du_burger: 1},
            cle=cle_de_la_part,
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
        reglement = Reglement.objects.get(uuid=cle_de_la_part)
        self.assertEqual(reglement.vente_id, vente.pk)
        self.assertEqual(reglement.montant, 1400)
        self.assertEqual(reglement.moyen, PaymentMethod.CC)
        self.assertEqual(
            LigneArticle.objects.filter(vente=vente).count(), nombre_de_lignes_avant
        )
        self.assertEqual(resume_de_l_addition(self.table)["reste_centimes"], 2000)
        # Le bandeau lit les lignes, moins les unites payees par la part : il ne
        # montre plus le burger paye. / The banner hides the paid burger.
        self.assertEqual(resume_de_l_addition(self.table)["total_centimes"], 2000)

    def test_part_par_articles_note_ses_unites_sans_couper_la_ligne(self):
        """Le burger paye est note par une PartDesArticles (1 unite, sur la ligne des
        2 burgers). La ligne garde ses 2 burgers : elle n'est jamais coupee. Il reste
        1 burger a payer sur l'ecran de partage.
        / The paid burger is recorded by a PartDesArticles; the line keeps its 2 units."""
        self._table_a_34_euros()
        cle_de_la_part = uuid_module.uuid4()

        self._payer_une_part(
            "articles",
            "carte_bancaire",
            3400,
            quantites={self.cle_du_burger: 1},
            cle=cle_de_la_part,
        )

        vente = self._vente_de_la_table()
        part = PartDesArticles.objects.get(reglement_id=cle_de_la_part)
        self.assertEqual(part.quantite, 1)
        self.assertEqual(part.ligne.vente_id, vente.pk)
        self.assertEqual(part.ligne.pricesold.price, self.prix_du_burger)
        self.assertEqual(part.ligne.qty, 2)
        groupe_du_burger = None
        for groupe in articles_du_partage_de_la_vente(vente):
            if groupe["cle"] == self.cle_du_burger:
                groupe_du_burger = groupe
        self.assertEqual(groupe_du_burger["quantite_restante"], 1)
        self.assertEqual(groupe_du_burger["quantite_payee"], 1)

    def test_part_par_montant_n_ecrit_qu_un_reglement(self):
        """10 € en especes : un reglement, aucune ligne.
        / 10 € cash: one payment, no line."""
        self._table_a_34_euros()
        cle_de_la_part = uuid_module.uuid4()

        reponse = self._payer_une_part(
            "montant", "espece", 3400, montant=1000, cle=cle_de_la_part
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        self.assertEqual(Reglement.objects.get(uuid=cle_de_la_part).montant, 1000)
        self.assertFalse(
            LigneArticle.objects.filter(uuid_transaction=cle_de_la_part).exists()
        )
        self.assertEqual(resume_de_l_addition(self.table)["reste_centimes"], 2400)

    def test_part_payee_annonce_son_montant_a_la_francaise(self):
        """Le bandeau de la part payee ecrit le montant comme le reste de la caisse :
        « Part payée : 10,00 € en espèce. » (virgule, espace insecable), jamais
        « 10.00 € ».
        / The paid-part banner writes the amount French style, like the rest of the UI."""
        self._table_a_34_euros()

        reponse = self._payer_une_part("montant", "espece", 3400, montant=1000)

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertIn('data-testid="partage-message-succes"', html)
        self.assertIn("Part payée : 10,00\u00a0€ en", html)
        self.assertNotIn("10.00", html)

    def test_part_plus_grande_que_le_reste_est_refusee(self):
        """50 € sur une addition de 34 € : refus, rien n'est ecrit.
        / 50 € on a 34 € bill: refused, nothing written."""
        self._table_a_34_euros()

        reponse = self._payer_une_part("montant", "espece", 3400, montant=5000)

        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(Reglement.objects.exists())

    def test_article_deja_paye_ne_peut_plus_etre_choisi(self):
        """Les 2 burgers sont payes : un 3e burger est refuse.
        / Both burgers are paid: a 3rd one is refused."""
        self._table_a_34_euros()
        self._payer_une_part(
            "articles", "carte_bancaire", 3400, quantites={self.cle_du_burger: 2}
        )

        reponse = self._payer_une_part(
            "articles", "carte_bancaire", 600, quantites={self.cle_du_burger: 1}
        )

        self.assertEqual(reponse.status_code, 400)
        self.assertEqual(Reglement.objects.count(), 1)

    def test_reste_annonce_different_est_refuse(self):
        """L'ecran annonce 30 € de reste, l'addition en doit 34 : refus.
        / The screen shows 30 € left, the bill owes 34 €: refused."""
        self._table_a_34_euros()

        reponse = self._payer_une_part("montant", "espece", 3000, montant=1000)

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("L&#x27;addition a changé", reponse.content.decode())
        self.assertFalse(Reglement.objects.exists())

    def test_moyen_cashless_est_refuse(self):
        """Une part ne se paie pas par carte cashless. / No cashless for a part."""
        self._table_a_34_euros()

        reponse = self._payer_une_part("montant", "nfc", 3400, montant=1000)

        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(Reglement.objects.exists())

    def test_meme_cle_ne_cree_qu_une_part(self):
        """Un double envoi de la meme part n'ajoute pas un 2e reglement.
        / A double submit of the same part adds no 2nd payment."""
        self._table_a_34_euros()
        cle_de_la_part = uuid_module.uuid4()

        self._payer_une_part(
            "montant", "espece", 3400, montant=1000, cle=cle_de_la_part
        )
        self._payer_une_part(
            "montant", "espece", 3400, montant=1000, cle=cle_de_la_part
        )

        self.assertEqual(Reglement.objects.count(), 1)

    # ------------------------------------------------------------------ #
    #  Derniere part / Last part
    # ------------------------------------------------------------------ #

    def test_derniere_part_incoherente_affiche_la_page_sans_erreur_500(self):
        """
        La derniere part : `encaisser_vente` leve EgaliteDeVenteRompue (reglements et
        lignes ne tiennent pas). La page du partage revient avec un message (400) ;
        le bloc atomic a tout annule, la part comprise.
        / Last part with broken equality: the sharing page comes back (400), all
        rolled back, the part included.
        """
        self._table_a_34_euros()
        vente = self._vente_de_la_table()

        with mock.patch(
            "laboutik.validation_des_lignes.encaisser_vente",
            side_effect=EgaliteDeVenteRompue("egalite rompue"),
        ):
            reponse = self._payer_une_part("reste", "espece", 3400)

        self.assertEqual(reponse.status_code, 400, reponse.content.decode()[:500])
        self.assertIn("incohérente", reponse.content.decode())
        self.assertFalse(Reglement.objects.exists())
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)

    def test_derniere_part_encaisse_la_vente_et_libere_la_table(self):
        """1 burger en CB, 10 € en especes, le reste en cheque : la vente est encaissee,
        avec trois reglements qui font 34 €, et la table est libre.
        / Burger by card, 10 € cash, the rest by cheque: settled, table free."""
        self._table_a_34_euros()
        vente = self._vente_de_la_table()

        self._payer_une_part(
            "articles", "carte_bancaire", 3400, quantites={self.cle_du_burger: 1}
        )
        self._payer_une_part("montant", "espece", 2000, montant=1000)
        reponse = self._payer_une_part("reste", "CH", 1000)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        self.assertIn('data-testid="paiement-succes"', reponse.content.decode())
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertIsNotNone(vente.numero)
        somme_des_reglements = 0
        for reglement in Reglement.objects.filter(vente=vente):
            somme_des_reglements += reglement.montant
        self.assertEqual(somme_des_reglements, 3400)
        somme_des_lignes = 0
        for ligne in LigneArticle.objects.filter(vente=vente):
            somme_des_lignes += ligne.total_catalogue
        self.assertEqual(somme_des_lignes, 3400)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)

    # ------------------------------------------------------------------ #
    #  Service direct / Direct service
    # ------------------------------------------------------------------ #

    def test_service_direct_premiere_part_cree_l_addition_sans_table(self):
        """Comptoir : la 1re part fait du panier une addition sans table.
        / Counter: the 1st part turns the cart into a table-less bill."""
        reponse = self._payer_une_part(
            "montant",
            "espece",
            2800,
            montant=1000,
            avec_table=False,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente = Vente.objects.get(statut=Vente.Statut.EN_ATTENTE)
        self.assertIsNone(vente.table)
        self.assertEqual(vente.point_de_vente, self.comptoir)
        self.assertIn(f'value="{vente.uuid}"', reponse.content.decode())

    def test_service_direct_premiere_part_ecrit_les_lignes_du_panier(self):
        """Comptoir : la 1re part ecrit les lignes du panier dans la vente, au statut O,
        avec un uuid d'envoi, comme « Ajouter et envoyer ».
        / Counter: the 1st part writes the cart's lines, like "Add and send"."""
        self._payer_une_part(
            "montant",
            "espece",
            2800,
            montant=1000,
            avec_table=False,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        vente = Vente.objects.get(statut=Vente.Statut.EN_ATTENTE)
        ligne = LigneArticle.objects.get(vente=vente)
        self.assertIsNotNone(ligne.uuid_transaction)
        self.assertEqual(ligne.status, LigneArticle.CREATED)
        self.assertEqual(ligne.total_catalogue, 2800)

    def test_part_par_articles_liste_ses_articles(self):
        """La page liste les articles payes par chaque part (ses PartDesArticles).
        / The page lists the items paid by each part."""
        self._table_a_34_euros()

        reponse = self._payer_une_part(
            "articles",
            "carte_bancaire",
            3400,
            quantites={self.cle_du_burger: 1},
        )

        self.assertIn("1 × Burger test partage", reponse.content.decode())

    def _premiere_part_au_comptoir(self):
        """10 € payes sur un panier de 2 burgers au comptoir ; renvoie la vente.
        / 10 € paid on a 2-burger counter cart; returns the sale."""
        self._payer_une_part(
            "montant",
            "espece",
            2800,
            montant=1000,
            avec_table=False,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )
        return Vente.objects.get(statut=Vente.Statut.EN_ATTENTE)

    def test_la_caisse_ne_rouvre_plus_le_partage_toute_seule(self):
        """Une addition du comptoir en partie payee ne rouvre pas la page au chargement :
        elle attend dans l'ecran Ventes.
        / A partly paid counter bill no longer reopens on load."""
        self._premiere_part_au_comptoir()

        reponse = self.client_http.get(
            "/laboutik/caisse/point_de_vente/", {"uuid_pv": str(self.comptoir.uuid)}
        )

        self.assertNotIn('data-testid="partage-reprise"', reponse.content.decode())

    def test_la_caisse_rouvre_le_partage_demande(self):
        """?partage=<uuid> : la page de partage se rouvre au chargement.
        / ?partage=<uuid>: the sharing page reopens on load."""
        vente = self._premiere_part_au_comptoir()

        reponse = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {"uuid_pv": str(self.comptoir.uuid), "partage": str(vente.uuid)},
        )

        html = reponse.content.decode()
        self.assertIn('data-testid="partage-reprise"', html)
        self.assertIn(str(vente.uuid), html)

    def test_un_partage_d_un_autre_point_de_vente_ne_se_rouvre_pas(self):
        """?partage=<uuid> sur la caisse de la salle : rien.
        / Another point of sale: nothing reopens."""
        vente = self._premiere_part_au_comptoir()

        reponse = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {"uuid_pv": str(self.salle.uuid), "partage": str(vente.uuid)},
        )

        self.assertNotIn('data-testid="partage-reprise"', reponse.content.decode())

    def test_un_partage_commence_au_comptoir_peut_etre_quitte(self):
        """Apres une part au comptoir, la page propose « Reprendre plus tard ».
        / After a counter part, the page offers "Resume later"."""
        reponse = self._payer_une_part(
            "montant",
            "espece",
            2800,
            montant=1000,
            avec_table=False,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        html = reponse.content.decode()
        self.assertIn('data-testid="partage-quitter"', html)
        self.assertIn("Reprendre plus tard", html)

    def test_service_direct_derniere_part_encaisse(self):
        """Comptoir : 10 € puis le reste, la vente est encaissee.
        / Counter: 10 € then the rest, the sale is settled."""
        self._payer_une_part(
            "montant",
            "espece",
            2800,
            montant=1000,
            avec_table=False,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )
        vente = Vente.objects.get(statut=Vente.Statut.EN_ATTENTE)

        reponse = self._payer_une_part(
            "reste",
            "carte_bancaire",
            1800,
            avec_table=False,
            uuid_addition=str(vente.uuid),
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        statuts_des_lignes = set(
            LigneArticle.objects.filter(vente=vente).values_list("status", flat=True)
        )
        self.assertEqual(statuts_des_lignes, {LigneArticle.VALID})

    # ------------------------------------------------------------------ #
    #  Le bon de preparation / The preparation ticket
    # ------------------------------------------------------------------ #

    def _brancher_la_cuisine(self, point_de_vente):
        """Les articles de ce point de vente partent en cuisine. Les tickets sortent tout
        de suite de l'imprimante Mock ; le test les lit dans `self.tickets`.
        / This point of sale's items go to the kitchen; tickets land in `self.tickets`."""
        self.cuisine = Printer.objects.create(
            name="CUISINE", printer_type=Printer.MOCK
        )
        ImprimanteDeCategorie.objects.create(
            printer=self.cuisine,
            categorie=self.categorie,
            point_de_vente=point_de_vente,
        )

        self.tickets = TicketsSortis()
        journal_du_mock = logging.getLogger("laboutik.printing.mock")
        niveau_habituel = journal_du_mock.level
        journal_du_mock.setLevel(logging.INFO)
        journal_du_mock.addHandler(self.tickets)
        self.addCleanup(journal_du_mock.setLevel, niveau_habituel)
        self.addCleanup(journal_du_mock.removeHandler, self.tickets)

        def imprimer_tout_de_suite(*args, **kwargs):
            resultat = imprimer_commande.apply(args=args, kwargs=kwargs)
            connection.set_tenant(self.tenant)
            return resultat

        remplacement = mock.patch.object(
            imprimer_commande, "delay", side_effect=imprimer_tout_de_suite
        )
        remplacement.start()
        self.addCleanup(remplacement.stop)

    def _part_au_comptoir(self, facon, moyen, reste_annonce, **champs):
        """Une part au comptoir, et ce qui part apres le commit.
        / A counter part, and what runs after the commit."""
        with self.captureOnCommitCallbacks(execute=True):
            return self._payer_une_part(
                facon, moyen, reste_annonce, avec_table=False, **champs
            )

    def test_le_bon_part_a_la_premiere_part_et_pas_aux_suivantes(self):
        """2 burgers : 10 €, puis 5 €, puis le reste. Un seul bon, a la 1re part.
        / 2 burgers: 10 €, then 5 €, then the rest. One ticket, at the 1st part."""
        self._brancher_la_cuisine(self.comptoir)

        premiere_reponse = self._part_au_comptoir(
            "montant",
            "espece",
            2800,
            montant=1000,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        vente = Vente.objects.get(statut=Vente.Statut.EN_ATTENTE)
        envoi = EnvoiEnPreparation.objects.get()
        self.assertEqual(envoi.vente, vente)
        self.assertEqual(
            envoi.uuid_de_l_envoi, LigneArticle.objects.get().uuid_transaction
        )
        html_de_la_premiere_part = premiere_reponse.content.decode()
        self.assertIn("Part payée : 10,00\u00a0€ en", html_de_la_premiere_part)
        self.assertIn(". Commande n° 1.</span>", html_de_la_premiere_part)
        (ticket,) = self.tickets.de(self.cuisine)
        self.assertIn("2 x Burger test partage", ticket)

        deuxieme_reponse = self._part_au_comptoir(
            "montant", "espece", 1800, montant=500, uuid_addition=str(vente.uuid)
        )
        html_de_la_deuxieme_part = deuxieme_reponse.content.decode()
        self.assertIn("Part payée : 5,00\u00a0€ en", html_de_la_deuxieme_part)
        self.assertNotIn("Commande n°", html_de_la_deuxieme_part)

        derniere_reponse = self._part_au_comptoir(
            "reste", "carte_bancaire", 1300, uuid_addition=str(vente.uuid)
        )
        html_de_la_derniere_part = derniere_reponse.content.decode()
        self.assertIn(
            'data-testid="paiement-succes-commande"', html_de_la_derniere_part
        )
        self.assertIn("Commande n° 1", html_de_la_derniere_part)
        self.assertIn("Envoyée : CUISINE", html_de_la_derniere_part)
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(EnvoiEnPreparation.objects.get(), envoi)
        self.assertEqual(len(self.tickets.textes), 1)

    def test_offrir_le_reste_au_comptoir_montre_la_commande(self):
        """Une part de 10 €, puis le mode gerant offre les 18 € restants : l'ecran de
        fin montre la commande partie a la 1re part.
        / A 10 € part, then a manager offers the rest: the order is shown."""
        self._brancher_la_cuisine(self.comptoir)
        ResponsableCaisse.objects.filter(user=self.caissier).update(edit_mode=True)
        self._part_au_comptoir(
            "montant",
            "espece",
            2800,
            montant=1000,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )
        vente = Vente.objects.get()

        with self.captureOnCommitCallbacks(execute=True):
            reponse = self.client_http.post(
                "/laboutik/partage/offrir_le_reste/",
                data={
                    "uuid_pv": str(self.comptoir.uuid),
                    "type_app": "unknown",
                    "id_table": "",
                    "uuid_addition": str(vente.uuid),
                    "reste_annonce_centimes": "1800",
                    "cle_idempotence_paiement": str(uuid_module.uuid4()),
                },
            )

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertIn('data-testid="paiement-succes-commande"', html)
        self.assertIn("Commande n° 1", html)
        self.assertEqual(len(self.tickets.textes), 1)

    def test_la_premiere_part_signale_une_imprimante_desactivee(self):
        """Le bon ne sort pas : le caissier le sait des la 1re part.
        / The ticket does not print: the cashier knows at the 1st part."""
        self._brancher_la_cuisine(self.comptoir)
        self.cuisine.active = False
        self.cuisine.save()

        reponse = self._part_au_comptoir(
            "montant",
            "espece",
            2800,
            montant=1000,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        self.assertIn(
            "Commande n° 1. Aucun ticket pour : CUISINE (imprimante désactivée).",
            reponse.content.decode(),
        )
        self.assertEqual(self.tickets.textes, [])

    def test_le_bon_de_la_premiere_part_n_a_pas_de_numero_de_vente(self):
        """La vente recoit son numero a la derniere part : le bon part avant.
        / The sale gets its number at the last part, after the ticket."""
        self._brancher_la_cuisine(self.comptoir)

        self._part_au_comptoir(
            "montant",
            "espece",
            2800,
            montant=1000,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        (ticket,) = self.tickets.de(self.cuisine)
        self.assertIn("Commande n° 1", ticket)
        self.assertNotIn("Vente n°", ticket)

    def test_une_premiere_part_qui_solde_tout_envoie_un_seul_bon(self):
        """La 1re part paie les 28 € : un bon, avec le numero de vente, et l'ecran de
        succes a la place du message.
        / The 1st part pays it all: one ticket, with the sale number, success screen."""
        self._brancher_la_cuisine(self.comptoir)

        reponse = self._part_au_comptoir(
            "reste",
            "espece",
            2800,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertIn('data-testid="paiement-succes"', html)
        self.assertIn('data-testid="paiement-succes-commande"', html)
        self.assertIn("Envoyée : CUISINE", html)
        self.assertNotIn("Part payée", html)
        vente = Vente.objects.get()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(EnvoiEnPreparation.objects.get().vente, vente)
        (ticket,) = self.tickets.de(self.cuisine)
        self.assertIn(f"Vente n° {vente.numero}", ticket)
        self.assertIn("Commande n° 1", ticket)

    def test_une_premiere_part_sans_article_a_preparer_n_envoie_rien(self):
        """La cuisine sert la salle, pas le comptoir : le message garde son texte seul.
        / The kitchen serves the room, not the counter: the message stays as is."""
        self._brancher_la_cuisine(self.salle)

        reponse = self._part_au_comptoir(
            "montant",
            "espece",
            2800,
            montant=1000,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        html = reponse.content.decode()
        self.assertIn("Part payée : 10,00\u00a0€ en", html)
        self.assertNotIn("Commande n°", html)
        self.assertEqual(EnvoiEnPreparation.objects.count(), 0)
        self.assertEqual(self.tickets.textes, [])

    def test_une_premiere_part_refusee_n_envoie_rien(self):
        """Le reste annonce est faux : refus, et rien n'est ecrit.
        / The announced remainder is wrong: refused, nothing is written."""
        self._brancher_la_cuisine(self.comptoir)

        reponse = self._part_au_comptoir(
            "montant",
            "espece",
            3000,
            montant=1000,
            panier=[(self.burger, self.prix_du_burger, 2)],
        )

        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(Vente.objects.exists())
        self.assertEqual(EnvoiEnPreparation.objects.count(), 0)
        self.assertEqual(self.tickets.textes, [])

    def test_une_premiere_part_rejouee_n_envoie_qu_un_bon(self):
        """Double appui : la meme cle deux fois. / Double tap: the same key twice."""
        self._brancher_la_cuisine(self.comptoir)
        cle_de_la_part = uuid_module.uuid4()

        for _appui in range(2):
            self._part_au_comptoir(
                "montant",
                "espece",
                2800,
                montant=1000,
                cle=cle_de_la_part,
                panier=[(self.burger, self.prix_du_burger, 2)],
            )

        self.assertEqual(Vente.objects.count(), 1)
        self.assertEqual(Reglement.objects.count(), 1)
        self.assertEqual(EnvoiEnPreparation.objects.count(), 1)
        self.assertEqual(len(self.tickets.textes), 1)

    def test_une_part_sur_une_table_n_envoie_rien_de_nouveau(self):
        """Le bon de la table est parti avec la commande. Ses parts n'envoient rien.
        / The table's ticket left with the order. Its parts send nothing."""
        self._brancher_la_cuisine(self.salle)
        with self.captureOnCommitCallbacks(execute=True):
            commande = self.client_http.post(
                "/laboutik/commande/envoyer_en_preparation/",
                data={
                    "uuid_pv": str(self.salle.uuid),
                    "id_table": str(self.table.uuid),
                    "type_app": "unknown",
                    f"repid-{self.burger.uuid}--{self.prix_du_burger.uuid}": "2",
                },
            )
        self.assertEqual(commande.status_code, 200, commande.content.decode()[:500])
        envoi_de_la_table = EnvoiEnPreparation.objects.get()

        with self.captureOnCommitCallbacks(execute=True):
            reponse = self._payer_une_part("montant", "espece", 2800, montant=1000)
            derniere_reponse = self._payer_une_part("reste", "carte_bancaire", 1800)

        html = reponse.content.decode()
        self.assertIn("Part payée : 10,00\u00a0€ en", html)
        self.assertNotIn("Commande n°", html)
        html_de_la_derniere_part = derniere_reponse.content.decode()
        self.assertIn('data-testid="paiement-succes"', html_de_la_derniere_part)
        self.assertNotIn("paiement-succes-commande", html_de_la_derniere_part)
        envoi_de_la_table.vente.refresh_from_db()
        self.assertEqual(envoi_de_la_table.vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(EnvoiEnPreparation.objects.get(), envoi_de_la_table)
        self.assertEqual(len(self.tickets.textes), 1)

    # ------------------------------------------------------------------ #
    #  Gardes / Guards
    # ------------------------------------------------------------------ #

    def test_payer_classique_refuse_une_addition_en_cours_de_partage(self):
        """Une part est payee : VALIDER (payer) refuse la table, sans rien ecrire.
        / A part is paid: payer() refuses the table, writing nothing."""
        self._table_a_34_euros()
        self._payer_une_part("montant", "espece", 3400, montant=1000)

        reponse = self.client_http.post(
            "/laboutik/paiement/payer/",
            data={
                "uuid_pv": str(self.salle.uuid),
                "id_table": str(self.table.uuid),
                "moyen_paiement": "espece",
                "given_sum": "",
                "total_attendu_addition": "3400",
            },
        )

        self.assertEqual(reponse.status_code, 400)
        self.assertIn("en cours de partage", reponse.content.decode())
        self.assertEqual(Reglement.objects.count(), 1)

    def test_cloture_pendant_un_partage_montre_l_alerte(self):
        """Une addition en partie payee ne bloque pas la cloture : l'alerte propose de
        garder ou d'abandonner. / A partly paid bill does not block the closure: the
        alert offers to keep or give up."""
        self._table_a_34_euros()
        self._payer_une_part("montant", "espece", 3400, montant=1000)

        reponse = self.client_http.post(
            "/laboutik/caisse/cloturer/", {"uuid_pv": str(self.salle.uuid)}
        )

        html = reponse.content.decode()
        self.assertEqual(reponse.status_code, 200, html[:500])
        self.assertNotIn("en cours de partage", html)
        self.assertIn('data-testid="cloture-garder"', html)

    def test_bandeau_de_la_table_montre_le_deja_paye(self):
        """Le bandeau de la table dit ce qui est paye et ce qui reste.
        / The table banner shows what is paid and what remains."""
        self._table_a_34_euros()
        self._payer_une_part("montant", "espece", 3400, montant=1000)

        reponse = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {"uuid_pv": str(self.salle.uuid), "id_table": str(self.table.uuid)},
        )

        html = reponse.content.decode()
        self.assertIn('data-testid="resto-addition-table-deja-paye"', html)
        self.assertIn('data-testid="resto-addition-table-continuer-partage"', html)

    # ------------------------------------------------------------------ #
    #  Tuile « Partager » / "Share" tile
    # ------------------------------------------------------------------ #

    def test_tuile_partager_affichee_au_comptoir(self):
        """Un panier ordinaire peut etre partage. / An ordinary cart can be shared."""
        reponse = self.client_http.post(
            "/laboutik/paiement/moyens_paiement/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                f"repid-{self.burger.uuid}--{self.prix_du_burger.uuid}": "2",
            },
        )

        self.assertIn('data-testid="paiement-btn-partager"', reponse.content.decode())

    def test_tuile_partager_absente_pour_un_retour_de_consigne(self):
        """Un retour de consigne ne se partage pas. / No sharing for a deposit return."""
        reponse = self.client_http.post(
            "/laboutik/paiement/moyens_paiement/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                f"repid-{self.consigne.uuid}--{self.prix_de_la_consigne.uuid}": "1",
            },
        )

        self.assertNotIn(
            'data-testid="paiement-btn-partager"', reponse.content.decode()
        )
