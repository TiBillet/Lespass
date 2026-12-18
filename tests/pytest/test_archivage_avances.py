"""
L'archive fiscale LNE exporte les avances reçues sur les additions ouvertes
(CHANTIER 10, §5.7).
/ The LNE fiscal archive exports the advances received on open bills.

LOCALISATION : tests/pytest/test_archivage_avances.py

RÈGLE MÉTIER TESTÉE
Une part payée sur une addition encore ouverte est comptée et marquée par la J du soir
(`Reglement.cloture_de_l_avance`). L'archive de la période l'exporte dans un bloc à
part (`avances.csv` et la clé `avances` de `donnees.json`) : uuid du règlement, date,
vente, montant et J qui l'a comptée. Elle est signée comme les autres fichiers.
Une avance comptée par une J d'une autre période n'est pas dans l'archive.
/ A part paid on an open bill is flagged by the evening J. The archive of the period
exports it in its own block, signed like the other files, with its date, sale, amount
and J. An advance flagged by a J of another period is left out.

D'OÙ VIENNENT LES VALEURS : une addition de 38,00 € (3800), une part de 20,00 € (2000)
payée en espèces le 10 avril 2026 à 22 h (heure de Paris), J du soir à 23 h.

Lancer / Run : make test ARGS="tests/pytest/test_archivage_avances.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import csv  # noqa: E402
import json  # noqa: E402
from datetime import date, datetime, time  # noqa: E402
from decimal import Decimal  # noqa: E402
from unittest.mock import patch  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from django.db import connection  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

import comptabilite.tasks  # noqa: E402
from BaseBillet.models import (  # noqa: E402
    Configuration,
    PaymentMethod,
    Product,
    SaleOrigin,
)
from BaseBillet.models_vente import Vente  # noqa: E402
from BaseBillet.services_vente import (  # noqa: E402
    ajouter_article,
    ajouter_reglement,
    ouvrir_vente,
)
from fabriques_vente import creer_tarif_vendu  # noqa: E402
from laboutik.archivage import (  # noqa: E402
    calculer_hash_fichiers,
    generer_fichiers_archive,
)
from laboutik.models import LaboutikConfiguration, PointDeVente  # noqa: E402

FUSEAU_DE_PARIS = ZoneInfo("Europe/Paris")
TOTAL_DE_L_ADDITION = 3800
PART_DU_PREMIER_SOIR = 2000


def heure_de_paris(annee, mois, jour, heure, minute=0):
    """Un moment en heure de Paris. / A moment in Paris time."""
    return datetime(annee, mois, jour, heure, minute, tzinfo=FUSEAU_DE_PARIS)


def lignes_du_csv(contenu_en_octets):
    """Les lignes d'un CSV de l'archive, en dicts. / An archive CSV's rows as dicts."""
    texte = contenu_en_octets.decode("utf-8-sig")
    return list(csv.DictReader(texte.splitlines(), delimiter=";"))


