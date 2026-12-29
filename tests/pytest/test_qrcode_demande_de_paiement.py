"""
tests/pytest/test_qrcode_demande_de_paiement.py

Payer une demande de paiement de l'API v2 par son lien de paiement QR.
/ Paying an API v2 payment request through its QR payment link.

LOCALISATION : tests/pytest/test_qrcode_demande_de_paiement.py

LE PARCOURS
1. Un outil extérieur crée une demande de paiement (`DemandeDePaiement`) par l'API v2.
   Lespass crée en même temps sa ligne de paiement QR : une `LigneArticle` CREATED,
   d'origine `QRCODE_MA`, avec LE MÊME uuid que la demande.
2. Le lien de la demande est celui de cette ligne :
   `/qrcodescanpay/<uuid hex>/process_qrcode/`. Le client l'ouvre, se connecte, voit
   son solde (`process_qrcode`) et confirme (`valid_payment`).
3. Le paiement suit le parcours QR existant : débit sur l'ancien Fedow, puis une seule
   transaction de base qui écrit la vente (`_ecrire_la_vente_payee`).
/ A request creates its QR line (same uuid); its link is that line's QR link; the
payment follows the existing QR flow.

RÈGLES MÉTIER TESTÉES / BUSINESS RULES TESTED
- Seul le compte dont l'e-mail est celui de la demande peut payer (comparaison sans
  la casse). Un autre compte voit une page d'erreur qui ne montre pas l'adresse de la
  demande, et rien n'est débité.
- Le paiement passe la demande en `PaymentComplete` et lui rattache le payeur, DANS LA
  MÊME transaction que la vente : si la vente n'est pas écrite, la demande reste à payer.
- Une demande payée ne se paie pas deux fois (message existant du parcours QR).
- Un QR code ordinaire (sans demande) reste payable par n'importe quel compte.
/ Only the request's account may pay; paying sets PaymentComplete in the sale's
transaction; no double payment; a plain QR code is unchanged.

CODE PARCOURU / CODE EXERCISED
- BaseBillet/services_vente.py — `creer_la_ligne_de_paiement_qrcode` (la ligne QR,
  partagée avec `generate_qrcode` et l'API v2) ;
- BaseBillet/views.py — QrCodeScanPay.process_qrcode, valid_payment,
  _ecrire_la_vente_payee.

SIMULATIONS / FAKES
Comme tests/pytest/test_qrcode_ecrit_la_vente.py :
- l'ancien Fedow est simulé (`fedow_connect.fedow_api.FedowAPI`, importé par la vue DANS
  ses méthodes) ; tout envoi HTTP réel (`_post`, `_get`) fait échouer le test ;
- Celery est simulé (`taches_celery_enregistrees`) : rien ne part au worker ;
- le singleton `LaboutikConfiguration` est créé à la main (tests/PIEGES.md 9.86) : il
  porte la clé de l'empreinte des ventes.
Schéma dédié (`FastTenantTestCase`), annulé à la fin de chaque test : rien à nettoyer.

Lancer / Run : make test ARGS="tests/pytest/test_qrcode_demande_de_paiement.py"
"""

import uuid
from decimal import Decimal
from unittest import mock

from django.db import connection
from django.utils import translation
from django_tenants.test.cases import FastTenantTestCase
from django_tenants.test.client import TenantClient

from AuthBillet.models import TibilletUser, Wallet
from BaseBillet.models import DemandeDePaiement, LigneArticle, SaleOrigin
from BaseBillet.models_vente import Vente
from BaseBillet.services_vente import creer_la_ligne_de_paiement_qrcode
from fabriques_panier import taches_celery_enregistrees
from fabriques_vente import verifier_egalites

# Le montant de la demande : 12,50 €, en euros (la demande) et en centimes (la ligne).
# / The request amount: 12.50 €, in euros (request) and cents (line).
MONTANT_DE_LA_DEMANDE = Decimal("12.50")
MONTANT_DE_LA_DEMANDE_EN_CENTIMES = 1250

REFERENCE_DE_LA_DEMANDE = "FACT-QR-0001"

URL_DE_LA_GENERATION_DU_QRCODE = "/qrcodescanpay/generate_qrcode/"
URL_DE_LA_CONFIRMATION_DU_PAIEMENT = "/qrcodescanpay/valid_payment/"

