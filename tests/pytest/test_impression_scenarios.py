"""
tests/pytest/test_impression_scenarios.py
Tous les scénarios d'impression de la caisse, de la vente au papier.
/ Every printing scenario of the POS, from the sale to the paper.

LOCALISATION : tests/pytest/test_impression_scenarios.py

Lancement / Run :
    make test impression

COMMENT LIRE LE JOURNAL :
Chaque test annonce son scénario (« ▶ SCÉNARIO 4 … »), puis les tickets sortent en texte,
dans un cadre, avec le nom de l'imprimante. Ils sortent de l'imprimante Mock
(laboutik/printing/mock.py), qui écrit dans le journal au lieu d'imprimer.

CE QUI EST VRAI, CE QUI EST SIMULÉ :
- Vrai : les pages de la caisse, la base, les tâches Celery (essais compris), la mise en
  page, les canaux WebSocket.
- Simulé : le papier. Les tâches tournent tout de suite, sans attendre entre deux essais.
/ Real: POS pages, database, Celery tasks with retries, layout, WebSocket channels.
Simulated: the paper.
"""

import base64
import json
import logging
import sys
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import pytest  # noqa: E402
from asgiref.sync import async_to_sync, sync_to_async  # noqa: E402
from channels.testing import WebsocketCommunicator  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import Client as ClientHttp  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from AuthBillet.models import TermUser, TibilletUser  # noqa: E402
from BaseBillet.models import (  # noqa: E402
    CategorieProduct,
    Configuration,
    LigneArticle,
    Price,
    Product,
)
from discovery.services import fabriquer_le_code_pin_d_appairage  # noqa: E402
from laboutik.management.commands.create_test_pos_data import (  # noqa: E402
    creer_les_imprimantes_de_preparation,
)
from laboutik.models import (  # noqa: E402
    ImprimanteDeCategorie,
    LaboutikConfiguration,
    PointDeVente,
    Printer,
    ResponsableCaisse,
    Table,
    Terminal,
)
from laboutik.printing import imprimer, imprimer_ticket_de_test  # noqa: E402
from laboutik.printing.mock import MockBackend  # noqa: E402
from laboutik.printing.tasks import imprimer_async, imprimer_commande  # noqa: E402
from laboutik.views import _construire_state  # noqa: E402
from tests.pytest.fabriques_responsable_caisse import (  # noqa: E402
    ouvrir_la_caisse_en_session,
)
from wsocket.consumers import (  # noqa: E402
    ImpressionReseauConsumer,
    LaboutikConsumer,
    PrinterConsumer,
)

pytestmark = pytest.mark.impression

journal = logging.getLogger("tests.impression")

USER_AGENT_ANDROID = (
    "Mozilla/5.0 (Linux; Android 11; {modele} Build/RQ3A.210705.001; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/120.0 Mobile Safari/537.36"
)


class TicketsSortis(logging.Handler):
    """
    Note les tickets que l'imprimante Mock écrit dans le journal. Les tests lisent donc le
    même texte que la personne qui regarde le journal.
    / Collects the tickets the Mock printer logs: tests read what a human reads.
    """

    def __init__(self):
        super().__init__()
        self.textes = []

    def emit(self, record):
        self.textes.append(record.getMessage())

    def de(self, printer):
        """Les tickets sortis sur cette imprimante. / This printer's tickets."""
        debut_attendu = f"\n[MOCK PRINTER] {printer.name} ("
        return [texte for texte in self.textes if texte.startswith(debut_attendu)]