class TestArchivageAvances(FastTenantTestCase):
    """
    Le bloc des avances de l'archive LNE.
    / The advances block of the LNE archive.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_archivage_avances"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-archivage-avances.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test archivage avances"

    def setUp(self):
        """
        Le lieu de test : singleton de caisse (clé des empreintes), configuration
        de Paris, un point de vente et un repas à 38,00 €.
        / The test venue: register singleton, Paris configuration, a point of sale,
        a meal.
        """
        connection.set_tenant(self.tenant)

        configuration_de_la_caisse = LaboutikConfiguration.get_solo()
        configuration_de_la_caisse.fond_de_caisse = 0
        configuration_de_la_caisse.save()

        configuration = Configuration.get_solo()
        configuration.fuseau_horaire = "Europe/Paris"
        configuration.heure_de_fermeture = time(2, 0)
        configuration.save()

        self.point_de_vente = PointDeVente.objects.create(
            name="Salle archive avances", code_journal="", hidden=True
        )
        self.tarif_du_repas = creer_tarif_vendu(
            nom="Repas de table",
            prix_en_euros="38.00",
            taux_tva="10.00",
            methode_caisse=Product.VENTE,
        )

    def _payer_une_part_et_cloturer_la_j(self):
        """
        Une addition de 38,00 € ouverte à 20 h, une part de 20,00 € en espèces à 22 h,
        la J du soir à 23 h. Rend (la part, la J).
        / A 38.00 bill, a 20.00 cash part at 22:00, the evening J at 23:00.
        """
        with patch(
            "django.utils.timezone.now",
            return_value=heure_de_paris(2026, 4, 10, 20, 0),
        ):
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
        with patch(
            "django.utils.timezone.now",
            return_value=heure_de_paris(2026, 4, 10, 22, 0),
        ):
            part = ajouter_reglement(
                addition, moyen=PaymentMethod.CASH, montant=PART_DU_PREMIER_SOIR
            )
        with patch(
            "django.utils.timezone.now",
            return_value=heure_de_paris(2026, 4, 10, 23, 0),
        ):
            journee = comptabilite.tasks._creer_la_cloture_journaliere()
        return part, journee

    def test_archive_exporte_les_avances_de_la_periode(self):
        """
        La part marquée par la J du 10 avril est dans l'archive du 10 avril : son uuid,
        sa date, sa vente, son montant et la J qui l'a comptée. Sa vente n'est pas
        réglée : elle n'est pas dans `ventes.csv`.
        / The part flagged by the April 10th J is in that day's archive.
        """
        part, journee = self._payer_une_part_et_cloturer_la_j()
        assert journee is not None

        fichiers = generer_fichiers_archive(
            schema=self.tenant.schema_name,
            debut=date(2026, 4, 10),
            fin=date(2026, 4, 10),
        )

        lignes_des_avances = lignes_du_csv(fichiers["avances.csv"])
        assert len(lignes_des_avances) == 1
        avance = lignes_des_avances[0]
        assert avance["uuid"] == str(part.uuid)
        assert avance["vente_uuid"] == str(part.vente_id)
        assert avance["vente_statut"] == Vente.Statut.EN_ATTENTE
        assert avance["moyen"] == PaymentMethod.CASH
        assert avance["montant"] == str(PART_DU_PREMIER_SOIR)
        # Même instant, écrit en UTC dans l'archive.
        # / Same instant, written in UTC in the archive.
        assert datetime.fromisoformat(avance["datetime"]) == heure_de_paris(
            2026, 4, 10, 22, 0
        )
        assert avance["cloture_uuid"] == str(journee.uuid)
        assert avance["cloture_numero_sequentiel"] == str(journee.numero_sequentiel)

        donnees = json.loads(fichiers["donnees.json"].decode("utf-8"))
        assert [ligne["uuid"] for ligne in donnees["avances"]] == [str(part.uuid)]
        meta = json.loads(fichiers["meta.json"].decode("utf-8"))
        assert meta["compteurs"]["avances"] == 1

        assert lignes_du_csv(fichiers["ventes.csv"]) == []

    def test_archive_signe_le_fichier_des_avances(self):
        """
        `avances.csv` est dans `hash.json` : il est couvert par l'intégrité.
        / avances.csv is covered by the integrity hash.
        """
        self._payer_une_part_et_cloturer_la_j()
        fichiers = generer_fichiers_archive(
            schema=self.tenant.schema_name,
            debut=date(2026, 4, 10),
            fin=date(2026, 4, 10),
        )

        hash_json = calculer_hash_fichiers(fichiers, "cle-de-test")

        assert "avances.csv" in hash_json["fichiers"]

    def test_archive_d_une_autre_periode_sans_l_avance(self):
        """
        L'archive du 11 au 12 avril ne contient pas l'avance comptée par la J du 10.
        / The April 11-12 archive does not contain the April 10 J's advance.
        """
        self._payer_une_part_et_cloturer_la_j()

        fichiers = generer_fichiers_archive(
            schema=self.tenant.schema_name,
            debut=date(2026, 4, 11),
            fin=date(2026, 4, 12),
        )

        assert lignes_du_csv(fichiers["avances.csv"]) == []
