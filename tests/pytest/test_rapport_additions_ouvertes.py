"""
tests/pytest/test_rapport_additions_ouvertes.py
La section « additions ouvertes » du rapport des ventes, le libellé « dont offert en
partie » et la lecture d'un ancien Z (CHANTIER 10, §5.1, D5, D10).
/ The "open bills" section of the sales report, the "of which partly offered" label,
and reading an old Z.

LOCALISATION : tests/pytest/test_rapport_additions_ouvertes.py

RÈGLES MÉTIER TESTÉES
- Une addition ouverte est une vente de la caisse, EN_ATTENTE, avec une table OU un
  règlement. Le rapport donne leur nombre, le reste à encaisser et le déjà reçu.
- Un panier en ligne abandonné n'est jamais une addition ; une vente en pause est comptée
  à part.
- Une addition créée après la fin de la période n'y est pas.
- La section est dans une J (mode service) et dans le rapport X, jamais dans H / M / A.
- Un Z enregistré avant le chantier (sans les nouvelles clés) s'affiche et s'imprime.
- Un article offert en partie est signalé « dont offert en partie » (D10).
/ Open bills are listed and counted; abandoned carts excluded; paused sales apart; not in
calendar mode; old Z still readable; partly offered items flagged.

Lancer / Run : make test ARGS="tests/pytest/test_rapport_additions_ouvertes.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import time, timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402

from django.db import connection  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from BaseBillet.models import (  # noqa: E402
    Configuration,
    LigneArticle,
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
from comptabilite.models import ClotureCaisse  # noqa: E402
from comptabilite.presentation import (  # noqa: E402
    SIGNE_MOINS,
    euros_a_la_francaise,
    phrase_de_reconciliation,
    sections_pour_affichage,
)
from comptabilite.rapport import (  # noqa: E402
    MODE_CALENDAIRE,
    MODE_SERVICE,
    RapportDesVentes,
)
from fabriques_vente import (  # noqa: E402
    creer_tarif_vendu,
    fabriquer_vente_encaissee,
)
from laboutik.models import LaboutikConfiguration, PointDeVente, Table  # noqa: E402
from laboutik.printing.formatters import (  # noqa: E402
    formatter_ticket_cloture,
    formatter_ticket_x,
)

TOTAL_DE_L_ADDITION = 3800
PART_PAYEE = 2000


class TestRapportAdditionsOuvertes(FastTenantTestCase):
    """
    Les additions ouvertes dans le rapport des ventes.
    / Open bills in the sales report.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_rapport_add_ouvertes"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-rapport-add-ouvertes.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test rapport additions ouvertes"

    def setUp(self):
        """
        Le lieu de test : singleton de caisse, fuseau, point de vente, un repas à
        38,00 € et un jus à 3,50 €.
        / The test venue.
        """
        connection.set_tenant(self.tenant)
        LaboutikConfiguration.get_solo().save()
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

    def _ouvrir_une_addition_de_38_euros(self, origine=SaleOrigin.LABOUTIK, table=None):
        """
        Une vente EN_ATTENTE avec un repas à 38,00 €, sans règlement.
        / A pending sale with one 38.00 € meal, no payment.
        """
        addition = ouvrir_vente(
            origine=origine,
            nature=Vente.Nature.VENTE,
            point_de_vente=self.point_de_vente,
        )
        if table is not None:
            Vente.objects.filter(pk=addition.pk).update(table=table)
        ajouter_article(
            addition,
            pricesold=self.tarif_du_repas,
            quantite=Decimal("1"),
            prix_unitaire=TOTAL_DE_L_ADDITION,
            taux_tva=Decimal("10"),
        )
        return addition

    def _rapport_du_service(self, mode=MODE_SERVICE, fin=None):
        """
        Le rapport de l'heure passée à l'heure qui vient (ou jusqu'à `fin`).
        / The report from an hour ago to an hour ahead (or up to `fin`).
        """
        if fin is None:
            fin = timezone.now() + timedelta(hours=1)
        return RapportDesVentes(timezone.now() - timedelta(hours=2), fin, mode=mode)

    # ------------------------------------------------------------------
    # La section
    # / The section
    # ------------------------------------------------------------------

    def test_additions_ouvertes_liste_table_et_partage_du_comptoir(self):
        """
        Deux additions ouvertes : celle d'une table (rien payé) et un partage du
        comptoir (20,00 € payés sur 38,00 €). Une vente en pause (ni table ni règlement)
        n'est pas une addition : elle est comptée à part.
        / A table bill and a counter split bill are listed; a paused sale is counted
        apart.
        """
        table = Table.objects.create(name="Table additions ouvertes 1")
        addition_de_la_table = self._ouvrir_une_addition_de_38_euros(table=table)
        addition_du_comptoir = self._ouvrir_une_addition_de_38_euros()
        ajouter_reglement(
            addition_du_comptoir, moyen=PaymentMethod.CASH, montant=PART_PAYEE
        )
        # Une vente en pause : sans table ni règlement.
        # / A paused sale: no table, no payment.
        self._ouvrir_une_addition_de_38_euros()

        section = self._rapport_du_service().section_additions_ouvertes()

        assert section["nombre"] == 2
        assert section["total_en_centimes"] == TOTAL_DE_L_ADDITION * 2
        assert section["deja_recu_en_centimes"] == PART_PAYEE
        assert section["reste_en_centimes"] == TOTAL_DE_L_ADDITION * 2 - PART_PAYEE
        assert section["ventes_en_pause"] == 1
        additions_par_vente = {
            addition["vente"]: addition for addition in section["additions"]
        }
        assert additions_par_vente[str(addition_de_la_table.uuid)] == {
            "vente": str(addition_de_la_table.uuid),
            "table": "Table additions ouvertes 1",
            "total_en_centimes": TOTAL_DE_L_ADDITION,
            "reste_en_centimes": TOTAL_DE_L_ADDITION,
            "deja_recu_en_centimes": 0,
        }
        assert additions_par_vente[str(addition_du_comptoir.uuid)] == {
            "vente": str(addition_du_comptoir.uuid),
            "table": "",
            "total_en_centimes": TOTAL_DE_L_ADDITION,
            "reste_en_centimes": TOTAL_DE_L_ADDITION - PART_PAYEE,
            "deja_recu_en_centimes": PART_PAYEE,
        }

    def test_panier_en_ligne_abandonne_absent(self):
        """
        Un panier en ligne (origine LESPASS) EN_ATTENTE avec des lignes n'est pas une
        addition.
        / An abandoned online cart is not a bill.
        """
        panier_en_ligne = self._ouvrir_une_addition_de_38_euros(
            origine=SaleOrigin.LESPASS
        )
        # Un règlement posé sur le panier le ferait ressembler à une addition : seule
        # l'origine le met à l'écart.
        # / A payment on the cart would make it look like a bill: only its origin
        # excludes it.
        ajouter_reglement(panier_en_ligne, moyen=PaymentMethod.CASH, montant=PART_PAYEE)

        section = self._rapport_du_service().section_additions_ouvertes()

        assert section["nombre"] == 0
        assert section["additions"] == []

    def test_vente_creee_apres_la_fin_absente(self):
        """
        Une addition créée après la fin de la période n'est pas dans cette période (une
        J du filet est calculée après sa fin).
        / A bill created after the period's end is not in it.
        """
        table = Table.objects.create(name="Table additions ouvertes 2")
        self._ouvrir_une_addition_de_38_euros(table=table)

        rapport_d_avant = self._rapport_du_service(
            fin=timezone.now() - timedelta(hours=1)
        )

        assert rapport_d_avant.section_additions_ouvertes()["nombre"] == 0

    def test_absente_des_h_m_a(self):
        """
        La section est dans une J (mode service) et dans le rapport X ; jamais dans un
        rapport en mode calendaire (H / M / A).
        / In a J and in the X report; never in calendar mode.
        """
        table = Table.objects.create(name="Table additions ouvertes 3")
        self._ouvrir_une_addition_de_38_euros(table=table)

        sections_du_service = self._rapport_du_service(
            MODE_SERVICE
        ).toutes_les_sections()
        sections_calendaires = self._rapport_du_service(
            MODE_CALENDAIRE
        ).toutes_les_sections()
        rapport_x = self._rapport_du_service(MODE_SERVICE).rapport_x()

        assert sections_du_service["additions_ouvertes"]["nombre"] == 1
        assert "additions_ouvertes" not in sections_calendaires
        assert rapport_x["additions_ouvertes"]["nombre"] == 1

    # ------------------------------------------------------------------
    # La règle « à l'instant de la fin »
    # / The "at the end instant" rule
    # ------------------------------------------------------------------

    def _reculer_l_addition(self, addition, heures):
        """
        Recule de `heures` la création de la vente, de ses articles et de ses
        règlements (les dates sont posées à l'écriture, `auto_now_add`).
        / Moves the sale, its items and payments back in time.
        """
        date_reculee = timezone.now() - timedelta(hours=heures)
        Vente.objects.filter(pk=addition.pk).update(datetime_creation=date_reculee)
        LigneArticle.objects.filter(vente=addition).update(datetime=date_reculee)
        Reglement.objects.filter(vente=addition).update(datetime=date_reculee)

    def test_addition_soldee_avant_la_fin_absente(self):
        """
        Une addition de table soldée avant la fin de la période n'est plus ouverte.
        / A bill settled before the end of the period is no longer open.
        """
        table = Table.objects.create(name="Table soldee avant la fin")
        addition = self._ouvrir_une_addition_de_38_euros(table=table)
        ajouter_reglement(
            addition, moyen=PaymentMethod.CASH, montant=TOTAL_DE_L_ADDITION
        )
        encaisser_vente(addition)

        section = self._rapport_du_service().section_additions_ouvertes()

        assert section["nombre"] == 0

    def test_addition_soldee_apres_la_fin_encore_ouverte_a_la_fin(self):
        """
        Une J du filet est calculée après sa fin : une addition soldée depuis est
        encore ouverte à la fin de la période. Son règlement daté après la fin n'est
        pas dans le déjà reçu.
        / An addition settled after the period's end is still open at that end; a
        payment dated after the end is not in "already received".
        """
        table = Table.objects.create(name="Table soldee apres la fin")
        addition = self._ouvrir_une_addition_de_38_euros(table=table)
        ajouter_reglement(addition, moyen=PaymentMethod.CASH, montant=PART_PAYEE)
        self._reculer_l_addition(addition, heures=3)
        ajouter_reglement(
            addition, moyen=PaymentMethod.CASH, montant=TOTAL_DE_L_ADDITION - PART_PAYEE
        )
        encaisser_vente(addition)

        fin_de_la_periode = timezone.now() - timedelta(hours=1)
        section = self._rapport_du_service(
            fin=fin_de_la_periode
        ).section_additions_ouvertes()

        assert section["nombre"] == 1
        assert section["total_en_centimes"] == TOTAL_DE_L_ADDITION
        assert section["deja_recu_en_centimes"] == PART_PAYEE
        assert section["reste_en_centimes"] == TOTAL_DE_L_ADDITION - PART_PAYEE

    def test_addition_annulee_absente(self):
        """
        Une addition annulée n'est pas ouverte.
        / A cancelled bill is not open.
        """
        table = Table.objects.create(name="Table annulee")
        addition = self._ouvrir_une_addition_de_38_euros(table=table)
        Vente.objects.filter(pk=addition.pk).update(statut=Vente.Statut.ANNULEE)

        section = self._rapport_du_service().section_additions_ouvertes()

        assert section["nombre"] == 0

    # ------------------------------------------------------------------
    # « Reçu les jours précédents » (R3, stocké négatif) dans les lecteurs
    # / "Received on previous days" (R3, stored negative) in the readers
    # ------------------------------------------------------------------

    def _reconciliation_avec_r3(self):
        """
        Une réconciliation où 20,00 € ont été reçus les jours précédents : argent reçu
        18,00 € = ventes 38,00 € − 20,00 € (R3 stocké -2000).
        / A reconciliation with 20.00 € received on previous days (R3 stored as -2000).
        """
        return {
            "argent_recu_en_centimes": 1800,
            "ventes_payees_en_argent_en_centimes": 3800,
            "recharges_en_centimes": 0,
            "recharges_remboursees_en_centimes": 0,
            "remboursements_en_centimes": 0,
            "cartes_videes_en_centimes": 0,
            "ecarts_d_encaissement_en_centimes": 0,
            "recu_sur_additions_ouvertes_en_centimes": 0,
            "recu_les_jours_precedents_en_centimes": -2000,
        }

    def test_phrase_et_tableau_ecrivent_r3_en_positif_apres_moins(self):
        """
        R3 est stocké négatif (-2000). La phrase écrit « − reçu les jours précédents
        20,00 € » (montant positif), le tableau une cellule de +20,00 : jamais
        « − −20,00 € », jamais un second retranchement.
        / R3 is stored negative: the sentence writes "− ... 20.00 €", the table cell is
        positive.
        """
        reconciliation = self._reconciliation_avec_r3()

        phrase = phrase_de_reconciliation(reconciliation)
        section = sections_pour_affichage({"reconciliation": reconciliation})[0]
        lignes_par_libelle = {
            ligne[0]["texte"]: ligne[1] for ligne in section["tableaux"][0]["lignes"]
        }

        assert phrase.endswith(
            f"{SIGNE_MOINS} reçu les jours précédents {euros_a_la_francaise(2000)}"
        )
        assert f"{SIGNE_MOINS} {SIGNE_MOINS}" not in phrase, (
            "le montant ne doit pas être écrit deux fois en négatif"
        )
        cellule_de_r3 = lignes_par_libelle["Reçu les jours précédents"]
        assert cellule_de_r3["valeur"] == Decimal("20")
        assert cellule_de_r3["texte"] == euros_a_la_francaise(2000)

    def test_ticket_z_imprime_r3_signe_et_le_bloc_des_additions_ouvertes(self):
        """
        Le ticket Z imprime « Reçu jours précédents » signé (-20.00) et, avec une
        addition ouverte (38,00 € dont 20,00 € reçus), le bloc des additions ouvertes :
        nombre, total, déjà reçu, reste dû.
        / The Z ticket prints the signed R3 line and the open-bills block.
        """
        table = Table.objects.create(name="Table ticket z")
        addition = self._ouvrir_une_addition_de_38_euros(table=table)
        ajouter_reglement(addition, moyen=PaymentMethod.CASH, montant=PART_PAYEE)
        rapport = self._rapport_du_service().toutes_les_sections()
        rapport["reconciliation"].update(self._reconciliation_avec_r3())
        cloture = ClotureCaisse.objects.create(
            niveau=ClotureCaisse.NIVEAU_JOURNALIER,
            numero_sequentiel=1,
            datetime_debut=timezone.now() - timedelta(hours=2),
            datetime_fin=timezone.now(),
            rapport_json=rapport,
        )

        pied_du_ticket = formatter_ticket_cloture(cloture)["footer"]

        assert "Reçu jours précédents: -20.00" in pied_du_ticket
        assert "Additions ouvertes: 1" in pied_du_ticket
        assert "Total additions: 38.00 EUR" in pied_du_ticket
        assert "Déjà reçu: 20.00 EUR" in pied_du_ticket
        assert "Reste dû: 18.00 EUR" in pied_du_ticket

    # ------------------------------------------------------------------
    # Les lecteurs
    # / The readers
    # ------------------------------------------------------------------

    def test_presentation_et_tickets_affichent_les_additions_ouvertes(self):
        """
        Avec une part payée sur une addition ouverte : la section et les deux lignes de
        réconciliation sont à l'écran, et le ticket X imprime les additions ouvertes.
        / The section and the two reconciliation rows are shown; the X ticket prints
        the open bills.
        """
        table = Table.objects.create(name="Table additions ouvertes 4")
        addition = self._ouvrir_une_addition_de_38_euros(table=table)
        ajouter_reglement(addition, moyen=PaymentMethod.CASH, montant=PART_PAYEE)

        rapport_x = self._rapport_du_service().rapport_x()
        sections = {
            section["cle"]: section for section in sections_pour_affichage(rapport_x)
        }

        assert "additions_ouvertes" in sections
        libelles_de_la_reconciliation = [
            ligne[0]["texte"]
            for ligne in sections["reconciliation"]["tableaux"][0]["lignes"]
        ]
        assert "Reçu sur des additions ouvertes" in libelles_de_la_reconciliation
        assert "20,00" in sections["reconciliation"]["phrase"]
        assert "reçu sur des additions ouvertes" in sections["reconciliation"]["phrase"]

        ticket_x = formatter_ticket_x(rapport_x, timezone.now())
        assert "Additions ouvertes: 1" in ticket_x["footer"]

    def test_ancien_z_sans_nouvelles_cles_s_affiche(self):
        """
        Un Z enregistré avant le chantier n'a ni la section, ni les deux termes de la
        réconciliation, ni « dont offert en partie » : la présentation et le ticket Z
        les lisent avec une valeur par défaut, sans erreur.
        / An old Z has none of the new keys: display and Z ticket read defaults.
        """
        fabriquer_vente_encaissee(
            origine=SaleOrigin.LABOUTIK,
            articles=[
                {
                    "pricesold": self.tarif_du_jus,
                    "quantite": Decimal("1"),
                    "prix_unitaire": 350,
                    "taux_tva": Decimal("20"),
                    "offert_en_totalite": True,
                }
            ],
        )
        rapport = self._rapport_du_service().toutes_les_sections()
        del rapport["additions_ouvertes"]
        del rapport["reconciliation"]["recu_sur_additions_ouvertes_en_centimes"]
        del rapport["reconciliation"]["recu_les_jours_precedents_en_centimes"]
        del rapport["reconciliation"]["detail_des_avances"]
        del rapport["offerts"]["dont_offert_en_partie"]

        sections = sections_pour_affichage(rapport)
        cles = [section["cle"] for section in sections]
        cloture = ClotureCaisse.objects.create(
            niveau=ClotureCaisse.NIVEAU_JOURNALIER,
            numero_sequentiel=1,
            datetime_debut=timezone.now() - timedelta(hours=2),
            datetime_fin=timezone.now(),
            rapport_json=rapport,
        )
        ticket = formatter_ticket_cloture(cloture)

        assert "reconciliation" in cles
        assert "offerts" in cles
        assert "additions_ouvertes" not in cles
        assert ticket["header"]["title"]
        assert not any("Additions ouvertes" in ligne for ligne in ticket["footer"])

    def test_offerts_affiche_dont_offert_en_partie(self):
        """
        Un jus à 3,50 € dont 1,50 € offerts (offert en partie) : la section des offerts
        donne le « dont offert en partie » (quantité de l'article entier, valeur
        réellement offerte), la présentation et le ticket l'écrivent.
        / A partly offered item is flagged: whole-item quantity, value really offered.
        """
        fabriquer_vente_encaissee(
            origine=SaleOrigin.LABOUTIK,
            articles=[
                {
                    "pricesold": self.tarif_du_jus,
                    "quantite": Decimal("1"),
                    "prix_unitaire": 350,
                    "taux_tva": Decimal("20"),
                    "part_offerte": 150,
                    "source_offert": LigneArticle.SourceOffert.OFFRIR,
                }
            ],
            reglements=[
                {"moyen": PaymentMethod.CASH, "montant": 200},
                {"moyen": PaymentMethod.FREE, "montant": 150},
            ],
        )
        # Un jus offert en entier : dans les offerts, mais pas « en partie ».
        # / A fully offered juice: in the gifts, but not "partly".
        fabriquer_vente_encaissee(
            origine=SaleOrigin.LABOUTIK,
            articles=[
                {
                    "pricesold": self.tarif_du_jus,
                    "quantite": Decimal("1"),
                    "prix_unitaire": 350,
                    "taux_tva": Decimal("20"),
                    "offert_en_totalite": True,
                }
            ],
        )

        rapport = self._rapport_du_service().toutes_les_sections()
        offerts = rapport["offerts"]

        assert Decimal(offerts["quantite"]) == 2
        assert Decimal(offerts["dont_offert_en_partie"]["quantite"]) == 1
        assert offerts["dont_offert_en_partie"]["valeur_catalogue_en_centimes"] == 150

        sections = {
            section["cle"]: section for section in sections_pour_affichage(rapport)
        }
        libelles = [
            ligne[0]["texte"] for ligne in sections["offerts"]["tableaux"][0]["lignes"]
        ]
        assert "Dont offert en partie" in libelles

        cloture = ClotureCaisse.objects.create(
            niveau=ClotureCaisse.NIVEAU_JOURNALIER,
            numero_sequentiel=1,
            datetime_debut=timezone.now() - timedelta(hours=2),
            datetime_fin=timezone.now(),
            rapport_json=rapport,
        )
        ticket = formatter_ticket_cloture(cloture)
        assert "dont offert en partie: 1 art." in ticket["footer"]
