"""
tests/pytest/test_ventes_en_pause.py — Mettre une vente en pause, la reprendre.
/ Pausing a sale, resuming it.

LOCALISATION : tests/pytest/test_ventes_en_pause.py

CE QUI EST COUVERT / WHAT IS COVERED :
- Mettre en pause (VentesEnPauseViewSet.mettre_en_pause) : une Vente EN_ATTENTE sans
  table ni reglement, ses lignes O ; rien d'encaisse, stock reserve et pas sorti ;
  les refus.
- La regle qui reconnait une pause (ventes_en_pause_du_lieu) : ni un partage commence,
  ni une addition de table, ni une vente en ligne.
- L'ecran Ventes : l'encadre « N ventes en attente ».
- Reprendre : la vente en pause disparait, la caisse remet ses lignes dans le panier.
- Supprimer.
- La cloture : l'alerte liste les ventes en pause, la cloture forcee les supprime.

Lancement / Run:
    poetry run pytest tests/pytest/test_ventes_en_pause.py -v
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
    Price,
    Product,
)
from BaseBillet.models_vente import Vente
from comptabilite.models import ClotureCaisse
from inventaire.models import Stock
from django.core.exceptions import PermissionDenied

from BaseBillet.models import SaleOrigin
from BaseBillet.services_vente import ouvrir_vente
from laboutik.models import PointDeVente, Table
from laboutik.services_ventes_en_pause import (
    reprendre_la_vente_en_pause,
    ventes_en_pause_du_lieu,
)
from laboutik.views import _tarifs_vendables_a_la_caisse
from tests.pytest.fabriques_ecran import textes_des_elements


class TestVentesEnPause(FastTenantTestCase):
    """
    Une vente mise de cote, puis reprise ou supprimee.
    / A sale put aside, then resumed or deleted.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_ventes_en_pause"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-ventes-en-pause.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """Champ requis sur Client. / Required field on Client."""
        tenant.name = "Test Ventes En Pause"

    def setUp(self):
        """Une biere a 3,50 € (stock 10), un burger a deux tarifs, un retour de
        gobelet, un comptoir et une salle avec Table 3.
        / A beer (stock 10), a two-price burger, a cup return, a counter, a room."""
        connection.set_tenant(self.tenant)

        configuration = Configuration.get_solo()
        configuration.module_caisse = True
        configuration.save()

        self.categorie = CategorieProduct.objects.create(name="Carte test pause")
        self.biere = Product.objects.create(
            name="Biere test pause",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_de_la_biere = Price.objects.create(
            product=self.biere, name="Pinte", prix=Decimal("3.50"), publish=True
        )
        self.burger = Product.objects.create(
            name="Burger test pause",
            categorie_article=Product.VENTE,
            methode_caisse=Product.VENTE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_du_burger_simple = Price.objects.create(
            product=self.burger, name="Simple", prix=Decimal("12.00"), publish=True
        )
        self.prix_du_burger_double = Price.objects.create(
            product=self.burger, name="Double", prix=Decimal("16.00"), publish=True
        )
        self.consigne = Product.objects.create(
            name="Retour gobelet test pause",
            methode_caisse=Product.RETOUR_CONSIGNE,
            categorie_pos=self.categorie,
            publish=True,
        )
        self.prix_de_la_consigne = Price.objects.create(
            product=self.consigne, name="Gobelet", prix=Decimal("-1.00"), publish=True
        )
        self.stock_de_la_biere = Stock.objects.create(
            product=self.biere, quantite=10, autoriser_vente_hors_stock=False
        )

        self.comptoir = PointDeVente.objects.create(
            name="Comptoir test pause",
            comportement=PointDeVente.DIRECT,
            service_direct=True,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.comptoir.products.add(self.biere, self.burger, self.consigne)
        self.salle = PointDeVente.objects.create(
            name="Salle test pause",
            comportement=PointDeVente.RESTAURANT,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
        )
        self.salle.products.add(self.biere, self.burger)
        self.table = Table.objects.create(name="Table 3 test pause")

        self.caissier, _caissier_cree = TibilletUser.objects.get_or_create(
            email="caissier-pause@tibillet.localhost",
            defaults={
                "username": "caissier-pause@tibillet.localhost",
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

    def _mettre_en_pause(self, lignes, point_de_vente=None, id_table=""):
        """POST « Mettre en pause ». lignes = [(cle du panier, quantite)].
        / POST of the pause button."""
        donnees = {
            "uuid_pv": str((point_de_vente or self.comptoir).uuid),
            "id_table": id_table,
            "type_app": "unknown",
        }
        for cle_du_panier, quantite in lignes:
            donnees[f"repid-{cle_du_panier}"] = str(quantite)
        return self.client_http.post("/laboutik/pause/mettre_en_pause/", data=donnees)

    def _panier_biere_et_burger(self):
        """2 bieres (tuile simple) et 1 burger double (tuile a deux tarifs).
        / 2 beers and 1 double burger."""
        return [
            (str(self.biere.uuid), 2),
            (f"{self.burger.uuid}--{self.prix_du_burger_double.uuid}", 1),
        ]

    def _une_vente_en_pause(self):
        reponse = self._mettre_en_pause(self._panier_biere_et_burger())
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        return ventes_en_pause_du_lieu().get()

    def _vendre_au_comptoir(self):
        """Une vente reglee : sans elle, la cloture n'a rien a clore.
        / A settled sale: without it, the closure has nothing to close."""
        reponse = self.client_http.post(
            "/laboutik/paiement/payer/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                "id_table": "",
                    "moyen_paiement": "espece",
                "given_sum": "",
                f"repid-{self.biere.uuid}": "1",
            },
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    # ------------------------------------------------------------------ #
    #  Mettre en pause / Pause
    # ------------------------------------------------------------------ #

    def test_mettre_en_pause_ecrit_une_vente_en_attente_et_ses_lignes(self):
        """Le panier devient une Vente EN_ATTENTE, sans table, avec une ligne O par
        article, au prix du moment. / The cart becomes a pending sale with CREATED lines."""
        vente = self._une_vente_en_pause()

        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
        self.assertIsNone(vente.table)
        self.assertEqual(vente.point_de_vente, self.comptoir)
        biere = LigneArticle.objects.get(
            vente=vente, pricesold__productsold__product=self.biere
        )
        self.assertEqual(biere.qty, 2)
        self.assertEqual(biere.total_catalogue, 700)
        self.assertEqual(biere.status, LigneArticle.CREATED)
        burger = LigneArticle.objects.get(
            vente=vente, pricesold__productsold__product=self.burger
        )
        self.assertEqual(burger.pricesold.price, self.prix_du_burger_double)
        self.assertEqual(burger.total_catalogue, 1600)

    def test_mettre_en_pause_n_encaisse_rien_ni_ne_sort_de_stock(self):
        """Ni reglement, ni ligne validee : le stock reel ne bouge pas.
        / No payment, no validated line: real stock unchanged."""
        vente = self._une_vente_en_pause()

        self.assertFalse(vente.reglements.exists())
        self.assertFalse(LigneArticle.objects.exclude(status=LigneArticle.CREATED).exists())
        self.stock_de_la_biere.refresh_from_db()
        self.assertEqual(self.stock_de_la_biere.quantite, 10)

    def test_une_pause_reserve_son_stock(self):
        """
        2 bieres en pause sur 10 : une autre pause de 9 bieres est refusee. La pause
        supprimee, les 9 passent.
        / A pause reserves its stock; deleting it frees the stock.
        """
        vente = self._une_vente_en_pause()

        refus = self._mettre_en_pause([(str(self.biere.uuid), 9)])
        self.assertEqual(refus.status_code, 400)

        self.client_http.post("/laboutik/pause/supprimer/", {"uuid_vente": str(vente.uuid)})
        acceptee = self._mettre_en_pause([(str(self.biere.uuid), 9)])
        self.assertEqual(acceptee.status_code, 200, acceptee.content.decode()[:500])

    def test_mettre_en_pause_vide_le_panier_au_retour(self):
        """Le message de succes vide le panier de la caisse (manageReset).
        / The success message empties the POS cart."""
        reponse = self._mettre_en_pause(self._panier_biere_et_burger())

        self.assertIn("manageReset();", reponse.content.decode())

    # ------------------------------------------------------------------ #
    #  Un 2e appui ne met pas en pause deux fois
    #  A second tap does not pause twice
    # ------------------------------------------------------------------ #

    def _mettre_en_pause_avec_la_cle(self, cle_de_l_envoi):
        """POST « Mettre en pause » du panier biere + burger, avec une cle d'envoi.
        / POST of the pause button with a send key."""
        donnees = {
            "uuid_pv": str(self.comptoir.uuid),
            "id_table": "",
            "type_app": "unknown",
            "cle_idempotence_envoi": str(cle_de_l_envoi),
        }
        for cle_du_panier, quantite in self._panier_biere_et_burger():
            donnees[f"repid-{cle_du_panier}"] = str(quantite)
        return self.client_http.post("/laboutik/pause/mettre_en_pause/", data=donnees)

    def test_deux_appuis_avec_la_meme_cle_ne_font_qu_une_pause(self):
        """
        La reponse du 1er appui s'est perdue : le caissier appuie de nouveau, avec la
        meme cle. Une seule vente en pause, et le 2e appui vide aussi le panier.
        / Same key twice: one paused sale only; the second tap empties the cart too.
        """
        cle_de_l_envoi = uuid_module.uuid4()

        premier_appui = self._mettre_en_pause_avec_la_cle(cle_de_l_envoi)
        deuxieme_appui = self._mettre_en_pause_avec_la_cle(cle_de_l_envoi)

        self.assertEqual(premier_appui.status_code, 200, premier_appui.content.decode()[:500])
        self.assertEqual(deuxieme_appui.status_code, 200, deuxieme_appui.content.decode()[:500])
        self.assertEqual(ventes_en_pause_du_lieu().count(), 1)
        self.assertEqual(LigneArticle.objects.filter(uuid_transaction=cle_de_l_envoi).count(), 2)
        self.assertIn("manageReset();", deuxieme_appui.content.decode())

    def test_deux_paniers_avec_deux_cles_font_deux_pauses(self):
        """Deux cles differentes = deux paniers differents : deux ventes en pause.
        / Two keys = two carts: two paused sales."""
        self._mettre_en_pause_avec_la_cle(uuid_module.uuid4())
        self._mettre_en_pause_avec_la_cle(uuid_module.uuid4())

        self.assertEqual(ventes_en_pause_du_lieu().count(), 2)

    def test_une_pause_reussie_renvoie_une_nouvelle_cle(self):
        """
        Le panier suivant doit partir avec une autre cle : la reponse remplace le
        champ #addition-cle-envoi (hors bande) par une cle differente.
        / The success response replaces the key field with a different key.
        """
        cle_de_l_envoi = uuid_module.uuid4()

        reponse = self._mettre_en_pause_avec_la_cle(cle_de_l_envoi)

        contenu = reponse.content.decode()
        self.assertIn('id="addition-cle-envoi"', contenu)
        self.assertIn('hx-swap-oob="true"', contenu)
        self.assertNotIn(str(cle_de_l_envoi), contenu)

    def test_la_caisse_pose_une_cle_d_envoi_dans_le_formulaire_du_panier(self):
        """Sans cle au rendu, l'envoi part sans protection : elle doit etre posee.
        / Without a key at render, sends are unprotected: it must be there."""
        contenu = self.client_http.get(
            "/laboutik/caisse/point_de_vente/", {"uuid_pv": str(self.comptoir.uuid)}
        ).content.decode()

        self.assertRegex(
            contenu,
            r'name="cle_idempotence_envoi" value="[0-9a-f]{8}-[0-9a-f]{4}-',
        )

    def test_mettre_en_pause_un_panier_vide_est_refuse(self):
        reponse = self._mettre_en_pause([])

        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(Vente.objects.exists())

    def test_mettre_en_pause_avec_une_table_est_refuse(self):
        """Une table garde deja son addition. / A table already keeps its bill."""
        reponse = self._mettre_en_pause(
            [(str(self.biere.uuid), 1)],
            point_de_vente=self.salle,
            id_table=str(self.table.uuid),
        )

        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(Vente.objects.exists())

    def test_mettre_en_pause_un_retour_de_consigne_est_refuse(self):
        """Les memes refus qu'une addition de table. / Same refusals as a table bill."""
        reponse = self._mettre_en_pause([(str(self.consigne.uuid), 1)])

        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(Vente.objects.exists())

    def test_le_bouton_pause_est_dans_le_ticket_sans_table(self):
        """Comptoir : le bouton est la. Table choisie : il n'y est pas.
        / Counter: the button is there. With a table: it is not."""
        comptoir = self.client_http.get(
            "/laboutik/caisse/point_de_vente/", {"uuid_pv": str(self.comptoir.uuid)}
        ).content.decode()
        avec_table = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {"uuid_pv": str(self.salle.uuid), "id_table": str(self.table.uuid)},
        ).content.decode()

        self.assertIn('data-testid="addition-mettre-en-pause"', comptoir)
        self.assertNotIn('data-testid="addition-mettre-en-pause"', avec_table)

    # ------------------------------------------------------------------ #
    #  Ecran Ventes / Sales screen
    # ------------------------------------------------------------------ #

    def test_l_ecran_ventes_montre_les_ventes_en_attente(self):
        """« 1 vente en attente », le total et les articles.
        / "1 paused sale", its total and its articles."""
        self._une_vente_en_pause()

        html = self.client_http.get("/laboutik/caisse/recap-en-cours/").content.decode()

        self.assertIn('data-testid="ventes-en-pause-titre"', html)
        self.assertIn("1 vente en attente", html)
        self.assertIn("23,00", html)
        self.assertIn("Biere test pause", html)
        self.assertIn('data-testid="vente-en-pause-1-reprendre"', html)

    def _commencer_un_partage_au_comptoir(self):
        """Une 1re part de 3,00 € en especes sur 2 bieres (7,00 €) au comptoir.
        / A first 3.00 € cash part on 2 beers at the counter."""
        reponse = self.client_http.post(
            "/laboutik/partage/payer_une_part/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                    "type_app": "unknown",
                "id_table": "",
                "uuid_addition": "",
                "reste_annonce_centimes": "700",
                "cle_idempotence_paiement": str(uuid_module.uuid4()),
                "facon": "montant",
                "moyen": "espece",
                "montant_centimes": "300",
                f"repid-{self.biere.uuid}": "2",
            },
        )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        # La vente du partage a un reglement ; une pause n'en a pas.
        # / The shared sale has a payment; a pause has none.
        return Vente.objects.filter(
            statut=Vente.Statut.EN_ATTENTE, reglements__isnull=False
        ).distinct().get()

    def test_l_ecran_ventes_montre_un_partage_commence(self):
        """Un partage commence au comptoir : « Partage commencé », le reste, un lien
        Reprendre avec ?partage=<uuid>, pas de bouton Supprimer.
        / A started counter sharing: remainder, Resume link, no Delete button."""
        vente = self._commencer_un_partage_au_comptoir()

        html = self.client_http.get("/laboutik/caisse/recap-en-cours/").content.decode()

        self.assertIn('data-testid="partage-en-cours-1"', html)
        self.assertIn("Partage commencé", html)
        self.assertIn("Reste 4,00", html)
        self.assertIn(f"partage={vente.uuid}", html)
        self.assertNotIn('data-testid="vente-en-pause-1-supprimer"', html)

    def test_le_titre_compte_pauses_et_partages(self):
        """Une vente en pause et un partage commence : « 2 ventes en attente ».
        / One paused sale and one started sharing: "2 ventes en attente"."""
        self._une_vente_en_pause()
        self._commencer_un_partage_au_comptoir()

        html = self.client_http.get("/laboutik/caisse/recap-en-cours/").content.decode()

        self.assertIn("2 ventes en attente", html)

    def test_l_ecran_ventes_sans_vente_en_pause_n_a_pas_d_encadre(self):
        html = self.client_http.get("/laboutik/caisse/recap-en-cours/").content.decode()

        self.assertNotIn('data-testid="ventes-en-pause-titre"', html)

    # ------------------------------------------------------------------ #
    #  Reprendre / Resume
    # ------------------------------------------------------------------ #

    def test_reprendre_redirige_vers_sa_caisse_sans_rien_supprimer(self):
        """Reprendre redirige vers la caisse du comptoir avec ?reprendre=<uuid>. La
        vente en pause existe encore : c'est la caisse qui la supprime.
        / Resume redirects with ?reprendre=<uuid>; the paused sale still exists."""
        commande = self._une_vente_en_pause()

        reponse = self.client_http.post(
            "/laboutik/pause/reprendre/", {"uuid_vente": str(commande.uuid)}
        )

        self.assertEqual(reponse.status_code, 204)
        self.assertIn(f"uuid_pv={self.comptoir.uuid}", reponse["HX-Redirect"])
        self.assertIn(f"reprendre={commande.uuid}", reponse["HX-Redirect"])
        self.assertTrue(Vente.objects.filter(pk=commande.pk).exists())

    def test_la_caisse_remet_les_lignes_et_supprime_la_pause(self):
        """La caisse rend les lignes (la biere en tuile simple, le burger avec son
        tarif), puis la vente en pause est supprimee.
        / The POS renders the lines, then the paused sale is deleted."""
        commande = self._une_vente_en_pause()
        reponse = self.client_http.post(
            "/laboutik/pause/reprendre/", {"uuid_vente": str(commande.uuid)}
        )

        html = self.client_http.get(reponse["HX-Redirect"]).content.decode()

        self.assertIn('data-testid="vente-a-reprendre"', html)
        self.assertIn(f'data-line-id="{self.biere.uuid}"', html)
        self.assertIn(
            f'data-line-id="{self.burger.uuid}--{self.prix_du_burger_double.uuid}"',
            html,
        )
        self.assertIn('data-quantite="2"', html)
        self.assertFalse(Vente.objects.exists())

    def test_recharger_la_caisse_ne_remet_pas_les_lignes_deux_fois(self):
        """2e chargement de la meme adresse : rien a reprendre, pas d'erreur.
        / Reloading the same URL: nothing to resume, no error."""
        commande = self._une_vente_en_pause()
        reponse = self.client_http.post(
            "/laboutik/pause/reprendre/", {"uuid_vente": str(commande.uuid)}
        )
        self.client_http.get(reponse["HX-Redirect"])

        rechargement = self.client_http.get(reponse["HX-Redirect"])

        self.assertEqual(rechargement.status_code, 200)
        self.assertNotIn(
            'data-testid="vente-a-reprendre"', rechargement.content.decode()
        )

    def test_reprendre_sur_un_point_de_vente_a_tables_ouvre_l_ecran_de_vente(self):
        """Vente mise en pause sans table sur la salle (point de vente a tables). Sa
        reprise ouvre l'ecran de vente, sans la grille des tables par-dessus : comme
        apres « Continuer sans table ». Les lignes sont bien rendues.
        / Resuming on a table point of sale opens the sales screen, without the grid."""
        reponse_de_la_pause = self._mettre_en_pause(
            self._panier_biere_et_burger(), point_de_vente=self.salle
        )
        self.assertEqual(reponse_de_la_pause.status_code, 200)
        vente_en_pause_de_la_salle = ventes_en_pause_du_lieu().get()
        reponse = self.client_http.post(
            "/laboutik/pause/reprendre/",
            {"uuid_vente": str(vente_en_pause_de_la_salle.uuid)},
        )

        html = self.client_http.get(reponse["HX-Redirect"]).content.decode()

        self.assertIn('data-testid="vente-a-reprendre"', html)
        self.assertNotIn('data-testid="resto-tables-screen"', html)

    def test_ouvrir_un_point_de_vente_a_tables_montre_la_grille(self):
        """Sans table choisie et sans reprise, la salle s'ouvre sur la grille des tables.
        / Without table and without resume, the table point of sale shows the grid."""
        html = self.client_http.get(
            "/laboutik/caisse/point_de_vente/", {"uuid_pv": str(self.salle.uuid)}
        ).content.decode()

        self.assertIn('data-testid="resto-tables-screen"', html)

    def test_reprendre_sur_un_autre_point_de_vente_ne_fait_rien(self):
        """?reprendre=<uuid> sur la caisse de la salle : la vente en pause du comptoir
        n'est ni rendue ni supprimee.
        / Another point of sale: the counter's paused sale is left untouched."""
        commande = self._une_vente_en_pause()

        html = self.client_http.get(
            "/laboutik/caisse/point_de_vente/",
            {"uuid_pv": str(self.salle.uuid), "reprendre": str(commande.uuid)},
        ).content.decode()

        self.assertNotIn('data-testid="vente-a-reprendre"', html)
        self.assertTrue(Vente.objects.filter(pk=commande.pk).exists())

    def test_reprendre_ecarte_un_tarif_qui_n_est_plus_vendu(self):
        """Le tarif double est depublie : le burger est signale, pas remis.
        / The double price is unpublished: the burger is reported, not put back."""
        commande = self._une_vente_en_pause()
        self.prix_du_burger_double.publish = False
        self.prix_du_burger_double.save()

        reponse = self.client_http.post(
            "/laboutik/pause/reprendre/", {"uuid_vente": str(commande.uuid)}
        )
        html = self.client_http.get(reponse["HX-Redirect"]).content.decode()

        self.assertIn('data-testid="vente-reprise-ecartes"', html)
        self.assertNotIn(f'data-line-id="{self.burger.uuid}--', html)
        self.assertIn(f'data-line-id="{self.biere.uuid}"', html)

    def test_le_commentaire_suit_la_vente_de_la_pause_a_la_reprise(self):
        """Sur la vente, dans l'encadré de l'écran Ventes, puis dans la caisse reprise.
        / On the sale, in the Sales screen box, then in the resumed register."""
        self.client_http.post(
            "/laboutik/pause/mettre_en_pause/",
            data={
                "uuid_pv": str(self.comptoir.uuid),
                "id_table": "",
                "type_app": "unknown",
                "commentaire": ' Sophie "S" <3 ',
                f"repid-{self.biere.uuid}": "1",
            },
        )
        vente = ventes_en_pause_du_lieu().get()
        self.assertEqual(vente.commentaire, 'Sophie "S" <3')

        ecran_ventes = self.client_http.get(
            "/laboutik/caisse/recap-en-cours/"
        ).content.decode()
        (commentaire_affiche,) = textes_des_elements(
            ecran_ventes, "vente-en-pause-1-commentaire"
        )
        self.assertEqual(commentaire_affiche.strip(), 'Sophie "S" <3')

        reponse = self.client_http.post(
            "/laboutik/pause/reprendre/", {"uuid_vente": str(vente.uuid)}
        )
        html = self.client_http.get(reponse["HX-Redirect"]).content.decode()
        self.assertIn(
            'data-commentaire="Sophie &quot;S&quot; &lt;3"',
            html,
        )

    def test_une_pause_sans_commentaire_n_affiche_pas_de_ligne_vide(self):
        self._une_vente_en_pause()

        ecran_ventes = self.client_http.get(
            "/laboutik/caisse/recap-en-cours/"
        ).content.decode()

        self.assertIn('data-testid="vente-en-pause-1"', ecran_ventes)
        self.assertNotIn('data-testid="vente-en-pause-1-commentaire"', ecran_ventes)

    def test_une_vente_en_pause_ne_se_reprend_qu_une_fois(self):
        """
        Deux reprises de la meme vente (deux caisses) : la 1re recoit les lignes,
        la 2e ne recoit rien. La vente en pause est effacee.
        / Two resumes of the same sale: only the 1st gets the lines.
        """
        commande = self._une_vente_en_pause()

        premiere_reprise = reprendre_la_vente_en_pause(
            str(commande.uuid), self.comptoir, _tarifs_vendables_a_la_caisse()
        )
        deuxieme_reprise = reprendre_la_vente_en_pause(
            str(commande.uuid), self.comptoir, _tarifs_vendables_a_la_caisse()
        )

        lignes_reprises, _noms_ecartes, _commentaire = premiere_reprise
        self.assertEqual(len(lignes_reprises), 2)
        self.assertIsNone(deuxieme_reprise)
        self.assertFalse(Vente.objects.exists())

    def test_une_vente_deja_reprise_affiche_un_bandeau(self):
        """
        La caisse ouverte avec ?reprendre=<uuid> d'une vente qui n'existe plus : un
        bandeau le dit, aucune ligne n'est remise.
        / A resume URL for a sale that no longer exists: a banner, no line.
        """
        commande = self._une_vente_en_pause()
        reponse = self.client_http.post(
            "/laboutik/pause/reprendre/", {"uuid_vente": str(commande.uuid)}
        )
        self.client_http.get(reponse["HX-Redirect"])

        html = self.client_http.get(reponse["HX-Redirect"]).content.decode()

        self.assertIn('data-testid="vente-reprise-introuvable"', html)
        self.assertNotIn('data-testid="vente-a-reprendre"', html)

    # ------------------------------------------------------------------ #
    #  Supprimer / Delete
    # ------------------------------------------------------------------ #

    def test_supprimer_verifie_l_acces_du_responsable_au_point_de_vente(self):
        """
        Le responsable de la session n'a pas acces au point de vente de la vente en
        pause : 403, la vente en pause reste.
        / The session manager has no access to the sale's POS: 403, nothing deleted.
        """
        commande = self._une_vente_en_pause()

        with mock.patch(
            "laboutik.views._valider_acces_au_point_de_vente",
            side_effect=PermissionDenied("refus"),
        ) as validation_de_l_acces:
            reponse = self.client_http.post(
                "/laboutik/pause/supprimer/",
                {"uuid_vente": str(commande.uuid)},
            )

        self.assertEqual(reponse.status_code, 403)
        # Le premier argument est la requete : on verifie le point de vente.
        # / The first argument is the request: check the point of sale.
        validation_de_l_acces.assert_called_once()
        self.assertEqual(
            validation_de_l_acces.call_args.args[1], str(self.comptoir.uuid)
        )
        self.assertTrue(Vente.objects.filter(pk=commande.pk).exists())

    def test_supprimer_efface_la_vente_en_pause(self):
        commande = self._une_vente_en_pause()

        reponse = self.client_http.post(
            "/laboutik/pause/supprimer/", {"uuid_vente": str(commande.uuid)}
        )

        self.assertEqual(reponse.status_code, 200)
        self.assertIn('id="ventes-en-pause"', reponse.content.decode())
        self.assertFalse(Vente.objects.exists())
        self.assertFalse(LigneArticle.objects.exists())

    # ------------------------------------------------------------------ #
    #  Cloture / Closure
    # ------------------------------------------------------------------ #

    def test_cloture_avec_une_vente_en_pause_affiche_l_alerte(self):
        """L'alerte liste la vente en pause, rien n'est cloture.
        / The alert lists the paused sale, nothing is closed."""
        self._vendre_au_comptoir()
        self._une_vente_en_pause()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self.client_http.post(
            "/laboutik/caisse/cloturer/", {"uuid_pv": str(self.comptoir.uuid)}
        )

        self.assertIn('data-testid="cloture-ventes-en-pause"', reponse.content.decode())
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant)
        self.assertTrue(ventes_en_pause_du_lieu().exists())

    def test_cloture_forcee_supprime_les_ventes_en_pause(self):
        """« Clôturer et abandonner » : la vente en pause est effacee, le Z est fait.
        / Forced closure: the paused sale is deleted, the closure is done."""
        self._vendre_au_comptoir()
        self._une_vente_en_pause()
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self.client_http.post(
            "/laboutik/caisse/cloturer/",
            {"uuid_pv": str(self.comptoir.uuid), "forcer": "1"},
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        self.assertFalse(ventes_en_pause_du_lieu().exists())
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant + 1)

    # ------------------------------------------------------------------ #
    #  La regle qui reconnait une pause / The rule that recognises a pause
    # ------------------------------------------------------------------ #

    def test_un_partage_commence_n_est_pas_une_pause(self):
        """Une addition partagee du comptoir a deja un reglement : ce n'est pas une
        pause. / A shared counter bill has a payment: not a pause."""
        vente_partagee = self._commencer_un_partage_au_comptoir()

        self.assertTrue(vente_partagee.reglements.exists())
        self.assertFalse(ventes_en_pause_du_lieu().exists())

    def test_l_addition_d_une_table_n_est_pas_une_pause(self):
        """Une vente en attente avec sa table n'est pas une pause.
        / A pending sale with its table is not a pause."""
        reponse = self.client_http.post(
            "/laboutik/commande/ajouter_a_la_table/",
            data={
                "uuid_pv": str(self.salle.uuid),
                "id_table": str(self.table.uuid),
                    f"repid-{self.biere.uuid}": "1",
            },
        )
        vente_de_la_table = Vente.objects.filter(table=self.table).first()

        self.assertIsNotNone(vente_de_la_table, reponse.content.decode()[:500])
        self.assertFalse(ventes_en_pause_du_lieu().exists())

    def test_une_vente_en_ligne_abandonnee_n_est_pas_une_pause(self):
        """Un paiement Stripe abandonne laisse une vente EN_ATTENTE d'une autre
        origine : ce n'est pas une pause.
        / An abandoned Stripe payment's pending sale has another origin."""
        vente_en_ligne = ouvrir_vente(origine=SaleOrigin.LESPASS, nature=Vente.Nature.VENTE)

        self.assertEqual(vente_en_ligne.statut, Vente.Statut.EN_ATTENTE)
        self.assertFalse(ventes_en_pause_du_lieu().exists())
