"""
tests/pytest/test_commentaire_de_vente.py
Le commentaire d'une vente : un prénom, un numéro de bipper, une consigne.
/ A sale's comment: a first name, a pager number, an instruction.

LOCALISATION : tests/pytest/test_commentaire_de_vente.py

Lancement / Run :
    make test impression

Le caissier l'écrit dans le panier (champ `commentaire` du formulaire). Il reste sur la
vente, et sort sur le bon de préparation.
/ The cashier types it in the cart. It stays on the sale and prints on the ticket.

La carte TiBillet, le complément et la 2e carte sont testés dans
tests/pytest/test_paiement_complementaire.py. La recharge cadeau seule et la consigne
rendue sur une carte le sont dans tests/pytest/test_caisse_ecrit_la_vente.py.
/ TiBillet card, complement, gift top-up and deposit return: tested in those files.
"""

import sys
import uuid

sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import pytest  # noqa: E402

from BaseBillet.models_vente import Vente  # noqa: E402
from laboutik.integrity import calculer_hmac_vente  # noqa: E402
from laboutik.models import (  # noqa: E402
    EnvoiEnPreparation,
    LaboutikConfiguration,
    PointDeVente,
)
from tests.pytest.fabriques_ecran import textes_des_elements  # noqa: E402
from tests.pytest.test_impression_vente_directe import PetitRestaurant  # noqa: E402

pytestmark = pytest.mark.impression


