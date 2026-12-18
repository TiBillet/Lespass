"""
tests/pytest/test_reglement_couvert_par_une_cloture.py
Garde des règlements couverts par une clôture J (CHANTIER 10, §4.1, §5.5, §5.8).
/ Guard on payments covered by a daily closure (J).

LOCALISATION : tests/pytest/test_reglement_couvert_par_une_cloture.py

RÈGLES MÉTIER TESTÉES
- Un règlement est « couvert » quand il porte le marqueur `cloture_de_l_avance`, OU quand
  sa date est avant la fin de la dernière J du lieu.
- Un règlement couvert ne se modifie pas (`ValueError`) et ne se supprime pas
  (`ProtectedError`), même si sa vente est encore EN_ATTENTE.
- La garde ne regarde PAS le statut de la vente : un règlement d'une vente REGLEE que
  aucune J ne couvre se supprime (les purges le font).
- `annuler_vente` refuse une vente qui a un règlement.
- La remise à zéro détache le marqueur avant de supprimer les clôtures.
/ A covered payment can be neither changed nor deleted. The guard ignores the sale
status. Cancelling a sale with a payment is refused.

Lancer / Run : make test ARGS="tests/pytest/test_reglement_couvert_par_une_cloture.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402

from django.db import connection, transaction  # noqa: E402
from django.db.models import ProtectedError  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from BaseBillet.models import PaymentMethod, Product, SaleOrigin  # noqa: E402
from BaseBillet.models_vente import Reglement, Vente  # noqa: E402
from BaseBillet.services_vente import (  # noqa: E402
    ajouter_article,
    ajouter_reglement,
    annuler_vente,
    ouvrir_vente,
)
from comptabilite.models import ClotureCaisse  # noqa: E402
from fabriques_vente import (  # noqa: E402
    creer_tarif_vendu,
    fabriquer_vente_encaissee,
)
from laboutik.management.commands.remettre_a_zero_les_ventes import (  # noqa: E402
    supprimer_les_ventes_et_la_caisse,
)
from laboutik.models import LaboutikConfiguration  # noqa: E402


class TestReglementCouvertParUneCloture(FastTenantTestCase):
    """
    Les gardes de modification et de suppression d'un règlement couvert par une J.
    / The change and delete guards on a payment covered by a J.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reglement_couvert"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reglement-couvert.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reglement couvert"

    def setUp(self):
        """
        Le lieu de test, son singleton de caisse (clé de l'empreinte) et un jus à 3,50 €.
        / The test venue, its register singleton and a juice at 3.50 €.
        """
        connection.set_tenant(self.tenant)
        LaboutikConfiguration.get_solo().save()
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

    def _vente_en_attente_avec_un_reglement(self):
        """
        Une vente EN_ATTENTE avec un jus et un règlement de 1,00 € en espèces (une part
        payée sur une addition ouverte). Rend (vente, règlement).
        / A pending sale with one juice and a 1.00 € cash payment (a part of an open bill).
        """
        vente = ouvrir_vente(origine=SaleOrigin.LABOUTIK, nature=Vente.Nature.VENTE)
        ajouter_article(
            vente,
            pricesold=self.tarif_du_jus,
            quantite=Decimal("1"),
            prix_unitaire=350,
            taux_tva=Decimal("20"),
        )
        reglement = ajouter_reglement(vente, moyen=PaymentMethod.CASH, montant=100)
        return vente, reglement

    def _vente_reglee_en_especes(self):
        """
        Une vente REGLEE : un jus payé 3,50 € en espèces. Rend (vente, règlement).
        / A SETTLED sale: one juice paid 3.50 € in cash.
        """
        vente = fabriquer_vente_encaissee(
            origine=SaleOrigin.LABOUTIK,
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
        return vente, vente.reglements.get()

    def _creer_une_j_qui_finit_a(self, moment_de_fin):
        """
        Une clôture journalière qui finit à `moment_de_fin`. Le numéro suit le dernier.
        / A daily closure ending at `moment_de_fin`.
        """
        dernier_numero = 0
        derniere_cloture = ClotureCaisse.objects.order_by("-numero_sequentiel").first()
        if derniere_cloture is not None:
            dernier_numero = derniere_cloture.numero_sequentiel
        return ClotureCaisse.objects.create(
            niveau=ClotureCaisse.NIVEAU_JOURNALIER,
            numero_sequentiel=dernier_numero + 1,
            datetime_debut=moment_de_fin - timedelta(hours=12),
            datetime_fin=moment_de_fin,
        )

    # ------------------------------------------------------------------
    # Les tests
    # / The tests
    # ------------------------------------------------------------------

    def test_modifier_un_reglement_couvert_par_une_j_est_refuse(self):
        """
        Une J finit après la date du règlement : le règlement ne se modifie plus, même
        si sa vente est EN_ATTENTE.
        / A J ends after the payment date: the payment can no longer be changed.
        """
        _vente, reglement = self._vente_en_attente_avec_un_reglement()
        self._creer_une_j_qui_finit_a(timezone.now() + timedelta(hours=1))

        reglement.montant = 200
        with self.assertRaises(ValueError):
            reglement.save()

        self.assertEqual(Reglement.objects.get(pk=reglement.pk).montant, 100)

    def test_supprimer_un_reglement_couvert_par_une_j_est_refuse(self):
        """
        Une J finit après la date du règlement : le règlement ne se supprime plus.
        / A J ends after the payment date: the payment can no longer be deleted.
        """
        _vente, reglement = self._vente_en_attente_avec_un_reglement()
        self._creer_une_j_qui_finit_a(timezone.now() + timedelta(hours=1))

        # `atomic()` : la suppression refusée casse la transaction du test ; le point de
        # sauvegarde permet de relire la base juste après.
        # / atomic(): the refused delete breaks the test transaction; the savepoint
        # lets us read the database right after.
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                reglement.delete()

        self.assertTrue(Reglement.objects.filter(pk=reglement.pk).exists())

    def test_supprimer_un_reglement_marque_est_refuse(self):
        """
        Un règlement marqué par une J ne se supprime pas, même si sa date est APRÈS la
        fin de cette J (cas du règlement commité après le calcul de la J).
        / A payment flagged by a J cannot be deleted, even dated after the J end.
        """
        _vente, reglement = self._vente_en_attente_avec_un_reglement()
        j_de_l_avance = self._creer_une_j_qui_finit_a(timezone.now() - timedelta(hours=1))
        # `.update()` ne passe pas par `save()` : c'est comme ça que la clôture marque.
        # / .update() skips save(): that is how the closure flags.
        Reglement.objects.filter(pk=reglement.pk).update(
            cloture_de_l_avance=j_de_l_avance
        )

        reglement_relu = Reglement.objects.get(pk=reglement.pk)
        with self.assertRaises(ProtectedError):
            reglement_relu.delete()

    def test_supprimer_un_reglement_avant_toute_j_est_permis(self):
        """
        Aucune J dans le lieu : le règlement d'une vente EN_ATTENTE se supprime.
        / No J in the venue: the payment of a pending sale can be deleted.
        """
        _vente, reglement = self._vente_en_attente_avec_un_reglement()

        reglement.delete()

        self.assertFalse(Reglement.objects.filter(pk=reglement.pk).exists())

    def test_supprimer_un_reglement_d_une_vente_reglee_non_couverte_est_permis(self):
        """
        La garde ne regarde PAS le statut de la vente : le règlement d'une vente REGLEE
        qu'aucune J ne couvre (J finie avant lui) se supprime, comme le font les purges.
        / The guard ignores the sale status: a SETTLED sale's uncovered payment is deletable.
        """
        vente, reglement = self._vente_reglee_en_especes()
        self._creer_une_j_qui_finit_a(timezone.now() - timedelta(hours=1))
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)

        reglement.delete()

        self.assertFalse(Reglement.objects.filter(pk=reglement.pk).exists())

    def test_annuler_une_vente_qui_a_un_reglement_est_refuse(self):
        """
        Une vente qui a un règlement ne s'annule pas : sa part comptée en avance ne
        ressortirait jamais des rapports.
        / A sale with a payment cannot be cancelled.
        """
        vente, _reglement = self._vente_en_attente_avec_un_reglement()

        with self.assertRaises(ValueError):
            annuler_vente(vente)

        self.assertEqual(
            Vente.objects.get(pk=vente.pk).statut, Vente.Statut.EN_ATTENTE
        )

    def test_remettre_a_zero_passe_avec_un_reglement_marque(self):
        """
        La remise à zéro supprime les clôtures puis les règlements : elle détache d'abord
        le marqueur (PROTECT), sinon la suppression de la J lève `ProtectedError`.
        / The reset detaches the flag before deleting the closures.
        """
        _vente, reglement = self._vente_en_attente_avec_un_reglement()
        j_de_l_avance = self._creer_une_j_qui_finit_a(timezone.now() + timedelta(hours=1))
        Reglement.objects.filter(pk=reglement.pk).update(
            cloture_de_l_avance=j_de_l_avance
        )

        supprimer_les_ventes_et_la_caisse(self.tenant)

        self.assertEqual(ClotureCaisse.objects.count(), 0)
        self.assertEqual(Reglement.objects.count(), 0)
