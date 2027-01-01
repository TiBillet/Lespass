"""
tests/pytest/test_impression_vente_directe.py
Le bon de préparation d'une vente directe, et son double sur le terminal.
/ The preparation ticket of a direct sale, and its copy on the terminal.

LOCALISATION : tests/pytest/test_impression_vente_directe.py

Lancement / Run :
    make test impression

Les tickets sortent de l'imprimante Mock (laboutik/printing/mock.py), qui écrit dans le
journal. Les tests lisent ce texte (`self.tickets`).
/ Tickets come out of the Mock printer, which writes to the log. Tests read that text.
"""

import json
import logging
import sys
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import pytest  # noqa: E402
from django.db import connection  # noqa: E402
from django.utils import translation  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from AuthBillet.models import TermUser, TibilletUser  # noqa: E402
from BaseBillet.models import (  # noqa: E402
    CategorieProduct,
    Configuration,
    LigneArticle,
    Price,
    PriceSold,
    Product,
    ProductSold,
    SaleOrigin,
)
from BaseBillet.models_vente import Reglement, Vente  # noqa: E402
from laboutik.affichage_des_ventes import numeros_de_commande_en_clair  # noqa: E402
from laboutik.models import (  # noqa: E402
    EnvoiEnPreparation,
    ImprimanteDeCategorie,
    LaboutikConfiguration,
    PointDeVente,
    Printer,
    ResponsableCaisse,
    Table,
    Terminal,
)
from laboutik.printing.formatters import articles_du_bon  # noqa: E402
from laboutik.printing.tasks import imprimer_async, imprimer_commande  # noqa: E402
from laboutik.services_table import (  # noqa: E402
    articles_par_imprimante_de_preparation,
)
from tests.pytest.fabriques_ecran import (  # noqa: E402
    attributs_des_elements,
    textes_des_elements,
)
from tests.pytest.fabriques_responsable_caisse import (  # noqa: E402
    ouvrir_la_caisse_en_session,
)
from tests.pytest.test_impression_scenarios import TicketsSortis  # noqa: E402

pytestmark = pytest.mark.impression


