"""
tests/pytest/test_rapport_avances.py
Le rapport des ventes compte l'argent reçu sur les additions encore ouvertes
(CHANTIER 10, §4 et §5.1).
/ The sales report counts the money received on still-open bills.

LOCALISATION : tests/pytest/test_rapport_avances.py

RÈGLES MÉTIER TESTÉES
- Une part payée sur une addition encore ouverte (vente de la caisse, EN_ATTENTE) est de
  l'argent reçu le jour où elle est reçue (R2) : règlements, tiroir et réconciliation la
  comptent. Le chiffre d'affaires, lui, attend le solde de l'addition.
- Au solde, ce qui a déjà été compté avant est retiré de l'argent (R3), pour que chaque
  règlement soit compté une seule fois.
- Deux façons de lire une période (`mode`) :
  - « service » : R2 = parts pas encore marquées par une J ; R3 = parts marquées ;
  - « calendaire » : R2 = parts datées dans la période ; R3 = parts datées avant.
- Seul l'argent compte (espèces, CB, chèque…) : un paiement cashless n'est jamais une
  avance.
- R2 est lu une seule fois par rapport : un règlement écrit entre deux sections n'entre
  ni dans les totaux ni dans le détail.
- Le mode est obligatoire, et seules deux valeurs sont permises.
/ A part paid on an open bill is money the day it is received (R2), revenue waits for
the settlement; at settlement the already-counted part is removed (R3). Two reading
modes. Only money counts. R2 is read once. The mode is mandatory.

D'OÙ VIENNENT LES VALEURS (spec §9) : une addition de 38,00 € (3800), une part de
20,00 € (2000) payée en espèces le premier soir, le reste de 18,00 € (1800) au solde.

Lancer / Run : make test ARGS="tests/pytest/test_rapport_avances.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import datetime, time, timedelta  # noqa: E402
from datetime import timezone as fuseau_utc  # noqa: E402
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

from Administration.admin.site import staff_admin_site  # noqa: E402
from AuthBillet.models import TibilletUser, Wallet  # noqa: E402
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
from comptabilite.models import ClotureCaisse  # noqa: E402
from comptabilite.rapport import (  # noqa: E402
    MODE_CALENDAIRE,
    MODE_SERVICE,
    RapportDesVentes,
    nom_du_moyen_de_paiement,
)
from fabriques_panier import identifiant_unique  # noqa: E402
from fabriques_vente import (  # noqa: E402
    creer_tarif_vendu,
    fabriquer_vente_encaissee,
)
from fedow_core.models import Asset  # noqa: E402
from laboutik.models import LaboutikConfiguration, PointDeVente  # noqa: E402

# Les montants de l'addition du fil rouge, en centimes (spec §9).
# / The running example's amounts, in cents.
TOTAL_DE_L_ADDITION = 3800
PART_DU_PREMIER_SOIR = 2000
RESTE_PAYE_AU_SOLDE = 1800


class TestRapportAvances(FastTenantTestCase):
    """
    L'argent reçu sur les additions ouvertes dans le rapport des ventes (R2 / R3).
    / Money received on open bills in the sales report (R2 / R3).
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_rapport_avances"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-rapport-avances.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test rapport avances"

    def setUp(self):
        """
        Le lieu de test : son singleton de caisse, son fuseau (Paris), un point de vente,
        un repas à 38,00 € et un jus à 3,50 €.
        / The test venue: register singleton, time zone, a point of sale, two products.
        """
        # Le rollback du test précédent a rendu le `search_path` au public.
        # / The previous test's rollback returned the search_path to public.
        connection.set_tenant(self.tenant)

        # Le singleton de la caisse porte la clé de l'empreinte des ventes.
        # / The register singleton carries the sales fingerprint key.
        LaboutikConfiguration.get_solo().save()

        # Le rapport temps réel de l'admin lit les heures saisies dans ce fuseau. Le
        # cache de la configuration garde les valeurs du test précédent : on l'écrit.
        # / The admin real-time report reads typed hours in this time zone.
        configuration = Configuration.get_solo()
        configuration.fuseau_horaire = "Europe/Paris"
        configuration.heure_de_fermeture = time(2, 0)
        configuration.save()

        self.point_de_vente = PointDeVente.objects.create(
            name="Salle", code_journal="", hidden=True
        )
        self.tarif_du_repas = creer_tarif_vendu(
            nom="Repas de table",
            prix_en_euros="38.00",
            taux_tva="10.00",
            methode_caisse=Product.VENTE,
            avec_compte=False,
        )
        self.tarif_du_jus = creer_tarif_vendu(
            nom="Jus",
            prix_en_euros="3.50",
            taux_tva="20.00",
            methode_caisse=Product.VENTE,
            avec_compte=False,
        )

    # ------------------------------------------------------------------
    # Outils du test
    # / Test helpers
    # ------------------------------------------------------------------

    def _ouvrir_l_addition_de_38_euros(self):
        """
        Une addition de la caisse : un repas à 38,00 €, encore EN_ATTENTE, sans
        règlement.
        / A register bill: one meal at 38.00 €, still pending, no payment.
        """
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

    def _payer_une_part(
        self, addition, montant, moyen=PaymentMethod.CASH, date=None, asset=None
    ):
        """
        Écrit un règlement sur l'addition. Avec `date`, la date du règlement est
        reculée par `.update()` (la date est posée à l'écriture, `auto_now_add`).
        / Writes a payment on the bill; with `date`, its date is moved by .update().
        """
        reglement = ajouter_reglement(
            addition, moyen=moyen, montant=montant, asset=asset
        )
        if date is not None:
            Reglement.objects.filter(pk=reglement.pk).update(datetime=date)
        return reglement

    def _creer_une_j(self, debut, fin):
        """
        Une clôture journalière [debut, fin[. Le numéro suit le dernier.
        / A daily closure [debut, fin[.
        """
        dernier_numero = 0
        derniere_cloture = ClotureCaisse.objects.order_by("-numero_sequentiel").first()
        if derniere_cloture is not None:
            dernier_numero = derniere_cloture.numero_sequentiel
        return ClotureCaisse.objects.create(
            niveau=ClotureCaisse.NIVEAU_JOURNALIER,
            numero_sequentiel=dernier_numero + 1,
            datetime_debut=debut,
            datetime_fin=fin,
        )

    def _marquer_comme_avance_de(self, reglement, cloture):
        """
        Pose le marqueur comme le fait la J (`.update()`, jamais `save()`).
        / Sets the flag the way the J does it (.update(), never save()).
        """
        Reglement.objects.filter(pk=reglement.pk).update(cloture_de_l_avance=cloture)

    def _monnaie_locale(self):
        """
        Une monnaie locale du moteur fedow_core, créée par le lieu de test.
        / A local currency created by the test venue.
        """
        portefeuille_d_origine = Wallet.objects.create(
            name=f"Portefeuille rapport avances {identifiant_unique()}"
        )
        return Asset.objects.create(
            name="Monnaie locale rapport avances",
            currency_code="EUR",
            category=Asset.TLF,
            tenant_origin=self.tenant,
            wallet_origin=portefeuille_d_origine,
        )

    def _contexte_du_rapport_temps_reel(self, parametres):
        """
        Appelle la vue du rapport temps réel de l'admin avec ces paramètres GET, et rend
        le contexte passé au gabarit (le rendu complet d'Unfold plante en test).
        / Calls the admin real-time report view, returns the template context.
        """
        email_de_l_administrateur = f"admin-{identifiant_unique()}@tibillet.localhost"
        administrateur = TibilletUser.objects.create(
            email=email_de_l_administrateur,
            username=email_de_l_administrateur,
            is_staff=True,
            is_superuser=True,
            is_active=True,
        )
        requete = RequestFactory().get(
            "/admin/comptabilite/cloturecaisse/rapport-temps-reel/", data=parametres
        )
        requete.user = administrateur
        SessionMiddleware(lambda requete_recue: None).process_request(requete)
        requete.session.save()
        requete._messages = FallbackStorage(requete)

        contexte_capture = {}

        def rendu_bouchonne(requete, nom_du_gabarit, contexte=None, *args, **kwargs):
            contexte_capture.update(contexte)
            return HttpResponse("bouchon")

        admin_des_clotures = ClotureCaisseAdmin(ClotureCaisse, staff_admin_site)
        with patch("django.shortcuts.render", side_effect=rendu_bouchonne):
            admin_des_clotures.rapport_temps_reel(requete)
        return contexte_capture

    # ------------------------------------------------------------------
    # Mode service
    # / Service mode
    # ------------------------------------------------------------------

    def test_part_du_soir_comptee_en_argent_pas_en_ca(self):
        """
        Spec §9, test 1 : une addition de 38,00 €, une part de 20,00 € en espèces ce
        soir. Le rapport du service compte 20,00 € d'argent (règlements, tiroir,
        réconciliation), et 0 de chiffre d'affaires : l'addition n'est pas soldée.
        / A 20 € cash part on a 38 € open bill: 20 € of money, 0 revenue.
        """
        addition = self._ouvrir_l_addition_de_38_euros()
        part = self._payer_une_part(addition, PART_DU_PREMIER_SOIR)

        rapport = RapportDesVentes(
            timezone.now() - timedelta(hours=1),
            timezone.now() + timedelta(hours=1),
            mode=MODE_SERVICE,
        )
        reconciliation = rapport.section_reconciliation()
        caisse_especes = rapport.section_caisse_especes()
        reglements = rapport.section_reglements()

        assert rapport.section_chiffre_affaires()["total_ttc_en_centimes"] == 0
        assert reconciliation["argent_recu_en_centimes"] == PART_DU_PREMIER_SOIR
        assert (
            reconciliation["recu_sur_additions_ouvertes_en_centimes"]
            == PART_DU_PREMIER_SOIR
        )
        assert reconciliation["recu_les_jours_precedents_en_centimes"] == 0
        assert caisse_especes["especes_recues_en_centimes"] == PART_DU_PREMIER_SOIR
        assert reglements["argent"]["total_en_centimes"] == PART_DU_PREMIER_SOIR
        assert (
            reglements["argent"]["par_moyen"]["CA"]["total_en_centimes"]
            == PART_DU_PREMIER_SOIR
        )

        # Le détail de R2 : ce que la J scellera et marquera.
        # / R2's detail: what the J will seal and flag.
        assert reconciliation["detail_des_avances"] == [
            {
                "uuid": str(part.uuid),
                "vente": str(addition.uuid),
                "moyen": PaymentMethod.CASH,
                "montant_en_centimes": PART_DU_PREMIER_SOIR,
                "datetime": Reglement.objects.get(pk=part.pk).datetime.isoformat(),
            }
        ]
        assert rapport.uuids_des_avances_recues() == [part.uuid]

        # L'addition reste ouverte : le rapport ne touche à rien.
        # / The bill stays open: the report touches nothing.
        addition.refresh_from_db()
        assert addition.statut == Vente.Statut.EN_ATTENTE

    def test_service_solde_le_lendemain_retire_la_part_deja_comptee(self):
        """
        Spec §9, test 2 : la part de 20,00 € a été marquée par la J d'hier. Aujourd'hui
        l'addition est soldée (18,00 € en espèces). Le rapport du service compte 38,00 €
        de chiffre d'affaires, mais seulement 18,00 € d'argent : les 20,00 € sont
        retirés (« reçu les jours précédents »).
        / The part was flagged by yesterday's J; today's report: revenue 38, money 18.
        """
        maintenant = timezone.now()
        addition = self._ouvrir_l_addition_de_38_euros()
        part = self._payer_une_part(
            addition, PART_DU_PREMIER_SOIR, date=maintenant - timedelta(days=1)
        )
        j_d_hier = self._creer_une_j(
            maintenant - timedelta(days=1, hours=12),
            maintenant - timedelta(hours=12),
        )
        self._marquer_comme_avance_de(part, j_d_hier)

        self._payer_une_part(addition, RESTE_PAYE_AU_SOLDE)
        encaisser_vente(addition)

        rapport = RapportDesVentes(
            j_d_hier.datetime_fin, maintenant + timedelta(hours=1), mode=MODE_SERVICE
        )
        reconciliation = rapport.section_reconciliation()
        caisse_especes = rapport.section_caisse_especes()
        reglements = rapport.section_reglements()

        assert (
            rapport.section_chiffre_affaires()["total_ttc_en_centimes"]
            == TOTAL_DE_L_ADDITION
        )
        assert reconciliation["argent_recu_en_centimes"] == RESTE_PAYE_AU_SOLDE
        assert reconciliation["recu_sur_additions_ouvertes_en_centimes"] == 0
        assert (
            reconciliation["recu_les_jours_precedents_en_centimes"]
            == -PART_DU_PREMIER_SOIR
        )
        assert caisse_especes["especes_recues_en_centimes"] == RESTE_PAYE_AU_SOLDE
        assert reglements["argent"]["total_en_centimes"] == RESTE_PAYE_AU_SOLDE
        assert reconciliation["detail_des_avances"] == []

        # Les cinq termes restent sur les ventes soldées : avec les deux termes des
        # additions, la somme vaut l'argent reçu.
        # / The five terms stay on settled sales; with the two new terms, the sum is
        # the money received.
        somme_des_termes = (
            reconciliation["ventes_payees_en_argent_en_centimes"]
            + reconciliation["recharges_en_centimes"]
            + reconciliation["remboursements_en_centimes"]
            + reconciliation["cartes_videes_en_centimes"]
            + reconciliation["ecarts_d_encaissement_en_centimes"]
            + reconciliation["recu_sur_additions_ouvertes_en_centimes"]
            + reconciliation["recu_les_jours_precedents_en_centimes"]
        )
        assert somme_des_termes == reconciliation["argent_recu_en_centimes"]
        assert reconciliation["ventes_payees_en_argent_en_centimes"] == (
            TOTAL_DE_L_ADDITION
        )

    def test_service_part_deja_marquee_pas_recomptee_le_lendemain(self):
        """
        Spec §9, test 22 : la part de 20,00 € a été comptée (et marquée) par la J
        d'hier ; l'addition est toujours ouverte. Le rapport du service d'aujourd'hui ne
        la compte pas une deuxième fois : argent 0, tiroir 0.
        / The part was counted (and flagged) by yesterday's J; the bill is still open.
        Today's service report does not count it again.
        """
        maintenant = timezone.now()
        addition = self._ouvrir_l_addition_de_38_euros()
        part = self._payer_une_part(
            addition, PART_DU_PREMIER_SOIR, date=maintenant - timedelta(days=1)
        )
        j_d_hier = self._creer_une_j(
            maintenant - timedelta(days=1, hours=12),
            maintenant - timedelta(hours=12),
        )
        self._marquer_comme_avance_de(part, j_d_hier)

        rapport = RapportDesVentes(
            j_d_hier.datetime_fin, maintenant + timedelta(hours=1), mode=MODE_SERVICE
        )
        reconciliation = rapport.section_reconciliation()

        assert rapport.uuids_des_avances_recues() == []
        assert reconciliation["recu_sur_additions_ouvertes_en_centimes"] == 0
        assert reconciliation["argent_recu_en_centimes"] == 0
        assert rapport.section_caisse_especes()["especes_recues_en_centimes"] == 0

    def test_comptoir_identique_a_avant(self):
        """
        Spec §9, test 3 : une vente de comptoir (un jus payé 3,50 € en espèces, encaissé
        tout de suite). R2 = R3 = 0, et les sections d'argent valent ce qu'elles
        valaient avant le chantier, dans les deux modes.
        / A counter sale: R2 = R3 = 0, money sections as before, in both modes.
        """
        fabriquer_vente_encaissee(
            origine=SaleOrigin.LABOUTIK,
            point_de_vente=self.point_de_vente,
            articles=[
                {
                    "pricesold": self.tarif_du_jus,
                    "quantite": Decimal("1"),
                    "prix_unitaire": 350,
                    "taux_tva": Decimal("20"),
                },
            ],
            reglements=[{"moyen": PaymentMethod.CASH, "montant": 350}],
        )
        debut = timezone.now() - timedelta(hours=1)
        fin = timezone.now() + timedelta(hours=1)
        rapport_du_service = RapportDesVentes(debut, fin, mode=MODE_SERVICE)
        rapport_calendaire = RapportDesVentes(debut, fin, mode=MODE_CALENDAIRE)

        # Le calcul de référence : ce que donnait le rapport avant le chantier.
        # / The reference computation: what the report gave before.
        reglements_attendus = {
            "total_en_centimes": 350,
            "par_moyen": {
                "CA": {
                    "libelle": nom_du_moyen_de_paiement(PaymentMethod.CASH),
                    "total_en_centimes": 350,
                },
            },
        }
        reconciliation_attendue = {
            "argent_recu_en_centimes": 350,
            "ventes_payees_en_argent_en_centimes": 350,
            "recharges_en_centimes": 0,
            "recharges_remboursees_en_centimes": 0,
            "remboursements_en_centimes": 0,
            "cartes_videes_en_centimes": 0,
            "ecarts_d_encaissement_en_centimes": 0,
            "recu_sur_additions_ouvertes_en_centimes": 0,
            "recu_les_jours_precedents_en_centimes": 0,
        }

        for rapport in [rapport_du_service, rapport_calendaire]:
            reconciliation = rapport.section_reconciliation()
            reconciliation.pop("detail_des_avances", None)
            assert reconciliation == reconciliation_attendue
            assert rapport.section_reglements()["argent"] == reglements_attendus
            caisse_especes = rapport.section_caisse_especes()
            assert caisse_especes["especes_recues_en_centimes"] == 350
            assert caisse_especes["especes_rendues_en_centimes"] == 0

        assert rapport_du_service.section_reconciliation()["detail_des_avances"] == []
        assert rapport_du_service.uuids_des_avances_recues() == []

    def test_cashless_jamais_en_avance(self):
        """
        Spec §9, test 29 : un paiement en monnaie locale (NFC) écrit au comptoir juste
        avant la fin de la période, la vente encaissée après. Ce n'est pas de
        l'argent : il n'entre jamais dans R2.
        / A local currency (NFC) payment written just before the end, settled after:
        never in R2.
        """
        monnaie_locale = self._monnaie_locale()
        maintenant = timezone.now()
        vente = ouvrir_vente(
            origine=SaleOrigin.LABOUTIK,
            nature=Vente.Nature.VENTE,
            point_de_vente=self.point_de_vente,
        )
        ajouter_article(
            vente,
            pricesold=self.tarif_du_jus,
            quantite=Decimal("1"),
            prix_unitaire=350,
            taux_tva=Decimal("20"),
        )
        self._payer_une_part(
            vente,
            350,
            moyen=PaymentMethod.LOCAL_EURO,
            date=maintenant - timedelta(minutes=2),
            asset=monnaie_locale.uuid,
        )
        encaisser_vente(vente)

        rapport = RapportDesVentes(
            maintenant - timedelta(hours=1),
            maintenant - timedelta(minutes=1),
            mode=MODE_SERVICE,
        )
        reconciliation = rapport.section_reconciliation()

        assert rapport.uuids_des_avances_recues() == []
        assert reconciliation["recu_sur_additions_ouvertes_en_centimes"] == 0
        assert reconciliation["argent_recu_en_centimes"] == 0
        assert rapport.section_reglements()["argent"]["total_en_centimes"] == 0

    def test_part_avec_monnaie_rendue_comptee_en_net(self):
        """
        Point de vigilance 2 : une part payée avec un billet de 20,00 €, et 5,00 € de
        monnaie rendue (un règlement espèces négatif). R2 la compte en net (15,00 €) ;
        le tiroir voit 20,00 € reçus et 5,00 € rendus.
        / A part paid with 20 € and 5 € of change: R2 counts the net (15 €).
        """
        addition = self._ouvrir_l_addition_de_38_euros()
        self._payer_une_part(addition, 2000)
        self._payer_une_part(addition, -500)

        rapport = RapportDesVentes(
            timezone.now() - timedelta(hours=1),
            timezone.now() + timedelta(hours=1),
            mode=MODE_SERVICE,
        )
        reconciliation = rapport.section_reconciliation()
        caisse_especes = rapport.section_caisse_especes()

        assert reconciliation["recu_sur_additions_ouvertes_en_centimes"] == 1500
        assert reconciliation["argent_recu_en_centimes"] == 1500
        assert caisse_especes["especes_recues_en_centimes"] == 2000
        assert caisse_especes["especes_rendues_en_centimes"] == -500
        assert rapport.section_reglements()["argent"]["total_en_centimes"] == 1500
        assert len(reconciliation["detail_des_avances"]) == 2

    def test_r2_lu_une_seule_fois(self):
        """
        Spec §4.2 (relecture 2, I1) : la liste des parts reçues (R2) est lue une seule
        fois par rapport. Une part écrite entre deux sections n'apparaît ni dans les
        totaux ni dans le détail : sinon la J marquerait un règlement qu'elle n'a pas
        compté.
        / R2 is read once per report: a part written between two sections shows
        neither in the totals nor in the detail.
        """
        addition = self._ouvrir_l_addition_de_38_euros()
        premiere_part = self._payer_une_part(addition, PART_DU_PREMIER_SOIR)

        rapport = RapportDesVentes(
            timezone.now() - timedelta(hours=1),
            timezone.now() + timedelta(hours=1),
            mode=MODE_SERVICE,
        )

        # Un espion sur la lecture en base de R2 : elle ne doit partir qu'une fois.
        # / A spy on R2's database read: it must run only once.
        with patch.object(
            RapportDesVentes,
            "_avances_recues_lues_en_base",
            autospec=True,
            side_effect=RapportDesVentes._avances_recues_lues_en_base,
        ) as lecture_de_r2:
            reglements = rapport.section_reglements()

            # Une deuxième part arrive pendant le calcul du rapport.
            # / A second part arrives while the report is computed.
            self._payer_une_part(addition, 1000)

            caisse_especes = rapport.section_caisse_especes()
            reconciliation = rapport.section_reconciliation()

        assert lecture_de_r2.call_count == 1
        assert reglements["argent"]["total_en_centimes"] == PART_DU_PREMIER_SOIR
        assert caisse_especes["especes_recues_en_centimes"] == PART_DU_PREMIER_SOIR
        assert (
            reconciliation["recu_sur_additions_ouvertes_en_centimes"]
            == PART_DU_PREMIER_SOIR
        )
        assert reconciliation["argent_recu_en_centimes"] == PART_DU_PREMIER_SOIR
        uuids_du_detail = []
        for avance in reconciliation["detail_des_avances"]:
            uuids_du_detail.append(avance["uuid"])
        assert uuids_du_detail == [str(premiere_part.uuid)]

    # ------------------------------------------------------------------
    # Mode calendaire
    # / Calendar mode
    # ------------------------------------------------------------------

    def test_calendaire_part_le_31_solde_le_1er_comptee_une_fois(self):
        """
        Spec §9, test 20 : une part de 20,00 € reçue le 31 décembre, l'addition soldée
        le 1ᵉʳ janvier (18,00 €). La clôture mensuelle de décembre compte 20,00 €
        d'argent (R2) ; celle de janvier 38,00 € de ventes (R1) moins les 20,00 € déjà
        comptés (R3) : 18,00 €. Total des deux mois : 38,00 €.
        / A part on Dec 31, settled Jan 1: December 20 €, January 38 − 20 = 18 €.
        """
        le_31_au_soir = datetime(2025, 12, 31, 22, 0, tzinfo=fuseau_utc.utc)
        le_1er_a_midi = datetime(2026, 1, 1, 12, 0, tzinfo=fuseau_utc.utc)
        debut_de_decembre = datetime(2025, 12, 1, 0, 0, tzinfo=fuseau_utc.utc)
        debut_de_janvier = datetime(2026, 1, 1, 0, 0, tzinfo=fuseau_utc.utc)
        debut_de_fevrier = datetime(2026, 2, 1, 0, 0, tzinfo=fuseau_utc.utc)

        addition = self._ouvrir_l_addition_de_38_euros()
        self._payer_une_part(addition, PART_DU_PREMIER_SOIR, date=le_31_au_soir)
        self._payer_une_part(addition, RESTE_PAYE_AU_SOLDE, date=le_1er_a_midi)
        encaisser_vente(addition, datetime_encaissement=le_1er_a_midi)

        mois_de_decembre = RapportDesVentes(
            debut_de_decembre, debut_de_janvier, mode=MODE_CALENDAIRE
        )
        mois_de_janvier = RapportDesVentes(
            debut_de_janvier, debut_de_fevrier, mode=MODE_CALENDAIRE
        )
        reconciliation_de_decembre = mois_de_decembre.section_reconciliation()
        reconciliation_de_janvier = mois_de_janvier.section_reconciliation()

        assert (
            reconciliation_de_decembre["recu_sur_additions_ouvertes_en_centimes"]
            == PART_DU_PREMIER_SOIR
        )
        assert (
            reconciliation_de_decembre["argent_recu_en_centimes"]
            == PART_DU_PREMIER_SOIR
        )
        assert mois_de_decembre.section_chiffre_affaires()["total_ttc_en_centimes"] == 0

        assert (
            reconciliation_de_janvier["recu_les_jours_precedents_en_centimes"]
            == -PART_DU_PREMIER_SOIR
        )
        assert reconciliation_de_janvier["recu_sur_additions_ouvertes_en_centimes"] == 0
        assert (
            reconciliation_de_janvier["argent_recu_en_centimes"] == RESTE_PAYE_AU_SOLDE
        )
        assert (
            mois_de_janvier.section_chiffre_affaires()["total_ttc_en_centimes"]
            == TOTAL_DE_L_ADDITION
        )
        assert (
            mois_de_janvier.section_reglements()["argent"]["total_en_centimes"]
            == RESTE_PAYE_AU_SOLDE
        )

        # Le détail des avances n'existe qu'en mode service : seule la J marque.
        # / The advances detail exists in service mode only: only the J flags.
        assert "detail_des_avances" not in reconciliation_de_decembre

    def test_calendaire_part_d_avant_la_periode_pas_recomptee(self):
        """
        Une part de 20,00 € reçue le 31 décembre, l'addition toujours ouverte fin
        janvier. Décembre l'a comptée ; janvier ne la compte pas une deuxième fois : en
        mode calendaire, R2 ne prend que les parts datées dans la période.
        / A part on Dec 31, the bill still open at the end of January: January does
        not count it again.
        """
        addition = self._ouvrir_l_addition_de_38_euros()
        self._payer_une_part(
            addition,
            PART_DU_PREMIER_SOIR,
            date=datetime(2025, 12, 31, 22, 0, tzinfo=fuseau_utc.utc),
        )

        mois_de_janvier = RapportDesVentes(
            datetime(2026, 1, 1, 0, 0, tzinfo=fuseau_utc.utc),
            datetime(2026, 2, 1, 0, 0, tzinfo=fuseau_utc.utc),
            mode=MODE_CALENDAIRE,
        )
        reconciliation = mois_de_janvier.section_reconciliation()

        assert reconciliation["recu_sur_additions_ouvertes_en_centimes"] == 0
        assert reconciliation["argent_recu_en_centimes"] == 0

    def test_calendaire_r3_ne_retire_pas_une_vente_en_ligne(self):
        """
        R3 ne lit que les additions de la caisse, comme R2. Une vente en ligne (origine
        LESPASS, 38,00 € par Stripe) encaissée le 1ᵉʳ janvier, dont le règlement est daté
        du 31 décembre : décembre ne l'a jamais comptée en R2 (ce n'est pas une
        addition), donc janvier ne la retire pas. Argent de janvier : 38,00 €.
        / R3 only reads register bills, like R2: an online sale whose payment is dated
        before the period is not removed.
        """
        vente_en_ligne = ouvrir_vente(
            origine=SaleOrigin.LESPASS, nature=Vente.Nature.VENTE
        )
        ajouter_article(
            vente_en_ligne,
            pricesold=self.tarif_du_repas,
            quantite=Decimal("1"),
            prix_unitaire=TOTAL_DE_L_ADDITION,
            taux_tva=Decimal("10"),
        )
        self._payer_une_part(
            vente_en_ligne,
            TOTAL_DE_L_ADDITION,
            moyen=PaymentMethod.STRIPE_NOFED,
            date=datetime(2025, 12, 31, 22, 0, tzinfo=fuseau_utc.utc),
        )
        encaisser_vente(
            vente_en_ligne,
            datetime_encaissement=datetime(2026, 1, 1, 12, 0, tzinfo=fuseau_utc.utc),
        )

        mois_de_janvier = RapportDesVentes(
            datetime(2026, 1, 1, 0, 0, tzinfo=fuseau_utc.utc),
            datetime(2026, 2, 1, 0, 0, tzinfo=fuseau_utc.utc),
            mode=MODE_CALENDAIRE,
        )
        reconciliation = mois_de_janvier.section_reconciliation()

        assert reconciliation["recu_les_jours_precedents_en_centimes"] == 0
        assert reconciliation["argent_recu_en_centimes"] == TOTAL_DE_L_ADDITION

    def test_admin_bornes_libres_comptent_la_part_une_fois(self):
        """
        Spec §9, test 23 : le rapport temps réel de l'admin, avec des bornes saisies qui
        couvrent la J de la part (marquée) ET le solde, lit la période en mode
        calendaire : la part est comptée une fois, l'argent vaut 38,00 €. En mode
        service, le marqueur la retirerait (18,00 €).
        / The admin real-time report with typed bounds covering the part and the
        settlement reads in calendar mode: money = 38 €.
        """
        maintenant = timezone.now()
        il_y_a_trois_jours = maintenant - timedelta(days=3)
        il_y_a_deux_jours = maintenant - timedelta(days=2)

        addition = self._ouvrir_l_addition_de_38_euros()
        part = self._payer_une_part(
            addition, PART_DU_PREMIER_SOIR, date=il_y_a_trois_jours
        )
        j_de_la_part = self._creer_une_j(
            il_y_a_trois_jours - timedelta(hours=12),
            il_y_a_trois_jours + timedelta(hours=1),
        )
        self._marquer_comme_avance_de(part, j_de_la_part)
        self._payer_une_part(addition, RESTE_PAYE_AU_SOLDE, date=il_y_a_deux_jours)
        encaisser_vente(addition, datetime_encaissement=il_y_a_deux_jours)

        # Les heures saisies sont en heure du lieu (Paris), comme dans le formulaire.
        # / Typed hours are in the venue's time, as in the form.
        fuseau_de_paris = ZoneInfo("Europe/Paris")
        debut_saisi = timezone.localtime(
            maintenant - timedelta(days=4), fuseau_de_paris
        )
        fin_saisie = timezone.localtime(maintenant - timedelta(days=1), fuseau_de_paris)
        contexte = self._contexte_du_rapport_temps_reel(
            {
                "datetime_debut": debut_saisi.strftime("%Y-%m-%dT%H:%M"),
                "datetime_fin": fin_saisie.strftime("%Y-%m-%dT%H:%M"),
            }
        )
        reconciliation = contexte["rapport"]["reconciliation"]

        assert reconciliation["argent_recu_en_centimes"] == TOTAL_DE_L_ADDITION
        assert reconciliation["recu_les_jours_precedents_en_centimes"] == 0
        assert (
            contexte["rapport"]["chiffre_affaires"]["total_ttc_en_centimes"]
            == TOTAL_DE_L_ADDITION
        )

    # ------------------------------------------------------------------
    # Le paramètre « mode »
    # / The "mode" parameter
    # ------------------------------------------------------------------

    def test_mode_obligatoire(self):
        """
        Le mode n'a pas de valeur par défaut : l'appelant dit toujours à quoi sert la
        période.
        / The mode has no default: the caller always says what the period is for.
        """
        with self.assertRaises(TypeError):
            RapportDesVentes(timezone.now() - timedelta(hours=1), timezone.now())

    def test_mode_inconnu_refuse(self):
        """
        Un mode autre que « service » ou « calendaire » est refusé.
        / A mode other than "service" or "calendaire" is refused.
        """
        with self.assertRaises(ValueError):
            RapportDesVentes(
                timezone.now() - timedelta(hours=1), timezone.now(), mode="mensuel"
            )