class TestCommentaireDeVente(PetitRestaurant):
    """Du champ du panier jusqu'à la vente et au bon.
    / From the cart field to the sale and the ticket."""

    @classmethod
    def get_test_schema_name(cls):
        return "test_commentaire"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-commentaire.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test commentaire"

    def _payer_une_part(self, caisse, reste_en_centimes, montant_en_centimes, **champs):
        """Une part en espèces, d'un montant libre. / A cash part, of a free amount.

        :param champs: uuid_pv, id_table, uuid_addition, commentaire, articles du panier
        """
        donnees = {
            "uuid_pv": str(self.comptoir.uuid),
            "type_app": "unknown",
            "id_table": "",
            "uuid_addition": "",
            "reste_annonce_centimes": str(reste_en_centimes),
            "cle_idempotence_paiement": str(uuid.uuid4()),
            "facon": "montant",
            "moyen": "espece",
            "montant_centimes": str(montant_en_centimes),
        }
        donnees.update(champs)
        with self.captureOnCommitCallbacks(execute=True):
            reponse = self._ouvrir(caisse).post(
                "/laboutik/partage/payer_une_part/", donnees
            )
        self.assertEqual(reponse.status_code, 200, reponse.content.decode()[:400])
        return reponse

    # ------------------------------------------------------------------ #
    #  La vente directe / The direct sale
    # ------------------------------------------------------------------ #

    def test_le_commentaire_est_sur_la_vente_et_sur_l_envoi(self):
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")

        for moyen in ("espece", "carte_bancaire", "CH", "gift"):
            with self.subTest(moyen=moyen):
                self._payer(
                    caisse, [self.burger], moyen=moyen, commentaire="  bipper 7 "
                )

                envoi = EnvoiEnPreparation.objects.order_by("numero_du_jour").last()
                self.assertEqual(envoi.vente.commentaire, "bipper 7")
                self.assertEqual(envoi.commentaire, "bipper 7")
        self.assertEqual(EnvoiEnPreparation.objects.count(), 4)

    def test_sans_article_a_preparer_le_commentaire_reste_sur_la_vente(self):
        self._payer(
            self._creer_une_caisse("Caisse A"), [self.biere], commentaire="Sophie"
        )

        self.assertEqual(Vente.objects.get().commentaire, "Sophie")
        self.assertFalse(EnvoiEnPreparation.objects.exists())

    def test_un_commentaire_trop_long_est_coupe_et_le_paiement_passe(self):
        self._brancher(self.cuisine, self.plats, self.comptoir)

        reponse = self._payer(
            self._creer_une_caisse("Caisse A"), [self.burger], commentaire="x" * 75
        )

        self.assertEqual(reponse.status_code, 200)
        vente = Vente.objects.get()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(vente.commentaire, "x" * 60)
        self.assertEqual(EnvoiEnPreparation.objects.get().commentaire, "x" * 60)

    def test_la_premiere_part_au_comptoir_pose_le_commentaire_une_fois(self):
        """Le champ est posté aux deux parts. / The field is posted with both parts."""
        self._brancher(self.cuisine, self.plats, self.comptoir)
        caisse = self._creer_une_caisse("Caisse A")
        tarif = self.burger.prices.get()

        self._payer_une_part(
            caisse,
            1400,
            1000,
            commentaire="bipper 7",
            **{f"repid-{self.burger.uuid}--{tarif.uuid}": "1"},
        )
        vente = Vente.objects.get()
        self._payer_une_part(
            caisse, 400, 400, commentaire="bipper 7", uuid_addition=str(vente.uuid)
        )

        vente.refresh_from_db()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(vente.commentaire, "bipper 7")
        self.assertEqual(EnvoiEnPreparation.objects.get().commentaire, "bipper 7")

    def test_le_commentaire_ne_change_pas_l_empreinte(self):
        """Un prénom s'efface plus tard sans casser la chaîne des ventes.
        / A first name can be erased later without breaking the sales chain."""
        self._payer(
            self._creer_une_caisse("Caisse A"), [self.burger], commentaire="Sophie"
        )
        cle = LaboutikConfiguration.get_solo().get_hmac_key()
        vente = Vente.objects.get()
        empreinte = calculer_hmac_vente(vente, cle, vente.previous_hmac)

        Vente.objects.filter(pk=vente.pk).update(commentaire="")

        vente_relue = Vente.objects.get()
        self.assertEqual(
            calculer_hmac_vente(vente_relue, cle, vente_relue.previous_hmac), empreinte
        )
        self.assertEqual(vente_relue.hmac_hash, empreinte)

    # ------------------------------------------------------------------ #
    #  Les tables / Tables
    # ------------------------------------------------------------------ #

    def _commentaires_des_envois(self):
        """Dans l'ordre des numéros de commande. / In order number sequence."""
        envois = EnvoiEnPreparation.objects.order_by("numero_du_jour")
        return list(envois.values_list("commentaire", flat=True))

    def test_deux_envois_de_table_gardent_chacun_leur_commentaire(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")

        self._commander(caisse, [self.burger], commentaire="sans oignons")
        self._commander(caisse, [self.burger], commentaire="bien cuit")

        self.assertEqual(Vente.objects.get().commentaire, "sans oignons\nbien cuit")
        self.assertEqual(
            self._commentaires_des_envois(), ["sans oignons", "bien cuit"]
        )

    def test_un_envoi_sans_commentaire_n_ajoute_pas_de_ligne_vide(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")

        self._commander(caisse, [self.burger])
        self._commander(caisse, [self.burger], commentaire="sans oignons")
        self._commander(caisse, [self.burger], commentaire="   ")

        self.assertEqual(Vente.objects.get().commentaire, "sans oignons")
        self.assertEqual(self._commentaires_des_envois(), ["", "sans oignons", ""])

    def test_le_double_appui_n_ajoute_le_commentaire_qu_une_fois(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        cle_de_l_envoi = str(uuid.uuid4())

        for _appui in range(2):
            self._commander(
                caisse,
                [self.burger],
                commentaire="sans oignons",
                cle_idempotence_envoi=cle_de_l_envoi,
            )

        self.assertEqual(Vente.objects.get().commentaire, "sans oignons")
        self.assertEqual(self._commentaires_des_envois(), ["sans oignons"])

    def test_payer_la_table_ajoute_le_commentaire_du_panier(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger], commentaire="sans oignons")

        self._payer_la_table(caisse, 1400, commentaire="ticket à Sophie")

        vente = Vente.objects.get()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(vente.commentaire, "sans oignons\nticket à Sophie")
        self.assertEqual(self._commentaires_des_envois(), ["sans oignons"])

    def test_une_table_partagee_en_trois_parts_garde_un_seul_commentaire(self):
        """Le champ est posté aux trois parts. / The field is posted with all parts."""
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger], commentaire="sans oignons")

        for reste, montant in ((1400, 500), (900, 500), (400, 400)):
            reponse = self._payer_une_part(
                caisse,
                reste,
                montant,
                uuid_pv=str(self.salle.uuid),
                id_table=str(self.table.uuid),
                commentaire="anniversaire",
            )
            if reste == 1400:
                # Sinon le commentaire partirait avec le prochain envoi de la table.
                # / Or the comment would leave with the table's next send.
                self.assertContains(reponse, "manageReset()")

        vente = Vente.objects.get()
        self.assertEqual(vente.statut, Vente.Statut.REGLEE)
        self.assertEqual(vente.commentaire, "sans oignons\nanniversaire")

    # ------------------------------------------------------------------ #
    #  Le bon et son double / The ticket and its copy
    # ------------------------------------------------------------------ #

    def test_le_bon_et_le_double_portent_le_commentaire_de_leur_envoi(self):
        """Le bon des desserts ne porte pas le « sans oignons » du plat.
        / Each ticket carries its own send's comment only."""
        self._brancher(self.cuisine, self.plats, self.salle)
        PointDeVente.objects.filter(pk=self.salle.pk).update(
            imprimer_le_bon_sur_le_terminal=True
        )
        caisse = self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)

        self._commander(caisse, [self.burger], commentaire="sans oignons")
        self._commander(caisse, [self.burger], commentaire="L'oncle \"Bob\" <3")

        for imprimante in (self.cuisine, self.imprimante_du_comptoir):
            with self.subTest(imprimante=imprimante.name):
                premier, second = self.tickets.de(imprimante)
                self.assertIn("Commentaire : sans oignons", premier)
                self.assertNotIn("Bob", premier)
                self.assertIn("Commentaire : L'oncle \"Bob\" <3", second)
                self.assertNotIn("sans oignons", second)

    def test_reimprimer_garde_le_commentaire_de_chaque_envoi(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger], commentaire="sans oignons")
        self._commander(caisse, [self.burger], commentaire="bien cuit")
        self._payer_la_table(caisse, 2800)
        self.tickets.textes.clear()

        self._reimprimer_le_bon(caisse, Vente.objects.get().uuid)

        premier, second = self.tickets.de(self.cuisine)
        self.assertIn("Commentaire : sans oignons", premier)
        self.assertNotIn("bien cuit", premier)
        self.assertIn("Commentaire : bien cuit", second)

    def test_sans_commentaire_le_bon_n_a_pas_la_ligne(self):
        self._brancher(self.cuisine, self.plats, self.comptoir)

        self._payer(self._creer_une_caisse("Caisse A"), [self.burger])

        (ticket,) = self.tickets.textes
        self.assertNotIn("Commentaire", ticket)

    def test_le_ticket_de_caisse_ne_porte_pas_le_commentaire(self):
        """Un prénom est une donnée personnelle. / A first name is personal data."""
        caisse = self._creer_une_caisse("Caisse A", self.imprimante_du_comptoir)
        self._payer(caisse, [self.burger], commentaire="Sophie")

        with self.captureOnCommitCallbacks(execute=True):
            self._ouvrir(caisse).post(
                "/laboutik/paiement/imprimer_ticket/",
                {"uuid_vente": str(Vente.objects.get().uuid)},
            )

        (ticket,) = self.tickets.de(self.imprimante_du_comptoir)
        self.assertIn("Burger", ticket)
        self.assertNotIn("Sophie", ticket)

    # ------------------------------------------------------------------ #
    #  Les écrans / The screens
    # ------------------------------------------------------------------ #

    def _commentaire_de_l_ecran_de_fin(self, reponse):
        self.assertEqual(reponse.status_code, 200)
        (texte,) = textes_des_elements(
            reponse.content.decode(), "paiement-succes-commentaire"
        )
        return " ".join(texte.split())

    def test_l_ecran_de_fin_affiche_toujours_le_commentaire(self):
        """Même vide, et même quand rien ne part en préparation.
        / Even empty, and even when nothing goes to preparation."""
        caisse = self._creer_une_caisse("Caisse A")
        for moyen in ("espece", "carte_bancaire", "CH", "gift"):
            with self.subTest(moyen=moyen):
                avec = self._payer(
                    caisse, [self.burger], moyen=moyen, commentaire="bipper 7"
                )
                sans = self._payer(caisse, [self.burger], moyen=moyen)
                self.assertEqual(
                    self._commentaire_de_l_ecran_de_fin(avec), "Commentaire : bipper 7"
                )
                self.assertEqual(
                    self._commentaire_de_l_ecran_de_fin(sans), "Commentaire : aucun"
                )

    def test_l_ecran_de_fin_d_un_partage_montre_le_commentaire_de_la_vente(self):
        caisse = self._creer_une_caisse("Caisse A")
        tarif = self.burger.prices.get()

        reponse = self._payer_une_part(
            caisse,
            1400,
            1400,
            commentaire="bipper 7",
            **{f"repid-{self.burger.uuid}--{tarif.uuid}": "1"},
        )

        self.assertEqual(
            self._commentaire_de_l_ecran_de_fin(reponse), "Commentaire : bipper 7"
        )

    def test_le_detail_garde_les_retours_a_la_ligne(self):
        self._brancher(self.cuisine, self.plats, self.salle)
        caisse = self._creer_une_caisse("Caisse A")
        self._commander(caisse, [self.burger], commentaire="sans oignons")
        self._commander(caisse, [self.burger], commentaire="<b>bien</b> cuit")
        self._payer_la_table(caisse, 2800)

        detail = self._ouvrir_le_detail(caisse, Vente.objects.get())

        self.assertIn("sans oignons<br>&lt;b&gt;bien&lt;/b&gt; cuit", detail)

    def test_le_detail_d_une_vente_sans_commentaire_n_a_pas_le_champ(self):
        caisse = self._creer_une_caisse("Caisse A")
        self._payer(caisse, [self.burger])

        detail = self._ouvrir_le_detail(caisse, Vente.objects.get())

        self.assertNotIn("detail-commentaire", detail)

    # ------------------------------------------------------------------ #
    #  Le bouton / The button
    # ------------------------------------------------------------------ #

    def _texte_du_bouton(self, html, testid):
        """Le texte lu par le caissier, sans « edit », le nom de l'icône.
        / The text the cashier reads, without the icon's name."""
        (texte,) = textes_des_elements(html, testid)
        return " ".join(texte.split()).removesuffix(" edit")

    def test_le_panier_a_toujours_le_bouton(self):
        """Avec ou sans imprimante, au comptoir comme sur une table.
        / With or without a printer, at the counter and on a table."""
        http = self._ouvrir(self._creer_une_caisse("Caisse A"))
        au_comptoir = {"uuid_pv": str(self.comptoir.uuid)}
        sur_une_table = {
            "uuid_pv": str(self.salle.uuid),
            "id_table": str(self.table.uuid),
        }
        for parametres in (au_comptoir, sur_une_table):
            with self.subTest(parametres=parametres):
                html = http.get(
                    "/laboutik/caisse/point_de_vente/", parametres
                ).content.decode()
                self.assertEqual(
                    self._texte_du_bouton(html, "bouton-commentaire-panier"),
                    "Commentaire aucun",
                )
                self.assertEqual(html.count('name="commentaire"'), 1)
                self.assertEqual(html.count('data-testid="commentaire-champ"'), 1)

    def test_le_choix_du_paiement_montre_le_commentaire_recu(self):
        """Les deux écrans : vente ordinaire, et client identifié.
        / Both screens: ordinary sale and identified client."""
        http = self._ouvrir(self._creer_une_caisse("Caisse A"))
        tarif = self.burger.prices.get()
        panier = {
            "uuid_pv": str(self.comptoir.uuid),
            "moyens_paiement": "espece",
            "email_adhesion": "sophie@example.org",
            "prenom_adhesion": "Sophie",
            "nom_adhesion": "Martin",
            f"repid-{self.burger.uuid}--{tarif.uuid}": "1",
        }
        for adresse in ("moyens_paiement", "identifier_client"):
            for recu, affiche in (
                ("L'oncle \"Bob\" <3", "Commentaire L'oncle \"Bob\" <3"),
                ("", "Commentaire aucun"),
            ):
                with self.subTest(adresse=adresse, recu=recu):
                    reponse = http.post(
                        f"/laboutik/paiement/{adresse}/", {**panier, "commentaire": recu}
                    )
                    self.assertEqual(reponse.status_code, 200)
                    self.assertEqual(
                        self._texte_du_bouton(
                            reponse.content.decode(), "bouton-commentaire-paiement"
                        ),
                        affiche,
                    )
