"""
tests/pytest/test_fec_avances.py
Le FEC des avances reçues sur les additions ouvertes (CHANTIER 10, §5.6).
/ The FEC of the advances received on open bills.

LOCALISATION : tests/pytest/test_fec_avances.py

RÈGLES MÉTIER TESTÉES
- La J de la part : débit du compte du moyen, crédit du compte des avances sur
  additions (419800). L'écriture est équilibrée. Le journal est celui de la vente.
- La J du solde : les règlements marqués débitent le 419800 au lieu du compte du moyen.
  L'écriture de la vente reste équilibrée.
- Une J sans vente, qui n'a que des avances, produit ses écritures. Elles sont datées du
  jour local du DÉBUT de la J. Le nom du fichier garde la date locale de sa fin.
- Le FEC et la balance d'un mois contiennent une J sans vente.
- L'API comptable liste une J d'avances seule, et ses routes répondent 200.
- Le solde du 419800 vaut le « déjà reçu » des additions ouvertes à la fin de la J.
- Les écritures d'avance suivent le marqueur, jamais la date : le crédit du 419800 d'une
  J vaut le détail des avances écrit dans son Z.
- Le compte 419800 : créé dans un lieu neuf ; ajouté par la migration aux lieux qui ont
  déjà un plan ; s'il est déjà pris par un autre compte, un avertissement, rien d'écrasé.
/ Business rules tested: advance entries (419800), settlement entries, J without sales,
month FEC and trial balance, accounting API, 419800 balance, marker-driven entries, the
419800 account in the chart.

D'OÙ VIENNENT LES VALEURS (spec §9) : une addition de 38,00 € (3800), une part de
20,00 € (2000) en espèces, le reste de 18,00 € (1800) au solde. Un jus à 3,50 € (350).

L'HEURE : chaque vente, part et clôture se fait à une heure choisie, en remplaçant
`django.utils.timezone.now` pendant l'appel (comme `test_cloture_avances.py`). Dates en
avril 2026 (heure d'été, Paris = UTC+2).
/ Time: each sale, part and closure happens at a chosen time (timezone.now patched).

Lancer / Run : make test ARGS="tests/pytest/test_fec_avances.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import importlib  # noqa: E402
from datetime import date, datetime, time  # noqa: E402
from decimal import Decimal  # noqa: E402
from unittest.mock import patch  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from django.apps import apps as registre_des_applications  # noqa: E402
from django.db import connection  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402
from rest_framework_api_key.models import APIKey  # noqa: E402

import comptabilite.tasks  # noqa: E402
from BaseBillet.models import (  # noqa: E402
    Configuration,
    ExternalApiKey,
    PaymentMethod,
    Product,
    SaleOrigin,
)
from BaseBillet.models_vente import Reglement, Vente  # noqa: E402
from BaseBillet.services_vente import (  # noqa: E402
    ajouter_article,
    ajouter_reglement,
    encaisser_vente,
    ouvrir_vente,
)
from comptabilite.balance import balance_de_la_periode  # noqa: E402
from comptabilite.fec import generer_fec_cloture  # noqa: E402
from comptabilite.models import ClotureCaisse  # noqa: E402
from comptabilite.ventes_a_facturer import ventes_a_facturer_de_la_cloture  # noqa: E402
from comptabilite.ventilation import ecritures_de_l_export  # noqa: E402
from fabriques_panier import identifiant_unique  # noqa: E402
from fabriques_vente import (  # noqa: E402
    creer_tarif_vendu,
    fabriquer_vente_encaissee,
    verifier_egalites,
)
from laboutik.models import (  # noqa: E402
    CompteComptable,
    LaboutikConfiguration,
    MappingMonnaie,
    PointDeVente,
)
from laboutik.plan_comptable import (  # noqa: E402
    ce_qui_manque_pour_exporter,
    charger_le_plan_comptable_par_defaut,
    s_assurer_que_le_plan_existe,
)
from laboutik.plan_comptable_par_defaut import COMPTE_PAR_DEFAUT  # noqa: E402

FUSEAU_DE_PARIS = ZoneInfo("Europe/Paris")

DOMAINE_DU_LIEU_DE_TEST = "test-fec-avances.tibillet.localhost"

# Le compte des avances sur additions et son libellé (spec §10, Q2).
# / The bill advances account and its label.
NUMERO_DU_COMPTE_DES_AVANCES = "419800"
LIBELLE_DU_COMPTE_DES_AVANCES = "Avances reçues sur additions"

# Le compte des espèces du plan par défaut. / The default plan's cash account.
NUMERO_DU_COMPTE_DES_ESPECES = "530000"

# Le compte de la carte bancaire (TPE) du plan par défaut.
# / The default plan's card terminal account.
NUMERO_DU_COMPTE_DE_LA_CARTE_BANCAIRE = "512100"

# Les montants du fil rouge, en centimes (spec §9).
# / The running example's amounts, in cents.
TOTAL_DE_L_ADDITION = 3800
PART_DU_PREMIER_SOIR = 2000
RESTE_PAYE_AU_SOLDE = 1800
PRIX_DU_JUS = 350

# Les codes journal des deux points de vente du test.
# / The journal codes of the test's two points of sale.
CODE_JOURNAL_DE_LA_SALLE = "SALLE"
CODE_JOURNAL_DU_BAR = "BAR"

# Le module de la migration de données du compte (son nom commence par un chiffre :
# il ne s'importe que par `importlib`).
# / The account data migration module (imported with importlib: its name starts
# with a digit).
MODULE_DE_LA_MIGRATION = "laboutik.migrations.0011_compte_avances_sur_additions"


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
    Chaque écriture : Σ débits = Σ crédits (la ventilation le vérifie aussi ; le test
    le relit pour ne pas dépendre d'elle).
    / Each entry: debits = credits, read again by the test.
    """
    for ecriture in ecritures:
        total_des_debits = 0
        total_des_credits = 0
        for ligne in ecriture["lignes"]:
            total_des_debits += ligne["debit"]
            total_des_credits += ligne["credit"]
        assert total_des_debits == total_des_credits, ecriture


