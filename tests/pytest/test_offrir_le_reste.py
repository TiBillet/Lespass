"""
tests/pytest/test_offrir_le_reste.py
« Offrir le reste » d'une addition partagée (CHANTIER 10, §5.10, D8, D10).
/ "Offer the rest" of a shared bill.

LOCALISATION : tests/pytest/test_offrir_le_reste.py

RÈGLES MÉTIER TESTÉES
- En mode gérant, une addition qui a déjà une part payée se solde en offrant ce qui
  reste dû : la vente est encaissée (REGLEE), la table est libérée.
- Le reste offert est réparti sur les articles dans l'ordre d'écriture. Chaque article
  reçoit au plus son total catalogue, moins la valeur des unités déjà payées par une
  part « articles ».
- Un article offert en entier passe à la TVA 0 (comme OFFRIR). Un article offert en
  partie garde son taux. Tout article touché porte la mention « offert » (OFFRIR).
- Un seul règlement FREE du reste, dont l'uuid est la clé d'idempotence.
- Refus sans rien écrire : pas en mode gérant, reste annoncé différent du reste relu,
  reste à 0 (pas de règlement FREE à 0).
- Le bouton n'apparaît qu'en mode gérant, et seulement quand une part est payée.
- La clôture du solde compte la part de la veille en « reçu les jours précédents » ;
  le chiffre d'affaires net est l'argent reçu. Au FEC, la J de la part crédite le
  419800, la J du solde le débite ; le montant offert n'écrit aucune ligne.
- Le service : `part_offerte` et `offert_en_totalite` sont exclusifs.
/ Business rules tested: offering the remainder settles the bill; its spread over the
items; VAT of fully and partly offered items; one FREE payment; refusals; the button;
closure and FEC of the settlement; the service's exclusive parameters.

D'OÙ VIENNENT LES VALEURS (spec §9, fil rouge) : une addition de 38,00 € (3800) =
un repas à 14,00 € (TVA 10 %) écrit en premier, puis un vin à 24,00 € (TVA 20 %).
Une part de 20,00 € (2000) en espèces la veille. Reste offert : 18,00 € (1800) =
14,00 € sur le repas (offert en entier) + 4,00 € sur le vin (offert en partie).
Vin : net 2000, HT = arrondi(2000 × 100 / 120 = 1666,67) = 1667, TVA 333.

L'HEURE : chaque commande, part, offre et clôture se fait à une heure choisie, en
remplaçant `django.utils.timezone.now` pendant l'appel (comme `test_fec_avances.py`).
Dates en avril 2026 (heure d'été, Paris = UTC+2).
/ Time: each step happens at a chosen time (timezone.now patched).

Lancer / Run : make test ARGS="tests/pytest/test_offrir_le_reste.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import uuid as uuid_module  # noqa: E402
from datetime import datetime, time  # noqa: E402
from decimal import Decimal  # noqa: E402
from unittest.mock import patch  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from django.db import connection  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

import comptabilite.tasks  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import (  # noqa: E402
    Configuration,
    LigneArticle,
    PaymentMethod,
    Product,
)
from BaseBillet.models_vente import Reglement, Vente  # noqa: E402
from BaseBillet.services_vente import (  # noqa: E402
    EgaliteDeVenteRompue,
    ajouter_reglement,
    appliquer_le_paiement_a_un_article,
)
from comptabilite.ventilation import ecritures_de_l_export  # noqa: E402
from fabriques_responsable_caisse import ouvrir_la_caisse_pour_ce_compte  # noqa: E402
from fabriques_vente import creer_tarif_vendu, verifier_egalites  # noqa: E402
from laboutik.models import LaboutikConfiguration, PointDeVente, Table  # noqa: E402
from laboutik.plan_comptable import s_assurer_que_le_plan_existe  # noqa: E402
from laboutik.services_addition_partagee import cle_d_article  # noqa: E402
from laboutik.services_table import vente_de_l_addition_de_la_table  # noqa: E402

FUSEAU_DE_PARIS = ZoneInfo("Europe/Paris")

# Les montants du fil rouge, en centimes (spec §9).
# / The running example's amounts, in cents.
PRIX_DU_REPAS = 1400
PRIX_DU_VIN = 2400
TOTAL_DE_L_ADDITION = 3800
PART_DE_LA_VEILLE = 2000
RESTE_OFFERT = 1800

# Le compte des avances sur additions et celui des espèces, plan par défaut.
# / The bill advances account and the cash account, default chart.
NUMERO_DU_COMPTE_DES_AVANCES = "419800"
NUMERO_DU_COMPTE_DES_ESPECES = "530000"
CODE_JOURNAL_DE_LA_SALLE = "SALLE"


def heure_de_paris(annee, mois, jour, heure, minute=0):
    """Un moment en heure de Paris. / A moment in Paris time."""
    return datetime(annee, mois, jour, heure, minute, tzinfo=FUSEAU_DE_PARIS)


def mouvements_du_compte(ecritures, numero_du_compte):
    """
    La somme des débits et la somme des crédits d'un compte, sur toutes les écritures.
    / The sum of debits and the sum of credits of an account, over all entries.

    :return: (débits, crédits), en centimes
    """
    total_des_debits = 0
    total_des_credits = 0
    for ecriture in ecritures:
        for ligne in ecriture["lignes"]:
            if ligne["compte"] == numero_du_compte:
                total_des_debits += ligne["debit"]
                total_des_credits += ligne["credit"]
    return total_des_debits, total_des_credits


def verifier_que_chaque_ecriture_est_equilibree(ecritures):
    """
    Chaque écriture : Σ débits = Σ crédits.
    / Each entry: debits = credits.
    """
    for ecriture in ecritures:
        total_des_debits = 0
        total_des_credits = 0
        for ligne in ecriture["lignes"]:
            total_des_debits += ligne["debit"]
            total_des_credits += ligne["credit"]
        assert total_des_debits == total_des_credits, ecriture


class TestOffrirLeReste(FastTenantTestCase):
    """
    « Offrir le reste » d'une addition dont une part est déjà payée.
    / "Offer the rest" of a bill with a part already paid.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_offrir_le_reste"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-offrir-le-reste.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test offrir le reste"

    def setUp(self):
        """
        Le lieu de test : caisse activée (Paris, fermeture à 2 h), plan comptable, une
        salle qui prend les commandes, une table, un repas à 14,00 € (TVA 10 %) et un
        vin à 24,00 € (TVA 20 %). Un caissier connecté a ouvert la caisse en mode
        gérant.
        / The test venue: register on, chart, a dining room, a table, a meal and a wine.
        A logged-in cashier opened the register in manager mode.
        """
        # Le rollback du test précédent a rendu le `search_path` au public.
        # / The previous test's rollback returned the search_path to public.
        connection.set_tenant(self.tenant)

        # Le singleton de la caisse porte la clé des empreintes (tests/PIEGES.md 9.86).
        # / The register singleton carries the fingerprint key.
        configuration_de_la_caisse = LaboutikConfiguration.get_solo()
        configuration_de_la_caisse.fond_de_caisse = 0
        configuration_de_la_caisse.save()

        # Toutes les valeurs lues par la caisse et la clôture sont écrites ici : le
        # cache de la configuration garde les valeurs du test précédent.
        # / Every value read by the register and the closure is written here.
        configuration = Configuration.get_solo()
        configuration.fuseau_horaire = "Europe/Paris"
        configuration.heure_de_fermeture = time(2, 0)
        configuration.module_monnaie_locale = True
        configuration.module_caisse = True
        configuration.save()

        s_assurer_que_le_plan_existe()

        tarif_vendu_du_repas = creer_tarif_vendu(
            nom="Repas offrir",
            prix_en_euros="14.00",
            taux_tva="10.00",
            methode_caisse=Product.VENTE,
            categorie_article=Product.VENTE,
        )
        tarif_vendu_du_vin = creer_tarif_vendu(
            nom="Vin offrir",
            prix_en_euros="24.00",
            taux_tva="20.00",
            methode_caisse=Product.VENTE,
            categorie_article=Product.VENTE,
        )
        self.prix_du_repas = tarif_vendu_du_repas.price
        self.repas = self.prix_du_repas.product
        self.prix_du_vin = tarif_vendu_du_vin.price
        self.vin = self.prix_du_vin.product

        self.salle = PointDeVente.objects.create(
            name="Salle offrir le reste",
            comportement=PointDeVente.DIRECT,
            service_direct=False,
            accepte_commandes=True,
            accepte_especes=True,
            accepte_carte_bancaire=True,
            accepte_cheque=True,
            code_journal=CODE_JOURNAL_DE_LA_SALLE,
        )
        self.salle.products.add(self.repas, self.vin)
        self.table = Table.objects.create(name="Table offrir le reste")

        self.caissier, _caissier_cree = TibilletUser.objects.get_or_create(
            email="caissier-offrir-le-reste@tibillet.localhost",
            defaults={
                "username": "caissier-offrir-le-reste@tibillet.localhost",
                "is_active": True,
            },
        )
        self.caissier.client_admin.add(self.tenant)
        self.client_http = TenantClient(self.tenant)
        self.client_http.force_login(self.caissier)
        # Mode gérant à oui (voir la fabrique). A appeler APRÈS la création de la salle.
        # / Manager mode on. Call it AFTER the dining room exists.
        self.responsable = ouvrir_la_caisse_pour_ce_compte(
            self.client_http, self.caissier
        )
        self.responsable.edit_mode = True
        self.responsable.save(update_fields=["edit_mode"])

    # ------------------------------------------------------------------
    # Outils du test
    # / Test helpers
    # ------------------------------------------------------------------

    def _ajouter_a_la_table_a(self, produit, prix, quantite, moment):
        """
        « Ajouter à la table » d'un article, à `moment` : sa ligne est écrite dans
        l'addition de la table.
        / "Add to table" of one item at `moment`.
        """
        donnees = {
            "uuid_pv": str(self.salle.uuid),
            "id_table": str(self.table.uuid),
            "type_app": "unknown",
            f"repid-{produit.uuid}--{prix.uuid}": str(quantite),
        }
        with patch("django.utils.timezone.now", return_value=moment):
            reponse = self.client_http.post(
                "/laboutik/commande/ajouter_a_la_table/", data=donnees
            )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    def _addition_de_38_euros(self):
        """
        Le repas à 14,00 € écrit à 20 h, puis le vin à 24,00 € à 20 h 05 (le 10 avril).
        / The meal written at 8 pm, then the wine at 8:05 pm (10 April).

        :return: la vente EN_ATTENTE de l'addition
        """
        self._ajouter_a_la_table_a(
            self.repas, self.prix_du_repas, 1, heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._ajouter_a_la_table_a(
            self.vin, self.prix_du_vin, 1, heure_de_paris(2026, 4, 10, 20, 5)
        )
        return vente_de_l_addition_de_la_table(self.table)

    def _payer_une_part_a(self, reste_annonce, moment, **champs_de_la_part):
        """
        Une part payée par l'écran de partage, à `moment`.
        / A part paid through the sharing screen, at `moment`.
        """
        donnees = {
            "uuid_pv": str(self.salle.uuid),
            "type_app": "unknown",
            "id_table": str(self.table.uuid),
            "uuid_addition": "",
            "reste_annonce_centimes": str(reste_annonce),
            "cle_idempotence_paiement": str(uuid_module.uuid4()),
            "moyen": "espece",
        }
        donnees.update(champs_de_la_part)
        with patch("django.utils.timezone.now", return_value=moment):
            reponse = self.client_http.post(
                "/laboutik/partage/payer_une_part/", data=donnees
            )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])

    def _payer_une_part_en_montant_a(self, montant, reste_annonce, moment):
        """Une part « montant » en espèces. / An amount part in cash."""
        self._payer_une_part_a(
            reste_annonce,
            moment,
            facon="montant",
            montant_centimes=str(montant),
        )

    def _offrir_le_reste_a(self, reste_annonce, moment, cle=None):
        """
        POST « Offrir le reste », à `moment`.
        / POST "Offer the rest", at `moment`.

        :return: la réponse HTTP
        """
        donnees = {
            "uuid_pv": str(self.salle.uuid),
            "type_app": "unknown",
            "id_table": str(self.table.uuid),
            "uuid_addition": "",
            "reste_annonce_centimes": str(reste_annonce),
            "cle_idempotence_paiement": str(cle or uuid_module.uuid4()),
        }
        with patch("django.utils.timezone.now", return_value=moment):
            return self.client_http.post(
                "/laboutik/partage/offrir_le_reste/", data=donnees
            )

    def _ouvrir_le_partage(self):
        """
        La page de partage de la table, le 10 avril à 23 h.
        Toutes les requêtes du test se font à une heure choisie : la session est
        réenregistrée à chaque requête, avec une date d'expiration calculée depuis
        l'heure de la requête. Une requête à l'heure réelle (décembre) après une
        requête d'avril trouverait la session expirée (403).
        / The table's sharing page, at a chosen time: the session expiry follows the
        request time, so a real-time request after an April one finds it expired.
        """
        with patch(
            "django.utils.timezone.now", return_value=heure_de_paris(2026, 4, 10, 23, 0)
        ):
            reponse = self.client_http.post(
                "/laboutik/partage/ouvrir/",
                data={
                    "uuid_pv": str(self.salle.uuid),
                    "id_table": str(self.table.uuid),
                },
            )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        return reponse.content.decode()

    def _cloturer_la_j_a(self, moment):
        """
        Le « Z de fin de service » demandé à `moment`. Rend la J créée, ou None.
        / The end-of-service Z requested at `moment`. Returns the J, or None.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            return comptabilite.tasks._creer_la_cloture_journaliere()

    def _ligne_de(self, vente, produit):
        """La ligne d'un produit dans la vente, relue. / A product's line, read back."""
        return LigneArticle.objects.get(
            vente=vente, pricesold__productsold__product=produit
        )

    def _part_la_veille_puis_j(self):
        """
        L'addition de 38,00 € le 10 avril, une part de 20,00 € en espèces à 22 h, puis
        la J du soir (11 avril, 1 h).
        / The 38.00 bill, a 20.00 cash part at 10 pm, then the evening J.

        :return: (la vente, la J du soir)
        """
        vente = self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 22, 0)
        )
        journee_de_la_part = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 1, 0))
        return vente, journee_de_la_part

    # ------------------------------------------------------------------
    # 1. Le solde
    # / 1. The settlement
    # ------------------------------------------------------------------

    def test_offrir_le_reste_solde_la_vente(self):
        """
        Spec §9 : 38,00 €, part de 20,00 € la veille, J du soir. Le lendemain, « Offrir
        le reste » : la vente est REGLEE, la table libre. Les 18,00 € offerts vont au
        repas (14,00 €, écrit en premier) puis au vin (4,00 €). Un règlement FREE de
        18,00 €. La J du solde : CA net 20,00 €, « reçu les jours précédents »
        −20,00 €, aucun argent reçu ce jour-là.
        / Settlement: sale REGLEE, 1800 offered in write order, one FREE of 1800, J of
        the settlement: net revenue 2000, R3 = 2000.
        """
        vente, _journee_de_la_part = self._part_la_veille_puis_j()

        reponse = self._offrir_le_reste_a(
            RESTE_OFFERT, heure_de_paris(2026, 4, 11, 20, 0)
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        vente.refresh_from_db()
        assert vente.statut == Vente.Statut.REGLEE
        self.table.refresh_from_db()
        assert self.table.statut == Table.LIBRE

        ligne_du_repas = self._ligne_de(vente, self.repas)
        ligne_du_vin = self._ligne_de(vente, self.vin)
        assert ligne_du_repas.part_offerte == PRIX_DU_REPAS
        assert ligne_du_vin.part_offerte == RESTE_OFFERT - PRIX_DU_REPAS
        assert ligne_du_repas.source_offert == LigneArticle.SourceOffert.OFFRIR
        assert ligne_du_vin.source_offert == LigneArticle.SourceOffert.OFFRIR

        reglements_offerts = list(
            Reglement.objects.filter(vente=vente, moyen=PaymentMethod.FREE)
        )
        assert len(reglements_offerts) == 1
        assert reglements_offerts[0].montant == RESTE_OFFERT
        verifier_egalites(vente)
        assert vente.total_ttc == PART_DE_LA_VEILLE

        journee_du_solde = self._cloturer_la_j_a(heure_de_paris(2026, 4, 12, 1, 0))

        assert journee_du_solde.total_general == PART_DE_LA_VEILLE
        assert journee_du_solde.total_argent_recu == 0
        assert (
            journee_du_solde.rapport_json["reconciliation"][
                "recu_les_jours_precedents_en_centimes"
            ]
            == -PART_DE_LA_VEILLE
        )

    def test_unites_payees_par_articles_non_offertes(self):
        """
        2 repas (une ligne de 28,00 €), puis le vin. Une part « articles » paie 1 repas
        (14,00 €). Reste 38,00 € : la ligne des repas reçoit au plus 14,00 € (28,00 −
        le repas payé), le vin reçoit les 24,00 € restants.
        / The repas line gets at most its total minus the paid unit; the wine gets the rest.
        """
        self._ajouter_a_la_table_a(
            self.repas, self.prix_du_repas, 2, heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._ajouter_a_la_table_a(
            self.vin, self.prix_du_vin, 1, heure_de_paris(2026, 4, 10, 20, 5)
        )
        vente = vente_de_l_addition_de_la_table(self.table)
        cle_du_repas = cle_d_article(self.prix_du_repas.uuid, PRIX_DU_REPAS)
        self._payer_une_part_a(
            2 * PRIX_DU_REPAS + PRIX_DU_VIN,
            heure_de_paris(2026, 4, 10, 21, 0),
            facon="articles",
            **{f"quantite_{cle_du_repas}": "1"},
        )

        reponse = self._offrir_le_reste_a(
            PRIX_DU_REPAS + PRIX_DU_VIN, heure_de_paris(2026, 4, 10, 22, 0)
        )

        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:500])
        ligne_des_repas = self._ligne_de(vente, self.repas)
        ligne_du_vin = self._ligne_de(vente, self.vin)
        assert ligne_des_repas.part_offerte == PRIX_DU_REPAS
        assert ligne_des_repas.total_ttc == PRIX_DU_REPAS
        assert ligne_du_vin.part_offerte == PRIX_DU_VIN
        verifier_egalites(vente)

    def test_article_offert_en_partie_garde_sa_tva(self):
        """
        Fil rouge : le vin reçoit 4,00 € offerts sur 24,00 €. Il garde sa TVA de 20 % :
        net 20,00 €, HT 16,67 €, TVA 3,33 €.
        / The partly offered wine keeps its 20 % VAT: net 2000, HT 1667, VAT 333.
        """
        vente = self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 21, 0)
        )

        self._offrir_le_reste_a(RESTE_OFFERT, heure_de_paris(2026, 4, 10, 22, 0))

        ligne_du_vin = self._ligne_de(vente, self.vin)
        assert ligne_du_vin.vat == Decimal("20.00")
        assert ligne_du_vin.total_ttc == 2000
        assert ligne_du_vin.total_ht == 1667
        assert ligne_du_vin.total_tva == 333

    def test_article_offert_en_entier_tva_zero(self):
        """
        Fil rouge : le repas (14,00 €) est offert en entier. Comme OFFRIR : TVA 0, net,
        HT et TVA à 0.
        / The fully offered meal: VAT 0, net, HT and VAT at 0.
        """
        vente = self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 21, 0)
        )

        self._offrir_le_reste_a(RESTE_OFFERT, heure_de_paris(2026, 4, 10, 22, 0))

        ligne_du_repas = self._ligne_de(vente, self.repas)
        assert ligne_du_repas.vat == Decimal("0")
        assert ligne_du_repas.total_ttc == 0
        assert ligne_du_repas.total_ht == 0
        assert ligne_du_repas.total_tva == 0

    # ------------------------------------------------------------------
    # 2. Les refus
    # / 2. Refusals
    # ------------------------------------------------------------------

    def _verifier_que_rien_n_est_ecrit(self, vente):
        """
        La vente reste EN_ATTENTE, sans règlement FREE, aucun article offert.
        / The sale stays pending, no FREE payment, no offered item.
        """
        vente.refresh_from_db()
        assert vente.statut == Vente.Statut.EN_ATTENTE
        assert not Reglement.objects.filter(
            vente=vente, moyen=PaymentMethod.FREE
        ).exists()
        assert not LigneArticle.objects.filter(vente=vente, part_offerte__gt=0).exists()

    def test_refuse_sans_mode_gerant(self):
        """
        Le responsable de la caisse n'est pas en mode gérant : refus (400, la caisse
        n'affiche que les refus en 400 ou 422), avec son message ; rien n'est écrit.
        / Not in manager mode: refused (400) with its message, nothing written.
        """
        vente = self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 21, 0)
        )
        self.responsable.edit_mode = False
        self.responsable.save(update_fields=["edit_mode"])

        reponse = self._offrir_le_reste_a(
            RESTE_OFFERT, heure_de_paris(2026, 4, 10, 22, 0)
        )

        assert reponse.status_code == 400
        assert "Seul le mode gérant peut offrir le reste." in reponse.content.decode()
        self._verifier_que_rien_n_est_ecrit(vente)

    def test_meme_cle_une_seule_ecriture(self):
        """
        Double appui : deux POST avec la même clé. Un seul règlement FREE, dont l'uuid
        est la clé ; la 2ᵉ réponse dit « déjà enregistré ».
        / Double tap: one FREE payment (uuid = key); the 2nd answer says "already done".
        """
        vente = self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 21, 0)
        )
        cle = uuid_module.uuid4()

        premiere_reponse = self._offrir_le_reste_a(
            RESTE_OFFERT, heure_de_paris(2026, 4, 10, 22, 0), cle
        )
        seconde_reponse = self._offrir_le_reste_a(
            RESTE_OFFERT, heure_de_paris(2026, 4, 10, 22, 1), cle
        )

        reglements_offerts = list(
            Reglement.objects.filter(vente=vente, moyen=PaymentMethod.FREE)
        )
        assert premiere_reponse.status_code == 200
        vente.refresh_from_db()
        assert vente.statut == Vente.Statut.REGLEE
        assert len(reglements_offerts) == 1
        assert reglements_offerts[0].uuid == cle
        assert "déjà enregistré" in seconde_reponse.content.decode()

    def test_vente_incoherente_affiche_la_page_sans_erreur_500(self):
        """
        `encaisser_vente` lève EgaliteDeVenteRompue (règlements et articles ne tiennent
        pas) : la page du partage revient avec un message (400). Le bloc atomic a tout
        annulé : ni règlement FREE, ni article offert.
        / Broken sale equality: the sharing page comes back (400), all rolled back.
        """
        vente = self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 21, 0)
        )

        with patch(
            "laboutik.validation_des_lignes.encaisser_vente",
            side_effect=EgaliteDeVenteRompue("egalite rompue"),
        ):
            reponse = self._offrir_le_reste_a(
                RESTE_OFFERT, heure_de_paris(2026, 4, 10, 22, 0)
            )

        assert reponse.status_code == 400
        assert "la vente est incohérente" in reponse.content.decode()
        self._verifier_que_rien_n_est_ecrit(vente)

    def test_reste_annonce_different_refuse(self):
        """
        L'écran annonce un reste de 19,00 € ; relu sous verrou, il vaut 18,00 € :
        refus (400), rien n'est écrit.
        / Announced remainder differs from the re-read one: refused, nothing written.
        """
        vente = self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 21, 0)
        )

        reponse = self._offrir_le_reste_a(
            RESTE_OFFERT + 100, heure_de_paris(2026, 4, 10, 22, 0)
        )

        assert reponse.status_code == 400
        assert "le reste est maintenant de 18,00\u00a0€" in reponse.content.decode()
        self._verifier_que_rien_n_est_ecrit(vente)

    def test_offrir_le_reste_a_zero_est_refuse(self):
        """
        Tout est déjà payé (règlement de 38,00 € écrit sans encaisser) : le reste vaut 0.
        Refus (400), aucun règlement FREE à 0 (contrainte `reglement_montant_non_nul`).
        / Remainder 0: refused, no FREE payment of 0.
        """
        vente = self._addition_de_38_euros()
        ajouter_reglement(vente, moyen=PaymentMethod.CASH, montant=TOTAL_DE_L_ADDITION)

        reponse = self._offrir_le_reste_a(0, heure_de_paris(2026, 4, 10, 22, 0))

        assert reponse.status_code == 400
        self._verifier_que_rien_n_est_ecrit(vente)

    # ------------------------------------------------------------------
    # 3. Le bouton
    # / 3. The button
    # ------------------------------------------------------------------

    def test_bouton_visible_en_mode_gerant_apres_une_part(self):
        """
        Mode gérant et une part payée : le bouton « Offrir le reste » est sur la page.
        / Manager mode and a paid part: the button is shown.
        """
        self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 21, 0)
        )

        html = self._ouvrir_le_partage()

        assert 'data-testid="partage-offrir-le-reste"' in html

    def test_bouton_cache_sans_part_payee(self):
        """
        Mode gérant mais aucune part payée : pas de bouton (OFFRIR existe déjà).
        / No paid part: no button.
        """
        self._addition_de_38_euros()

        html = self._ouvrir_le_partage()

        assert 'data-testid="partage-offrir-le-reste"' not in html

    def test_bouton_cache_sans_mode_gerant(self):
        """
        Une part payée mais pas de mode gérant : pas de bouton.
        / A paid part but no manager mode: no button.
        """
        self._addition_de_38_euros()
        self._payer_une_part_en_montant_a(
            PART_DE_LA_VEILLE, TOTAL_DE_L_ADDITION, heure_de_paris(2026, 4, 10, 21, 0)
        )
        self.responsable.edit_mode = False
        self.responsable.save(update_fields=["edit_mode"])

        html = self._ouvrir_le_partage()

        assert 'data-testid="partage-offrir-le-reste"' not in html

    # ------------------------------------------------------------------
    # 4. Le FEC
    # / 4. The FEC
    # ------------------------------------------------------------------

    def test_fec_part_puis_offrir_le_reste(self):
        """
        La J de la part : débit 530000 / crédit 419800 de 20,00 €. La J du solde : débit
        419800 de 20,00 € pour la part ; les ventes et la TVA sont créditées du net
        vendu (20,00 €) ; les 18,00 € offerts n'écrivent aucune ligne. Les deux J sont
        équilibrées et le 419800 revient à zéro.
        / Part's J credits 419800; settlement J debits it; the offered amount writes no
        line; both J balanced.
        """
        _vente, journee_de_la_part = self._part_la_veille_puis_j()
        self._offrir_le_reste_a(RESTE_OFFERT, heure_de_paris(2026, 4, 11, 20, 0))
        journee_du_solde = self._cloturer_la_j_a(heure_de_paris(2026, 4, 12, 1, 0))

        ecritures_de_la_part = ecritures_de_l_export(journee_de_la_part)["ecritures"]
        ecritures_du_solde = ecritures_de_l_export(journee_du_solde)["ecritures"]

        verifier_que_chaque_ecriture_est_equilibree(ecritures_de_la_part)
        verifier_que_chaque_ecriture_est_equilibree(ecritures_du_solde)
        assert mouvements_du_compte(
            ecritures_de_la_part, NUMERO_DU_COMPTE_DES_AVANCES
        ) == (0, PART_DE_LA_VEILLE)
        assert mouvements_du_compte(
            ecritures_de_la_part, NUMERO_DU_COMPTE_DES_ESPECES
        ) == (PART_DE_LA_VEILLE, 0)
        assert mouvements_du_compte(
            ecritures_du_solde, NUMERO_DU_COMPTE_DES_AVANCES
        ) == (PART_DE_LA_VEILLE, 0)

        total_des_debits_du_solde = 0
        total_des_credits_du_solde = 0
        for ecriture in ecritures_du_solde:
            for ligne in ecriture["lignes"]:
                total_des_debits_du_solde += ligne["debit"]
                total_des_credits_du_solde += ligne["credit"]
        assert total_des_debits_du_solde == PART_DE_LA_VEILLE
        assert total_des_credits_du_solde == PART_DE_LA_VEILLE

    # ------------------------------------------------------------------
    # 5. Le service
    # / 5. The service
    # ------------------------------------------------------------------

    def test_part_offerte_et_offert_en_totalite_exclusifs(self):
        """
        `appliquer_le_paiement_a_un_article` refuse `part_offerte` avec
        `offert_en_totalite` (ValueError), sans rien écrire.
        / Both parameters together: ValueError, nothing written.
        """
        vente = self._addition_de_38_euros()
        ligne_du_repas = self._ligne_de(vente, self.repas)

        with self.assertRaises(ValueError):
            appliquer_le_paiement_a_un_article(
                ligne_du_repas,
                taux_tva=Decimal("0"),
                offert_en_totalite=True,
                part_offerte=500,
            )

        ligne_du_repas.refresh_from_db()
        assert ligne_du_repas.part_offerte == 0
        assert not Reglement.objects.filter(vente=vente).exists()
