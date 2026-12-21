"""
tests/pytest/test_reprise_de_solde_rapport.py
Les reprises de solde dans le rapport des ventes : hors des recharges encaissées, sur
leur propre ligne de l'annexe, sans toucher à l'argent ni au chiffre d'affaires par
moyen ; et une écriture de clôture équilibrée sur le compte de contrepartie.
/ Balance takeovers in the sales report: out of collected top-ups, own appendix line,
money and revenue-by-method untouched; balanced closing entry on the counter-account.

LOCALISATION : tests/pytest/test_reprise_de_solde_rapport.py

Spec : TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md §5.4 et §5.7 (option a).

Scénario commun : une recharge de monnaie locale de 10,00 € payée en espèces, et une
reprise de solde de 23,50 € (article de recharge hors chiffre d'affaires, règlement
« Reprise de solde »), écrites comme le fait `laboutik/reprise_de_solde.py`.
/ Common scenario: a 10.00 € cash top-up and a 23.50 € balance takeover.

Schéma dédié, annulé après chaque test.
/ Dedicated schema, rolled back after each test.
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import json  # noqa: E402
from datetime import datetime, time, timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402
from unittest.mock import patch  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from django.core.serializers.json import DjangoJSONEncoder  # noqa: E402
from django.db import connection  # noqa: E402
from django.utils import timezone, translation  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

import comptabilite.tasks  # noqa: E402
from AuthBillet.models import Wallet  # noqa: E402
from BaseBillet.models import (  # noqa: E402
    Configuration,
    LigneArticle,
    PaymentMethod,
    Product,
    SaleOrigin,
)
from comptabilite.models import ClotureCaisse  # noqa: E402
from comptabilite.presentation import sections_pour_affichage  # noqa: E402
from comptabilite.rapport import MODE_SERVICE, RapportDesVentes  # noqa: E402
from comptabilite.ventilation import ventiler_cloture  # noqa: E402
from fabriques_panier import identifiant_unique  # noqa: E402
from fabriques_vente import creer_tarif_vendu, fabriquer_vente_encaissee  # noqa: E402
from fedow_core.models import Asset  # noqa: E402
from laboutik.models import (  # noqa: E402
    CompteComptable,
    LaboutikConfiguration,
    MappingMoyenDePaiement,
    MappingMonnaie,
)

MONTANT_DE_LA_RECHARGE_EN_ESPECES = 1000
MONTANT_DE_LA_REPRISE = 2350

FUSEAU_DE_PARIS = ZoneInfo("Europe/Paris")
MOMENT_DES_VENTES = datetime(2026, 3, 10, 18, 0, tzinfo=FUSEAU_DE_PARIS)
MOMENT_DU_Z = datetime(2026, 3, 10, 23, 0, tzinfo=FUSEAU_DE_PARIS)


def comptes_de_l_ecriture(ecriture):
    """
    Les lignes d'une écriture de `ventiler_cloture` : {compte: (débit, crédit)}.
    / An entry's lines as {account: (debit, credit)}.
    """
    debit_et_credit_par_compte = {}
    for ligne in ecriture["lignes"]:
        debit_et_credit_par_compte[ligne["compte"]] = (ligne["debit"], ligne["credit"])
    return debit_et_credit_par_compte


class TestRepriseDeSoldeDansLeRapport(FastTenantTestCase):
    """
    La reprise de solde vue par le rapport, la présentation et la ventilation.
    / The balance takeover seen by the report, the display and the ventilation.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reprise_de_solde_rapport"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reprise-de-solde-rapport.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reprise de solde rapport"

    def setUp(self):
        """
        Le lieu de test (Paris, fermeture à 2 h), sa monnaie locale, le tarif de
        recharge, et la correspondance « Reprise de solde » → 471000.
        / Test venue, its local currency, the top-up price, the RS → 471000 mapping.
        """
        # Le rollback du test précédent a rendu le `search_path` au public.
        # / The previous test's rollback returned the search_path to public.
        connection.set_tenant(self.tenant)
        LaboutikConfiguration.get_solo().save()

        configuration = Configuration.get_solo()
        configuration.fuseau_horaire = "Europe/Paris"
        configuration.heure_de_fermeture = time(2, 0)
        configuration.save()

        self.monnaie_locale = Asset.objects.create(
            name=f"Monnaie locale reprise {identifiant_unique()}",
            currency_code="EUR",
            category=Asset.TLF,
            tenant_origin=self.tenant,
            wallet_origin=Wallet.objects.create(
                name=f"Portefeuille reprise {identifiant_unique()}"
            ),
        )
        self.tarif_de_la_recharge = creer_tarif_vendu(
            nom="Recharge",
            prix_en_euros="0.00",
            taux_tva="0.00",
            methode_caisse=Product.RECHARGE_EUROS,
        )

        compte_d_attente = CompteComptable.objects.get(numero_de_compte="471000")
        MappingMoyenDePaiement.objects.update_or_create(
            moyen_de_paiement=PaymentMethod.REPRISE_SOLDE,
            defaults={
                "libelle_moyen": "Reprise de solde",
                "compte_de_tresorerie": compte_d_attente,
            },
        )

        self.debut_de_la_periode = timezone.now() - timedelta(hours=1)
        self.fin_de_la_periode = timezone.now() + timedelta(hours=1)

    # ------------------------------------------------------------------
    # Outils / Helpers
    # ------------------------------------------------------------------

    def _article_de_recharge(self, montant_en_centimes):
        return {
            "pricesold": self.tarif_de_la_recharge,
            "quantite": Decimal("1"),
            "prix_unitaire": montant_en_centimes,
            "taux_tva": Decimal("0"),
            "hors_chiffre_affaires": True,
            "asset": self.monnaie_locale.uuid,
            "status": LigneArticle.VALID,
        }

    def _recharge_payee_en_especes(self):
        return fabriquer_vente_encaissee(
            origine=SaleOrigin.LABOUTIK,
            articles=[self._article_de_recharge(MONTANT_DE_LA_RECHARGE_EN_ESPECES)],
            reglements=[
                {
                    "moyen": PaymentMethod.CASH,
                    "montant": MONTANT_DE_LA_RECHARGE_EN_ESPECES,
                }
            ],
        )

    def _reprise_de_solde(self):
        # Le règlement n'a pas de monnaie : comme laboutik/reprise_de_solde.py.
        # / The payment has no asset, as in laboutik/reprise_de_solde.py.
        return fabriquer_vente_encaissee(
            origine=SaleOrigin.LABOUTIK,
            articles=[self._article_de_recharge(MONTANT_DE_LA_REPRISE)],
            reglements=[
                {
                    "moyen": PaymentMethod.REPRISE_SOLDE,
                    "montant": MONTANT_DE_LA_REPRISE,
                }
            ],
        )

    def _rapport(self):
        return RapportDesVentes(
            self.debut_de_la_periode, self.fin_de_la_periode, mode=MODE_SERVICE
        )

    def _cloturer_la_journee(self):
        with patch("django.utils.timezone.now", return_value=MOMENT_DU_Z):
            uuid_de_la_cloture = comptabilite.tasks.generer_cloture_pour_tenant(
                schema_name=self.tenant.schema_name,
                niveau=ClotureCaisse.NIVEAU_JOURNALIER,
            )
        return ClotureCaisse.objects.get(uuid=uuid_de_la_cloture)

    # ------------------------------------------------------------------
    # Le rapport / The report
    # ------------------------------------------------------------------

    def test_la_reprise_n_est_pas_dans_les_recharges_encaissees(self):
        self._recharge_payee_en_especes()
        self._reprise_de_solde()

        recharges_et_cartes = self._rapport().section_annexe()["recharges_et_cartes"]
        recharges_encaissees = recharges_et_cartes["recharges_encaissees"]

        assert recharges_encaissees["total_en_centimes"] == 1000
        assert set(recharges_encaissees["par_moyen"].keys()) == {"CA"}

    def test_la_reprise_a_sa_ligne_dans_l_annexe(self):
        self._recharge_payee_en_especes()
        self._reprise_de_solde()

        recharges_et_cartes = self._rapport().section_annexe()["recharges_et_cartes"]

        assert recharges_et_cartes["reprises_de_solde"] == {
            "nombre": 1,
            "total_en_centimes": 2350,
        }

    def test_la_reprise_ne_change_pas_l_argent_recu_ni_les_ventes_payees_en_argent(
        self,
    ):
        self._recharge_payee_en_especes()
        reconciliation_sans_la_reprise = self._rapport().section_reconciliation()
        argent_sans_la_reprise = self._rapport().section_reglements()["argent"]

        self._reprise_de_solde()
        reconciliation_avec_la_reprise = self._rapport().section_reconciliation()
        argent_avec_la_reprise = self._rapport().section_reglements()["argent"]

        assert reconciliation_avec_la_reprise == reconciliation_sans_la_reprise
        assert argent_avec_la_reprise == argent_sans_la_reprise
        assert argent_avec_la_reprise["total_en_centimes"] == 1000

    def test_le_chiffre_d_affaires_par_moyen_reste_juste_avec_une_reprise(self):
        self._recharge_payee_en_especes()
        self._reprise_de_solde()

        chiffre_affaires = self._rapport().section_chiffre_affaires()
        somme_des_moyens = 0
        for ligne_du_moyen in chiffre_affaires["par_moyen"].values():
            somme_des_moyens += ligne_du_moyen["total_en_centimes"]

        assert somme_des_moyens == chiffre_affaires["total_ttc_en_centimes"]
        assert "plusieurs_moyens" not in chiffre_affaires["par_moyen"]

    # ------------------------------------------------------------------
    # La présentation / The display
    # ------------------------------------------------------------------

    def test_la_presentation_affiche_la_ligne_reprises_de_solde(self):
        self._reprise_de_solde()
        rapport = json.loads(
            json.dumps(self._rapport().toutes_les_sections(), cls=DjangoJSONEncoder)
        )

        with translation.override("fr"):
            sections = sections_pour_affichage(rapport)

        assert "Reprises de solde" in json.dumps(
            sections, ensure_ascii=False, default=str
        )

    def test_une_ancienne_cloture_sans_la_cle_s_affiche(self):
        self._reprise_de_solde()
        rapport = json.loads(
            json.dumps(self._rapport().toutes_les_sections(), cls=DjangoJSONEncoder)
        )
        del rapport["annexe"]["recharges_et_cartes"]["reprises_de_solde"]

        with translation.override("fr"):
            sections = sections_pour_affichage(rapport)

        assert "Reprises de solde" not in json.dumps(
            sections, ensure_ascii=False, default=str
        )

    # ------------------------------------------------------------------
    # La ventilation de la clôture / The closing entries
    # ------------------------------------------------------------------

    def _comptes_de_la_reprise_ventilee(self):
        with patch("django.utils.timezone.now", return_value=MOMENT_DES_VENTES):
            self._reprise_de_solde()
        cloture = self._cloturer_la_journee()

        comptes_de_toutes_les_ecritures = {}
        for ecriture in ventiler_cloture(cloture):
            comptes_de_toutes_les_ecritures.update(comptes_de_l_ecriture(ecriture))
        return comptes_de_toutes_les_ecritures

    def test_la_ventilation_de_la_reprise_est_equilibree(self):
        comptes = self._comptes_de_la_reprise_ventilee()

        assert comptes["471000"] == (2350, 0)
        assert comptes["419100"] == (0, 2350)

    def test_la_reprise_va_au_471000_meme_si_la_monnaie_a_son_compte(self):
        # Le lieu a mis un compte sur sa monnaie locale : le règlement de la reprise
        # n'a pas de monnaie, il reste donc sur le compte du moyen (471000).
        # / The venue mapped its currency: the takeover still debits 471000.
        MappingMonnaie.objects.create(
            asset_uuid=self.monnaie_locale.uuid,
            compte_de_tresorerie=CompteComptable.objects.get(numero_de_compte="419100"),
        )

        comptes = self._comptes_de_la_reprise_ventilee()

        assert comptes["471000"] == (2350, 0)
        assert comptes["419100"] == (0, 2350)