class PetitRestaurant(FastTenantTestCase):
    """Un petit restaurant : une salle avec des tables, et un comptoir en vente directe.
    / A small restaurant: a room with tables, and a direct sale counter.

    Cette classe n'a aucun test : seulement les outils. Elle sert à :
    - TestBonEnVenteDirecte (ce fichier) ;
    - TestCommentaireDeVente (tests/pytest/test_commentaire_de_vente.py).
    / No test here, only helpers, shared by the two classes above.
    """

    def setUp(self):
        connection.set_tenant(self.tenant)
        configuration = Configuration.get_solo()
        configuration.module_caisse = True
        configuration.save()
        LaboutikConfiguration.get_solo().save()

        self.plats = CategorieProduct.objects.create(name="Plats")
        self.boissons = CategorieProduct.objects.create(name="Boissons")
        self.burger = self._creer_un_article("Burger", self.plats, "14.00")
        self.biere = self._creer_un_article("Bière pression", self.boissons, "5.00")

        self.salle = self._creer_un_point_de_vente("Salle", PointDeVente.RESTAURANT)
        self.comptoir = self._creer_un_point_de_vente("Comptoir", PointDeVente.DIRECT)
        self.table = Table.objects.create(name="Table 4")

        self.cuisine = self._creer_une_imprimante("CUISINE")
        self.bar = self._creer_une_imprimante("BAR")
        self.imprimante_du_comptoir = self._creer_une_imprimante("COMPTOIR")

        camille, _cree = TibilletUser.objects.get_or_create(
            email="camille-impression@example.org",
            defaults={
                "username": "camille-impression@example.org",
                "first_name": "Camille",
            },
        )
        self.responsable = ResponsableCaisse.objects.create(
            user=camille, edit_mode=True
        )
        self.responsable.points_de_vente.set(PointDeVente.objects.all())

        self.navigateurs = {}
        self.tickets = TicketsSortis()
        journal_du_mock = logging.getLogger("laboutik.printing.mock")
        niveau_habituel = journal_du_mock.level
        journal_du_mock.setLevel(logging.INFO)
        journal_du_mock.addHandler(self.tickets)
        self.addCleanup(journal_du_mock.setLevel, niveau_habituel)
        self.addCleanup(journal_du_mock.removeHandler, self.tickets)

        # Les tâches tournent tout de suite, avec leurs vrais essais (Celery « apply »).
        # Les arguments passent par du JSON, comme dans la vraie file d'attente.
        # / Tasks run at once with their real retries; arguments go through JSON.
        for tache in (imprimer_async, imprimer_commande):
            remplacement = mock.patch.object(
                tache, "delay", side_effect=self._lancer_tout_de_suite(tache)
            )
            remplacement.start()
            self.addCleanup(remplacement.stop)

    # ------------------------------------------------------------------ #
    #  Outils / Helpers
    # ------------------------------------------------------------------ #

    def _lancer_tout_de_suite(self, tache):
        def lancer(*args, **kwargs):
            arguments, arguments_nommes = json.loads(json.dumps([args, kwargs]))
            resultat = tache.apply(args=arguments, kwargs=arguments_nommes)
            connection.set_tenant(self.tenant)
            return resultat

        return lancer

    def _creer_un_article(self, nom, categorie, prix, nom_du_tarif="Normal"):
        article = Product.objects.create(
            name=nom,
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=categorie,
            publish=True,
        )
        Price.objects.create(
            product=article, name=nom_du_tarif, prix=Decimal(prix), publish=True
        )
        return article

    def _creer_un_point_de_vente(self, nom, comportement):
        point_de_vente = PointDeVente.objects.create(
            name=nom, comportement=comportement, accepte_especes=True
        )
        point_de_vente.products.add(self.burger, self.biere)
        return point_de_vente

    def _creer_une_imprimante(self, nom):
        return Printer.objects.create(name=nom, printer_type=Printer.MOCK)

    def _creer_une_caisse(self, nom, printer=None):
        """Un terminal appairé. / A paired terminal."""
        email = f"{uuid.uuid4()}@terminals.local"
        compte = TermUser.objects.create(
            email=email,
            username=email,
            first_name=nom,
            terminal_role=TibilletUser.ROLE_LABOUTIK,
        )
        return Terminal.objects.create(name=nom, term_user=compte, printer=printer)

    def _ouvrir(self, caisse):
        """Le navigateur de cette caisse, ouverte par Camille : toujours la même session.
        / This register's browser, always the same session."""
        if caisse.name in self.navigateurs:
            return self.navigateurs[caisse.name]
        navigateur = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        navigateur.force_login(caisse.term_user)
        ouvrir_la_caisse_en_session(navigateur, self.responsable)
        self.navigateurs[caisse.name] = navigateur
        return navigateur

    def _brancher(self, imprimante, categorie, point_de_vente):
        """La fiche imprimante, bloc « Commandes à préparer ». / The printer's orders."""
        ImprimanteDeCategorie.objects.create(
            printer=imprimante, categorie=categorie, point_de_vente=point_de_vente
        )

    def _payer(self, caisse, articles, moyen="espece", **champs):
        """
        Paie ces articles au comptoir, en vente directe. Rend la réponse HTTP.
        / Pays for these articles at the counter. Returns the HTTP response.

        Un article cité deux fois est vendu en deux exemplaires. Chaque article a un
        seul tarif. Le statut de la réponse n'est pas vérifié ici : un test peut
        attendre un refus.
        / An article listed twice is sold twice. The status is not checked here.

        :param caisse: Terminal qui encaisse
        :param articles: liste de Product
        :param moyen: code du champ « moyen_paiement » (espece, carte_bancaire, CH, gift…)
        :param champs: champs du formulaire à ajouter ou à remplacer (uuid_pv, tag_id…)
        """
        donnees = {
            "uuid_pv": str(self.comptoir.uuid),
            "moyen_paiement": moyen,
            "given_sum": "0",
        }
        total_en_centimes = 0
        for article in articles:
            tarif = article.prices.get()
            total_en_centimes += int(tarif.prix * 100)
            nom_du_champ = f"repid-{article.uuid}--{tarif.uuid}"
            donnees[nom_du_champ] = str(int(donnees.get(nom_du_champ, "0")) + 1)
        donnees["total"] = str(total_en_centimes)
        donnees.update(champs)

        with (
            mock.patch("laboutik.views.FedowConfig") as fedow,
            mock.patch("laboutik.views.FedowAPI"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            fedow.get_solo.return_value.can_fedow.return_value = False
            return self._ouvrir(caisse).post("/laboutik/paiement/payer/", donnees)

    def _commander(self, caisse, articles, **champs):
        """« Envoi prépa » pour la Table 4. / "Send to prep" for Table 4.

        :param champs: champs du formulaire à ajouter (commentaire…)
        """
        donnees = {
            "uuid_pv": str(self.salle.uuid),
            "id_table": str(self.table.uuid),
            "type_app": "unknown",
        }
        for article in articles:
            tarif = article.prices.get()
            donnees[f"repid-{article.uuid}--{tarif.uuid}"] = "1"
        donnees.update(champs)
        with self.captureOnCommitCallbacks(execute=True):
            reponse = self._ouvrir(caisse).post(
                "/laboutik/commande/envoyer_en_preparation/", donnees
            )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])

    def _ouvrir_la_liste(self, caisse):
        """Le HTML de la liste des ventes. / The sales list HTML."""
        reponse = self._ouvrir(caisse).get("/laboutik/caisse/liste-ventes/")
        self.assertEqual(reponse.status_code, 200)
        return reponse.content.decode()

    def _ouvrir_le_detail(self, caisse, vente):
        """Le HTML du détail d'une vente. / A sale's detail HTML."""
        reponse = self._ouvrir(caisse).get(
            f"/laboutik/caisse/detail-vente/{vente.uuid}/"
        )
        self.assertEqual(reponse.status_code, 200)
        return reponse.content.decode()

    def _reimprimer_le_bon(self, caisse, uuid_de_la_vente):
        """Le bouton « Réimprimer le bon ». / The "Reprint the ticket" button."""
        return self._ouvrir(caisse).post(
            "/laboutik/paiement/reimprimer_bon/", {"uuid_vente": str(uuid_de_la_vente)}
        )

    def _payer_la_table(self, caisse, total_en_centimes, **champs):
        """Encaisse l'addition de la Table 4, en espèces. / Settles Table 4 in cash."""
        reponse = self._payer(
            caisse,
            [],
            uuid_pv=str(self.salle.uuid),
            id_table=str(self.table.uuid),
            total="",
            total_attendu_addition=str(total_en_centimes),
            **champs,
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])