class TestScenariosDImpression(FastTenantTestCase):
    """Un petit restaurant : une salle, une terrasse, un comptoir, trois caisses.
    / A small restaurant: a room, a terrace, a counter, three registers."""

    @classmethod
    def get_test_schema_name(cls):
        return "test_impression_scenarios"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-impression-scenarios.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test impression scenarios"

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
        self.terrasse = self._creer_un_point_de_vente(
            "Terrasse", PointDeVente.RESTAURANT
        )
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

    def _raconter(self, texte):
        """Annonce le scénario dans le journal. / Announces the scenario in the log."""
        journal.info(f"\n\n▶ {texte}")

    def _creer_un_article(self, nom, categorie, prix):
        article = Product.objects.create(
            name=nom,
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=categorie,
            publish=True,
        )
        Price.objects.create(
            product=article, name="Normal", prix=Decimal(prix), publish=True
        )
        return article

    def _creer_un_point_de_vente(self, nom, comportement):
        point_de_vente = PointDeVente.objects.create(
            name=nom, comportement=comportement, accepte_especes=True
        )
        point_de_vente.products.add(self.burger, self.biere)
        return point_de_vente

    def _creer_une_imprimante(self, nom, type_d_imprimante=Printer.MOCK, **champs):
        return Printer.objects.create(
            name=nom, printer_type=type_d_imprimante, **champs
        )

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
        """Le navigateur de cette caisse, ouverte par Camille : toujours la meme session.
        / This register's browser, always the same session."""
        if caisse.name in self.navigateurs:
            return self.navigateurs[caisse.name]
        navigateur = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        navigateur.force_login(caisse.term_user)
        ouvrir_la_caisse_en_session(navigateur, self.responsable)
        self.navigateurs[caisse.name] = navigateur
        return navigateur

    def _vendre_au_comptoir(self, caisse):
        """Une bière payée en espèces. Rend la vente. / One beer paid in cash."""
        with (
            mock.patch("laboutik.views.FedowConfig") as fedow,
            mock.patch("laboutik.views.FedowAPI"),
        ):
            fedow.get_solo.return_value.can_fedow.return_value = False
            reponse = self._ouvrir(caisse).post(
                "/laboutik/paiement/payer/",
                {
                    "uuid_pv": str(self.comptoir.uuid),
                    "moyen_paiement": "espece",
                    "total": "500",
                    "given_sum": "0",
                    f"repid-{self.biere.uuid}": "1",
                },
            )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])
        return LigneArticle.objects.latest("datetime").vente

    def _demander_le_ticket(self, caisse, vente):
        """Le bouton « Imprimer ». Rend le message affiché. / The "Print" button."""
        reponse = self._ouvrir(caisse).post(
            "/laboutik/paiement/imprimer_ticket/", {"uuid_vente": str(vente.uuid)}
        )
        self.assertEqual(reponse.status_code, 200)
        return reponse.content.decode()

    def _commander(self, caisse, articles, point_de_vente=None, chemin=None):
        """« Envoi prépa » pour la Table 4. / "Send to prep" for Table 4."""
        donnees = {
            "uuid_pv": str((point_de_vente or self.salle).uuid),
            "id_table": str(self.table.uuid),
            "type_app": "unknown",
        }
        for article in articles:
            tarif = article.prices.get()
            donnees[f"repid-{article.uuid}--{tarif.uuid}"] = "1"
        with self.captureOnCommitCallbacks(execute=True):
            reponse = self._ouvrir(caisse).post(
                chemin or "/laboutik/commande/envoyer_en_preparation/", donnees
            )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])

    def _brancher(self, imprimante, categorie, point_de_vente):
        """La fiche imprimante, bloc « Commandes à préparer ». / The printer's orders."""
        ImprimanteDeCategorie.objects.create(
            printer=imprimante, categorie=categorie, point_de_vente=point_de_vente
        )

    def _mettre_en_panne(self, *imprimantes):
        """Ces imprimantes Mock refusent tout ticket. Rend la liste des essais ratés.
        / These Mock printers refuse every ticket. Returns the failed attempts."""
        essais_rates = []
        imprimer_pour_de_vrai = MockBackend.print_ticket

        def imprimer_ou_refuser(backend, printer, ticket_data):
            if printer.pk in [imprimante.pk for imprimante in imprimantes]:
                essais_rates.append(printer.name)
                return {"ok": False, "error": "plus de papier (simulé)"}
            return imprimer_pour_de_vrai(backend, printer, ticket_data)

        panne = mock.patch.object(MockBackend, "print_ticket", imprimer_ou_refuser)
        panne.start()
        self.addCleanup(panne.stop)
        return essais_rates

    def _connecter(self, consumer, caisse, **parametres):
        """Le WebSocket de cette caisse. / This register's WebSocket."""
        connexion = WebsocketCommunicator(consumer.as_asgi(), "/")
        connexion.scope.update(
            {
                "user": TibilletUser.objects.get(pk=caisse.term_user.pk),
                "tenant": self.tenant,
                "session": self._ouvrir(caisse).session,
                "url_route": {"kwargs": parametres},
            }
        )
        return connexion

    def _alertes_affichees(self, caisses, action):
        """
        Lance l'action, et rend l'alerte reçue par chaque caisse (None si aucune).
        / Runs the action and returns the alert each register received (None if none).
        """
        ecrans = []
        for caisse in caisses:
            ecrans.append(
                self._connecter(
                    LaboutikConsumer, caisse, pv_uuid=str(self.comptoir.uuid)
                )
            )

        async def scenario():
            for ecran in ecrans:
                await ecran.connect()
            await sync_to_async(action)()
            alertes = []
            for ecran in ecrans:
                # Une vente pousse aussi d'autres messages (stock) : on garde l'alerte.
                # / A sale also pushes other messages (stock): keep the alert only.
                alerte = None
                while not await ecran.receive_nothing(timeout=0.3):
                    message = await ecran.receive_from()
                    if "resto-alerte-impression-message" in message:
                        alerte = message
                alertes.append(alerte)
                await ecran.disconnect()
            return alertes

        alertes = async_to_sync(scenario)()
        for caisse, alerte in zip(caisses, alertes):
            journal.info(f"  écran de {caisse.name} : {'ALERTE' if alerte else 'rien'}")
        return alertes

    def _appairer(self, modele, terminal=None):
        """Crée un terminal, puis tape son PIN sur un appareil de ce modèle.
        / Creates a terminal, then types its PIN on a device of this model."""
        if terminal is None:
            terminal = Terminal.objects.create(
                name=f"Caisse {uuid.uuid4().hex[:6]}",
                terminal_role=TibilletUser.ROLE_LABOUTIK,
            )
        code_pin = fabriquer_le_code_pin_d_appairage(terminal).pin_code
        cache.clear()
        reponse = ClientHttp(HTTP_HOST="tibillet.localhost").post(
            "/api/discovery/claim/",
            {"pin_code": code_pin},
            HTTP_USER_AGENT=USER_AGENT_ANDROID.format(modele=modele),
        )
        connection.set_tenant(self.tenant)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        terminal.refresh_from_db()
        return terminal

    # ------------------------------------------------------------------ #
    #  Tickets des clients / Customer tickets
    # ------------------------------------------------------------------ #

    def test_01_chaque_caisse_a_sa_propre_imprimante(self):
        self._raconter("SCÉNARIO 1 — Deux caisses, chacune sa propre imprimante")
        caisse_a = self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)
        caisse_b = self._creer_une_caisse("Caisse B", self.bar)

        self._demander_le_ticket(caisse_a, self._vendre_au_comptoir(caisse_a))
        self.assertEqual(len(self.tickets.de(self.imprimante_du_comptoir)), 1)
        self.assertEqual(len(self.tickets.de(self.bar)), 0)

        self._demander_le_ticket(caisse_b, self._vendre_au_comptoir(caisse_b))
        self.assertEqual(len(self.tickets.de(self.imprimante_du_comptoir)), 1)
        self.assertEqual(len(self.tickets.de(self.bar)), 1)
        self.assertIn("Bière pression", self.tickets.de(self.bar)[0])
        self.assertIn("5.00", self.tickets.de(self.bar)[0])

    def test_02_plusieurs_caisses_partagent_une_imprimante(self):
        self._raconter("SCÉNARIO 2 — Deux caisses partagent l'imprimante du comptoir")
        for nom in ("Caisse A", "Caisse B"):
            caisse = self._creer_une_caisse(nom, self.imprimante_du_comptoir)
            self._demander_le_ticket(caisse, self._vendre_au_comptoir(caisse))
        self.assertEqual(len(self.tickets.de(self.imprimante_du_comptoir)), 2)
        self.assertEqual(len(self.tickets.textes), 2)

    def test_03_une_caisse_sans_imprimante_le_dit(self):
        self._raconter(
            "SCÉNARIO 3 — Caisse sans imprimante, puis imprimante désactivée"
        )
        sans_imprimante = self._creer_une_caisse("Caisse sans imprimante")
        vente = self._vendre_au_comptoir(sans_imprimante)
        message = self._demander_le_ticket(sans_imprimante, vente)
        self.assertIn("Aucune imprimante", message)

        self.bar.active = False
        self.bar.save()
        imprimante_eteinte = self._creer_une_caisse("Caisse désactivée", self.bar)
        message = self._demander_le_ticket(imprimante_eteinte, vente)
        self.assertIn("Aucune imprimante", message)
        self.assertEqual(self.tickets.textes, [])

    def test_04_la_deuxieme_impression_est_un_duplicata(self):
        self._raconter("SCÉNARIO 4 — Le même ticket, imprimé deux fois")
        caisse = self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)
        vente = self._vendre_au_comptoir(caisse)
        self._demander_le_ticket(caisse, vente)
        self._demander_le_ticket(caisse, vente)
        original, copie = self.tickets.de(self.imprimante_du_comptoir)
        self.assertNotIn("DUPLICATA", original)
        self.assertIn("DUPLICATA", copie)

    def test_05_le_ticket_x_sort_sur_l_imprimante_de_la_caisse(self):
        self._raconter("SCÉNARIO 5 — Ticket X")
        caisse = self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)
        self._vendre_au_comptoir(caisse)
        reponse = self._ouvrir(caisse).post(
            "/laboutik/caisse/imprimer-ticket-x/", {"uuid_pv": str(self.comptoir.uuid)}
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])
        self.assertEqual(len(self.tickets.de(self.imprimante_du_comptoir)), 1)

    def test_06_papier_de_57_et_de_80_mm(self):
        self._raconter(
            "SCÉNARIO 6 — Le même ticket sur un papier de 57 mm, puis de 80 mm"
        )
        self.bar.dots_per_line = Printer.PAPIER_57_MM
        self.bar.save()
        vendeuse = self._creer_une_caisse("Caisse A")
        vente = self._vendre_au_comptoir(vendeuse)
        for nom, imprimante, caracteres_par_ligne in (
            ("Caisse étroite", self.bar, 32),
            ("Caisse large", self.imprimante_du_comptoir, 48),
        ):
            self._demander_le_ticket(self._creer_une_caisse(nom, imprimante), vente)
            lignes = self.tickets.de(imprimante)[0].split("\n")
            lignes_du_cadre = [ligne for ligne in lignes if ligne.startswith("║")]
            self.assertTrue(lignes_du_cadre)
            for ligne in lignes_du_cadre:
                self.assertEqual(len(ligne) - 4, caracteres_par_ligne)

    # ------------------------------------------------------------------ #
    #  Commandes / Orders
    # ------------------------------------------------------------------ #

    def test_07_une_commande_se_decoupe_entre_la_cuisine_et_le_bar(self):
        self._raconter("SCÉNARIO 7 — Burger en cuisine, bière au bar")
        self._brancher(self.cuisine, self.plats, self.salle)
        self._brancher(self.bar, self.boissons, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger, self.biere])

        (ticket_de_la_cuisine,) = self.tickets.de(self.cuisine)
        (ticket_du_bar,) = self.tickets.de(self.bar)
        self.assertIn("Burger", ticket_de_la_cuisine)
        self.assertNotIn("Bière", ticket_de_la_cuisine)
        self.assertIn("Bière", ticket_du_bar)
        self.assertNotIn("Burger", ticket_du_bar)
        for ticket in (ticket_de_la_cuisine, ticket_du_bar):
            self.assertIn("Table 4", ticket)
            self.assertIn("Commande n° 1", ticket)
            self.assertIn("Pris par Camille", ticket)

    def test_08_la_cuisine_imprime_quel_que_soit_le_terminal(self):
        self._raconter("SCÉNARIO 8 — Trois caisses, une seule cuisine")
        self._brancher(self.cuisine, self.plats, self.salle)
        caisses = (
            self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir),
            self._creer_une_caisse("Caisse B", self.bar),
            self._creer_une_caisse("Caisse C, sans imprimante"),
        )
        for caisse in caisses:
            self._commander(caisse, [self.burger])
        tickets = self.tickets.de(self.cuisine)
        self.assertEqual(len(tickets), 3)
        self.assertEqual(len(self.tickets.textes), 3)
        for numero, ticket in enumerate(tickets, start=1):
            self.assertIn(f"Commande n° {numero}", ticket)

    def test_09_chaque_point_de_vente_a_sa_cuisine(self):
        self._raconter("SCÉNARIO 9 — Burger de la salle, puis burger de la terrasse")
        cuisine_de_la_terrasse = self._creer_une_imprimante("CUISINE TERRASSE")
        self._brancher(self.cuisine, self.plats, self.salle)
        self._brancher(cuisine_de_la_terrasse, self.plats, self.terrasse)
        caisse = self._creer_une_caisse("Caisse A")

        self._commander(caisse, [self.burger], self.salle)
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)
        self.assertEqual(len(self.tickets.de(cuisine_de_la_terrasse)), 0)
        self._commander(caisse, [self.burger], self.terrasse)
        self.assertEqual(len(self.tickets.de(self.cuisine)), 1)
        self.assertEqual(len(self.tickets.de(cuisine_de_la_terrasse)), 1)

    def test_10_une_categorie_sans_imprimante_ne_sort_nulle_part(self):
        self._raconter("SCÉNARIO 10 — Seuls les plats ont une imprimante")
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.biere])
        self.assertEqual(self.tickets.textes, [])
        self._commander(caisse, [self.burger, self.biere])
        (ticket,) = self.tickets.textes
        self.assertNotIn("Bière", ticket)

    def test_11_une_seule_imprimante_pour_tout(self):
        self._raconter(
            "SCÉNARIO 11 — La même imprimante pour les clients et les commandes"
        )
        self._brancher(self.imprimante_du_comptoir, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)
        self._commander(caisse, [self.burger])
        self._demander_le_ticket(caisse, self._vendre_au_comptoir(caisse))
        commande, ticket_du_client = self.tickets.de(self.imprimante_du_comptoir)
        self.assertIn("Table 4", commande)
        self.assertIn("5.00", ticket_du_client)

    def test_12_deux_copies_et_une_reimpression_gardent_le_numero(self):
        self._raconter("SCÉNARIO 12 — Deux copies, puis « Réimprimer »")
        self.cuisine.copies_des_commandes = 2
        self.cuisine.save()
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger])
        self.assertEqual(len(self.tickets.de(self.cuisine)), 2)
        self._commander(caisse, [], chemin="/laboutik/commande/reimprimer/")
        tickets = self.tickets.de(self.cuisine)
        self.assertEqual(len(tickets), 4)
        for ticket in tickets:
            self.assertIn("Commande n° 1", ticket)

    # ------------------------------------------------------------------ #
    #  Pannes et alertes / Failures and alerts
    # ------------------------------------------------------------------ #

    def test_13_ticket_client_rate_alerte_sa_caisse_seulement(self):
        self._raconter("SCÉNARIO 13 — L'imprimante du comptoir est en panne")
        caisse_a = self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)
        caisse_b = self._creer_une_caisse("Caisse B", self.imprimante_du_comptoir)
        vente = self._vendre_au_comptoir(caisse_a)
        essais_rates = self._mettre_en_panne(self.imprimante_du_comptoir)

        alerte_a, alerte_b = self._alertes_affichees(
            [caisse_a, caisse_b], lambda: self._demander_le_ticket(caisse_a, vente)
        )

        # Le premier essai, puis trois autres. / The first try, then three more.
        self.assertEqual(essais_rates, ["COMPTOIR"] * 4)
        self.assertIsNotNone(alerte_a)
        self.assertIn("COMPTOIR", alerte_a)
        self.assertIsNone(alerte_b)

    def test_14_commande_ratee_alerte_la_caisse_qui_l_a_envoyee(self):
        self._raconter("SCÉNARIO 14 — La cuisine est en panne, le bar marche")
        self._brancher(self.cuisine, self.plats, self.salle)
        self._brancher(self.bar, self.boissons, self.salle)
        caisse_a = self._creer_une_caisse("Caisse A")
        caisse_b = self._creer_une_caisse("Caisse B")
        essais_rates = self._mettre_en_panne(self.cuisine)

        alerte_a, alerte_b = self._alertes_affichees(
            [caisse_a, caisse_b],
            lambda: self._commander(caisse_a, [self.burger, self.biere]),
        )

        self.assertEqual(essais_rates, ["CUISINE"] * 4)
        # Le bar n'est pas réimprimé à chaque essai de la cuisine.
        # / The bar is not printed again at each kitchen retry.
        self.assertEqual(len(self.tickets.de(self.bar)), 1)
        self.assertIn("CUISINE", alerte_a)
        self.assertIn("Table 4", alerte_a)
        self.assertNotIn("BAR", alerte_a)
        self.assertIsNone(alerte_b)

    def test_23_deux_navigateurs_du_meme_compte_sont_deux_ecrans(self):
        self._raconter("SCÉNARIO 23 — Une commande ratée, envoyée depuis un navigateur")
        self._brancher(self.cuisine, self.plats, self.salle)
        self._mettre_en_panne(self.cuisine)
        # Un compte humain, sans terminal, ouvert sur deux ordinateurs.
        # / One human account, no terminal, open on two computers.
        gerante, _cree = TibilletUser.objects.get_or_create(
            email="gerante-impression@example.org",
            defaults={"username": "gerante-impression@example.org"},
        )
        gerante.client_admin.add(self.tenant)
        ordinateur_du_bar = SimpleNamespace(name="Ordinateur bar", term_user=gerante)
        ordinateur_du_bureau = SimpleNamespace(
            name="Ordinateur bureau", term_user=gerante
        )

        alerte_du_bar, alerte_du_bureau = self._alertes_affichees(
            [ordinateur_du_bar, ordinateur_du_bureau],
            lambda: self._commander(ordinateur_du_bar, [self.burger]),
        )

        self.assertIsNotNone(alerte_du_bar)
        self.assertIn("CUISINE", alerte_du_bar)
        self.assertIsNone(alerte_du_bureau)

    # ------------------------------------------------------------------ #
    #  Imprimante intégrée à une tablette / Built-in printer
    # ------------------------------------------------------------------ #

    def test_15_seule_la_tablette_hote_imprime(self):
        self._raconter(
            "SCÉNARIO 15 — La caisse A imprime sur l'imprimante de la borne B"
        )
        borne_b = self._creer_une_caisse("Borne B")
        integree = self._creer_une_imprimante(
            "INTÉGRÉE À B", Printer.SUNMI_INNER, host=borne_b
        )
        caisse_a = self._creer_une_caisse("Caisse A", integree)
        vente = self._vendre_au_comptoir(caisse_a)

        # La borne n'a pas besoin d'y sortir ses propres tickets pour être l'hôte.
        # / The kiosk tablet hosts the printer even if its own tickets go elsewhere.
        etat_de_b = _construire_state(
            user=TibilletUser.objects.get(pk=borne_b.term_user.pk)
        )
        etat_de_a = _construire_state(
            user=TibilletUser.objects.get(pk=caisse_a.term_user.pk)
        )
        self.assertEqual(etat_de_b["printer"]["uuid"], str(integree.pk))
        self.assertIsNone(etat_de_a["printer"])

        canal_de_b = self._connecter(
            PrinterConsumer, borne_b, printer_uuid=str(integree.pk)
        )
        canal_de_a = self._connecter(
            PrinterConsumer, caisse_a, printer_uuid=str(integree.pk)
        )

        async def scenario():
            b_acceptee, _code = await canal_de_b.connect()
            a_acceptee, _code = await canal_de_a.connect()
            await sync_to_async(self._demander_le_ticket)(caisse_a, vente)
            ticket = json.loads(await canal_de_b.receive_from(timeout=5))
            un_seul = await canal_de_b.receive_nothing(timeout=0.3)
            await canal_de_b.disconnect()
            return b_acceptee, a_acceptee, ticket, un_seul

        b_acceptee, a_acceptee, ticket, un_seul = async_to_sync(scenario)()

        lignes = [commande.get("value") or "" for commande in ticket["commands"]]
        journal.info("  reçu par la borne B :\n    " + "\n    ".join(lignes))
        self.assertTrue(b_acceptee)
        self.assertFalse(a_acceptee)
        self.assertTrue(un_seul)
        self.assertIn("Bière pression", "\n".join(lignes))

    def test_16_une_imprimante_integree_sans_tablette_alerte(self):
        self._raconter("SCÉNARIO 16 — Imprimante intégrée dont on ignore la tablette")
        orpheline = self._creer_une_imprimante("ORPHELINE", Printer.SUNMI_INNER)
        caisse = self._creer_une_caisse("Caisse A", orpheline)
        vente = self._vendre_au_comptoir(caisse)
        (alerte,) = self._alertes_affichees(
            [caisse], lambda: self._demander_le_ticket(caisse, vente)
        )
        self.assertIn("ORPHELINE", alerte)

    # ------------------------------------------------------------------ #
    #  Réseau local / Local network
    # ------------------------------------------------------------------ #

    def test_17_une_epson_de_cuisine_passe_par_la_caisse_qui_commande(self):
        self._raconter("SCÉNARIO 17 — Commande sur une Epson du réseau local")
        epson = self._creer_une_imprimante(
            "EPSON CUISINE", Printer.ESCPOS_RESEAU, ip_address="192.168.1.50"
        )
        self._brancher(epson, self.plats, self.salle)
        caisse_a = self._creer_une_caisse("Caisse A")
        caisse_b = self._creer_une_caisse("Caisse B")
        canal_de_a = self._connecter(ImpressionReseauConsumer, caisse_a)
        canal_de_b = self._connecter(ImpressionReseauConsumer, caisse_b)

        async def scenario():
            await canal_de_a.connect()
            await canal_de_b.connect()
            await sync_to_async(self._commander)(caisse_a, [self.burger])
            travail = json.loads(await canal_de_a.receive_from(timeout=5))
            b_tranquille = await canal_de_b.receive_nothing(timeout=0.3)
            await canal_de_a.disconnect()
            await canal_de_b.disconnect()
            return travail, b_tranquille

        travail, b_tranquille = async_to_sync(scenario)()
        octets = base64.b64decode(travail["octets_en_base64"])
        journal.info(
            f"  Caisse A envoie {len(octets)} octets à "
            f"{travail['adresse_ip']}:{travail['port']}"
        )
        self.assertTrue(b_tranquille)
        self.assertEqual(
            (travail["adresse_ip"], travail["port"]), ("192.168.1.50", 9100)
        )
        self.assertIn(b"Burger", octets)

    # ------------------------------------------------------------------ #
    #  Appairage et ticket de test / Pairing and test ticket
    # ------------------------------------------------------------------ #

    def test_18_l_appairage_d_une_sunmi_cree_son_imprimante(self):
        self._raconter("SCÉNARIO 18 — Appairage : V2s, V3 Mix, D3 mini")
        for modele, largeur_attendue in (
            ("V2s", Printer.PAPIER_57_MM),
            ("V3_MIX", Printer.PAPIER_80_MM),
            # Largeur inconnue : 57 mm en attendant la vérification.
            # / Unknown width: 57 mm until checked.
            ("D3 MINI", Printer.PAPIER_57_MM),
        ):
            with self.subTest(modele=modele):
                terminal = self._appairer(modele)
                imprimante = terminal.imprimante_integree
                journal.info(
                    f"  {modele} : {imprimante.name}, "
                    f"{imprimante.get_dots_per_line_display()}"
                )
                self.assertEqual(terminal.printer, imprimante)
                self.assertEqual(imprimante.printer_type, Printer.SUNMI_INNER)
                self.assertEqual(imprimante.dots_per_line, largeur_attendue)
                self.assertTrue(imprimante.papier_a_verifier)

    def test_19_un_autre_appareil_ne_cree_pas_d_imprimante(self):
        self._raconter("SCÉNARIO 19 — Appairage d'un téléphone ordinaire")
        # « V2031 » est un téléphone vivo, pas une Sunmi V2.
        # / "V2031" is a vivo phone, not a Sunmi V2.
        for modele in ("V2031", "SM-G991B", "Pixel 8"):
            with self.subTest(modele=modele):
                terminal = self._appairer(modele)
                self.assertIsNone(terminal.printer)
                self.assertFalse(Printer.objects.filter(host=terminal).exists())

    def test_20_un_nouvel_appairage_respecte_les_reglages(self):
        self._raconter("SCÉNARIO 20 — Nouvel appairage d'un D3 mini déjà réglé")
        terminal = self._appairer("D3 MINI")
        imprimante = terminal.imprimante_integree
        imprimante.dots_per_line = Printer.PAPIER_80_MM
        imprimante.papier_a_verifier = False
        imprimante.save()
        terminal.printer = self.imprimante_du_comptoir
        terminal.term_user = None
        terminal.save()

        terminal = self._appairer("D3 MINI", terminal)

        self.assertEqual(Printer.objects.filter(host=terminal).count(), 1)
        imprimante.refresh_from_db()
        self.assertEqual(imprimante.dots_per_line, Printer.PAPIER_80_MM)
        self.assertFalse(imprimante.papier_a_verifier)
        self.assertEqual(terminal.printer, self.imprimante_du_comptoir)

    def test_21_le_ticket_de_test_de_l_admin(self):
        self._raconter("SCÉNARIO 21 — « Imprimer un ticket de test »")
        self.assertTrue(imprimer_ticket_de_test(self.cuisine)["ok"])
        self.assertIn("TEST", self.tickets.de(self.cuisine)[0])

    def test_24_le_restaurant_de_demo_imprime_ses_commandes(self):
        self._raconter("SCÉNARIO 24 — Les imprimantes des données de démo")
        self.plats.name = "Restauration"
        self.plats.save()
        self.boissons.name = "Softs"
        self.boissons.save()
        # Deux fois : relancer la démo ne crée pas de doublon.
        # / Twice: re-running the demo creates no duplicate.
        creer_les_imprimantes_de_preparation(self.salle)
        creer_les_imprimantes_de_preparation(self.salle)

        self._commander(self._creer_une_caisse("Caisse A"), [self.burger, self.biere])

        (plats,) = self.tickets.de(Printer.objects.get(name="Cuisine (mock)"))
        (boissons,) = self.tickets.de(Printer.objects.get(name="Comptoir bar (mock)"))
        self.assertIn("Burger", plats)
        self.assertIn("Bière", boissons)

    def test_22_une_imprimante_d_un_type_inconnu_est_refusee(self):
        self._raconter("SCÉNARIO 22 — Type d'imprimante inconnu")
        self.cuisine.printer_type = "??"
        self.assertFalse(imprimer(self.cuisine, {})["ok"])
