"""
tests/pytest/test_cloture_avances.py
Les clôtures comptent et marquent l'argent reçu sur les additions encore ouvertes
(CHANTIER 10, §4 et §5.2).
/ Closures count and flag the money received on still-open bills.

LOCALISATION : tests/pytest/test_cloture_avances.py

RÈGLES MÉTIER TESTÉES
- Une J compte une part payée sur une addition encore ouverte (« reçu sur des additions
  ouvertes ») et la MARQUE (`Reglement.cloture_de_l_avance`). La J du solde retire ce
  qui est marqué (« reçu les jours précédents ») : chaque règlement est compté une fois.
- Une J se crée même un jour sans vente réglée, s'il y a une part en attente d'une J.
  La toute première J d'un lieu commence à la première part si elle est plus ancienne
  que la première vente réglée.
- Le filet automatique ne ferme jamais une addition.
- Le marquage suit le détail écrit dans le Z ; s'il est incomplet, rien n'est enregistré.
- Le marqueur reste dans son lieu.
- Le tiroir, le ticket X et l'écran Ventes suivent la règle : le service est en cours
  dès qu'une part attend une J, et une part marquée n'est plus recomptée.
- Une M sans vente mais avec une part reçue ce mois-là est créée (mode calendaire).
- La continuité des J saute une J sans vente sans couper le contrôle des numéros.
/ A J counts and flags a part paid on an open bill; the settlement J removes what is
flagged. A part alone makes a J. The safety net never closes a bill. Flagging follows
the stored detail. The register screens follow the same rule.

D'OÙ VIENNENT LES VALEURS (spec §9) : une addition de 38,00 € (3800), une part de
20,00 € (2000) payée en espèces le premier soir, le reste de 18,00 € (1800) au solde.
Un jus de comptoir à 3,50 € (350) payé en espèces.

L'HEURE : l'heure d'encaissement d'une vente est scellée dans son empreinte. Chaque
vente, chaque part et chaque clôture se fait donc à une heure choisie, en remplaçant
`django.utils.timezone.now` pendant l'appel (comme `test_cloture_unique.py`). Les dates
sont en mars et avril 2026, après le passage à l'heure d'été (29 mars).
/ Time: each sale, part and closure happens at a chosen time (timezone.now patched).

Lancer / Run : make test ARGS="tests/pytest/test_cloture_avances.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import datetime, time, timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402
from unittest.mock import patch  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from django.contrib.messages.storage.fallback import FallbackStorage  # noqa: E402
from django.contrib.sessions.middleware import SessionMiddleware  # noqa: E402
from django.db import connection  # noqa: E402
from django.http import HttpResponse  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402
from django_tenants.utils import tenant_context  # noqa: E402

import comptabilite.tasks  # noqa: E402
from Administration.admin.site import staff_admin_site  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import (  # noqa: E402
    Configuration,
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
from comptabilite.admin import ClotureCaisseAdmin  # noqa: E402
from comptabilite.integrite import (  # noqa: E402
    verifier_chaine_clotures,
    verifier_continuite_des_journees,
)
from comptabilite.models import ClotureCaisse  # noqa: E402
from comptabilite.rapport import MODE_SERVICE, RapportDesVentes  # noqa: E402
from Customers.models import Client  # noqa: E402
from fabriques_ecran import (  # noqa: E402
    euros,
    lire_l_element,
    texte_sans_espaces_en_trop,
)
from fabriques_responsable_caisse import ouvrir_la_caisse_pour_ce_compte  # noqa: E402
from fabriques_panier import identifiant_unique  # noqa: E402
from fabriques_vente import (  # noqa: E402
    creer_tarif_vendu,
    fabriquer_vente_encaissee,
    verifier_egalites,
)
from laboutik.integrity import verifier_chaine_ventes  # noqa: E402
from laboutik.models import LaboutikConfiguration, PointDeVente  # noqa: E402
from laboutik.printing.formatters import formatter_ticket_x  # noqa: E402
from laboutik.views import (  # noqa: E402
    _calculer_datetime_ouverture_service,
    _section_du_tiroir_du_service_en_cours,
)

FUSEAU_DE_PARIS = ZoneInfo("Europe/Paris")

# Les montants du fil rouge, en centimes (spec §9).
# / The running example's amounts, in cents.
TOTAL_DE_L_ADDITION = 3800
PART_DU_PREMIER_SOIR = 2000
RESTE_PAYE_AU_SOLDE = 1800
PRIX_DU_JUS = 350

# L'écran Ventes de la caisse (laboutik/urls.py).
# / The register Sales screen.
URL_DU_RECAP_EN_COURS = "/laboutik/caisse/recap-en-cours/"


def heure_de_paris(annee, mois, jour, heure, minute=0):
    """Un moment en heure de Paris. / A moment in Paris time."""
    return datetime(annee, mois, jour, heure, minute, tzinfo=FUSEAU_DE_PARIS)


class TestClotureAvances(FastTenantTestCase):
    """
    Les clôtures J / M et l'argent reçu sur les additions ouvertes.
    / J / M closures and the money received on open bills.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_cloture_avances"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-cloture-avances.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test cloture avances"

    def setUp(self):
        """
        Le lieu de test : son singleton de caisse (fond de caisse à 0), sa configuration
        (Paris, fermeture à 2 h : le filet passe à 4 h), un point de vente, un repas à
        38,00 € et un jus à 3,50 €.
        / The test venue: register singleton, configuration, a point of sale, two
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
        # Les routes de la caisse (écran Ventes) sont gardées par `module_caisse`, qui
        # exige `module_monnaie_locale`.
        # / Register routes need module_caisse, which needs module_monnaie_locale.
        configuration = Configuration.get_solo()
        configuration.fuseau_horaire = "Europe/Paris"
        configuration.heure_de_fermeture = time(2, 0)
        configuration.module_monnaie_locale = True
        configuration.module_caisse = True
        configuration.save()

        self.point_de_vente = PointDeVente.objects.create(
            name="Salle avances", code_journal="", hidden=True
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
        Une addition de la caisse ouverte à `moment` : un repas à 38,00 €, EN_ATTENTE.
        / A register bill opened at `moment`: one meal at 38.00 €, pending.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            addition = ouvrir_vente(
                origine=SaleOrigin.LABOUTIK,
                nature=Vente.Nature.VENTE,
                point_de_vente=self.point_de_vente,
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
        Une part payée en espèces sur l'addition, à `moment` (date du règlement).
        / A cash part paid on the bill at `moment`.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            return ajouter_reglement(
                addition, moyen=PaymentMethod.CASH, montant=montant
            )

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

    def _vendre_un_jus_a(self, moment):
        """
        Une vente de comptoir encaissée à `moment`, sur le point de vente (elle passe
        par le tiroir) : un jus à 3,50 € en espèces.
        / A counter sale settled at `moment` at the point of sale: one juice in cash.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            vente = fabriquer_vente_encaissee(
                origine=SaleOrigin.LABOUTIK,
                point_de_vente=self.point_de_vente,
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

    def _lancer_la_tache_horaire_a(self, moment):
        """
        La tâche horaire du lieu (filet J, puis H, M, A) à `moment`.
        / The venue's hourly task at `moment`.
        """
        with patch("django.utils.timezone.now", return_value=moment):
            comptabilite.tasks.generer_les_clotures_automatiques_du_lieu(
                self.tenant.schema_name
            )

    def _journees(self):
        """Les J du lieu, par numéro. / The venue's J, by number."""
        return list(
            ClotureCaisse.objects.filter(
                niveau=ClotureCaisse.NIVEAU_JOURNALIER
            ).order_by("numero_sequentiel")
        )

    def _marqueur_de(self, reglement):
        """La J qui a marqué ce règlement, relue en base. / The flagging J."""
        return Reglement.objects.get(pk=reglement.pk).cloture_de_l_avance

    def _cle_du_lieu(self):
        """La clé des empreintes du lieu. / The venue's fingerprint key."""
        return LaboutikConfiguration.get_solo().get_or_create_hmac_key()

    # ------------------------------------------------------------------
    # La J du soir et la J du solde
    # / The evening J and the settlement J
    # ------------------------------------------------------------------

    def test_j_du_soir_marque_la_part(self):
        """
        Spec §9, test 1 : un jus au comptoir et une part de 20,00 € sur une addition
        ouverte. La J du soir compte 3,50 € de CA et 23,50 € d'argent, marque la part
        (et seulement elle), et laisse l'addition ouverte.
        / The evening J: revenue 3.50, money 23.50, the part (only) is flagged.
        """
        vente_du_jus = self._vendre_un_jus_a(heure_de_paris(2026, 4, 10, 19, 0))
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        part = self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )

        journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        assert journee is not None
        assert journee.total_general == PRIX_DU_JUS
        assert journee.total_argent_recu == PRIX_DU_JUS + PART_DU_PREMIER_SOIR
        reconciliation = journee.rapport_json["reconciliation"]
        assert (
            reconciliation["recu_sur_additions_ouvertes_en_centimes"]
            == PART_DU_PREMIER_SOIR
        )
        assert [ligne["uuid"] for ligne in reconciliation["detail_des_avances"]] == [
            str(part.uuid)
        ]

        assert self._marqueur_de(part) == journee
        reglement_du_jus = vente_du_jus.reglements.get()
        assert self._marqueur_de(reglement_du_jus) is None

        addition.refresh_from_db()
        assert addition.statut == Vente.Statut.EN_ATTENTE

    def test_j_du_solde_soustrait_la_part_marquee(self):
        """
        Spec §9, test 2 : la part de 20,00 € dans la J1 (argent 2000). Le lendemain le
        reste de 18,00 € et le solde : la J2 compte 38,00 € de CA et 18,00 € d'argent,
        dont « reçu les jours précédents » −20,00 €. Somme des deux J : 38,00 € d'argent
        et 38,00 € de CA.
        / J1 money 2000; J2 revenue 3800, money 1800. Both sums are 3800.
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
        seconde_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))

        assert premiere_journee.total_argent_recu == PART_DU_PREMIER_SOIR
        assert premiere_journee.total_general == 0
        assert seconde_journee.total_general == TOTAL_DE_L_ADDITION
        assert seconde_journee.total_argent_recu == RESTE_PAYE_AU_SOLDE
        assert (
            seconde_journee.rapport_json["reconciliation"][
                "recu_les_jours_precedents_en_centimes"
            ]
            == -PART_DU_PREMIER_SOIR
        )

        somme_de_l_argent = (
            premiere_journee.total_argent_recu + seconde_journee.total_argent_recu
        )
        somme_du_chiffre_d_affaires = (
            premiere_journee.total_general + seconde_journee.total_general
        )
        assert somme_de_l_argent == TOTAL_DE_L_ADDITION
        assert somme_du_chiffre_d_affaires == TOTAL_DE_L_ADDITION

    def test_j_creee_avec_une_part_seule(self):
        """
        Spec §9, test 5 : après une première J, une journée sans aucune vente réglée
        mais avec une part de 20,00 €. La J se crée quand même : 0 vente, pas de plage
        de numéros, 20,00 € d'argent, la part marquée.
        / A day without settled sale but with a part still makes a J.
        """
        self._vendre_un_jus_a(heure_de_paris(2026, 4, 9, 19, 0))
        self._cloturer_la_j_a(heure_de_paris(2026, 4, 9, 23, 0))

        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        part = self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )

        journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        assert journee is not None
        assert journee.nombre_transactions == 0
        assert journee.numero_premiere_vente is None
        assert journee.numero_derniere_vente is None
        assert journee.total_general == 0
        assert journee.total_argent_recu == PART_DU_PREMIER_SOIR
        assert self._marqueur_de(part) == journee

    def test_premiere_j_du_lieu_prend_une_part_anterieure(self):
        """
        Spec §5.2 : un lieu sans aucune J. Une part de 20,00 € le 9 à 22 h, puis un jus
        le 10 à 19 h. La toute première J commence à la part (la plus ancienne), pas au
        jus, et compte les deux.
        / The venue's very first J starts at the part, older than the first sale.
        """
        moment_de_la_part = heure_de_paris(2026, 4, 9, 22, 0)
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 9, 20, 0)
        )
        part = self._payer_une_part_a(addition, PART_DU_PREMIER_SOIR, moment_de_la_part)
        self._vendre_un_jus_a(heure_de_paris(2026, 4, 10, 19, 0))

        journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        assert journee.datetime_debut == moment_de_la_part
        assert journee.total_argent_recu == PRIX_DU_JUS + PART_DU_PREMIER_SOIR
        assert self._marqueur_de(part) == journee

    # ------------------------------------------------------------------
    # Le filet automatique
    # / The automatic safety net
    # ------------------------------------------------------------------

    def test_filet_garde_l_addition_ouverte_et_compte_la_part(self):
        """
        Spec §9, test 6 : une addition de 38,00 € avec une part de 20,00 €, et un jus.
        Le filet du lendemain (5 h, seuil 4 h) crée la J : la part est comptée et
        marquée ; l'addition reste EN_ATTENTE avec son article et sa part.
        / The automatic J counts and flags the part; the bill stays open and intact.
        """
        self._vendre_un_jus_a(heure_de_paris(2026, 4, 10, 19, 0))
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        part = self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )

        self._lancer_la_tache_horaire_a(heure_de_paris(2026, 4, 11, 5, 0))

        journees = self._journees()
        assert len(journees) == 1
        assert journees[0].datetime_fin == heure_de_paris(2026, 4, 11, 4, 0)
        assert journees[0].total_argent_recu == PRIX_DU_JUS + PART_DU_PREMIER_SOIR
        assert self._marqueur_de(part) == journees[0]

        addition.refresh_from_db()
        assert addition.statut == Vente.Statut.EN_ATTENTE
        assert addition.articles.count() == 1
        assert addition.reglements.count() == 1

    def test_addition_ouverte_trois_jours_comptee_une_fois(self):
        """
        Spec §9, test 21 : une part de 20,00 € le 10 au soir, l'addition reste ouverte
        trois jours sans autre activité. Le filet du 11 crée une J (la part) ; ceux du
        12 et du 13 n'en créent aucune : la part n'est comptée qu'une fois.
        / An open bill over three days: one J only, the part counted once.
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )

        self._lancer_la_tache_horaire_a(heure_de_paris(2026, 4, 11, 5, 0))
        self._lancer_la_tache_horaire_a(heure_de_paris(2026, 4, 12, 5, 0))
        self._lancer_la_tache_horaire_a(heure_de_paris(2026, 4, 13, 5, 0))

        journees = self._journees()
        assert len(journees) == 1
        assert journees[0].total_argent_recu == PART_DU_PREMIER_SOIR

        addition.refresh_from_db()
        assert addition.statut == Vente.Statut.EN_ATTENTE

    # ------------------------------------------------------------------
    # La course à la borne de J, le marquage contrôlé
    # / The race at the J bound, the controlled flagging
    # ------------------------------------------------------------------

    def test_course_reglement_invisible_compte_dans_la_j_suivante(self):
        """
        Spec §9, test 13 (relecture E1) : une part écrite AVANT la fin de la J1 mais
        commitée après son calcul. Sans deux connexions : la J1 est créée, la part est
        écrite, puis sa date est reculée avant la fin de la J1 (`.update()`). La part
        n'est pas marquée par la J1 ; la J2 la compte (en R2) et la marque ; la J3 du
        solde la retire (R3). Comptée une seule fois.
        / A part written before J1's end but invisible to it: counted once, in J2.
        """
        self._vendre_un_jus_a(heure_de_paris(2026, 4, 10, 19, 0))
        fin_de_la_premiere_j = heure_de_paris(2026, 4, 10, 23, 0)
        premiere_journee = self._cloturer_la_j_a(fin_de_la_premiere_j)

        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 23, 5)
        )
        part = self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 23, 10)
        )
        Reglement.objects.filter(pk=part.pk).update(
            datetime=fin_de_la_premiere_j - timedelta(minutes=5)
        )
        assert self._marqueur_de(part) is None

        seconde_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 1, 0))
        self._solder_l_addition_a(
            addition, RESTE_PAYE_AU_SOLDE, heure_de_paris(2026, 4, 11, 20, 0)
        )
        troisieme_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))

        assert premiere_journee.total_argent_recu == PRIX_DU_JUS
        assert seconde_journee is not None
        assert seconde_journee.total_argent_recu == PART_DU_PREMIER_SOIR
        assert (
            seconde_journee.rapport_json["reconciliation"][
                "recu_les_jours_precedents_en_centimes"
            ]
            == 0
        )
        assert self._marqueur_de(part) == seconde_journee
        assert troisieme_journee.total_argent_recu == RESTE_PAYE_AU_SOLDE

        somme_de_l_argent = (
            premiere_journee.total_argent_recu
            + seconde_journee.total_argent_recu
            + troisieme_journee.total_argent_recu
        )
        assert somme_de_l_argent == PRIX_DU_JUS + TOTAL_DE_L_ADDITION

    def test_pose_du_marqueur_incomplete_plante(self):
        """
        Spec §9, test 30 (relecture I1) : la part est dans le détail du rapport, puis
        supprimée avant l'enregistrement de la J (simulé : le calcul des sections est
        suivi de la suppression). Le marquage touche 0 ligne au lieu de 1 : la J lève
        une erreur et rien n'est enregistré.
        / The flagged count differs from the detail: the J raises, nothing recorded.
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        part = self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )

        rapport_des_ventes_reel = comptabilite.tasks.RapportDesVentes

        class RapportPuisPartSupprimee(rapport_des_ventes_reel):
            """Le vrai rapport ; la part disparaît après le calcul. / Real report."""

            def toutes_les_sections(self):
                sections = super().toutes_les_sections()
                Reglement.objects.filter(pk=part.pk).delete()
                return sections

        with patch("comptabilite.tasks.RapportDesVentes", RapportPuisPartSupprimee):
            with self.assertRaises(ValueError):
                self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        assert ClotureCaisse.objects.count() == 0

    def test_deux_parts_de_part_et_d_autre_d_une_j(self):
        """
        Point de vigilance 1 : une part de 10,00 € à 20 h, une J à 21 h, une seconde
        part de 8,00 € à 22 h, une J à 23 h. La J2 ne compte que la seconde part (la
        première n'est pas recomptée). Le lendemain, solde de 20,00 € : la J3 retire les
        deux parts (−18,00 €).
        / Two parts on either side of a J: each counted once.
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 19, 0)
        )
        premiere_part = self._payer_une_part_a(
            addition, 1000, heure_de_paris(2026, 4, 10, 20, 0)
        )
        premiere_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 21, 0))
        seconde_part = self._payer_une_part_a(
            addition, 800, heure_de_paris(2026, 4, 10, 22, 0)
        )
        seconde_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        self._solder_l_addition_a(addition, 2000, heure_de_paris(2026, 4, 11, 20, 0))
        troisieme_journee = self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))

        assert premiere_journee.total_argent_recu == 1000
        assert seconde_journee.total_argent_recu == 800
        assert self._marqueur_de(premiere_part) == premiere_journee
        assert self._marqueur_de(seconde_part) == seconde_journee
        assert troisieme_journee.total_general == TOTAL_DE_L_ADDITION
        assert troisieme_journee.total_argent_recu == 2000
        assert (
            troisieme_journee.rapport_json["reconciliation"][
                "recu_les_jours_precedents_en_centimes"
            ]
            == -1800
        )

    def test_marqueur_reste_dans_son_lieu(self):
        """
        Point de vigilance 3 : deux lieux ont chacun une part en attente d'une J (le
        lieu de test et le lieu de dev `lespass`, dans la transaction du test, annulée
        à la fin). La J du lieu de test marque sa part, jamais celle de l'autre lieu ;
        l'autre lieu la voit toujours en attente.
        DÉPENDANCE : ce test a besoin du lieu de dev `lespass` (schéma `lespass`, créé
        par les données de démo). Le clonage des schémas de test ne donne qu'un schéma
        par classe : le second lieu est donc celui de dev. Sans lui, le test échoue avec
        un message clair.
        / The J flags its own venue's part only; the other venue's part stays waiting.
        DEPENDENCY: needs the dev venue `lespass` (demo data); fails with a clear
        message without it.
        """
        autre_lieu = Client.objects.filter(schema_name="lespass").first()
        if autre_lieu is None:
            self.fail(
                "Le lieu de dev « lespass » est absent : ce test en a besoin comme "
                "second lieu (lancer les données de démo)."
            )
        with tenant_context(autre_lieu):
            point_de_vente_de_l_autre_lieu = PointDeVente.objects.create(
                name=f"Salle avances autre lieu {identifiant_unique()}",
                code_journal="",
                hidden=True,
            )
            tarif_de_l_autre_lieu = creer_tarif_vendu(
                nom="Repas autre lieu",
                prix_en_euros="38.00",
                taux_tva="10.00",
                methode_caisse=Product.VENTE,
            )
            addition_de_l_autre_lieu = ouvrir_vente(
                origine=SaleOrigin.LABOUTIK,
                nature=Vente.Nature.VENTE,
                point_de_vente=point_de_vente_de_l_autre_lieu,
            )
            ajouter_article(
                addition_de_l_autre_lieu,
                pricesold=tarif_de_l_autre_lieu,
                quantite=Decimal("1"),
                prix_unitaire=TOTAL_DE_L_ADDITION,
                taux_tva=Decimal("10"),
            )
            part_de_l_autre_lieu = ajouter_reglement(
                addition_de_l_autre_lieu,
                moyen=PaymentMethod.CASH,
                montant=PART_DU_PREMIER_SOIR,
            )

        maintenant = timezone.now()
        addition = self._ouvrir_l_addition_de_38_euros_a(maintenant - timedelta(hours=2))
        part = self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, maintenant - timedelta(hours=1)
        )
        journee = self._cloturer_la_j_a(maintenant + timedelta(minutes=1))

        assert self._marqueur_de(part) == journee
        assert [
            ligne["uuid"]
            for ligne in journee.rapport_json["reconciliation"]["detail_des_avances"]
        ] == [str(part.uuid)]

        with tenant_context(autre_lieu):
            assert self._marqueur_de(part_de_l_autre_lieu) is None
            avances_de_l_autre_lieu = RapportDesVentes(
                maintenant, maintenant + timedelta(minutes=2), mode=MODE_SERVICE
            ).uuids_des_avances_recues()
            assert part_de_l_autre_lieu.uuid in avances_de_l_autre_lieu

    # ------------------------------------------------------------------
    # Intégrité
    # / Integrity
    # ------------------------------------------------------------------

    def test_chaines_saines_apres_marquage_et_solde(self):
        """
        Spec §9, test 24 : la chaîne des ventes et celle des clôtures sont saines après
        la J qui marque la part, puis après la J du solde.
        / Sales and closure chains are sound after flagging, then after settlement.
        """
        self._vendre_un_jus_a(heure_de_paris(2026, 4, 10, 19, 0))
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))

        assert verifier_chaine_ventes(self._cle_du_lieu()) == []
        assert verifier_chaine_clotures(self._cle_du_lieu()) == []

        self._solder_l_addition_a(
            addition, RESTE_PAYE_AU_SOLDE, heure_de_paris(2026, 4, 11, 20, 0)
        )
        self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))

        assert verifier_chaine_ventes(self._cle_du_lieu()) == []
        assert verifier_chaine_clotures(self._cle_du_lieu()) == []

    def test_continuite_avec_j_sans_vente(self):
        """
        Spec §5.2 (relecture E11) : J1 avec un jus, J2 sans vente (une part seule), J3
        avec un jus. Les J se suivent : aucune anomalie de continuité.
        / J1 with a sale, J2 with a part only, J3 with a sale: no continuity anomaly.
        """
        self._vendre_un_jus_a(heure_de_paris(2026, 4, 9, 19, 0))
        self._cloturer_la_j_a(heure_de_paris(2026, 4, 9, 23, 0))
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        journee_sans_vente = self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))
        self._vendre_un_jus_a(heure_de_paris(2026, 4, 11, 19, 0))
        self._cloturer_la_j_a(heure_de_paris(2026, 4, 11, 23, 0))

        assert journee_sans_vente.numero_premiere_vente is None
        assert len(self._journees()) == 3
        assert verifier_continuite_des_journees() == []

    def test_continuite_voit_un_trou_derriere_une_j_sans_vente(self):
        """
        Spec §5.2 (relecture E11) : J1 (ventes 1 à 2), J2 sans vente, J3 qui commence
        à la vente 4. La vente 3 manque : l'anomalie est vue, en comparant J3 à la
        dernière J qui a des ventes (J1). Les J sont écrites à la main : seuls leurs
        champs comptent pour ce contrôle.
        / A gap behind a J without sales is still detected.
        """
        debut = heure_de_paris(2026, 4, 9, 19, 0)
        bornes_des_journees = [
            (debut, debut + timedelta(days=1), 1, 2),
            (debut + timedelta(days=1), debut + timedelta(days=2), None, None),
            (debut + timedelta(days=2), debut + timedelta(days=3), 4, 4),
        ]
        numero_de_la_cloture = 0
        for datetime_debut, datetime_fin, premiere, derniere in bornes_des_journees:
            numero_de_la_cloture += 1
            ClotureCaisse.objects.create(
                niveau=ClotureCaisse.NIVEAU_JOURNALIER,
                numero_sequentiel=numero_de_la_cloture,
                datetime_debut=datetime_debut,
                datetime_fin=datetime_fin,
                numero_premiere_vente=premiere,
                numero_derniere_vente=derniere,
            )

        anomalies = verifier_continuite_des_journees()

        assert len(anomalies) == 1
        assert anomalies[0]["numero"] == 3

    # ------------------------------------------------------------------
    # Le tiroir, le ticket X et l'écran Ventes
    # / The drawer, the X ticket and the Sales screen
    # ------------------------------------------------------------------

    def test_tiroir_et_x_du_lendemain_sans_la_part_marquee(self):
        """
        Spec §9, test 22 : la part de 20,00 € est marquée par la J du 10. Le 11, un jus
        à 3,50 €. Le tiroir en cours et le rapport X du 11 ne comptent que le jus : la
        part marquée n'est pas recomptée.
        / The next day's drawer and X report show only the new money.
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 10, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 10, 22, 0)
        )
        self._cloturer_la_j_a(heure_de_paris(2026, 4, 10, 23, 0))
        self._vendre_un_jus_a(heure_de_paris(2026, 4, 11, 19, 0))

        moment_de_la_lecture = heure_de_paris(2026, 4, 11, 20, 0)
        with patch("django.utils.timezone.now", return_value=moment_de_la_lecture):
            section_du_tiroir = _section_du_tiroir_du_service_en_cours()
            debut_du_service = _calculer_datetime_ouverture_service()
            rapport_x = RapportDesVentes(
                debut_du_service, moment_de_la_lecture, mode=MODE_SERVICE
            ).rapport_x()

        assert section_du_tiroir["especes_recues_en_centimes"] == PRIX_DU_JUS
        assert debut_du_service == heure_de_paris(2026, 4, 10, 23, 0)
        assert rapport_x["reconciliation"]["argent_recu_en_centimes"] == PRIX_DU_JUS
        assert (
            rapport_x["reconciliation"]["recu_sur_additions_ouvertes_en_centimes"] == 0
        )

    def test_ecran_ventes_et_x_avec_une_part_seule(self):
        """
        Spec §9, test 28 (relecture I4) : après une J, aucune vente réglée mais une part
        de 20,00 € en espèces. Le service est en cours (il commence à la fin de la J) ;
        l'écran Ventes l'affiche (solde du tiroir 20,00 €, pas « aucune vente ») ; le
        ticket X imprime « Reçu sur additions ».
        / With a part only, the service is running: Sales screen and X ticket show it.
        """
        maintenant = timezone.now()
        self._vendre_un_jus_a(maintenant - timedelta(hours=3))
        journee = self._cloturer_la_j_a(maintenant - timedelta(hours=2))
        addition = self._ouvrir_l_addition_de_38_euros_a(maintenant - timedelta(hours=1))
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, maintenant - timedelta(minutes=30)
        )

        debut_du_service = _calculer_datetime_ouverture_service()
        assert debut_du_service == journee.datetime_fin

        rapport_x = RapportDesVentes(
            debut_du_service, timezone.now(), mode=MODE_SERVICE
        ).rapport_x()
        ticket_x = formatter_ticket_x(rapport_x, debut_du_service)
        lignes_du_ticket_avec_la_part = [
            ligne for ligne in ticket_x["footer"] if "Reçu sur additions" in ligne
        ]
        assert len(lignes_du_ticket_avec_la_part) == 1
        assert "20.00" in lignes_du_ticket_avec_la_part[0]

        email_de_l_admin = f"admin-cloture-avances-{identifiant_unique()}@tibillet.localhost"
        administrateur = TibilletUser.objects.create(
            email=email_de_l_admin,
            username=email_de_l_admin,
            is_staff=True,
            is_superuser=True,
            is_active=True,
        )
        administrateur.client_admin.add(self.tenant)
        client_du_caissier = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        client_du_caissier.force_login(administrateur)
        ouvrir_la_caisse_pour_ce_compte(client_du_caissier, administrateur)

        reponse = client_du_caissier.get(URL_DU_RECAP_EN_COURS)
        contenu = reponse.content.decode()

        assert reponse.status_code == 200, contenu[:400]
        assert 'data-testid="recap-aucune-vente"' not in contenu
        texte_du_solde, _attributs = lire_l_element(contenu, "recap-solde-du-tiroir")
        assert texte_sans_espaces_en_trop(texte_du_solde) == texte_sans_espaces_en_trop(
            euros("20,00")
        )

    def test_rapport_temps_reel_sans_j_commence_a_la_part(self):
        """
        Spec §5.2 : un lieu sans aucune J, une part de 20,00 € reçue avant la première
        vente réglée (un jus). Le rapport temps réel de l'admin, bornes par défaut,
        commence à la part et compte les deux.
        / Without any J, the admin real-time report starts at the part.
        """
        moment_de_la_part = timezone.now() - timedelta(hours=2)
        addition = self._ouvrir_l_addition_de_38_euros_a(
            moment_de_la_part - timedelta(minutes=30)
        )
        self._payer_une_part_a(addition, PART_DU_PREMIER_SOIR, moment_de_la_part)
        self._vendre_un_jus_a(timezone.now() - timedelta(hours=1))

        email_de_l_admin = f"admin-cloture-avances-{identifiant_unique()}@tibillet.localhost"
        administrateur = TibilletUser.objects.create(
            email=email_de_l_admin,
            username=email_de_l_admin,
            is_staff=True,
            is_superuser=True,
            is_active=True,
        )
        requete = RequestFactory().get(
            "/admin/comptabilite/cloturecaisse/rapport-temps-reel/"
        )
        requete.user = administrateur
        SessionMiddleware(lambda requete_recue: None).process_request(requete)
        requete.session.save()
        requete._messages = FallbackStorage(requete)

        # Le rendu complet d'Unfold plante en test : on garde le contexte du gabarit.
        # / Unfold's full rendering fails in tests: keep the template context.
        contexte_capture = {}

        def rendu_bouchonne(requete, nom_du_gabarit, contexte=None, *args, **kwargs):
            contexte_capture.update(contexte)
            return HttpResponse("bouchon")

        admin_des_clotures = ClotureCaisseAdmin(ClotureCaisse, staff_admin_site)
        with patch("django.shortcuts.render", side_effect=rendu_bouchonne):
            admin_des_clotures.rapport_temps_reel(requete)

        assert contexte_capture["datetime_debut"] == moment_de_la_part
        assert (
            contexte_capture["rapport"]["reconciliation"]["argent_recu_en_centimes"]
            == PRIX_DU_JUS + PART_DU_PREMIER_SOIR
        )

    # ------------------------------------------------------------------
    # Les clôtures calendaires
    # / Calendar closures
    # ------------------------------------------------------------------

    def test_semaine_de_la_premiere_part_cloturee_meme_soldee_avant_la_premiere_j(self):
        """
        Spec §5.2 : un lieu sans aucune clôture. Sa toute première recette est une part
        de 20,00 € le dimanche 12 avril à 23 h ; l'addition est soldée le lundi 13 à
        0 h 30, AVANT le filet (4 h). La première J commence donc au solde, comme la
        première vente réglée. La semaine du 6 au 12 avril est quand même clôturée
        (20,00 € d'argent) ; celle du 13 au 19 compte 38,00 € de CA et 18,00 € d'argent :
        la part est dans une seule semaine.
        / The very first part, settled before the first J: its week still exists and
        the part is counted in exactly one week.
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 4, 12, 22, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 4, 12, 23, 0)
        )
        self._solder_l_addition_a(
            addition, RESTE_PAYE_AU_SOLDE, heure_de_paris(2026, 4, 13, 0, 30)
        )

        self._lancer_la_tache_horaire_a(heure_de_paris(2026, 4, 13, 5, 0))
        self._lancer_la_tache_horaire_a(heure_de_paris(2026, 4, 20, 5, 0))

        semaines = list(
            ClotureCaisse.objects.filter(
                niveau=ClotureCaisse.NIVEAU_HEBDOMADAIRE
            ).order_by("datetime_debut")
        )
        assert [semaine.datetime_debut for semaine in semaines] == [
            heure_de_paris(2026, 4, 6, 0, 0),
            heure_de_paris(2026, 4, 13, 0, 0),
        ]
        assert semaines[0].total_general == 0
        assert semaines[0].total_argent_recu == PART_DU_PREMIER_SOIR
        assert semaines[1].total_general == TOTAL_DE_L_ADDITION
        assert semaines[1].total_argent_recu == RESTE_PAYE_AU_SOLDE

        argent_de_toutes_les_semaines = 0
        for semaine in semaines:
            argent_de_toutes_les_semaines += semaine.total_argent_recu
        assert argent_de_toutes_les_semaines == TOTAL_DE_L_ADDITION

    def test_mois_avec_une_part_seule_est_cloture(self):
        """
        Spec §5.2 : une part de 20,00 € le 31 mars, aucune vente réglée en mars ; le
        solde le 1ᵉʳ avril. Une J (Z demandé) chaque soir. La tâche horaire ne passe que
        le 1ᵉʳ mai, après le solde : la première vente réglée du lieu est alors en
        avril, et c'est la part qui fait partir les mois de mars. Elle crée la M de mars
        (0 de CA, 20,00 € d'argent) et la M d'avril (38,00 € de CA, 18,00 € d'argent) :
        la part est comptée une seule fois sur les deux mois.
        / March M with a part only exists (periods start at the part, not at the first
        settled sale); April M removes it; counted once.
        """
        addition = self._ouvrir_l_addition_de_38_euros_a(
            heure_de_paris(2026, 3, 31, 20, 0)
        )
        self._payer_une_part_a(
            addition, PART_DU_PREMIER_SOIR, heure_de_paris(2026, 3, 31, 22, 0)
        )
        self._cloturer_la_j_a(heure_de_paris(2026, 3, 31, 23, 0))
        self._solder_l_addition_a(
            addition, RESTE_PAYE_AU_SOLDE, heure_de_paris(2026, 4, 1, 20, 0)
        )
        self._cloturer_la_j_a(heure_de_paris(2026, 4, 1, 23, 0))

        self._lancer_la_tache_horaire_a(heure_de_paris(2026, 5, 1, 5, 0))

        mois_de_mars = ClotureCaisse.objects.get(
            niveau=ClotureCaisse.NIVEAU_MENSUEL,
            datetime_debut=heure_de_paris(2026, 3, 1, 0, 0),
        )
        mois_d_avril = ClotureCaisse.objects.get(
            niveau=ClotureCaisse.NIVEAU_MENSUEL,
            datetime_debut=heure_de_paris(2026, 4, 1, 0, 0),
        )
        assert mois_de_mars.total_general == 0
        assert mois_de_mars.total_argent_recu == PART_DU_PREMIER_SOIR
        assert mois_d_avril.total_general == TOTAL_DE_L_ADDITION
        assert mois_d_avril.total_argent_recu == RESTE_PAYE_AU_SOLDE
