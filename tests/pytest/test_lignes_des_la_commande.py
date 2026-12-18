"""
tests/pytest/test_lignes_des_la_commande.py — Les lignes d'une table sont ecrites a la commande.
/ A table's sale lines are written when ordered.

LOCALISATION : tests/pytest/test_lignes_des_la_commande.py

CE QUI EST COUVERT / WHAT IS COVERED :
- « Ajouter et envoyer » ecrit les LigneArticle de la commande dans la vente EN_ATTENTE
  de l'addition (uuid_transaction = uuid de l'envoi), au statut O : le stock est
  reserve, pas sorti.
- L'encaissement passe les lignes en V et sort le stock, une seule fois
  (laboutik/validation_des_lignes.py). Une addition abandonnee ne sort rien.
- Le stock reserve compte dans le controle de stock : deux tables ne commandent pas
  la meme derniere unite.
- Le paiement de la table n'ecrit pas ces lignes une 2e fois : seulement celles du
  panier en cours.
- Une table se paie aussi en cashless, et s'offre en mode gerant
  (tests/pytest/test_addition_payee_en_nfc_et_offerte.py).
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
from BaseBillet.models_vente import Reglement, Vente
from comptabilite.models import ClotureCaisse
from inventaire.models import MouvementStock, Stock
from laboutik.models import PointDeVente, Table
from BaseBillet.models import PaymentMethod
from BaseBillet.services_vente import ajouter_reglement
from laboutik.integrity import calculer_hmac
from laboutik.models import LaboutikConfiguration
from laboutik.services_table import (
    abandonner_les_additions_ouvertes,
    vente_de_l_addition_de_la_table,
)
from laboutik.validation_des_lignes import (
    encaisser_et_valider,
    quantite_disponible_a_la_caisse,
)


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
        # Ouvre la caisse avec ce compte comme responsable (session du client).
        # A appeler APRES la creation des points de vente du test.
        # / Opens the register with this account as manager (client session).
        self.responsable_de_la_caisse = ouvrir_la_caisse_pour_ce_compte(
            self.client_http, self.caissier
        )

    # ------------------------------------------------------------------ #
    #  Outils / Helpers
    # ------------------------------------------------------------------ #

    def _sortir_du_mode_gerant(self):
        """Le responsable de la caisse quitte le mode gerant : plus d'OFFRIR.
        Le mode gerant est lu en base a chaque requete.
        / The register's manager leaves manager mode (read from the database)."""
        self.responsable_de_la_caisse.edit_mode = False
        self.responsable_de_la_caisse.save(update_fields=["edit_mode"])

    def _formulaire(self, articles, avec_table=True):
        """Les champs de #addition-form. articles = [(produit, prix, quantite)].
        / The #addition-form fields."""
        donnees = {
            "uuid_pv": str(self.salle.uuid if avec_table else self.comptoir.uuid),
            "id_table": str(self.table.uuid) if avec_table else "",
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
        """2 burgers et 1 cafe : 2 lignes dans la vente en attente, avec le meme uuid
        d'envoi. / 2 burgers and 1 coffee: 2 lines on the pending sale, one send uuid."""
        self._ajouter_a_la_table(
            [(self.burger, self.prix_du_burger, 2), (self.cafe, self.prix_du_cafe, 1)]
        )

        vente = vente_de_l_addition_de_la_table(self.table)
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
        lignes = LigneArticle.objects.filter(vente=vente)
        self.assertEqual(lignes.count(), 2)
        uuids_des_envois = set()
        for ligne in lignes:
            uuids_des_envois.add(ligne.uuid_transaction)
        self.assertEqual(len(uuids_des_envois), 1)
        self.assertNotIn(None, uuids_des_envois)
        total_des_lignes = 0
        for ligne in lignes:
            total_des_lignes += ligne.total_catalogue
        self.assertEqual(total_des_lignes, 3000)

    def test_ajouter_a_la_table_reserve_le_stock_sans_le_sortir(self):
        """2 burgers envoyes : lignes au statut O, aucun mouvement de stock, le stock
        reel reste a 10 et le stock disponible tombe a 8.
        / 2 burgers sent: CREATED lines, no stock movement, real stock 10, available 8."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])

        vente = vente_de_l_addition_de_la_table(self.table)
        for ligne in LigneArticle.objects.filter(vente=vente):
            self.assertEqual(ligne.status, LigneArticle.CREATED)
        self.assertFalse(MouvementStock.objects.filter(stock=self.stock_du_burger).exists())
        self.stock_du_burger.refresh_from_db()
        self.assertEqual(self.stock_du_burger.quantite, 10)
        self.assertEqual(quantite_disponible_a_la_caisse(self.stock_du_burger), 8)

    def test_une_2e_table_ne_commande_pas_le_stock_reserve(self):
        """Stock 3, vente hors stock interdite : la Table 9 envoie 2 burgers, une autre
        table en demande 2 → refus. Elle peut encore en commander 1.
        / Stock 3: table 9 sends 2, another table asking for 2 is refused; 1 is fine."""
        Stock.objects.filter(pk=self.stock_du_burger.pk).update(quantite=3)
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        autre_table = Table.objects.create(name="Table 10 test lignes")

        donnees = self._formulaire([(self.burger, self.prix_du_burger, 2)])
        donnees["id_table"] = str(autre_table.uuid)
        reponse_refusee = self.client_http.post(
            "/laboutik/commande/ajouter_a_la_table/", data=donnees
        )
        self.assertEqual(reponse_refusee.status_code, 400)
        self.assertIn("Stock insuffisant", reponse_refusee.content.decode())

        donnees = self._formulaire([(self.burger, self.prix_du_burger, 1)])
        donnees["id_table"] = str(autre_table.uuid)
        reponse_acceptee = self.client_http.post(
            "/laboutik/commande/ajouter_a_la_table/", data=donnees
        )
        self.assertEqual(reponse_acceptee.status_code, 200)

    def test_l_encaissement_valide_les_lignes_et_sort_le_stock_une_fois(self):
        """Paiement de la table : lignes en V, un seul mouvement de vente, stock 8.
        Rejouer l'encaissement ne sort rien de plus.
        / Paying the table: VALID lines, one sale movement, stock 8; replay is a no-op."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        vente = vente_de_l_addition_de_la_table(self.table)

        reponse = self._payer_la_table("espece", [], 2800)
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        for ligne in LigneArticle.objects.filter(vente=vente):
            self.assertEqual(ligne.status, LigneArticle.VALID)
        self.assertEqual(
            MouvementStock.objects.filter(stock=self.stock_du_burger).count(), 1
        )
        self.stock_du_burger.refresh_from_db()
        self.assertEqual(self.stock_du_burger.quantite, 8)

        _vente_encaissee, produits_stock_negatif = encaisser_et_valider(vente)
        self.assertEqual(produits_stock_negatif, [])
        self.stock_du_burger.refresh_from_db()
        self.assertEqual(self.stock_du_burger.quantite, 8)
        self.assertEqual(
            MouvementStock.objects.filter(stock=self.stock_du_burger).count(), 1
        )

    def test_la_validation_recalcule_l_empreinte_de_la_ligne(self):
        """L'empreinte d'une ligne contient son statut : apres O → V, elle est
        recalculee avec le meme maillon precedent.
        / A line's fingerprint includes its status: recomputed after CREATED → VALID."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = vente_de_l_addition_de_la_table(self.table)

        self._payer_la_table("espece", [], 1400)

        cle_hmac = LaboutikConfiguration.get_solo().get_or_create_hmac_key()
        ligne = LigneArticle.objects.get(vente=vente)
        self.assertEqual(ligne.status, LigneArticle.VALID)
        self.assertEqual(
            ligne.hmac_hash, calculer_hmac(ligne, cle_hmac, ligne.previous_hmac or "")
        )

    def test_une_addition_abandonnee_sort_son_stock_en_perte(self):
        """
        Une addition abandonnee a la cloture : ses articles ont ete servis sans etre
        payes. 2 burgers sur 10 sortent en « Perte/casse », avec la table dans le
        motif. Stock reel 8, stock disponible 8 (la reservation a disparu).
        / An abandoned bill: its 2 served burgers leave as a loss. Real stock 8,
        available stock 8.
        """
        from inventaire.models import TypeMouvement

        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])

        abandonner_les_additions_ouvertes()

        mouvement = MouvementStock.objects.get(stock=self.stock_du_burger)
        self.assertEqual(mouvement.type_mouvement, TypeMouvement.PE)
        self.assertEqual(mouvement.quantite, -2)
        self.assertIn(self.table.name, mouvement.motif)
        self.stock_du_burger.refresh_from_db()
        self.assertEqual(self.stock_du_burger.quantite, 8)
        self.assertEqual(quantite_disponible_a_la_caisse(self.stock_du_burger), 8)

    def test_une_addition_partiellement_payee_ne_sort_pas_en_perte(self):
        """Une addition dont une part est payee est epargnee par l'abandon : pas de
        perte, son stock reste reserve.
        / A bill with a paid part is spared: no loss."""
        from BaseBillet.models import PaymentMethod
        from BaseBillet.services_vente import ajouter_reglement

        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        vente = vente_de_l_addition_de_la_table(self.table)
        ajouter_reglement(vente, moyen=PaymentMethod.CASH, montant=100)

        abandonner_les_additions_ouvertes()

        self.assertFalse(MouvementStock.objects.filter(stock=self.stock_du_burger).exists())

    def test_l_api_des_ventes_ne_montre_pas_une_addition_en_cours(self):
        """/api/v2/sales/?status=ALL ne renvoie aucune ligne d'une addition en
        attente ; apres l'encaissement, ses lignes y sont.
        / The sales API never shows a pending bill's lines; after settlement it does."""
        from rest_framework_api_key.models import APIKey

        from BaseBillet.models import ExternalApiKey

        self.caissier.is_superuser = True
        self.caissier.save(update_fields=["is_superuser"])
        api_key_obj, cle_claire = APIKey.objects.create_key(name="ventes-lignes-test")
        ExternalApiKey.objects.create(
            name="ventes-lignes-test", user=self.caissier, key=api_key_obj, sale=True
        )
        entetes = {"HTTP_AUTHORIZATION": f"Api-Key {cle_claire}"}
        from datetime import timedelta

        from django.utils import timezone

        maintenant = timezone.now()
        periode = {
            "start": (maintenant - timedelta(hours=1)).isoformat(),
            "end": (maintenant + timedelta(hours=1)).isoformat(),
        }

        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = vente_de_l_addition_de_la_table(self.table)
        uuid_de_la_ligne = str(LigneArticle.objects.get(vente=vente).uuid)

        reponse_avant = self.client_http.get(
            "/api/v2/sales/", {**periode, "status": "ALL"}, **entetes
        )
        self.assertEqual(reponse_avant.status_code, 200, reponse_avant.content[:300])
        self.assertNotIn(uuid_de_la_ligne, reponse_avant.content.decode())

        self._payer_la_table("espece", [], 1400)
        # Le cache de la liste dure 60 s : on le vide pour relire.
        # / The list is cached for 60 s: clear it to read again.
        from django.core.cache import cache

        cache.clear()
        reponse_apres = self.client_http.get("/api/v2/sales/", periode, **entetes)
        self.assertEqual(reponse_apres.status_code, 200)
        self.assertIn(uuid_de_la_ligne, reponse_apres.content.decode())

    def test_l_api_place_une_table_payee_apres_minuit_au_jour_de_l_encaissement(self):
        """
        Une table commandee la veille et payee aujourd'hui sort dans la fenetre
        d'aujourd'hui (heure d'encaissement de la vente), pas dans celle de la veille
        (heure de la commande). Sinon elle ne sortirait dans aucune fenetre.
        / A table ordered yesterday and paid today is listed today, not yesterday.
        """
        from datetime import timedelta

        from django.core.cache import cache
        from django.utils import timezone
        from rest_framework_api_key.models import APIKey

        from BaseBillet.models import ExternalApiKey

        self.caissier.is_superuser = True
        self.caissier.save(update_fields=["is_superuser"])
        api_key_obj, cle_claire = APIKey.objects.create_key(name="ventes-minuit-test")
        ExternalApiKey.objects.create(
            name="ventes-minuit-test", user=self.caissier, key=api_key_obj, sale=True
        )
        entetes = {"HTTP_AUTHORIZATION": f"Api-Key {cle_claire}"}

        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = vente_de_l_addition_de_la_table(self.table)
        ligne = LigneArticle.objects.get(vente=vente)
        # La commande date de la veille. `.update()` : la date seule change.
        # / The order is from yesterday. update(): only the date changes.
        maintenant = timezone.now()
        hier = maintenant - timedelta(days=1)
        LigneArticle.objects.filter(pk=ligne.pk).update(datetime=hier)
        self._payer_la_table("espece", [], 1400)
        cache.clear()

        fenetre_d_aujourd_hui = {
            "start": (maintenant - timedelta(hours=1)).isoformat(),
            "end": (maintenant + timedelta(hours=1)).isoformat(),
        }
        fenetre_de_la_veille = {
            "start": (hier - timedelta(hours=1)).isoformat(),
            "end": (hier + timedelta(hours=1)).isoformat(),
        }
        reponse_d_aujourd_hui = self.client_http.get(
            "/api/v2/sales/", fenetre_d_aujourd_hui, **entetes
        )
        reponse_de_la_veille = self.client_http.get(
            "/api/v2/sales/", fenetre_de_la_veille, **entetes
        )

        self.assertEqual(reponse_d_aujourd_hui.status_code, 200)
        self.assertIn(str(ligne.uuid), reponse_d_aujourd_hui.content.decode())
        self.assertNotIn(str(ligne.uuid), reponse_de_la_veille.content.decode())

    def test_aucune_vente_de_caisse_reglee_ne_garde_une_ligne_creee(self):
        """Comptoir, table : apres l'encaissement, aucune vente LABOUTIK reglee n'a
        de ligne au statut O.
        / Counter and table: no settled register sale keeps a CREATED line."""
        self._vendre_au_comptoir()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        self._payer_la_table(
            "carte_bancaire", [(self.cafe, self.prix_du_cafe, 1)], 1600
        )

        self.assertTrue(
            Vente.objects.filter(statut=Vente.Statut.REGLEE).count() >= 2
        )
        self.assertFalse(
            LigneArticle.objects.filter(
                vente__statut=Vente.Statut.REGLEE,
                status=LigneArticle.CREATED,
            ).exists()
        )

    def test_la_vente_de_l_addition_connait_sa_table(self):
        """Le 1er envoi ouvre une vente rattachee a la table (Vente.table), et les
        envois suivants gardent cette vente.
        / The first send opens a sale linked to the table; later sends keep it."""
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        self._ajouter_a_la_table([(self.cafe, self.prix_du_cafe, 1)])

        ventes_de_la_table = Vente.objects.filter(table=self.table)
        self.assertEqual(ventes_de_la_table.count(), 1)
        self.assertEqual(
            ventes_de_la_table.get(), vente_de_l_addition_de_la_table(self.table)
        )

    def test_une_table_payee_sans_addition_garde_sa_table(self):
        """Une table sans addition, payee directement avec un panier : la vente
        encaissee porte la table.
        / A table without a bill paid straight from the cart: the sale has the table."""
        reponse = self._payer_la_table(
            "espece", [(self.cafe, self.prix_du_cafe, 1)], ""
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente = Vente.objects.get(table=self.table)
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)

    def test_une_table_avec_une_addition_ne_se_supprime_pas(self):
        """Vente.table est en PROTECT : supprimer la table leve ProtectedError.
        / Vente.table is PROTECT: deleting the table raises ProtectedError."""
        from django.db.models import ProtectedError

        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        with self.assertRaises(ProtectedError):
            self.table.delete()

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

    def test_une_table_ne_s_offre_pas_sans_mode_gerant(self):
        """OFFRIR (gift) sans responsable en mode gerant : refuse, la vente reste en
        attente. Avec le mode gerant, voir test_addition_payee_en_nfc_et_offerte.py.
        / GIFT without a manager in manager mode is refused."""
        self._sortir_du_mode_gerant()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        reponse = self._payer_la_table("gift", [], 1400)

        self.assertEqual(reponse.status_code, 400)
        vente = vente_de_l_addition_de_la_table(self.table)
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)

    def test_l_ecran_des_moyens_d_une_table_propose_le_cashless(self):
        """La tuile cashless est proposee pour une table ; OFFRIR seulement en mode
        gerant (absent ici).
        / The cashless tile is offered for a table; GIFT only in manager mode."""
        self._sortir_du_mode_gerant()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])

        reponse = self.client_http.post(
            "/laboutik/paiement/moyens_paiement/", data=self._formulaire([])
        )

        html = reponse.content.decode()
        self.assertIn('data-testid="paiement-btn-cashless"', html)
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
        """« Clôturer et abandonner » : vente annulee, table libre, Z fait.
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
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant + 1)

    def test_cloture_forcee_epargne_une_addition_a_part_payee(self):
        """Une part deja payee : « abandonner » ne l'annule pas, la J est faite.
        / A part already paid: "abandonner" does not cancel it, the J is made."""
        self._vendre_au_comptoir()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        vente = vente_de_l_addition_de_la_table(self.table)
        self.client_http.post(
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
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer=True)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
        self.assertEqual(Reglement.objects.filter(vente=vente).count(), 1)
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant + 1)

    def test_cloture_forcee_sans_vente_reglee_libere_quand_meme_les_tables(self):
        """
        Aucune vente reglee depuis la derniere J, une table non encaissee : « Tout
        clôturer quand même » abandonne l'addition et libere la table, sans creer de J.
        / No settled sale, one unpaid table: forced closure gives up the bill and
        frees the table, without creating a J.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = vente_de_l_addition_de_la_table(self.table)
        nombre_de_clotures_avant = ClotureCaisse.objects.count()

        reponse = self._cloturer(forcer=True)

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        self.assertIn("Aucune vente à clôturer", reponse.content.decode())
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.ANNULEE)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.LIBRE)
        self.assertEqual(ClotureCaisse.objects.count(), nombre_de_clotures_avant)

    def test_cloture_sans_forcer_et_sans_vente_ne_change_rien(self):
        """
        Sans « forcer » et sans vente reglee : 400, la table garde son addition.
        / Not forced, no settled sale: 400, the table keeps its bill.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = vente_de_l_addition_de_la_table(self.table)

        with mock.patch(
            "laboutik.views.additions_de_tables_non_encaissees", return_value=[]
        ):
            reponse = self._cloturer()

        self.assertEqual(reponse.status_code, 400)
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)

    def test_abandon_epargne_une_addition_qui_a_une_part_payee(self):
        """
        Une part de 10 € est payee apres les controles de la cloture : l'abandon
        relit la vente sous verrou et l'epargne. Rien n'est annule.
        / A part paid after the closure checks: the give-up spares the sale.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 2)])
        vente = vente_de_l_addition_de_la_table(self.table)
        ajouter_reglement(vente, moyen=PaymentMethod.CASH, montant=1000)

        resultat = abandonner_les_additions_ouvertes()

        self.assertEqual(resultat["abandonnees"], 0)
        self.assertEqual(resultat["epargnees"], [vente])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)

    def test_abandon_epargne_une_addition_reglee_entre_temps(self):
        """
        L'addition est encaissee sur un autre terminal apres la lecture de la liste :
        la vente relue sous verrou est REGLEE, elle est epargnee (pas de ValueError).
        / The bill is settled elsewhere after the list was read: spared, no error.
        """
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = vente_de_l_addition_de_la_table(self.table)
        liste_lue_avant_l_encaissement = [
            {"table": self.table, "vente": vente, "reste_centimes": 1400}
        ]
        Vente.objects.filter(pk=vente.pk).update(statut=Vente.Statut.REGLEE)

        with mock.patch(
            "laboutik.services_table.additions_de_tables_non_encaissees",
            return_value=liste_lue_avant_l_encaissement,
        ):
            resultat = abandonner_les_additions_ouvertes()

        self.assertEqual(resultat["abandonnees"], 0)
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)

    def test_la_cloture_epargne_une_table_arrivee_apres_les_controles(self):
        """
        La cloture lit « aucune table ouverte », puis une table commande avant la
        fin de service. Sa vente reste en attente, la table occupee : rien n'est
        orphelin.
        / The closure reads "no open table", then a table orders: its pending sale
        and its occupied status are kept.
        """
        self._vendre_au_comptoir()
        self._ajouter_a_la_table([(self.burger, self.prix_du_burger, 1)])
        vente = vente_de_l_addition_de_la_table(self.table)

        with mock.patch(
            "laboutik.views.additions_de_tables_non_encaissees", return_value=[]
        ):
            reponse = self._cloturer()

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
        self.table.refresh_from_db()
        self.assertEqual(self.table.statut, Table.OCCUPEE)
        vente = vente_de_l_addition_de_la_table(self.table)
        self.assertEqual(vente.statut, Vente.Statut.EN_ATTENTE)