# Les messages de la vue. Le texte source (msgid) est traduit dans la langue de la
# réponse par `_message_traduit_comme_la_reponse`.
# / The view's messages, translated into the response language by the test.
MESSAGE_AUTRE_COMPTE = "Cette demande de paiement est adressée à un autre compte."
MESSAGE_DEJA_TRAITE = "This payment has already been processed"


def _chemin_du_lien_de_paiement(uuid_de_la_ligne):
    """Le lien de paiement QR (celui de la demande). / The QR payment link."""
    return f"/qrcodescanpay/{uuid_de_la_ligne.hex}/process_qrcode/"


def _transaction_de_l_ancien_fedow(uuid_de_la_monnaie, montant_en_centimes):
    """
    Une transaction telle que la rend le client de l'ancien Fedow après un débit.
    Copiée de tests/pytest/test_qrcode_ecrit_la_vente.py.
    / A transaction as returned by the old Fedow client after a debit.
    """
    return {
        "uuid": uuid.uuid4(),
        "asset": uuid_de_la_monnaie,
        "amount": montant_en_centimes,
    }


def _fiches_des_monnaies(categories_par_monnaie):
    """
    Le faux `asset.retrieve` : rend la fiche de la monnaie demandée (sa catégorie).
    Copié de tests/pytest/test_qrcode_ecrit_la_vente.py.
    / The fake `asset.retrieve`: returns the requested currency's record.
    """
    categories_par_uuid_texte = {}
    for uuid_de_la_monnaie, categorie in categories_par_monnaie.items():
        categories_par_uuid_texte[str(uuid_de_la_monnaie)] = categorie

    def fiche_de_la_monnaie(uuid_texte):
        return {"category": categories_par_uuid_texte[uuid_texte]}

    return fiche_de_la_monnaie