class TestBonEnVenteDirecte(PetitRestaurant):
    """Le bon part quand la vente directe est payée.
    / The ticket leaves when the direct sale is paid."""

    @classmethod
    def get_test_schema_name(cls):
        return "test_bon_vente_directe"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-bon-vente-directe.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test bon vente directe"

    # ------------------------------------------------------------------ #
    #  L'envoi et sa vente / The send and its sale
    # ------------------------------------------------------------------ #

    def test_l_envoi_d_une_table_connait_sa_vente(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        self._commander(self._creer_une_caisse("Caisse A"), [self.burger])
        envoi = EnvoiEnPreparation.objects.get()
        self.assertEqual(envoi.vente, LigneArticle.objects.latest("datetime").vente)
        self.assertFalse(self.comptoir.imprimer_le_bon_sur_le_terminal)

    # ------------------------------------------------------------------ #
    #  Le contenu du bon / The ticket's content
    # ------------------------------------------------------------------ #

    def test_le_bon_porte_le_tarif_et_jamais_deux_fois_le_meme_nom(self):
        """« Burger » a le tarif « Normal ». « Frites » a un tarif nommé « Frites ».
        / The price name is printed, unless it equals the product name."""
        frites = self._creer_un_article(
            "Frites", self.plats, "4.00", nom_du_tarif="Frites"
        )
        self.salle.products.add(frites)
        self._brancher(self.cuisine, self.plats, self.salle)

        self._commander(self._creer_une_caisse("Caisse A"), [self.burger, frites])

        (ticket,) = self.tickets.de(self.cuisine)
        self.assertIn("1 x Burger Normal", ticket)
        self.assertIn("1 x Frites", ticket)
        self.assertNotIn("Frites Frites", ticket)

    def test_une_pesee_garde_son_poids_sur_le_bon(self):
        """Une ligne de 0,350 kg. / A 0.350 kg line."""
        fromage = self._creer_un_article("Fromage", self.plats, "12.90")
        produit_vendu = ProductSold.objects.create(product=fromage)
        tarif_vendu = PriceSold.objects.create(
            productsold=produit_vendu,
            price=fromage.prices.get(),
            prix=Decimal("12.90"),
        )
        pesee = LigneArticle.objects.create(
            pricesold=tarif_vendu,
            qty=Decimal("0.350"),
            amount=1290,
            weight_quantity=350,
            sale_origin=SaleOrigin.LABOUTIK,
            point_de_vente=self.comptoir,
        )

        articles = articles_du_bon([pesee])

        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["qty"], "0,350 kg")
        self.assertEqual(articles[0]["name"], "Fromage Normal")
        self.assertEqual((articles[0]["price"], articles[0]["total"]), (0, 0))

    def test_le_bon_d_une_table_n_a_pas_de_numero_de_vente(self):
        """Une table reçoit son numéro de vente à l'encaissement : son bon part avant.
        / A table gets its sale number when it pays, after its ticket."""
        self._brancher(self.cuisine, self.plats, self.salle)

        self._commander(self._creer_une_caisse("Caisse A"), [self.burger])

        (ticket,) = self.tickets.de(self.cuisine)
        self.assertIn("Commande n° 1", ticket)
        self.assertNotIn("Vente n°", ticket)

    def test_le_bon_reimprime_porte_le_numero_de_la_vente(self):
        """La tâche relit la vente : le numéro donné entre-temps est imprimé.
        / The task reads the sale again: a number given since is printed."""
        self._brancher(self.cuisine, self.plats, self.salle)
        self._commander(self._creer_une_caisse("Caisse A"), [self.burger])
        envoi = EnvoiEnPreparation.objects.get()
        Vente.objects.filter(pk=envoi.vente_id).update(numero=1873)

        imprimer_commande.delay(str(envoi.uuid_de_l_envoi), self.tenant.schema_name)

        _premier_ticket, ticket_reimprime = self.tickets.de(self.cuisine)
        self.assertIn("Vente n° 1873", ticket_reimprime)

    def test_les_lignes_sont_rangees_par_imprimante(self):
        """Une imprimante désactivée garde son groupe, mais son ticket ne sort pas. Un
        article sans imprimante n'entre dans aucun groupe.
        / A disabled printer keeps its group; an item without a printer has none."""
        desserts = CategorieProduct.objects.create(name="Desserts")
        tarte = self._creer_un_article("Tarte", desserts, "6.00")
        self.salle.products.add(tarte)
        self._brancher(self.cuisine, self.plats, self.salle)
        self._brancher(self.bar, self.boissons, self.salle)
        self.bar.active = False
        self.bar.save()

        self._commander(
            self._creer_une_caisse("Caisse A"), [self.biere, tarte, self.burger]
        )

        envoi = EnvoiEnPreparation.objects.get()
        noms_par_imprimante = {}
        for groupe in articles_par_imprimante_de_preparation(envoi.uuid_de_l_envoi):
            noms_par_imprimante[groupe["printer"].name] = [
                ligne.pricesold.productsold.product.name for ligne in groupe["lignes"]
            ]
        self.assertEqual(
            noms_par_imprimante, {"BAR": ["Bière pression"], "CUISINE": ["Burger"]}
        )
        self.assertEqual(self.tickets.de(self.bar), [])
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)

    # ------------------------------------------------------------------ #
    #  Le bon part au paiement / The ticket leaves with the payment
    # ------------------------------------------------------------------ #

    def _verifier_que_rien_n_est_parti(self):
        """Ni envoi, ni numéro, ni ticket. / No send, no number, no ticket."""
        self.assertEqual(EnvoiEnPreparation.objects.count(), 0)
        self.assertEqual(self.tickets.textes, [])

    def test_chaque_moyen_simple_envoie_un_seul_bon(self):
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")

        for moyen in ("espece", "carte_bancaire", "CH", "gift"):
            with self.subTest(moyen=moyen):
                nombre_avant = EnvoiEnPreparation.objects.count()
                self.tickets.textes.clear()

                reponse = self._payer(caisse, [self.burger], moyen=moyen)

                self.assertEqual(reponse.status_code, 200)
                self.assertEqual(EnvoiEnPreparation.objects.count(), nombre_avant + 1)
                envoi = EnvoiEnPreparation.objects.order_by("numero_du_jour").last()
                vente = envoi.vente
                self.assertEqual(vente.statut, Vente.Statut.REGLEE)
                (ticket,) = self.tickets.de(self.cuisine)
                self.assertIn("1 x Burger", ticket)
                self.assertIn(f"Vente n° {vente.numero}", ticket)
                self.assertIn(f"Commande n° {envoi.numero_du_jour}", ticket)

    def test_un_panier_melange_n_envoie_que_ce_qui_se_prepare(self):
        """Le burger part en cuisine. La bière n'a pas d'imprimante au comptoir.
        / The burger goes to the kitchen; the beer has no printer here."""
        self._brancher(self.cuisine, self.plats, self.comptoir)

        self._payer(self._creer_une_caisse("Caisse A"), [self.burger, self.biere])

        self.assertEqual(EnvoiEnPreparation.objects.count(), 1)
        (ticket,) = self.tickets.textes
        self.assertIn("Burger", ticket)
        self.assertNotIn("Bière", ticket)

    def test_un_article_sans_imprimante_pour_ce_point_de_vente_n_envoie_rien(self):
        """Les plats ont une imprimante en salle, pas au comptoir.
        / Dishes have a printer in the room, not at the counter."""
        self._brancher(self.cuisine, self.plats, self.salle)

        reponse = self._payer(self._creer_une_caisse("Caisse A"), [self.burger])

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.REGLEE)
        self._verifier_que_rien_n_est_parti()

    def test_choisir_un_moyen_n_envoie_rien(self):
        """L'écran des moyens de paiement n'écrit rien.
        / The payment methods screen writes nothing."""
        self._brancher(self.cuisine, self.plats, self.comptoir)
        tarif = self.burger.prices.get()

        with self.captureOnCommitCallbacks(execute=True):
            reponse = self._ouvrir(self._creer_une_caisse("Caisse A")).post(
                "/laboutik/paiement/moyens_paiement/",
                {
                    "uuid_pv": str(self.comptoir.uuid),
                    f"repid-{self.burger.uuid}--{tarif.uuid}": "1",
                },
            )

        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, "espece")
        self._verifier_que_rien_n_est_parti()

    def test_payer_une_table_n_envoie_pas_de_nouveau_bon(self):
        """Les lignes de la table portent l'uuid de leur envoi, pas celui du paiement.
        / The table's lines carry their send's uuid, not the payment's."""
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger])
        envoi_de_la_table = EnvoiEnPreparation.objects.get()

        reponse = self._payer(
            caisse,
            [],
            uuid_pv=str(self.salle.uuid),
            id_table=str(self.table.uuid),
            total="",
            total_attendu_addition="1400",
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])
        envoi_de_la_table.vente.refresh_from_db()
        self.assertEqual(envoi_de_la_table.vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(EnvoiEnPreparation.objects.get(), envoi_de_la_table)
        self.assertEqual(len(self.tickets.textes), 1)
        self.assertContains(reponse, 'data-testid="paiement-succes"')
        self.assertNotContains(reponse, "paiement-succes-commande")

    def test_payer_une_table_est_refuse_si_le_panier_a_un_article_a_preparer(self):
        """Le deuxième burger est dans le panier, pas encore envoyé en cuisine.
        / The second burger is in the cart, not sent to the kitchen yet."""
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger])

        reponse = self._payer(
            caisse,
            [self.burger],
            uuid_pv=str(self.salle.uuid),
            id_table=str(self.table.uuid),
            total="",
            total_attendu_addition="2800",
        )

        self.assertContains(reponse, "envoyez-le avant", status_code=400)
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.EN_ATTENTE)
        self.assertFalse(Reglement.objects.exists())
        self.assertEqual(EnvoiEnPreparation.objects.count(), 1)
        self.assertEqual(len(self.tickets.textes), 1)

    def test_payer_une_table_accepte_un_article_du_panier_sans_preparation(self):
        """La bière n'a pas d'imprimante en salle : elle est payée avec la table.
        / The beer has no printer in the room: it is paid along with the table."""
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger])

        reponse = self._payer(
            caisse,
            [self.biere],
            uuid_pv=str(self.salle.uuid),
            id_table=str(self.table.uuid),
            total="",
            total_attendu_addition="1900",
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])
        vente = Vente.objects.get()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(Reglement.objects.get().montant, 1900)
        self.assertEqual(EnvoiEnPreparation.objects.count(), 1)
        self.assertEqual(len(self.tickets.textes), 1)

    def test_un_retour_de_consigne_en_especes_n_envoie_rien(self):
        """Même si la catégorie du gobelet rendu a une imprimante.
        / Even when the returned cup's category has a printer."""
        gobelet = self._creer_un_article("Gobelet", self.boissons, "1.00")
        retour = self._creer_un_article("Retour gobelet", self.boissons, "-1.00")
        retour.methode_caisse = Product.RETOUR_CONSIGNE
        retour.consigne_remboursee = gobelet
        retour.save()
        self.comptoir.products.add(retour)
        self._brancher(self.bar, self.boissons, self.comptoir)

        reponse = self._payer(self._creer_une_caisse("Caisse A"), [retour])

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])
        vente = Vente.objects.get()
        self.assertEqual(vente.nature, Vente.Nature.AVOIR)
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self._verifier_que_rien_n_est_parti()

    def test_la_meme_cle_deux_fois_n_envoie_qu_un_bon(self):
        """Double appui sur « Valider ». / Double tap on "Validate"."""
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")
        cle_du_paiement = str(uuid.uuid4())

        for _appui in range(2):
            self._payer(caisse, [self.burger], cle_idempotence_paiement=cle_du_paiement)

        self.assertEqual(Vente.objects.count(), 1)
        envoi = EnvoiEnPreparation.objects.get()
        self.assertEqual(str(envoi.uuid_de_l_envoi), cle_du_paiement)
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)

    def test_une_table_puis_une_vente_directe_ont_des_numeros_qui_se_suivent(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")

        self._commander(caisse, [self.burger])
        self._payer(caisse, [self.burger])

        ticket_de_la_table, ticket_du_comptoir = self.tickets.de(self.cuisine)
        self.assertIn("Commande n° 1", ticket_de_la_table)
        self.assertIn("Commande n° 2", ticket_du_comptoir)

    def test_une_pause_n_envoie_rien_et_la_reprise_payee_envoie_un_bon(self):
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")
        navigateur = self._ouvrir(caisse)
        tarif = self.burger.prices.get()

        with self.captureOnCommitCallbacks(execute=True):
            pause = navigateur.post(
                "/laboutik/pause/mettre_en_pause/",
                {
                    "uuid_pv": str(self.comptoir.uuid),
                    "id_table": "",
                    "type_app": "unknown",
                    f"repid-{self.burger.uuid}--{tarif.uuid}": "1",
                },
            )
        self.assertEqual(pause.status_code, 200, pause.content.decode()[:400])
        vente_en_pause = Vente.objects.get()
        self.assertEqual(vente_en_pause.statut, Vente.Statut.EN_ATTENTE)
        self._verifier_que_rien_n_est_parti()

        # La caisse relit la vente en pause, rend son panier, puis la supprime.
        # / The register reads the paused sale, gives its cart back, then deletes it.
        with self.captureOnCommitCallbacks(execute=True):
            reprise = navigateur.get(
                "/laboutik/caisse/point_de_vente/",
                {
                    "uuid_pv": str(self.comptoir.uuid),
                    "reprendre": str(vente_en_pause.uuid),
                },
            )
        self.assertEqual(reprise.status_code, 200)
        self.assertFalse(Vente.objects.exists())
        self._verifier_que_rien_n_est_parti()

        self._payer(caisse, [self.burger])

        self.assertEqual(EnvoiEnPreparation.objects.count(), 1)
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)

    def test_un_broker_injoignable_ne_casse_pas_le_paiement(self):
        """L'argent est encaissé : la caisse affiche un succès, même sans ticket.
        / The money is collected: the register shows a success, even with no ticket."""
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")

        with mock.patch.object(
            imprimer_commande, "delay", side_effect=ConnectionError("broker")
        ) as demande_d_impression:
            reponse = self._payer(caisse, [self.burger])

        demande_d_impression.assert_called_once()
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, 'data-testid="paiement-succes"')
        vente = Vente.objects.get()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(Reglement.objects.get().vente, vente)
        self.assertEqual(EnvoiEnPreparation.objects.get().vente, vente)

    # ------------------------------------------------------------------ #
    #  Le double sur le terminal / The copy on the terminal
    # ------------------------------------------------------------------ #

    def _preparer_le_double(self, point_de_vente):
        """
        Les plats partent en cuisine, les boissons au bar, et la case est cochée.
        Rend une caisse branchée sur l'imprimante du comptoir.
        / Dishes to the kitchen, drinks to the bar, box ticked. Returns a register.
        """
        self._brancher(self.cuisine, self.plats, point_de_vente)
        self._brancher(self.bar, self.boissons, point_de_vente)
        point_de_vente.imprimer_le_bon_sur_le_terminal = True
        point_de_vente.save()
        return self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)

    def test_le_double_range_tous_les_articles_par_imprimante(self):
        caisse = self._preparer_le_double(self.comptoir)

        self._payer(caisse, [self.burger, self.biere])

        (double,) = self.tickets.de(self.imprimante_du_comptoir)
        self.assertLess(double.index("CUISINE"), double.index("Burger Normal"))
        self.assertLess(double.index("Burger Normal"), double.index("BAR"))
        self.assertLess(double.index("BAR"), double.index("Bière pression Normal"))
        self.assertNotIn("14.00", double)
        self.assertEqual(double.count("Commande n° 1"), 1)
        self.assertIn(f"Vente n° {Vente.objects.get().numero}", double)
        self.assertIn("Pris par Camille", double)
        self.assertNotIn("DUPLICATA", double)
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)
        self.assertEqual(len(self.tickets.de(self.bar)), 1)

    def test_le_numero_de_commande_est_le_titre_du_double(self):
        """Le titre est la seule ligne imprimée en gros.
        / The title is the only line printed in large type."""
        caisse = self._preparer_le_double(self.comptoir)

        with mock.patch.object(imprimer_async, "delay") as demande_du_double:
            self._payer(caisse, [self.burger])

        _uuid_de_l_imprimante, double, _schema = demande_du_double.call_args.args
        self.assertEqual(double["header"]["title"], "Commande n° 1")
        self.assertEqual(double["header"]["numero"], "")
        self.assertEqual(double["nom_de_la_table"], "")
        self.assertEqual(double["articles"][0], {"name": "CUISINE", "texte_seul": True})
        self.assertEqual(double["terminal_uuid"], str(caisse.pk))
        self.assertTrue(double["ecran"])
        self.assertNotIn("impression_meta", double)

    def test_le_double_ne_montre_pas_un_article_sans_preparation(self):
        """La tarte n'a pas d'imprimante : elle n'est pas à préparer.
        / The pie has no printer: nothing to prepare."""
        desserts = CategorieProduct.objects.create(name="Desserts")
        tarte = self._creer_un_article("Tarte", desserts, "6.00")
        self.comptoir.products.add(tarte)
        caisse = self._preparer_le_double(self.comptoir)

        self._payer(caisse, [self.burger, tarte])

        (double,) = self.tickets.de(self.imprimante_du_comptoir)
        self.assertIn("Burger Normal", double)
        self.assertNotIn("Tarte", double)

    def test_pas_de_double_si_la_case_est_decochee(self):
        """Les articles ne sont même pas relus. / Items are not even read."""
        caisse = self._preparer_le_double(self.comptoir)
        self.comptoir.imprimer_le_bon_sur_le_terminal = False
        self.comptoir.save()

        with mock.patch(
            "laboutik.views.articles_par_imprimante_de_preparation"
        ) as lecture_des_articles:
            self._payer(caisse, [self.burger])

        lecture_des_articles.assert_not_called()
        self.assertEqual(self.tickets.de(self.imprimante_du_comptoir), [])
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)

    def test_pas_de_double_si_tout_sort_deja_sur_le_terminal(self):
        """Le terminal imprime lui-même le bon des plats. Seuls : pas de double. Avec une
        bière, qui sort au bar : le bon des plats, et le double.
        / Dishes print on the terminal itself: no copy, unless a beer goes elsewhere."""
        self._brancher(self.imprimante_du_comptoir, self.plats, self.comptoir)
        self._brancher(self.bar, self.boissons, self.comptoir)
        self.comptoir.imprimer_le_bon_sur_le_terminal = True
        self.comptoir.save()
        caisse = self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)

        self._payer(caisse, [self.burger])
        self.assertEqual(len(self.tickets.de(self.imprimante_du_comptoir)), 1)

        self.tickets.textes.clear()
        self._payer(caisse, [self.burger, self.biere])
        bon, double = self.tickets.de(self.imprimante_du_comptoir)
        self.assertNotIn("Bière", bon)
        self.assertIn("Bière", double)

    def test_un_envoi_de_table_a_aussi_son_double(self):
        """La case lue est celle de la salle. Le comptoir ne l'a pas cochée.
        / The room's box is read; the counter's is not ticked."""
        caisse = self._preparer_le_double(self.salle)

        self._commander(caisse, [self.burger, self.biere])

        (double,) = self.tickets.de(self.imprimante_du_comptoir)
        self.assertIn("Table 4", double)
        self.assertIn("Commande n° 1", double)
        self.assertNotIn("Vente n°", double)
        self.assertIn("Burger Normal", double)
        self.assertIn("Bière pression Normal", double)

    def test_le_double_dit_sa_table_a_l_alerte(self):
        """Si le double ne sort pas, l'alerte de la caisse nomme la table.
        / If the copy fails, the register's alert names the table."""
        caisse = self._preparer_le_double(self.salle)

        with mock.patch.object(imprimer_async, "delay") as demande_du_double:
            self._commander(caisse, [self.burger])

        _uuid_de_l_imprimante, double, _schema = demande_du_double.call_args.args
        self.assertEqual(double["nom_de_la_table"], "Table 4")

    def test_un_double_en_erreur_ne_bloque_ni_le_paiement_ni_le_bon(self):
        """Le bon de cuisine est demandé avant le double.
        / The kitchen ticket is asked for before the copy."""
        caisse = self._preparer_le_double(self.comptoir)

        with mock.patch(
            "laboutik.views.formatter_double_du_terminal",
            side_effect=ValueError("double"),
        ) as mise_en_forme_du_double:
            reponse = self._payer(caisse, [self.burger])

        mise_en_forme_du_double.assert_called_once()
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, 'data-testid="paiement-succes"')
        self.assertEqual(Vente.objects.get().statut, Vente.Statut.REGLEE)
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)
        self.assertEqual(self.tickets.de(self.imprimante_du_comptoir), [])

    def test_une_imprimante_desactivee_garde_sa_section_sur_le_double(self):
        """Le double est alors le seul papier de ces articles.
        / The copy is then the only paper for these items."""
        caisse = self._preparer_le_double(self.comptoir)
        self.bar.active = False
        self.bar.save()

        self._payer(caisse, [self.biere])

        self.assertEqual(self.tickets.de(self.bar), [])
        (double,) = self.tickets.de(self.imprimante_du_comptoir)
        self.assertLess(double.index("BAR"), double.index("Bière pression Normal"))

    def test_le_double_sort_une_seule_fois_meme_avec_deux_copies(self):
        caisse = self._preparer_le_double(self.comptoir)
        Printer.objects.update(copies_des_commandes=2)

        self._payer(caisse, [self.burger])

        self.assertEqual(len(self.tickets.de(self.cuisine)), 2)
        self.assertEqual(len(self.tickets.de(self.imprimante_du_comptoir)), 1)

    def test_pas_de_double_sans_terminal(self):
        """Un admin encaisse depuis son navigateur : il n'a pas d'imprimante.
        / An admin sells from a browser: no printer."""
        self._preparer_le_double(self.comptoir)
        admin_du_lieu = self.responsable.user
        admin_du_lieu.client_admin.add(self.tenant)
        ordinateur = SimpleNamespace(name="Ordinateur", term_user=admin_du_lieu)

        reponse = self._payer(ordinateur, [self.burger])

        self.assertEqual(reponse.status_code, 200)
        (bon,) = self.tickets.textes
        self.assertIn("CUISINE", bon)

    # ------------------------------------------------------------------ #
    #  L'écran « Paiement réussi » / The "Payment successful" screen
    # ------------------------------------------------------------------ #

    def test_l_ecran_de_fin_dit_le_numero_et_les_imprimantes(self):
        """Le même bloc pour chaque moyen de paiement simple.
        / The same block for each simple payment method."""
        self._brancher(self.cuisine, self.plats, self.comptoir)
        self._brancher(self.bar, self.boissons, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")

        moyens = ("espece", "carte_bancaire", "CH", "gift")
        for numero_attendu, moyen in enumerate(moyens, start=1):
            with self.subTest(moyen=moyen):
                reponse = self._payer(caisse, [self.burger, self.biere], moyen=moyen)

                self.assertContains(reponse, 'data-testid="paiement-succes-commande"')
                self.assertContains(reponse, f"Commande n° {numero_attendu}<")
                # L'ordre des imprimantes suit celui des lignes de la vente.
                # / Printers follow the order of the sale's lines.
                self.assertContains(reponse, "Envoyée : CUISINE, BAR")
                self.assertNotContains(reponse, "Aucun ticket pour")
                self.assertContains(reponse, "Ticket caisse")
                self.assertContains(reponse, 'data-testid="btn-imprimer-ticket"')

    def test_l_ecran_de_fin_signale_une_imprimante_desactivee(self):
        self._brancher(self.cuisine, self.plats, self.comptoir)
        self._brancher(self.bar, self.boissons, self.comptoir)
        self.bar.active = False
        self.bar.save()

        reponse = self._payer(
            self._creer_une_caisse("Caisse A"), [self.burger, self.biere]
        )

        self.assertContains(reponse, "Envoyée : CUISINE<")
        self.assertContains(reponse, "Aucun ticket pour : BAR (imprimante désactivée)")

    def test_l_ecran_de_fin_sans_aucune_imprimante_active(self):
        """Rien n'est sorti : l'écran ne dit pas « Envoyée ».
        / Nothing was printed: the screen does not say "sent"."""
        self._brancher(self.bar, self.boissons, self.comptoir)
        self.bar.active = False
        self.bar.save()

        reponse = self._payer(self._creer_une_caisse("Caisse A"), [self.biere])

        self.assertContains(reponse, "Commande n° 1")
        self.assertNotContains(reponse, "Envoyée")
        self.assertContains(reponse, "Aucun ticket pour : BAR (imprimante désactivée)")

    def test_l_ecran_de_fin_sans_envoi_n_a_pas_de_bloc_commande(self):
        """Les plats n'ont pas d'imprimante au comptoir.
        / Dishes have no printer at the counter."""
        reponse = self._payer(self._creer_une_caisse("Caisse A"), [self.burger])

        self.assertContains(reponse, 'data-testid="paiement-succes"')
        self.assertContains(reponse, "Ticket caisse")
        self.assertNotContains(reponse, "paiement-succes-commande")

    # ------------------------------------------------------------------ #
    #  Retrouver la commande, et relancer son bon
    #  / Find the order again, and reprint its ticket
    # ------------------------------------------------------------------ #

    def test_la_liste_et_le_detail_montrent_la_commande(self):
        """Une vente sans rien à préparer n'a pas de commande.
        / A sale with nothing to prepare has no order."""
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")
        self._payer(caisse, [self.burger])
        self._payer(caisse, [self.biere])
        vente_du_burger = EnvoiEnPreparation.objects.get().vente
        vente_de_la_biere = Vente.objects.exclude(pk=vente_du_burger.pk).get()

        self.assertEqual(
            textes_des_elements(self._ouvrir_la_liste(caisse), "vente-commande"),
            ["Commande 1"],
        )
        self.assertEqual(
            textes_des_elements(
                self._ouvrir_le_detail(caisse, vente_du_burger), "vente-commande"
            ),
            ["Commande 1"],
        )
        self.assertNotIn(
            "vente-commande", self._ouvrir_le_detail(caisse, vente_de_la_biere)
        )

    def test_deux_envois_de_table_donnent_deux_numeros(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger])
        self._commander(caisse, [self.burger])
        self._payer_la_table(caisse, 2800)

        self.assertEqual(
            textes_des_elements(self._ouvrir_la_liste(caisse), "vente-commande"),
            ["Commandes 1, 2"],
        )

    def test_les_numeros_suivent_le_jour_puis_le_numero(self):
        """Une table ouverte la veille : la commande 12 d'hier passe avant la 3 du jour.
        / A table opened the day before: yesterday's 12 comes before today's 3."""
        vente = Vente.objects.create(origine=SaleOrigin.LABOUTIK)
        for jour, numero in ((2, 5), (2, 3), (1, 12)):
            EnvoiEnPreparation.objects.create(
                uuid_de_l_envoi=uuid.uuid4(),
                jour_de_service=date(2026, 12, jour),
                numero_du_jour=numero,
                vente=vente,
            )

        with translation.override("fr"):
            self.assertEqual(numeros_de_commande_en_clair(vente), "Commandes 12, 3, 5")

    def test_reimprimer_le_bon_d_une_table_payee_porte_le_numero_de_vente(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger])
        self._payer_la_table(caisse, 1400)
        vente = Vente.objects.get()

        reponse = self._reimprimer_le_bon(caisse, vente.uuid)

        self.assertContains(reponse, "Bon relancé")
        premier_bon, bon_relance = self.tickets.de(self.cuisine)
        self.assertNotIn("Vente n°", premier_bon)
        self.assertIn(f"Vente n° {vente.numero}", bon_relance)
        self.assertIn("Commande n° 1", bon_relance)

    def test_reimprimer_relance_chaque_envoi_et_le_double(self):
        """Deux envois pour une table : deux bons et deux doubles, sans nouveau numéro.
        / Two sends for one table: two tickets, two copies, no new number."""
        caisse = self._preparer_le_double(self.salle)
        self._commander(caisse, [self.burger])
        self._commander(caisse, [self.burger])
        self._payer_la_table(caisse, 2800)
        self.tickets.textes.clear()

        reponse = self._reimprimer_le_bon(caisse, Vente.objects.get().uuid)

        self.assertContains(reponse, "Bon relancé")
        for imprimante in (self.cuisine, self.imprimante_du_comptoir):
            premier, second = self.tickets.de(imprimante)
            self.assertIn("Commande n° 1", premier)
            self.assertIn("Commande n° 2", second)
        self.assertEqual(EnvoiEnPreparation.objects.count(), 2)

    def test_reimprimer_depuis_un_terminal_sans_imprimante(self):
        """Les bons sortent en cuisine. Ce terminal n'a pas de double à donner.
        / Tickets print in the kitchen; this terminal has no printer for a copy."""
        caisse = self._preparer_le_double(self.comptoir)
        self._payer(caisse, [self.burger])
        self.tickets.textes.clear()
        caisse_sans_imprimante = self._creer_une_caisse("Caisse B")

        reponse = self._reimprimer_le_bon(
            caisse_sans_imprimante, Vente.objects.get().uuid
        )

        self.assertContains(reponse, "Bon relancé")
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)
        self.assertEqual(len(self.tickets.textes), 1)

    def test_reimprimer_sans_envoi_ou_uuid_inconnu_donne_un_message(self):
        """Un uuid mal formé donne le même message qu'un uuid inconnu.
        / A malformed uuid gives the same message as an unknown one."""
        caisse = self._creer_une_caisse("Caisse A")
        self._payer(caisse, [self.burger])

        messages_attendus = (
            (Vente.objects.get().uuid, "n'a pas de bon de préparation"),
            (uuid.uuid4(), "Données manquantes pour l'impression"),
            ("pas-un-uuid", "Données manquantes pour l'impression"),
            ("", "Données manquantes pour l'impression"),
        )
        for uuid_envoye, message_attendu in messages_attendus:
            with self.subTest(uuid_envoye=uuid_envoye):
                reponse = self._reimprimer_le_bon(caisse, uuid_envoye)

                self.assertEqual(reponse.status_code, 200)
                (message,) = textes_des_elements(
                    reponse.content.decode(), "alerte-messages-texte"
                )
                self.assertIn(message_attendu, message)
        self.assertEqual(self.tickets.textes, [])

    def test_reimprimer_avec_un_broker_injoignable_previent_le_caissier(self):
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")
        self._payer(caisse, [self.burger])

        with mock.patch.object(
            imprimer_commande, "delay", side_effect=ConnectionError("broker")
        ):
            reponse = self._reimprimer_le_bon(caisse, Vente.objects.get().uuid)

        self.assertEqual(reponse.status_code, 200)
        self.assertNotContains(reponse, "Bon relancé")
        (message,) = textes_des_elements(
            reponse.content.decode(), "alerte-messages-texte"
        )
        self.assertEqual(
            message,
            "Les tickets n'ont pas pu être envoyés aux imprimantes. "
            "Réessayez dans un instant.",
        )

    def test_reimprimer_signale_une_imprimante_desactivee(self):
        """Le bar est désactivé : son bon ne sort pas, le caissier le lit.
        / The bar's printer is disabled: its ticket is skipped, the cashier is told."""
        self._brancher(self.cuisine, self.plats, self.comptoir)
        self._brancher(self.bar, self.boissons, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")
        self._payer(caisse, [self.burger, self.biere])
        self.bar.active = False
        self.bar.save()
        self.tickets.textes.clear()

        reponse = self._reimprimer_le_bon(caisse, Vente.objects.get().uuid)

        (message,) = textes_des_elements(
            reponse.content.decode(), "alerte-messages-texte"
        )
        self.assertEqual(
            message,
            "Bon relancé. Aucun ticket pour : BAR (imprimante désactivée).",
        )
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)
        self.assertEqual(self.tickets.de(self.bar), [])

    def test_reimprimer_une_table_signale_une_imprimante_desactivee(self):
        """Le bouton « Réimprimer » du bandeau de table. / The table banner's button."""
        self._brancher(self.cuisine, self.plats, self.salle)
        self._brancher(self.bar, self.boissons, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger])
        self._commander(caisse, [self.biere])
        self.bar.active = False
        self.bar.save()

        reponse = self._ouvrir(caisse).post(
            "/laboutik/commande/reimprimer/",
            {
                "uuid_pv": str(self.salle.uuid),
                "id_table": str(self.table.uuid),
                "type_app": "unknown",
            },
        )

        self.assertContains(
            reponse,
            "Tickets relancés pour Table 4. "
            "Aucun ticket pour : BAR (imprimante désactivée).",
        )

    def test_le_bouton_n_existe_que_si_la_vente_a_un_envoi(self):
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")
        self._payer(caisse, [self.burger])
        self._payer(caisse, [self.biere])
        vente_du_burger = EnvoiEnPreparation.objects.get().vente
        vente_de_la_biere = Vente.objects.exclude(pk=vente_du_burger.pk).get()

        (bouton,) = attributs_des_elements(
            self._ouvrir_le_detail(caisse, vente_du_burger), "btn-reimprimer-bon"
        )
        self.assertEqual(bouton["hx-post"], "/laboutik/paiement/reimprimer_bon/")
        self.assertEqual(
            json.loads(bouton["hx-vals"]), {"uuid_vente": str(vente_du_burger.uuid)}
        )
        self.assertEqual(bouton["hx-target"], f"#reimpression-{vente_du_burger.uuid}")
        self.assertNotIn(
            "btn-reimprimer-bon", self._ouvrir_le_detail(caisse, vente_de_la_biere)
        )

    def test_reimprimer_une_table_ressort_aussi_le_double(self):
        """Le bouton « Réimprimer » du bandeau de table, avant le paiement. Un envoi
        sans fiche `EnvoiEnPreparation` ressort son bon, sans double ni numéro.
        / The table banner's button. A send without a record prints its ticket only."""
        caisse = self._preparer_le_double(self.salle)
        self._commander(caisse, [self.burger])
        self._commander(caisse, [self.burger])
        EnvoiEnPreparation.objects.get(numero_du_jour=1).delete()
        self.tickets.textes.clear()

        reponse = self._ouvrir(caisse).post(
            "/laboutik/commande/reimprimer/",
            {
                "uuid_pv": str(self.salle.uuid),
                "id_table": str(self.table.uuid),
                "type_app": "unknown",
            },
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])
        bon_sans_numero, bon_numerote = self.tickets.de(self.cuisine)
        self.assertNotIn("Commande n°", bon_sans_numero)
        self.assertIn("Commande n° 2", bon_numerote)
        (double,) = self.tickets.de(self.imprimante_du_comptoir)
        self.assertIn("Commande n° 2", double)