class TestFecAvances(FastTenantTestCase):
    """
    Le FEC, la balance et l'API comptable des avances sur additions ; le compte 419800.
    / FEC, trial balance and accounting API of bill advances; the 419800 account.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_fec_avances"

    @classmethod
    def get_test_tenant_domain(cls):
        return DOMAINE_DU_LIEU_DE_TEST

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test FEC avances"

    def setUp(self):
        """
        Le lieu de test : son singleton de caisse, sa configuration (Paris, fermeture à
        2 h), deux points de vente (la salle des additions, le bar du comptoir), un repas
        à 38,00 € et un jus à 3,50 €.
        / The test venue: register singleton, configuration, two points of sale, two
        products.
        """
        # Le rollback du test précédent a rendu le `search_path` au public.
        # / The previous test's rollback returned the search_path to public.
        connection.set_tenant(self.tenant)

        # Le singleton de la caisse porte la clé des empreintes (tests/PIEGES.md 9.86).
        # / The register singleton carries the fingerprint key.
        configuration_de_la_caisse = LaboutikConfiguration.get_solo()
        configuration_de_la_caisse.fond_de_caisse = 0
        configuration_de_la_caisse.save()

        # Toutes les valeurs lues par la clôture sont écrites ici : le cache de la
        # configuration garde les valeurs du test précédent.
        # / Every value read by the closure is written here (the cache survives).
        configuration = Configuration.get_solo()
        configuration.fuseau_horaire = "Europe/Paris"
        configuration.heure_de_fermeture = time(2, 0)
        configuration.save()

        # Le plan par défaut, si le lieu n'en a pas encore (le FEC le charge aussi).
        # / The default chart, if the venue has none yet.
        s_assurer_que_le_plan_existe()

        self.salle = PointDeVente.objects.create(
            name="Salle", code_journal=CODE_JOURNAL_DE_LA_SALLE, hidden=True
        )
        self.bar = PointDeVente.objects.create(
            name="Bar", code_journal=CODE_JOURNAL_DU_BAR, hidden=True
        )
        self.tarif_du_repas = creer_tarif_vendu(
            nom="Repas de table",
            prix_en_euros="38.00",
            taux_tva="10.00",
            methode_caisse=Product.VENTE,
        )
        self.tarif_du_jus = creer_tarif_vendu(
            nom="Jus",
            prix_en_euros="3.50",
            taux_tva="20.00",
            methode_caisse=Product.VENTE,
        )

    # ------------------------------------------------------------------
    # Outils du test
    # / Test helpers
    # ------------------------------------------------------------------

    def _ouvrir_l_addition_de_38_euros_a(self, moment):
        """
        Une addition de la salle ouverte à `moment` : un repas à 38,00 €, EN_ATTENTE.
        / A bill opened at `moment` in the dining room: one meal at 38.00 €, pending.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            addition = ouvrir_vente(
                origine=SaleOrigin.LABOUTIK,
                nature=Vente.Nature.VENTE,
                point_de_vente=self.salle,
            )
            ajouter_article(
                addition,
                pricesold=self.tarif_du_repas,
                quantite=Decimal("1"),
                prix_unitaire=TOTAL_DE_L_ADDITION,
                taux_tva=Decimal("10"),
            )
        return addition

    def _payer_une_part_a(self, addition, montant, moment):
        """
        Une part payée en espèces sur l'addition, à `moment`.
        / A cash part paid on the bill at `moment`.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            return ajouter_reglement(
                addition, moyen=PaymentMethod.CASH, montant=montant
            )

    def _payer_une_part_par_carte_a(self, addition, montant, moment):
        """
        Une part payée par carte bancaire (TPE) sur l'addition, à `moment`.
        / A card part paid on the bill at `moment`.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            return ajouter_reglement(addition, moyen=PaymentMethod.CC, montant=montant)

    def _solder_l_addition_a(self, addition, montant_du_reste, moment):
        """
        Le reste payé en espèces puis l'addition encaissée, à `moment`.
        / The remainder paid in cash, then the bill settled, at `moment`.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            ajouter_reglement(
                addition, moyen=PaymentMethod.CASH, montant=montant_du_reste
            )
            encaisser_vente(addition)
        addition.refresh_from_db()
        verifier_egalites(addition)
        return addition

    def _vendre_un_jus_au_bar_a(self, moment):
        """
        Une vente de comptoir au bar, encaissée à `moment` : un jus à 3,50 € en espèces.
        / A counter sale at the bar, settled at `moment`: one juice in cash.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            vente = fabriquer_vente_encaissee(
                origine=SaleOrigin.LABOUTIK,
                point_de_vente=self.bar,
                articles=[
                    {
                        "pricesold": self.tarif_du_jus,
                        "quantite": Decimal("1"),
                        "prix_unitaire": PRIX_DU_JUS,
                        "taux_tva": Decimal("20"),
                    },
                ],
                reglements=[
                    {"moyen": PaymentMethod.CASH, "montant": PRIX_DU_JUS},
                ],
            )
        verifier_egalites(vente)
        return vente

    def _cloturer_la_j_a(self, moment):
        """
        Le « Z de fin de service » demandé à `moment`. Rend la J créée, ou None.
        / The end-of-service Z requested at `moment`. Returns the J, or None.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            return comptabilite.tasks._creer_la_cloture_journaliere()

    def _cloturer_le_mois_precedent_a(self, moment):
        """
        La clôture M du mois qui précède `moment`, en heure locale du lieu.
        / The M closure of the month before `moment`.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            uuid_de_la_cloture = comptabilite.tasks.generer_cloture_pour_tenant(
                schema_name=self.tenant.schema_name,
                niveau=ClotureCaisse.NIVEAU_MENSUEL,
            )
        return ClotureCaisse.objects.get(uuid=uuid_de_la_cloture)

    def _une_j_du_bar_puis_une_j_d_avances_seule(self):
        """
        Le 9 avril à 23 h, un jus au bar ; la J1 se ferme le 10 avril à 1 h (elle est
        datée du 9, jour de sa première vente). Le 10 avril à 20 h, une addition dans la
        salle et une part de 20,00 € à 22 h ; aucune vente réglée. La J2 se ferme le
        11 avril à 1 h 30 : elle commence le 10 avril à 1 h et finit le 11.
        / J1 (one juice) dated 9 April; J2 with a part only, from 10 April 1 am to
        11 April 1:30 am.

        :return: (J1, J2, la part)
        """
        self._vendre_un_jus_au_bar_a(heure_de_paris(2026, 4, 9, 23, 0))
        premiere_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 1, 0))

        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        part = self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        journee_d_avances = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 1, 30))
        return premiere_journee, journee_d_avances, part

    def _creer_une_cle_d_api(self):
        """
        Une clé d'API du lieu, avec les droits « comptabilité » et « ventes ». Rend le
        texte de la clé, celui qu'un logiciel met dans l'en-tête `Authorization`.
        / A venue API key with the accounting and sale rights; returns the key text.
        """
        nom_de_la_cle = f"compta-{identifiant_unique()}"
        cle_technique, texte_de_la_cle = APIKey.objects.create_key(name=nom_de_la_cle)
        ExternalApiKey.objects.create(
            name=nom_de_la_cle,
            key=cle_technique,
            comptabilite=True,
            sale=True,
        )
        return texte_de_la_cle

    def _fonction_de_la_migration(self):
        """
        La fonction de la migration de données du compte 419800.
        / The 419800 account data migration function.
        """
        module_de_la_migration = importlib.import_module(MODULE_DE_LA_MIGRATION)
        return module_de_la_migration.ajouter_le_compte_des_avances_sur_additions

    # ------------------------------------------------------------------
    # 1. La J de la part et la J du solde
    # / 1. The part's J and the settlement J
    # ------------------------------------------------------------------

    def test_fec_j_de_la_part_equilibre(self):
        """
        Spec §9, test 9 : un jus au bar et une part de 20,00 € sur une addition de la
        salle, puis la J. L'écriture du journal SALLE : débit 530000 de 20,00 €, crédit
        419800 de 20,00 €, rien d'autre. Celle du journal BAR : le jus seul. Chaque
        écriture est équilibrée.
        / The part's J: SALLE journal = cash debit / 419800 credit of 20.00; BAR journal
        = the juice only; each entry balanced.
        """
        self._vendre_un_jus_au_bar_a(heure_de_paris(2026, 4, 10, 19, 0))
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        ecritures = ecritures_de_l_export(journee)["ecritures"]

        verifier_que_chaque_ecriture_est_equilibree(ecritures)
        ecriture_par_journal = {}
        for ecriture in ecritures:
            ecriture_par_journal[ecriture["journal"]] = ecriture
        assert sorted(ecriture_par_journal.keys()) == [
            CODE_JOURNAL_DU_BAR,
            CODE_JOURNAL_DE_LA_SALLE,
        ]

        lignes_de_la_salle = []
        for ligne in ecriture_par_journal[CODE_JOURNAL_DE_LA_SALLE]["lignes"]:
            lignes_de_la_salle.append(
                (ligne["compte"], ligne["debit"], ligne["credit"])
            )
        assert lignes_de_la_salle == [
            (NUMERO_DU_COMPTE_DES_ESPECES, PART_DU_PREMIER_SOIR, 0),
            (NUMERO_DU_COMPTE_DES_AVANCES, 0, PART_DU_PREMIER_SOIR),
        ]

        debits_du_bar, credits_du_bar = mouvements_du_compte(
            [ecriture_par_journal[CODE_JOURNAL_DU_BAR]], NUMERO_DU_COMPTE_DES_AVANCES
        )
        assert (debits_du_bar, credits_du_bar) == (0, 0)

    def test_fec_j_du_solde_debite_les_avances(self):
        """
        Spec §9, test 9 : la part de 20,00 € dans la J1, le solde de 18,00 € dans la J2.
        L'écriture de la J2 : débit 419800 de 20,00 €, débit 530000 de 18,00 €, crédits
        des ventes et de la TVA = 38,00 €. Sur les deux J, le 419800 revient à zéro.
        / Settlement J: 419800 debit 20.00, cash debit 18.00, sales + VAT credit 38.00;
        over both J, 419800 nets to zero.
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        premiere_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))
        self._solder_l_addition_a(
            addition, RESTE_PAYE_AU_SOLDE, heure_de_paris(2026, 4, 11, 20, 0)
        )
        journee_du_solde = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))

        ecritures_du_solde = ecritures_de_l_export(journee_du_solde)["ecritures"]

        verifier_que_chaque_ecriture_est_equilibree(ecritures_du_solde)
        assert len(ecritures_du_solde) == 1
        assert ecritures_du_solde[0]["journal"] == CODE_JOURNAL_DE_LA_SALLE
        assert mouvements_du_compte(
            ecritures_du_solde, NUMERO_DU_COMPTE_DES_AVANCES
        ) == (PART_DU_PREMIER_SOIR, 0)
        assert mouvements_du_compte(
            ecritures_du_solde, NUMERO_DU_COMPTE_DES_ESPECES
        ) == (RESTE_PAYE_AU_SOLDE, 0)

        total_des_credits = 0
        for ligne in ecritures_du_solde[0]["lignes"]:
            total_des_credits += ligne["credit"]
        assert total_des_credits == TOTAL_DE_L_ADDITION

        ecritures_des_deux_journees = (
            ecritures_de_l_export(premiere_journee)["ecritures"] + ecritures_du_solde
        )
        debits_des_avances, credits_des_avances = mouvements_du_compte(
            ecritures_des_deux_journees, NUMERO_DU_COMPTE_DES_AVANCES
        )
        assert debits_des_avances == credits_des_avances == PART_DU_PREMIER_SOIR

    # ------------------------------------------------------------------
    # 2. La J sans vente / The J without sales
    # ------------------------------------------------------------------

    def test_fec_j_sans_vente_produit_et_date(self):
        """
        Spec §9, test 15 et §5.6 : une J qui n'a qu'une part (aucune vente réglée).
        Son FEC a deux lignes : débit 530000 et crédit 419800 de 20,00 €, au journal
        SALLE. Elles sont datées du 10 avril, jour local du DÉBUT de la J (10 avril à
        1 h) ; le nom du fichier garde la date locale de sa fin (11 avril).
        / A J with a part only: two lines, dated 10 April (local start of the J); the
        file name keeps the local end date (11 April).
        """
        _premiere_journee, journee_d_avances, _part = (
            self._une_j_du_bar_puis_une_j_d_avances_seule()
        )
        assert journee_d_avances.numero_premiere_vente is None

        contenu_en_octets, nom_du_fichier, _type = generer_fec_cloture(
            journee_d_avances
        )

        lignes_de_texte = contenu_en_octets.decode("utf-8").split("\r\n")
        colonnes = lignes_de_texte[0].split("\t")
        lignes_du_fec = []
        for ligne_de_texte in lignes_de_texte[1:]:
            valeurs = ligne_de_texte.split("\t")
            lignes_du_fec.append(dict(zip(colonnes, valeurs)))

        assert len(lignes_du_fec) == 2
        comptes_debit_credit = []
        for ligne_du_fec in lignes_du_fec:
            assert ligne_du_fec["JournalCode"] == CODE_JOURNAL_DE_LA_SALLE
            assert ligne_du_fec["EcritureDate"] == "20260410"
            assert ligne_du_fec["PieceRef"] == str(journee_d_avances.numero_sequentiel)
            comptes_debit_credit.append(
                (
                    ligne_du_fec["CompteNum"],
                    ligne_du_fec["Debit"],
                    ligne_du_fec["Credit"],
                )
            )
        assert comptes_debit_credit == [
            (NUMERO_DU_COMPTE_DES_ESPECES, "20,00", "0,00"),
            (NUMERO_DU_COMPTE_DES_AVANCES, "0,00", "20,00"),
        ]
        assert nom_du_fichier == (
            f"FEC-20260411-{journee_d_avances.numero_sequentiel}.txt"
        )

    def test_fec_mois_avec_j_sans_vente(self):
        """
        Spec §9, test 26 : le FEC de la M d'avril contient la J du bar ET la J qui n'a
        que la part. La balance d'avril (même choix des J) crédite le 419800 de 20,00 €.
        / The April M FEC holds the bar J and the advances-only J; the April trial
        balance credits 419800 with 20.00.
        """
        premiere_journee, journee_d_avances, _part = (
            self._une_j_du_bar_puis_une_j_d_avances_seule()
        )
        mois_d_avril = self._cloturer_le_mois_precedent_a(
            heure_de_paris(2026, 5, 10, 12, 0)
        )

        ecritures_du_mois = ecritures_de_l_export(mois_d_avril)["ecritures"]

        verifier_que_chaque_ecriture_est_equilibree(ecritures_du_mois)
        pieces_du_mois = []
        for ecriture in ecritures_du_mois:
            pieces_du_mois.append(ecriture["piece"])
        assert pieces_du_mois == [
            str(premiere_journee.numero_sequentiel),
            str(journee_d_avances.numero_sequentiel),
        ]
        assert mouvements_du_compte(
            ecritures_du_mois, NUMERO_DU_COMPTE_DES_AVANCES
        ) == (0, PART_DU_PREMIER_SOIR)

        balance_d_avril = balance_de_la_periode(date(2026, 4, 1), date(2026, 4, 30))
        ligne_des_avances = None
        for ligne in balance_d_avril["lignes"]:
            if ligne["numero"] == NUMERO_DU_COMPTE_DES_AVANCES:
                ligne_des_avances = ligne
        assert ligne_des_avances is not None
        assert ligne_des_avances["credit"] == PART_DU_PREMIER_SOIR
        assert balance_d_avril["equilibree"] is True

    def test_api_comptable_liste_une_j_d_avances(self):
        """
        Spec §9, test 26 : l'API comptable liste la J qui n'a que la part, après la J
        du bar. Ses routes `entries`, `fec` et `sales` répondent 200 ; `entries` porte
        le crédit du 419800 ; `sales` n'a aucune vente.
        / The accounting API lists the advances-only J; entries, fec and sales answer
        200.
        """
        premiere_journee, journee_d_avances, _part = (
            self._une_j_du_bar_puis_une_j_d_avances_seule()
        )
        texte_de_la_cle = self._creer_une_cle_d_api()
        client_http = APIClient()
        client_http.defaults["HTTP_HOST"] = DOMAINE_DU_LIEU_DE_TEST
        en_tete_de_la_cle = f"Api-Key {texte_de_la_cle}"

        reponse_de_la_liste = client_http.get(
            "/api/v2/closures/", HTTP_AUTHORIZATION=en_tete_de_la_cle
        )
        assert reponse_de_la_liste.status_code == 200, reponse_de_la_liste.content
        numeros_de_la_liste = []
        for element in reponse_de_la_liste.json()["results"]:
            numeros_de_la_liste.append(element["number"])
        assert numeros_de_la_liste == [
            premiere_journee.numero_sequentiel,
            journee_d_avances.numero_sequentiel,
        ]

        adresse_de_la_j = f"/api/v2/closures/{journee_d_avances.uuid}"
        reponse_des_ecritures = client_http.get(
            f"{adresse_de_la_j}/entries/", HTTP_AUTHORIZATION=en_tete_de_la_cle
        )
        assert reponse_des_ecritures.status_code == 200, reponse_des_ecritures.content
        assert reponse_des_ecritures.json()["accountingDate"] == "2026-04-10"
        assert len(reponse_des_ecritures.json()["entries"]) == 1

        reponse_du_fec = client_http.get(
            f"{adresse_de_la_j}/fec/", HTTP_AUTHORIZATION=en_tete_de_la_cle
        )
        assert reponse_du_fec.status_code == 200, reponse_du_fec.content
        assert NUMERO_DU_COMPTE_DES_AVANCES in reponse_du_fec.content.decode("utf-8")

        reponse_des_ventes = client_http.get(
            f"{adresse_de_la_j}/sales/", HTTP_AUTHORIZATION=en_tete_de_la_cle
        )
        assert reponse_des_ventes.status_code == 200, reponse_des_ventes.content
        assert reponse_des_ventes.json()["results"] == []
        assert reponse_des_ventes.json()["nextAfterNumber"] is None

    # ------------------------------------------------------------------
    # 3. Le 419800 suit ce que les Z ont compté
    # / 3. 419800 follows what the Z counted
    # ------------------------------------------------------------------

    def test_solde_419800_egal_deja_recu_des_additions_ouvertes(self):
        """
        Spec §9, test 14 : deux additions. J1 : une part de 20,00 € sur A, une de
        10,00 € sur B. J2 : A soldée (18,00 €), 5,00 € de plus sur B. À la fin de la J2,
        seule B est ouverte, avec 15,00 € déjà reçus. Le solde créditeur du 419800 sur
        les FEC des deux J vaut ces 15,00 €.
        / Two bills; at the end of J2 only B is open with 15.00 received; the 419800
        credit balance over both FEC is 15.00.
        """
        addition_a = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        addition_b = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 30)
        )
        self._payer_une_part_a(
            addition_a, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        self._payer_une_part_a(addition_b, 1000, heure_de_paris(2026, 4, 10, 22, 10))
        premiere_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        self._solder_l_addition_a(
            addition_a, RESTE_PAYE_AU_SOLDE, heure_de_paris(2026, 4, 11, 20, 0)
        )
        self._payer_une_part_a(addition_b, 500, heure_de_paris(2026, 4, 11, 21, 0))
        seconde_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))

        ecritures_des_deux_journees = (
            ecritures_de_l_export(premiere_journee)["ecritures"]
            + ecritures_de_l_export(seconde_journee)["ecritures"]
        )
        verifier_que_chaque_ecriture_est_equilibree(ecritures_des_deux_journees)
        debits_des_avances, credits_des_avances = mouvements_du_compte(
            ecritures_des_deux_journees, NUMERO_DU_COMPTE_DES_AVANCES
        )

        additions_ouvertes = seconde_journee.rapport_json["additions_ouvertes"]
        assert additions_ouvertes["nombre"] == 1
        assert additions_ouvertes["deja_recu_en_centimes"] == 1500
        assert credits_des_avances - debits_des_avances == 1500

    def test_detail_du_z_egal_aux_avances_marquees(self):
        """
        Spec §5.6 : les écritures d'avance suivent le marqueur, jamais la date. Une part
        de 10,00 € est écrite après la J1, puis datée AVANT sa fin (la course E1 : la J1
        ne l'a pas vue). C'est la J2 qui la compte et la marque. Dans chaque J : la liste
        du détail du Z = les règlements marqués par la J, et le crédit du 419800 = la
        somme du détail.
        / Advance entries follow the marker, never the date. A part dated inside J1 but
        unseen by it is counted and flagged by J2; in each J the Z detail = the flagged
        payments, and the 419800 credit = the detail's sum.
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        premiere_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        part_en_retard = self._payer_une_part_a(
            addition, 1000, heure_de_paris(2026, 4, 10, 23, 30)
        )
        Reglement.objects.filter(pk=part_en_retard.pk).update(
            datetime=heure_de_paris(2026, 4, 10, 22, 30)
        )
        seconde_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))

        for journee in [premiere_journee, seconde_journee]:
            detail_des_avances = journee.rapport_json["reconciliation"][
                "detail_des_avances"
            ]
            uuids_du_detail = set()
            somme_du_detail = 0
            for ligne_du_detail in detail_des_avances:
                uuids_du_detail.add(ligne_du_detail["uuid"])
                somme_du_detail += ligne_du_detail["montant_en_centimes"]
            uuids_marques = set()
            for reglement_marque in journee.avances.all():
                uuids_marques.add(str(reglement_marque.uuid))
            assert uuids_du_detail == uuids_marques

            ecritures = ecritures_de_l_export(journee)["ecritures"]
            verifier_que_chaque_ecriture_est_equilibree(ecritures)
            assert mouvements_du_compte(ecritures, NUMERO_DU_COMPTE_DES_AVANCES) == (
                0,
                somme_du_detail,
            )

        uuids_marques_par_la_seconde = set()
        for reglement_marque in seconde_journee.avances.all():
            uuids_marques_par_la_seconde.add(reglement_marque.uuid)
        assert uuids_marques_par_la_seconde == {part_en_retard.uuid}

    # ------------------------------------------------------------------
    # 4. Le compte 419800 dans le plan comptable
    # / 4. The 419800 account in the chart of accounts
    # ------------------------------------------------------------------

    def test_lieu_neuf_a_le_compte(self):
        """
        Un lieu sans aucun compte reçoit le plan par défaut (le filet) : il a le 419800
        « Avances reçues sur additions », compte de tiers. La clé du plan par défaut est
        `avances_sur_additions` ; celle des recharges (419100) ne change pas.
        / A venue without accounts gets the default chart, with 419800.
        """
        assert (
            COMPTE_PAR_DEFAUT["avances_sur_additions"] == NUMERO_DU_COMPTE_DES_AVANCES
        )
        assert COMPTE_PAR_DEFAUT["avances_clients"] == "419100"

        MappingMonnaie.objects.all().delete()
        CompteComptable.objects.all().delete()
        s_assurer_que_le_plan_existe()

        compte_des_avances = CompteComptable.objects.get(
            numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES
        )
        assert compte_des_avances.libelle_du_compte == LIBELLE_DU_COMPTE_DES_AVANCES
        assert compte_des_avances.nature_du_compte == CompteComptable.TIERS

    def test_migration_ajoute_le_compte_a_un_lieu_qui_a_deja_un_plan(self):
        """
        Spec §5.9 : un lieu existant a déjà son plan, sans le 419800. La migration de
        données le crée, avec son libellé. Rejouée, elle ne change rien. Un lieu sans
        aucun compte n'en reçoit pas un seul : le filet lui chargera tout le plan.
        / The data migration adds 419800 to a venue that already has a chart; replayed,
        it changes nothing; a venue without any account gets nothing.
        """
        ajouter_le_compte = self._fonction_de_la_migration()
        CompteComptable.objects.filter(
            numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES
        ).delete()
        nombre_de_comptes_avant = CompteComptable.objects.count()

        ajouter_le_compte(registre_des_applications, None)
        ajouter_le_compte(registre_des_applications, None)

        compte_des_avances = CompteComptable.objects.get(
            numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES
        )
        assert compte_des_avances.libelle_du_compte == LIBELLE_DU_COMPTE_DES_AVANCES
        assert compte_des_avances.nature_du_compte == CompteComptable.TIERS
        assert CompteComptable.objects.count() == nombre_de_comptes_avant + 1

        MappingMonnaie.objects.all().delete()
        CompteComptable.objects.all().delete()
        ajouter_le_compte(registre_des_applications, None)
        assert CompteComptable.objects.count() == 0

    def test_compte_419800_deja_pris_avertit_sans_ecraser(self):
        """
        Spec §5.6 et Q2 : le lieu a déjà un 419800 pour autre chose. Le chargeur du plan
        par défaut et la migration de données préviennent (le numéro est nommé), et ne
        touchent pas au compte.
        / 419800 already used for something else: the loader and the data migration
        warn and leave the account untouched.
        """
        CompteComptable.objects.filter(
            numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES
        ).delete()
        CompteComptable.objects.create(
            numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES,
            libelle_du_compte="Avances sur commandes de groupes",
            nature_du_compte=CompteComptable.TIERS,
        )

        avertissements = charger_le_plan_comptable_par_defaut()

        avertissements_du_compte = []
        for avertissement in avertissements:
            if NUMERO_DU_COMPTE_DES_AVANCES in avertissement:
                avertissements_du_compte.append(avertissement)
        assert len(avertissements_du_compte) == 1
        assert "Avances sur commandes de groupes" in avertissements_du_compte[0]

        ajouter_le_compte = self._fonction_de_la_migration()
        with patch("builtins.print") as impression_simulee:
            ajouter_le_compte(registre_des_applications, None)
        nombre_de_messages_qui_nomment_le_compte = 0
        for appel in impression_simulee.call_args_list:
            texte_imprime = str(appel.args[0])
            if NUMERO_DU_COMPTE_DES_AVANCES in texte_imprime:
                nombre_de_messages_qui_nomment_le_compte += 1
        assert nombre_de_messages_qui_nomment_le_compte == 1

        comptes_au_numero = CompteComptable.objects.filter(
            numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES
        )
        assert comptes_au_numero.count() == 1
        assert (
            comptes_au_numero.get().libelle_du_compte
            == "Avances sur commandes de groupes"
        )

    # ------------------------------------------------------------------
    # 5. Paiement mixte, Z et FEC, API de facturation, « Plan complet ? »
    # / 5. Mixed payment, Z and FEC, invoicing API, "Complete plan?"
    # ------------------------------------------------------------------

    def _addition_part_par_carte_puis_reste_en_especes(self):
        """
        Une addition de 38,00 € : une part de 20,00 € par carte le 10 avril (J1), le
        reste de 18,00 € en espèces et le solde le 11 avril (J2).
        / A 38.00 bill: 20.00 by card in J1, 18.00 in cash and settlement in J2.

        :return: (J1, J2)
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_par_carte_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        premiere_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))
        self._solder_l_addition_a(
            addition, RESTE_PAYE_AU_SOLDE, heure_de_paris(2026, 4, 11, 20, 0)
        )
        journee_du_solde = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))
        return premiere_journee, journee_du_solde

    def test_fec_paiement_mixte_carte_puis_especes_equilibre(self):
        """
        Une part par carte, le reste en espèces. J1 : débit 512100 de 20,00 €, crédit
        419800 de 20,00 €. J2 : débit 419800 de 20,00 €, débit 530000 de 18,00 €, rien
        sur 512100 (la carte a été écrite en J1). Chaque écriture est équilibrée.
        / Card part then cash: J1 card debit / 419800 credit; J2 419800 + cash debits,
        nothing on the card account. Each entry balanced.
        """
        premiere_journee, journee_du_solde = (
            self._addition_part_par_carte_puis_reste_en_especes()
        )

        ecritures_de_la_part = ecritures_de_l_export(premiere_journee)["ecritures"]
        ecritures_du_solde = ecritures_de_l_export(journee_du_solde)["ecritures"]

        verifier_que_chaque_ecriture_est_equilibree(ecritures_de_la_part)
        verifier_que_chaque_ecriture_est_equilibree(ecritures_du_solde)
        assert mouvements_du_compte(
            ecritures_de_la_part, NUMERO_DU_COMPTE_DE_LA_CARTE_BANCAIRE
        ) == (PART_DU_PREMIER_SOIR, 0)
        assert mouvements_du_compte(
            ecritures_de_la_part, NUMERO_DU_COMPTE_DES_AVANCES
        ) == (0, PART_DU_PREMIER_SOIR)
        assert mouvements_du_compte(
            ecritures_du_solde, NUMERO_DU_COMPTE_DE_LA_CARTE_BANCAIRE
        ) == (0, 0)
        assert mouvements_du_compte(
            ecritures_du_solde, NUMERO_DU_COMPTE_DES_AVANCES
        ) == (PART_DU_PREMIER_SOIR, 0)
        assert mouvements_du_compte(
            ecritures_du_solde, NUMERO_DU_COMPTE_DES_ESPECES
        ) == (RESTE_PAYE_AU_SOLDE, 0)

    def test_fec_par_compte_egal_au_z_par_moyen_avec_des_avances(self):
        """
        Pour chaque J du scénario mixte, le solde du FEC de chaque compte de moyen
        (débits − crédits) vaut l'argent du Z pour ce moyen : 512100 = carte,
        530000 = espèces. J1 : carte 20,00 €, espèces 0. J2 : carte 0, espèces 18,00 €.
        / For each J, the FEC balance of each method account equals the Z money for
        that method.
        """
        premiere_journee, journee_du_solde = (
            self._addition_part_par_carte_puis_reste_en_especes()
        )

        compte_par_moyen = {
            PaymentMethod.CC: NUMERO_DU_COMPTE_DE_LA_CARTE_BANCAIRE,
            PaymentMethod.CASH: NUMERO_DU_COMPTE_DES_ESPECES,
        }
        soldes_attendus_par_journee = {
            premiere_journee.pk: {PaymentMethod.CC: 2000, PaymentMethod.CASH: 0},
            journee_du_solde.pk: {PaymentMethod.CC: 0, PaymentMethod.CASH: 1800},
        }
        for journee in [premiere_journee, journee_du_solde]:
            argent_par_moyen = journee.rapport_json["reglements"]["argent"]["par_moyen"]
            ecritures = ecritures_de_l_export(journee)["ecritures"]
            for moyen, numero_du_compte in compte_par_moyen.items():
                argent_du_z = 0
                if str(moyen) in argent_par_moyen:
                    argent_du_z = argent_par_moyen[str(moyen)]["total_en_centimes"]
                debits, credits = mouvements_du_compte(ecritures, numero_du_compte)
                assert debits - credits == argent_du_z, (journee.pk, moyen)
                assert argent_du_z == soldes_attendus_par_journee[journee.pk][moyen]

    def test_sales_d_une_addition_avec_une_avance(self):
        """
        Fige le comportement de l'API de facturation (`sales`) pour une addition avec
        une avance (docstring de `comptabilite/ventes_a_facturer.py`). Un jus au bar
        dans la J1 pour qu'elle ait des ventes. J1 : `sales` ne rend que le jus,
        l'addition n'y est pas. J2 : `sales` rend l'addition, avec ses 38,00 € entiers
        sur les comptes des moyens (20,00 € sur 512100, 18,00 € sur 530000), aucun
        paiement sur le 419800. Le FEC de la J2, lui, débite le 419800 de 20,00 €.
        Changer ce comportement doit être un choix : ce test le rappelle.
        / Pins the invoicing API behaviour for a bill with an advance: J1 lists only the
        juice; J2 lists the bill with its whole 38.00 on the method accounts, none on
        419800, while the FEC debits 419800.
        """
        vente_du_jus = self._vendre_un_jus_au_bar_a(heure_de_paris(2026, 4, 10, 19, 0))
        premiere_journee, journee_du_solde = (
            self._addition_part_par_carte_puis_reste_en_especes()
        )

        ventes_de_la_part, _numero = ventes_a_facturer_de_la_cloture(premiere_journee)
        uuids_de_la_part = []
        for decoupe in ventes_de_la_part:
            uuids_de_la_part.append(decoupe["vente"].uuid)
        assert uuids_de_la_part == [vente_du_jus.uuid]

        ventes_du_solde, _numero = ventes_a_facturer_de_la_cloture(journee_du_solde)
        assert len(ventes_du_solde) == 1
        montant_par_compte = {}
        for paiement in ventes_du_solde[0]["paiements_de_la_facture"]:
            numero_du_compte = paiement["compte"].numero_de_compte
            if numero_du_compte not in montant_par_compte:
                montant_par_compte[numero_du_compte] = 0
            montant_par_compte[numero_du_compte] += paiement["montant"]
        assert montant_par_compte == {
            NUMERO_DU_COMPTE_DE_LA_CARTE_BANCAIRE: PART_DU_PREMIER_SOIR,
            NUMERO_DU_COMPTE_DES_ESPECES: RESTE_PAYE_AU_SOLDE,
        }
        assert ventes_du_solde[0]["virements"] == []

        ecritures_du_solde = ecritures_de_l_export(journee_du_solde)["ecritures"]
        assert mouvements_du_compte(
            ecritures_du_solde, NUMERO_DU_COMPTE_DES_AVANCES
        ) == (PART_DU_PREMIER_SOIR, 0)

    def test_plan_complet_signale_le_419800_manquant_s_il_y_a_des_avances(self):
        """
        « Plan complet ? » (1 ter) : une part comptée comme avance par une J, puis le
        419800 supprimé. Le manque nomme le 419800 et renvoie au plan. Sans avance
        comptée, l'absence du 419800 n'est pas un manque.
        / "Complete plan?" reports a missing 419800 once a J counted an advance; not
        before.
        """
        CompteComptable.objects.filter(
            numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES
        ).delete()

        phrases_sans_avance = []
        for manque in ce_qui_manque_pour_exporter():
            phrases_sans_avance.append(manque["phrase"])
        for phrase in phrases_sans_avance:
            assert NUMERO_DU_COMPTE_DES_AVANCES not in phrase

        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        manques_qui_nomment_le_compte = []
        for manque in ce_qui_manque_pour_exporter():
            if NUMERO_DU_COMPTE_DES_AVANCES in manque["phrase"]:
                manques_qui_nomment_le_compte.append(manque)
        assert len(manques_qui_nomment_le_compte) == 1
        assert manques_qui_nomment_le_compte[0]["lien"].endswith(
            "/laboutik/comptecomptable/"
        )