class TestPayerUneDemandeDePaiementParLeLienQrCode(FastTenantTestCase):
    """
    Le paiement d'une demande par son lien QR, dans un schéma dédié (rollback à la fin
    de chaque test).
    / Paying a request through its QR link, in a dedicated schema.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_qrcode_demande_paiement"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-qrcode-demande-paiement.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test QR code demande de paiement"

    def setUp(self):
        """
        Le lieu du test, le singleton de la caisse, Celery simulé, aucun envoi réseau
        réel vers l'ancien Fedow. Puis un client, et une demande de 12,50 € à son
        e-mail, avec sa ligne de paiement QR de même uuid.
        / Test venue, register singleton, faked Celery, no real network. Then a
        customer and a 12.50 € request to their e-mail, with its QR line.
        """
        from laboutik.models import LaboutikConfiguration

        # Le rollback du test précédent a rendu le `search_path` au public.
        # / The previous test's rollback returned the search_path to public.
        connection.set_tenant(self.tenant)

        # Le singleton de la caisse doit exister en base (PIEGES 9.86) : il porte la
        # clé de l'empreinte des ventes.
        # / The register singleton must exist in the database: it holds the HMAC key.
        LaboutikConfiguration.get_solo().save()

        # Toutes les tâches Celery sont interceptées : rien ne part au worker.
        # / Every Celery task is intercepted: nothing is sent to the worker.
        self.taches_demandees = self.enterContext(taches_celery_enregistrees())

        # Aucun envoi HTTP réel vers l'ancien Fedow : le test échoue s'il y en a un.
        # / No real HTTP call to the old Fedow: the test fails if one happens.
        envoi_reseau_interdit = AssertionError(
            "Appel réseau réel vers l'ancien Fedow interdit dans un test pytest."
        )
        self.enterContext(
            mock.patch("fedow_connect.fedow_api._post", side_effect=envoi_reseau_interdit)
        )
        self.enterContext(
            mock.patch("fedow_connect.fedow_api._get", side_effect=envoi_reseau_interdit)
        )

        self.client_de_la_demande = self._creer_utilisateur("client-demande")
        self.demande = DemandeDePaiement.objects.create(
            reference=REFERENCE_DE_LA_DEMANDE,
            montant=MONTANT_DE_LA_DEMANDE,
            email=self.client_de_la_demande.email,
            libelle="Votre commande chez TEST Enterprise",
        )
        # La ligne de paiement QR de la demande, comme la crée l'API v2 : même uuid.
        # / The request's QR payment line, as the API v2 creates it: same uuid.
        self.ligne_de_la_demande = creer_la_ligne_de_paiement_qrcode(
            MONTANT_DE_LA_DEMANDE_EN_CENTIMES,
            {"demande_de_paiement": REFERENCE_DE_LA_DEMANDE},
            uuid_de_la_ligne=self.demande.uuid,
        )

    # ------------------------------------------------------------------
    # Assistants / Helpers
    # ------------------------------------------------------------------

    def _creer_utilisateur(self, prefixe):
        """
        Un utilisateur jetable, adresse confirmée. `TibilletUser` vit en SHARED_APPS :
        l'adresse porte un suffixe unique.
        / A throwaway user with a confirmed address, unique suffix (SHARED_APPS).
        """
        adresse = f"{prefixe}-{uuid.uuid4().hex[:8]}@tibillet.localhost"
        utilisateur = TibilletUser.objects.create(
            email=adresse,
            username=adresse,
            is_active=True,
            email_valid=True,
        )
        return utilisateur

    def _navigateur_de(self, utilisateur):
        """Un client HTTP connecté sous cette identité.
        / An HTTP client logged in as this identity."""
        navigateur = TenantClient(self.tenant)
        navigateur.force_login(utilisateur)
        return navigateur

    def _faux_fedow(self):
        """
        L'ancien Fedow simulé : solde large, et un débit de 12,50 € en monnaie
        fédérée (FED). Le portefeuille rendu est un VRAI `Wallet` (la vue le pose
        sur des clés étrangères).
        / The faked old Fedow: large balance, a 12.50 € FED debit. Real Wallet.
        """
        portefeuille_du_payeur = Wallet.objects.create(
            name=f"Wallet QR simule {uuid.uuid4().hex[:8]}"
        )
        uuid_de_la_monnaie = uuid.uuid4()
        faux_fedow = mock.MagicMock()
        faux_fedow.wallet.get_or_create_wallet.return_value = (
            portefeuille_du_payeur,
            False,
        )
        faux_fedow.wallet.get_total_fiducial_and_all_federated_token.return_value = 99999
        faux_fedow.transaction.to_place_from_qrcode.return_value = [
            _transaction_de_l_ancien_fedow(
                uuid_de_la_monnaie, MONTANT_DE_LA_DEMANDE_EN_CENTIMES
            )
        ]
        faux_fedow.asset.retrieve.side_effect = _fiches_des_monnaies(
            {uuid_de_la_monnaie: "FED"}
        )
        return faux_fedow

    def _ouvrir_le_lien(self, utilisateur, ligne, faux_fedow):
        """Le client ouvre le lien de paiement (`process_qrcode`).
        / The customer opens the payment link."""
        with mock.patch("fedow_connect.fedow_api.FedowAPI", return_value=faux_fedow):
            reponse = self._navigateur_de(utilisateur).get(
                _chemin_du_lien_de_paiement(ligne.uuid)
            )
        return reponse

    def _confirmer_le_paiement(self, utilisateur, ligne, faux_fedow):
        """Le client confirme le paiement (`valid_payment`).
        / The customer confirms the payment."""
        with mock.patch("fedow_connect.fedow_api.FedowAPI", return_value=faux_fedow):
            reponse = self._navigateur_de(utilisateur).post(
                URL_DE_LA_CONFIRMATION_DU_PAIEMENT,
                data={"ligne_article_uuid_hex": ligne.uuid.hex},
            )
        return reponse

    def _gabarits_de(self, reponse):
        """Les noms des gabarits rendus. / Names of the rendered templates."""
        noms = []
        for gabarit in reponse.templates:
            noms.append(gabarit.name or "")
        return noms

    def _a_rendu_le_gabarit(self, reponse, morceau_du_nom):
        """Vrai si un gabarit rendu contient ce morceau de nom.
        / True if a rendered template name contains this part."""
        for nom in self._gabarits_de(reponse):
            if morceau_du_nom in nom:
                return True
        return False

    def _message_traduit_comme_la_reponse(self, reponse, message_source):
        """
        Le message source, traduit dans la langue de la réponse.
        / The source message, translated into the response language.
        """
        langue_de_la_reponse = reponse.wsgi_request.LANGUAGE_CODE
        with translation.override(langue_de_la_reponse):
            return str(translation.gettext(message_source))

    # ------------------------------------------------------------------
    # 1. Ouvrir le lien / Opening the link
    # ------------------------------------------------------------------

    def test_process_qrcode_avec_un_autre_compte_affiche_l_erreur_sans_l_adresse(self):
        """
        Un autre compte que celui de la demande ouvre le lien : page d'erreur, avec le
        message « adressée à un autre compte ». La page ne montre pas l'adresse de la
        demande.
        / Another account opens the link: error page, without the request's address.
        """
        autre_compte = self._creer_utilisateur("autre-compte")

        reponse = self._ouvrir_le_lien(autre_compte, self.ligne_de_la_demande, self._faux_fedow())

        assert self._a_rendu_le_gabarit(reponse, "payment_error"), self._gabarits_de(reponse)
        message_attendu = self._message_traduit_comme_la_reponse(reponse, MESSAGE_AUTRE_COMPTE)
        assert str(reponse.context["error_message"]) == message_attendu
        assert self.demande.email not in reponse.content.decode()

    def test_process_qrcode_avec_le_bon_compte_autre_casse_affiche_la_validation(self):
        """
        L'e-mail de la demande est écrit en majuscules : le compte du client est quand
        même reconnu. Il voit la page de validation, avec le montant de la demande.
        / The request's e-mail is upper case: the account is still recognised and
        sees the validation page with the amount.
        """
        self.demande.email = self.client_de_la_demande.email.upper()
        self.demande.save(update_fields=["email"])

        reponse = self._ouvrir_le_lien(
            self.client_de_la_demande, self.ligne_de_la_demande, self._faux_fedow()
        )

        assert self._a_rendu_le_gabarit(reponse, "payment_validation"), self._gabarits_de(reponse)
        assert reponse.context["amount"] == MONTANT_DE_LA_DEMANDE_EN_CENTIMES

    # ------------------------------------------------------------------
    # 2. Confirmer le paiement / Confirming the payment
    # ------------------------------------------------------------------

    def test_valid_payment_avec_un_autre_compte_refuse_sans_debit(self):
        """
        Un autre compte confirme le paiement : page d'erreur, l'ancien Fedow n'est
        jamais appelé pour débiter. La ligne reste en attente (CREATED), la demande
        reste à payer, aucune vente n'existe.
        / Another account confirms: error page, no debit, line still CREATED, request
        still due, no sale.
        """
        autre_compte = self._creer_utilisateur("autre-compte")
        faux_fedow = self._faux_fedow()

        reponse = self._confirmer_le_paiement(autre_compte, self.ligne_de_la_demande, faux_fedow)

        assert self._a_rendu_le_gabarit(reponse, "payment_error"), self._gabarits_de(reponse)
        message_attendu = self._message_traduit_comme_la_reponse(reponse, MESSAGE_AUTRE_COMPTE)
        assert str(reponse.context["error_message"]) == message_attendu
        assert faux_fedow.transaction.to_place_from_qrcode.call_count == 0

        self.ligne_de_la_demande.refresh_from_db()
        assert self.ligne_de_la_demande.status == LigneArticle.CREATED
        self.demande.refresh_from_db()
        assert self.demande.statut == DemandeDePaiement.PAYMENT_DUE
        assert self.demande.utilisateur is None
        assert Vente.objects.count() == 0

    def test_valid_payment_avec_le_bon_compte_ecrit_la_vente_et_passe_la_demande_payee(self):
        """
        Le client de la demande confirme : la vente est écrite (une ligne de même uuid
        que la demande), la demande passe à `PaymentComplete` et le payeur lui est
        rattaché.
        / The request's customer confirms: the sale is written, the request becomes
        PaymentComplete with the payer attached.
        """
        reponse = self._confirmer_le_paiement(
            self.client_de_la_demande, self.ligne_de_la_demande, self._faux_fedow()
        )

        assert self._a_rendu_le_gabarit(reponse, "payment_confirmation"), self._gabarits_de(reponse)

        vente = Vente.objects.get()
        assert vente.statut == Vente.Statut.REGLEE
        assert vente.origine == SaleOrigin.QRCODE_MA
        assert vente.client_id == self.client_de_la_demande.pk
        ligne_de_la_vente = vente.articles.get()
        assert ligne_de_la_vente.uuid == self.demande.uuid
        assert ligne_de_la_vente.amount == MONTANT_DE_LA_DEMANDE_EN_CENTIMES

        self.demande.refresh_from_db()
        assert self.demande.statut == DemandeDePaiement.PAYMENT_COMPLETE
        assert self.demande.utilisateur_id == self.client_de_la_demande.pk

        verifier_egalites(vente)

    def test_echec_de_l_ecriture_de_la_vente_laisse_la_demande_a_payer(self):
        """
        L'ancien Fedow débite, puis l'encaissement de la vente échoue (simulé). Rien
        n'est écrit : pas de vente, la ligne passe en échec (FAILED), et la demande
        reste `PaymentDue`, sans payeur. Le statut de la demande est écrit dans la
        même transaction que la vente.
        / The debit succeeds, then settling fails: no sale, line FAILED, request still
        due without payer (same transaction as the sale).
        """
        from BaseBillet.services_vente import EgaliteDeVenteRompue

        with mock.patch(
            "BaseBillet.services_vente.encaisser_vente",
            side_effect=EgaliteDeVenteRompue("égalité rompue simulée"),
        ):
            reponse = self._confirmer_le_paiement(
                self.client_de_la_demande, self.ligne_de_la_demande, self._faux_fedow()
            )

        assert self._a_rendu_le_gabarit(reponse, "payment_error"), self._gabarits_de(reponse)
        assert Vente.objects.count() == 0
        self.ligne_de_la_demande.refresh_from_db()
        assert self.ligne_de_la_demande.status == LigneArticle.FAILED
        self.demande.refresh_from_db()
        assert self.demande.statut == DemandeDePaiement.PAYMENT_DUE
        assert self.demande.utilisateur is None

    def test_reclic_apres_paiement_affiche_deja_traite(self):
        """
        Le client a payé, puis rouvre le lien de l'e-mail : le parcours QR dit que le
        paiement est déjà traité. Aucun second débit n'est possible.
        / The customer paid, then reopens the link: "already processed".
        """
        self._confirmer_le_paiement(
            self.client_de_la_demande, self.ligne_de_la_demande, self._faux_fedow()
        )

        reponse = self._ouvrir_le_lien(
            self.client_de_la_demande, self.ligne_de_la_demande, self._faux_fedow()
        )

        assert self._a_rendu_le_gabarit(reponse, "payment_error"), self._gabarits_de(reponse)
        message_attendu = self._message_traduit_comme_la_reponse(reponse, MESSAGE_DEJA_TRAITE)
        assert str(reponse.context["error_message"]) == message_attendu

    # ------------------------------------------------------------------
    # 3. Un QR code ordinaire ne change pas / A plain QR code does not change
    # ------------------------------------------------------------------

    def test_qrcode_ordinaire_sans_demande_reste_payable_par_tout_compte(self):
        """
        Un encaisseur génère un QR code ordinaire (sans demande de paiement). N'importe
        quel compte peut le payer : la vente est écrite. La demande du `setUp` n'est
        pas touchée.
        / A plain QR code (no request) can be paid by any account; the setUp request
        is untouched.
        """
        encaisseur = self._creer_utilisateur("encaisseur")
        # Le droit `initiate_payment` distingue celui qui ENCAISSE de celui qui PAIE.
        # / The initiate_payment right distinguishes the collector from the payer.
        encaisseur.initiate_payment.add(self.tenant)
        reponse_de_la_generation = self._navigateur_de(encaisseur).post(
            URL_DE_LA_GENERATION_DU_QRCODE,
            data={
                "amount": str(MONTANT_DE_LA_DEMANDE_EN_CENTIMES / 100),
                "asset_type": "EUR",
            },
        )
        assert reponse_de_la_generation.status_code == 200
        uuid_du_qrcode = uuid.UUID(reponse_de_la_generation.context["ligne_article_uuid_hex"])
        ligne_du_qrcode = LigneArticle.objects.get(uuid=uuid_du_qrcode)

        un_compte_quelconque = self._creer_utilisateur("compte-quelconque")
        reponse = self._confirmer_le_paiement(
            un_compte_quelconque, ligne_du_qrcode, self._faux_fedow()
        )

        assert self._a_rendu_le_gabarit(reponse, "payment_confirmation"), self._gabarits_de(reponse)
        vente = Vente.objects.get()
        assert vente.articles.get().uuid == uuid_du_qrcode
        verifier_egalites(vente)

        self.demande.refresh_from_db()
        assert self.demande.statut == DemandeDePaiement.PAYMENT_DUE
        assert self.demande.utilisateur is None
