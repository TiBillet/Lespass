"""
tests/pytest/test_api_v2_payment_requests.py

Teste la route des demandes de paiement de l'API v2 : `/api/v2/payment-requests/`.
En particulier ce que la vue répond, ce qu'elle enregistre et la tâche qu'elle lance.
/ Tests the API v2 payment requests route: what the view answers, stores and starts.

POURQUOI CETTE ROUTE / WHY THIS ROUTE
-------------------------------------
Un outil extérieur demande à Lespass d'encaisser un montant auprès d'un client.
Lespass enregistre la demande et répond avec le lien de paiement. Une tâche Celery
envoie aussi ce lien par e-mail au client : toujours pour OFN, et pour le format
générique seulement si le contenu a `"sendEmail": true`.
Le premier outil est CoopCircuit (OpenFoodNetwork, OFN). OFN envoie son propre
contenu JSON, qu'un adaptateur traduit en demande de paiement.
/ An outside tool asks Lespass to collect an amount from a customer. Lespass stores
the request and answers with the payment link; a Celery task also e-mails it
(always for OFN, for the generic format only with `"sendEmail": true`).
The first tool is CoopCircuit (OFN), whose own JSON goes through an adapter.

OFN renvoie le webhook dès que la réponse n'est pas 2xx (même un 4xx). Le code de
réponse est donc une vraie décision, et c'est ce que ces tests vérifient.
/ OFN retries on any non-2xx answer, so the status code is a real decision.

LES DEUX ADRESSES / THE TWO ADDRESSES
-------------------------------------
- `POST /api/v2/payment-requests/` : clé dans l'en-tête `Authorization: Api-Key <clé>`.
- `POST /api/v2/payment-requests/<clé>/key/` : clé dans l'adresse. Provisoire, pour
  OFN qui ne sait pas encore envoyer d'en-tête.
Les deux font le même travail. / Both do the same work.

RÈGLES MÉTIER TESTÉES / BUSINESS RULES TESTED
---------------------------------------------
1. Clé absente, fausse, ou sans le droit « Demandes de paiement » → 403.
2. Un contenu qui a `event` ou `data.payment_method` suit l'adaptateur OFN. Sinon,
   il suit le format générique (schema.org Invoice).
3. OFN, dans l'ordre :
   a. enveloppe illisible (`id`, `event`, `at`, `data.payment_method.name`) → 400 ;
   b. `event` différent de `order.balance_due` → 200 sans contenu, rien n'est fait ;
   c. `payment_method.name` différent de "TiBillet" (comparaison exacte) → 200 sans
      contenu, MÊME si le reste est invalide ;
   d. reste du contenu invalide → 400.
4. Format générique invalide (champ manquant, e-mail invalide, montant illisible,
   ≤ 0, > 9 999,99 ou avec plus de deux décimales, devise différente de celle du
   lieu, `sendEmail` qui n'est pas un booléen) → 400, avec les erreurs du format
   générique.
5. Demande neuve → 201. Elle est enregistrée au statut PaymentDue, sans utilisateur,
   sans date d'envoi, rattachée à la clé. La tâche est lancée une fois avec l'uuid
   de la demande pour OFN, et pour le format générique seulement avec
   `"sendEmail": true` (par défaut : pas de tâche). La réponse est un `Invoice` schema.org qui reprend la demande et contient le lien
   de paiement. `@context` et `@type` sont acceptés dans le contenu générique.
6. Doublon (même référence) → 200 avec la même réponse, la demande ne change pas,
   pas de nouvelle tâche, même si le doublon demande l'e-mail. Avertissement dans les logs si le montant ou l'e-mail
   diffère.
7. GET → 405.
8. Une demande neuve crée aussi sa ligne de paiement QR (`LigneArticle`
   CREATED, origine `QRCODE_MA`), avec LE MÊME uuid que la demande et le montant en
   centimes. Un doublon ou un contenu refusé n'en crée pas. Le lien de paiement est
   celui de cette ligne : `https://<lieu>/qrcodescanpay/<uuid hex>/process_qrcode/`.
   / Lot 3: a new request also creates its QR payment line, with the SAME uuid; the
   payment link is that line's QR link.

LA TÂCHE CELERY `envoyer_la_demande_de_paiement` (classe à part, appelée directement)
/ THE CELERY TASK (separate class, called directly)
8. Elle trouve ou crée le compte du client à partir de l'e-mail, sans e-mail de
   validation, et le rattache à la demande.
9. Adresse connue comme invalide (`email_error`) : aucun e-mail, rien n'est rempli,
   un avertissement dans les logs (le domaine seulement, jamais l'adresse entière).
10. L'e-mail part vers l'e-mail de la demande, avec le lien, le montant, la
    référence et le libellé. `date_envoi` est alors remplie.
11. `date_envoi` déjà remplie (tâche relancée) : aucun e-mail.
12. Demande introuvable : pas de plantage, une erreur dans les logs.
13. Échec de l'envoi (SMTP) : pas de plantage, `date_envoi` reste vide pour qu'un
    nouvel essai reste possible, une erreur dans les logs.

LE CONTRAT LU PAR CES TESTS / THE CONTRACT READ BY THESE TESTS
--------------------------------------------------------------
- Routes : `api_v2/urls.py`, basename `paymentrequest`.
- `ExternalApiKey.payment_request` : le droit de la clé.
- `BaseBillet.models.DemandeDePaiement` : `uuid`, `reference` (unique), `montant`,
  `email`, `libelle`, `utilisateur` (vide), `statut` (`PaymentDue`, `PaymentComplete`),
  `date_envoi` (vide), `cle_api`.
- `api_v2/views_payment_requests.py` : son journal `logging.getLogger(__name__)` et la
  tâche `envoyer_la_demande_de_paiement` importée dans ce module.
- `BaseBillet.models.LigneArticle` : la ligne de paiement QR de la demande (même
  uuid, `status` CREATED, `sale_origin` et `payment_method` `QRCODE_MA`, `amount` en
  centimes, `qty` 1, métadonnées JSON qui nomment la référence).
- Le lien de paiement : `https://<domaine du lieu>/qrcodescanpay/<uuid hex>/process_qrcode/`.

LES SIMULACRES / THE FAKES
--------------------------
- `envoyer_la_demande_de_paiement` : dans la classe de la vue, simulée LÀ OÙ la vue
  la lit. On compte ses `.delay(...)` sans l'exécuter. Dans la classe de la tâche,
  elle est vraie et appelée comme une fonction. Les e-mails vont dans
  `django.core.mail.outbox` (boîte de test de Django).
  / Mocked in the view class; real and called as a function in the task class.
- `Configuration.get_solo` : rend une configuration modifiée et JAMAIS sauvée
  (tests/PIEGES.md 13.5). Un `save()` mettrait la valeur dans memcached, et
  l'annulation du test ne l'enlèverait pas.
- `transaction.on_commit` : le test tourne dans une transaction annulée à la fin,
  donc `on_commit` ne part jamais seul. `self.captureOnCommitCallbacks(execute=True)`
  l'exécute.

Schéma dédié (`FastTenantTestCase`) : copié d'un modèle, et chaque test est annulé à
la fin. Rien ne déborde sur la base de dev, il n'y a rien à nettoyer.
/ Dedicated schema: cloned from a template, each test rolled back.

Lancement / Run (le serveur de dev doit tourner / the dev server must be running):
    make test ARGS="tests/pytest/test_api_v2_payment_requests.py"
Un seul test / One test:
    make test ARGS="tests/pytest/test_api_v2_payment_requests.py -k doublon"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django

django.setup()

import copy
import json
import smtplib
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core import mail
from django.db import connection
from django.utils import timezone
from django_tenants.test.cases import FastTenantTestCase
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from AuthBillet.models import TibilletUser
from BaseBillet.models import (
    Configuration,
    DemandeDePaiement,
    ExternalApiKey,
    LigneArticle,
    PaymentMethod,
    SaleOrigin,
)
from BaseBillet.tasks import envoyer_la_demande_de_paiement
from fabriques_panier import identifiant_unique

DOMAINE_DU_LIEU_DE_TEST = "test-payment-requests.tibillet.localhost"

ADRESSE_AVEC_LA_CLE_DANS_L_EN_TETE = "/api/v2/payment-requests/"

# L'endroit où la vue lit la tâche : c'est là qu'on la simule.
# / Where the view looks the task up: that is where it is mocked.
TACHE_LUE_PAR_LA_VUE = "api_v2.views_payment_requests.envoyer_la_demande_de_paiement"

# Le journal de la vue. / The view's logger.
JOURNAL_DE_LA_VUE = "api_v2.views_payment_requests"

# Le journal de la tâche Celery. / The Celery task's logger.
JOURNAL_DE_LA_TACHE = "BaseBillet.tasks"

REFERENCE_GENERIQUE = "FACT-2026-0042"
NUMERO_DE_COMMANDE_OFN = "R555555555"

# Une demande au format générique (un schema.org/Invoice).
# / A request in the generic format (close to schema.org/Invoice).
CONTENU_GENERIQUE_D_EXEMPLE = {
    "identifier": REFERENCE_GENERIQUE,
    "description": "Votre commande chez TEST Enterprise",
    "totalPaymentDue": {
        "price": "20.00",
        "priceCurrency": "EUR",
    },
    "customer": {
        "email": "test@example.com",
    },
}

# Le contenu envoyé par le bouton « Test webhook endpoint » d'OFN, recopié ici car
# `input_ofn` n'est pas versionné. Deux changements pour qu'il nous concerne :
# devise EUR (celle du lieu de test) et moyen de paiement « TiBillet ».
# / OFN's "Test webhook endpoint" sample, copied here because `input_ofn` is not
# versioned. Two changes so it concerns us: EUR currency and "TiBillet" method.
CONTENU_OFN_D_EXEMPLE = {
    "id": "713169fb-cd46-4911-be56-b9e9597575a0",
    "event": "order.balance_due",
    "at": "2026-10-05 13:54:18 +0200",
    "data": {
        "order": {
            "number": NUMERO_DE_COMMANDE_OFN,
            "email": "test@example.com",
            "total": "20.0",
            "currency": "EUR",
            "outstanding_balance": "20.0",
        },
        "payment_method": {
            "id": 0,
            "name": "TiBillet",
        },
        "enterprise": {
            "abn": "65797115831",
            "acn": "",
            "name": "TEST Enterprise",
            "address": {
                "address1": "1 testing street",
                "address2": "",
                "city": "TestCity",
                "zipcode": "1234",
            },
        },
    },
}


def _trouver_le_parent(contenu, chemin):
    """
    Pour un chemin comme "data.order.email", rend le dictionnaire qui contient le
    champ ("data.order") et le nom du champ ("email").
    / For a path like "data.order.email", returns the dict holding the field and
    the field name.
    """
    morceaux_du_chemin = chemin.split(".")
    parent = contenu
    for morceau in morceaux_du_chemin[:-1]:
        parent = parent[morceau]
    nom_du_champ = morceaux_du_chemin[-1]
    return parent, nom_du_champ


def _copie_modifiee(contenu_d_exemple, changements=None, champs_a_retirer=None):
    """
    Une copie d'un contenu d'exemple, avec quelques champs changés ou retirés.
    Les champs sont désignés par leur chemin : "data.order.currency".
    / A copy of a sample content, with some fields changed or removed.
    """
    contenu = copy.deepcopy(contenu_d_exemple)

    if changements is not None:
        for chemin, nouvelle_valeur in changements.items():
            parent, nom_du_champ = _trouver_le_parent(contenu, chemin)
            parent[nom_du_champ] = nouvelle_valeur

    if champs_a_retirer is not None:
        for chemin in champs_a_retirer:
            parent, nom_du_champ = _trouver_le_parent(contenu, chemin)
            del parent[nom_du_champ]

    return contenu


def _contenu_generique(changements=None, champs_a_retirer=None):
    """
    Exemple / Example:
        _contenu_generique(changements={"totalPaymentDue.priceCurrency": "AUD"})
    """
    return _copie_modifiee(CONTENU_GENERIQUE_D_EXEMPLE, changements, champs_a_retirer)


def _contenu_ofn(changements=None, champs_a_retirer=None):
    """
    Exemple / Example:
        _contenu_ofn(champs_a_retirer=["data.order.email"])
    """
    return _copie_modifiee(CONTENU_OFN_D_EXEMPLE, changements, champs_a_retirer)


def _adresse_avec_la_cle_dans_l_adresse(texte_de_la_cle):
    return f"/api/v2/payment-requests/{texte_de_la_cle}/key/"


class TestDemandesDePaiementReponsesDeLaVue(FastTenantTestCase):
    """
    Le code de réponse de la vue, son contenu, les demandes créées et les tâches
    lancées. / The view's status code and body, the requests created, the tasks.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_api_v2_payment_requests"

    @classmethod
    def get_test_tenant_domain(cls):
        return DOMAINE_DU_LIEU_DE_TEST

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test demandes de paiement"

    def setUp(self):
        """
        Le lieu de test : devise EUR, une clé avec le droit « Demandes de paiement »
        et une clé sans ce droit. La tâche Celery est simulée.
        / The test venue: EUR currency, a key with the right and one without.
        The Celery task is mocked.
        """
        # Le rollback du test précédent a rendu le `search_path` au public.
        # / The previous test's rollback returned the search_path to public.
        connection.set_tenant(self.tenant)

        # La configuration est modifiée mais JAMAIS sauvée (tests/PIEGES.md 13.5) :
        # chaque appel à `get_solo()` rend cette instance.
        # / Modified but NEVER saved; every `get_solo()` call returns this instance.
        self.configuration = Configuration.get_solo()
        self.configuration.currency_code = "EUR"
        simulacre_de_la_configuration = patch.object(
            Configuration, "get_solo", return_value=self.configuration,
        )
        simulacre_de_la_configuration.start()
        self.addCleanup(simulacre_de_la_configuration.stop)

        # La tâche est simulée là où la vue la lit : on compte ses `.delay(...)`.
        # / The task is mocked where the view reads it: we count its `.delay(...)`.
        simulacre_de_la_tache = patch(TACHE_LUE_PAR_LA_VUE)
        self.tache_simulee = simulacre_de_la_tache.start()
        self.addCleanup(simulacre_de_la_tache.stop)

        self.cle_externe_avec_le_droit, self.texte_de_la_cle_avec_le_droit = (
            self._creer_une_cle_d_api(droit_demandes_de_paiement=True)
        )
        self.cle_externe_sans_le_droit, self.texte_de_la_cle_sans_le_droit = (
            self._creer_une_cle_d_api(droit_demandes_de_paiement=False)
        )

        self.client = APIClient()
        self.client.defaults["HTTP_HOST"] = DOMAINE_DU_LIEU_DE_TEST

    # ------------------------------------------------------------------
    # Outils du test / Test helpers
    # ------------------------------------------------------------------

    def _creer_une_cle_d_api(self, droit_demandes_de_paiement):
        """
        Une clé d'API du lieu, avec ou sans le droit « Demandes de paiement ».
        Rend la clé du lieu et son texte (celui qu'un outil envoie).
        / A venue API key, with or without the right; returns the key and its text.
        """
        nom_de_la_cle = f"dp-{identifiant_unique()}"
        cle_technique, texte_de_la_cle = APIKey.objects.create_key(name=nom_de_la_cle)
        cle_externe = ExternalApiKey.objects.create(
            name=nom_de_la_cle,
            key=cle_technique,
            payment_request=droit_demandes_de_paiement,
        )
        return cle_externe, texte_de_la_cle

    def _poster_avec_la_cle_dans_l_en_tete(self, contenu, texte_de_la_cle=None):
        """
        Un POST JSON sur l'adresse normale. Les `on_commit` de la vue sont exécutés,
        comme après une vraie transaction.
        / A JSON POST on the normal address. The view's on_commit callbacks run.
        """
        if texte_de_la_cle is None:
            texte_de_la_cle = self.texte_de_la_cle_avec_le_droit

        with self.captureOnCommitCallbacks(execute=True):
            reponse = self.client.post(
                ADRESSE_AVEC_LA_CLE_DANS_L_EN_TETE,
                data=contenu,
                format="json",
                HTTP_AUTHORIZATION=f"Api-Key {texte_de_la_cle}",
            )
        return reponse

    def _poster_avec_la_cle_dans_l_adresse(self, contenu, texte_de_la_cle=None):
        """
        Un POST JSON comme OFN : la clé est dans l'adresse, sans en-tête.
        / A JSON POST like OFN: the key is in the address, no header.
        """
        if texte_de_la_cle is None:
            texte_de_la_cle = self.texte_de_la_cle_avec_le_droit

        with self.captureOnCommitCallbacks(execute=True):
            reponse = self.client.post(
                _adresse_avec_la_cle_dans_l_adresse(texte_de_la_cle),
                data=contenu,
                format="json",
            )
        return reponse

    def _nombre_de_demandes(self):
        return DemandeDePaiement.objects.count()

    def _nombre_de_taches_lancees(self):
        return self.tache_simulee.delay.call_count

    def _lignes_de_paiement_qrcode(self):
        """Les lignes de paiement QR du lieu de test. / The test venue's QR payment lines."""
        return LigneArticle.objects.filter(sale_origin=SaleOrigin.QRCODE_MA)

    def _verifier_que_rien_n_a_ete_fait(self):
        self.assertEqual(self._nombre_de_demandes(), 0)
        self.assertEqual(self._nombre_de_taches_lancees(), 0)
        # Pas de demande, donc pas de ligne de paiement QR (lot 3).
        # / No request, hence no QR payment line (lot 3).
        self.assertEqual(self._lignes_de_paiement_qrcode().count(), 0)

    def _verifier_la_ligne_de_paiement_qrcode(self, demande, montant_en_centimes):
        """
        La ligne de paiement QR d'une demande neuve : une seule, au statut CREATED,
        avec le même uuid que la demande et le montant en centimes. Ses métadonnées
        nomment la référence de la demande.
        / A new request's QR payment line: one, CREATED, same uuid, amount in cents,
        metadata naming the reference.
        """
        lignes = self._lignes_de_paiement_qrcode()
        self.assertEqual(lignes.count(), 1)
        ligne = lignes.get()
        self.assertEqual(ligne.uuid, demande.uuid)
        self.assertEqual(ligne.status, LigneArticle.CREATED)
        self.assertEqual(ligne.payment_method, PaymentMethod.QRCODE_MA)
        self.assertEqual(ligne.amount, montant_en_centimes)
        self.assertEqual(ligne.qty, Decimal("1"))

        # `process_qrcode` lit les métadonnées comme un texte JSON (`json.loads`).
        # / process_qrcode reads the metadata as JSON text.
        metadonnees = ligne.metadata
        if isinstance(metadonnees, str):
            metadonnees = json.loads(metadonnees)
        self.assertEqual(metadonnees.get("demande_de_paiement"), demande.reference)

    def _verifier_la_reponse_de_la_demande(self, reponse, demande):
        """
        Le contenu d'une réponse 201 ou d'un doublon : un `Invoice` schema.org qui
        reprend la demande enregistrée, avec le lien de paiement. Le lien est celui
        de la ligne de paiement QR de la demande (même uuid).
        / A 201 or duplicate body: a schema.org Invoice with the stored request and
        the payment link.
        """
        contenu_de_la_reponse = reponse.json()
        self.assertEqual(contenu_de_la_reponse["@context"], "https://schema.org")
        self.assertEqual(contenu_de_la_reponse["@type"], "Invoice")
        self.assertEqual(contenu_de_la_reponse["identifier"], demande.reference)
        self.assertEqual(contenu_de_la_reponse["description"], demande.libelle)

        montant_du = contenu_de_la_reponse["totalPaymentDue"]
        self.assertEqual(montant_du["@type"], "PriceSpecification")
        self.assertEqual(montant_du["price"], str(demande.montant))
        self.assertEqual(montant_du["priceCurrency"], "EUR")

        client_de_la_demande = contenu_de_la_reponse["customer"]
        self.assertEqual(client_de_la_demande["@type"], "Person")
        self.assertEqual(client_de_la_demande["email"], demande.email)

        # Le statut est déjà une valeur schema.org : il est renvoyé tel quel.
        # / The status is already a schema.org value: returned as is.
        self.assertEqual(contenu_de_la_reponse["paymentStatus"], demande.statut)
        lien_attendu = (
            f"https://{DOMAINE_DU_LIEU_DE_TEST}/qrcodescanpay/"
            f"{demande.uuid.hex}/process_qrcode/"
        )
        self.assertEqual(contenu_de_la_reponse["url"], lien_attendu)

    # ------------------------------------------------------------------
    # 1. La clé / The key
    # ------------------------------------------------------------------

    def test_sans_en_tete_authorization_repond_403(self):
        with self.captureOnCommitCallbacks(execute=True):
            reponse = self.client.post(
                ADRESSE_AVEC_LA_CLE_DANS_L_EN_TETE,
                data=_contenu_generique(),
                format="json",
            )

        self.assertEqual(reponse.status_code, 403)
        self._verifier_que_rien_n_a_ete_fait()

    def test_cle_fausse_dans_l_en_tete_repond_403(self):
        reponse = self._poster_avec_la_cle_dans_l_en_tete(
            _contenu_generique(), texte_de_la_cle="faux.cle",
        )

        self.assertEqual(reponse.status_code, 403)
        self._verifier_que_rien_n_a_ete_fait()

    def test_cle_fausse_dans_l_adresse_repond_403(self):
        """
        Une clé avec un point (forme `préfixe.secret`) et une sans point : les deux
        arrivent jusqu'à la vue et sont refusées, sans 404.
        / A key with and without a dot: both reach the view and get 403, not 404.
        """
        textes_de_cles_fausses = [
            "faux.cle",
            "pas-une-cle",
        ]
        for texte_de_la_cle_fausse in textes_de_cles_fausses:
            with self.subTest(texte_de_la_cle_fausse=texte_de_la_cle_fausse):
                reponse = self._poster_avec_la_cle_dans_l_adresse(
                    _contenu_ofn(), texte_de_la_cle=texte_de_la_cle_fausse,
                )

                self.assertEqual(reponse.status_code, 403)
                self._verifier_que_rien_n_a_ete_fait()

    def test_cle_sans_le_droit_repond_403(self):
        """Dans l'en-tête comme dans l'adresse. / In the header and in the address."""
        reponse_en_tete = self._poster_avec_la_cle_dans_l_en_tete(
            _contenu_generique(), texte_de_la_cle=self.texte_de_la_cle_sans_le_droit,
        )
        reponse_adresse = self._poster_avec_la_cle_dans_l_adresse(
            _contenu_ofn(), texte_de_la_cle=self.texte_de_la_cle_sans_le_droit,
        )

        self.assertEqual(reponse_en_tete.status_code, 403)
        self.assertEqual(reponse_adresse.status_code, 403)
        self._verifier_que_rien_n_a_ete_fait()

    def test_cle_valide_dans_l_adresse_est_acceptee_malgre_son_point(self):
        """
        Une vraie clé a la forme `préfixe.secret`. Par défaut, le routeur DRF refuse
        le point dans l'adresse et répondrait 404.
        / A real key looks like `prefix.secret`; DRF's router refuses dots by default.
        """
        self.assertIn(".", self.texte_de_la_cle_avec_le_droit)

        reponse = self._poster_avec_la_cle_dans_l_adresse(_contenu_ofn())

        self.assertEqual(reponse.status_code, 201)

    def test_get_repond_405(self):
        """Seul POST est prévu, aux deux adresses. / Only POST, at both addresses."""
        reponse_en_tete = self.client.get(
            ADRESSE_AVEC_LA_CLE_DANS_L_EN_TETE,
            HTTP_AUTHORIZATION=f"Api-Key {self.texte_de_la_cle_avec_le_droit}",
        )
        reponse_adresse = self.client.get(
            _adresse_avec_la_cle_dans_l_adresse(self.texte_de_la_cle_avec_le_droit),
        )

        self.assertEqual(reponse_en_tete.status_code, 405)
        self.assertEqual(reponse_adresse.status_code, 405)

    # ------------------------------------------------------------------
    # 2. Format générique / Generic format
    # ------------------------------------------------------------------

    def test_demande_generique_valide_cree_la_demande_sans_lancer_la_tache(self):
        """
        201 : la demande est créée SANS utilisateur, au statut PaymentDue, sans date
        d'envoi, rattachée à la clé. Sans `sendEmail`, aucun e-mail n'est lancé :
        l'outil reçoit le lien de paiement dans la réponse et le transmet lui-même.
        / 201: request created without a user, status PaymentDue, no sending date,
        linked to the key. Without `sendEmail`, no task: the tool gets the link.
        """
        reponse = self._poster_avec_la_cle_dans_l_en_tete(_contenu_generique())

        self.assertEqual(reponse.status_code, 201)

        self.assertEqual(self._nombre_de_demandes(), 1)
        demande = DemandeDePaiement.objects.get(reference=REFERENCE_GENERIQUE)
        self.assertEqual(demande.montant, Decimal("20.00"))
        self.assertEqual(demande.email, "test@example.com")
        self.assertEqual(demande.libelle, "Votre commande chez TEST Enterprise")
        self.assertIsNone(demande.utilisateur)
        self.assertEqual(demande.statut, DemandeDePaiement.PAYMENT_DUE)
        self.assertIsNone(demande.date_envoi)
        self.assertEqual(demande.cle_api, self.cle_externe_avec_le_droit)

        self.assertEqual(self._nombre_de_taches_lancees(), 0)
        self._verifier_la_reponse_de_la_demande(reponse, demande)

    def test_demande_generique_avec_send_email_false_ne_lance_pas_la_tache(self):
        """
        `"sendEmail": false` écrit en toutes lettres : même effet que l'absence du
        champ. / Explicit `false`: same as no field.
        """
        contenu = _contenu_generique(changements={"sendEmail": False})

        reponse = self._poster_avec_la_cle_dans_l_en_tete(contenu)

        self.assertEqual(reponse.status_code, 201)
        self.assertEqual(self._nombre_de_demandes(), 1)
        self.assertEqual(self._nombre_de_taches_lancees(), 0)

    def test_demande_generique_avec_send_email_true_lance_la_tache(self):
        """
        201 avec `"sendEmail": true` : Lespass envoie aussi le lien par e-mail. La
        tâche reçoit seulement l'uuid de la demande. La réponse contient quand même
        le lien de paiement.
        / 201 with `"sendEmail": true`: the task gets the uuid; the body still holds
        the payment link.
        """
        contenu = _contenu_generique(changements={"sendEmail": True})

        reponse = self._poster_avec_la_cle_dans_l_en_tete(contenu)

        self.assertEqual(reponse.status_code, 201)
        self.assertEqual(self._nombre_de_demandes(), 1)
        demande = DemandeDePaiement.objects.get(reference=REFERENCE_GENERIQUE)

        self.tache_simulee.delay.assert_called_once_with(str(demande.uuid))
        self._verifier_la_reponse_de_la_demande(reponse, demande)

    def test_demande_generique_avec_context_et_type_invoice_est_acceptee(self):
        """
        Le contenu générique est un schema.org/Invoice. Un outil qui envoie aussi
        `@context` et `@type` n'est pas refusé : ces deux clés ne sont pas lues.
        / The generic content is a schema.org Invoice. `@context` and `@type` are
        accepted but not read.
        """
        contenu = _contenu_generique(changements={
            "@context": "https://schema.org",
            "@type": "Invoice",
        })

        reponse = self._poster_avec_la_cle_dans_l_en_tete(contenu)

        self.assertEqual(reponse.status_code, 201)
        self.assertEqual(self._nombre_de_demandes(), 1)

    def test_champ_manquant_dans_une_demande_generique_repond_400(self):
        """
        Un cas par champ manquant. L'erreur est donnée au format générique : son
        premier niveau est le champ du format générique.
        / One case per missing field; errors use the generic format's field names.
        """
        champs_obligatoires = [
            "identifier",
            "description",
            "totalPaymentDue.price",
            "totalPaymentDue.priceCurrency",
            "customer.email",
        ]
        for champ_retire in champs_obligatoires:
            with self.subTest(champ_retire=champ_retire):
                contenu = _contenu_generique(champs_a_retirer=[champ_retire])

                reponse = self._poster_avec_la_cle_dans_l_en_tete(contenu)

                self.assertEqual(reponse.status_code, 400)
                champ_de_premier_niveau = champ_retire.split(".")[0]
                self.assertIn(champ_de_premier_niveau, reponse.json())
                self._verifier_que_rien_n_a_ete_fait()

    def test_valeur_invalide_dans_une_demande_generique_repond_400(self):
        """
        Tout ce qui pourrait faire échouer la suite est refusé ici, avant de créer la
        demande. Un cas par valeur invalide.
        / Anything that could break the next steps is refused here.
        """
        changements_invalides = [
            {"identifier": "R" * 51},
            {"customer.email": "pas-une-adresse"},
            {"totalPaymentDue.price": "vingt euros"},
            {"totalPaymentDue.price": "0"},
            {"totalPaymentDue.price": "-5.00"},
            {"totalPaymentDue.price": "10000.00"},
            {"totalPaymentDue.price": "20.005"},
            {"totalPaymentDue.priceCurrency": "AUD"},
            {"sendEmail": "pas un booléen"},
        ]
        for changement in changements_invalides:
            with self.subTest(changement=changement):
                contenu = _contenu_generique(changements=changement)

                reponse = self._poster_avec_la_cle_dans_l_en_tete(contenu)

                self.assertEqual(reponse.status_code, 400)
                self._verifier_que_rien_n_a_ete_fait()

    def test_demande_generique_recue_deux_fois_repond_200_avec_la_meme_reponse(self):
        """
        Un outil qui renvoie sa demande (par exemple après un délai dépassé) retrouve
        son lien. Une seule demande, une seule tâche.
        / A tool that resends its request gets its link back; one request, one task.
        """
        contenu = _contenu_generique(changements={"sendEmail": True})

        premiere_reponse = self._poster_avec_la_cle_dans_l_en_tete(contenu)
        seconde_reponse = self._poster_avec_la_cle_dans_l_en_tete(contenu)

        self.assertEqual(premiere_reponse.status_code, 201)
        self.assertEqual(seconde_reponse.status_code, 200)
        self.assertEqual(seconde_reponse.json(), premiere_reponse.json())
        self.assertEqual(self._nombre_de_demandes(), 1)
        self.assertEqual(self._nombre_de_taches_lancees(), 1)

    def test_doublon_generique_qui_demande_l_email_ensuite_ne_lance_rien(self):
        """
        Un doublon ne change rien à la demande, même s'il demande l'e-mail alors que
        le premier envoi ne le demandait pas.
        / A duplicate changes nothing, even if it asks for the e-mail the first
        call did not ask for.
        """
        premiere_reponse = self._poster_avec_la_cle_dans_l_en_tete(_contenu_generique())
        seconde_reponse = self._poster_avec_la_cle_dans_l_en_tete(
            _contenu_generique(changements={"sendEmail": True}),
        )

        self.assertEqual(premiere_reponse.status_code, 201)
        self.assertEqual(seconde_reponse.status_code, 200)
        self.assertEqual(self._nombre_de_demandes(), 1)
        self.assertEqual(self._nombre_de_taches_lancees(), 0)

    def test_demande_generique_creee_cree_sa_ligne_de_paiement_qrcode(self):
        """
        Lot 3 : la demande se paie par un lien de paiement QR. Sa ligne (CREATED,
        origine QR code) naît avec elle, avec le même uuid et 20,00 € en centimes.
        / Lot 3: the request is paid through a QR payment link; its line is born with
        it, same uuid, 20.00 € in cents.
        """
        reponse = self._poster_avec_la_cle_dans_l_en_tete(_contenu_generique())

        self.assertEqual(reponse.status_code, 201)
        demande = DemandeDePaiement.objects.get(reference=REFERENCE_GENERIQUE)
        self._verifier_la_ligne_de_paiement_qrcode(demande, montant_en_centimes=2000)

    def test_doublon_ne_cree_pas_une_seconde_ligne_de_paiement_qrcode(self):
        """
        Un doublon retrouve la demande existante : toujours une seule ligne de
        paiement QR, celle de la demande.
        / A duplicate finds the existing request: still one QR payment line.
        """
        premiere_reponse = self._poster_avec_la_cle_dans_l_en_tete(_contenu_generique())
        seconde_reponse = self._poster_avec_la_cle_dans_l_en_tete(_contenu_generique())

        self.assertEqual(premiere_reponse.status_code, 201)
        self.assertEqual(seconde_reponse.status_code, 200)
        demande = DemandeDePaiement.objects.get(reference=REFERENCE_GENERIQUE)
        self._verifier_la_ligne_de_paiement_qrcode(demande, montant_en_centimes=2000)

    # ------------------------------------------------------------------
    # 3. Format OFN : l'enveloppe / OFN format: the envelope
    # ------------------------------------------------------------------

    def test_enveloppe_ofn_illisible_repond_400(self):
        """
        Les champs lus AVANT de savoir si la commande nous concerne. Un cas par
        champ manquant. / Fields read before knowing whether the order concerns us.
        """
        champs_de_l_enveloppe = [
            "id",
            "event",
            "at",
            "data.payment_method.name",
        ]
        for champ_retire in champs_de_l_enveloppe:
            with self.subTest(champ_retire=champ_retire):
                contenu = _contenu_ofn(champs_a_retirer=[champ_retire])

                reponse = self._poster_avec_la_cle_dans_l_adresse(contenu)

                self.assertEqual(reponse.status_code, 400)
                self._verifier_que_rien_n_a_ete_fait()

    # ------------------------------------------------------------------
    # 4. Format OFN : les webhooks qui ne nous concernent pas
    # / OFN format: webhooks not for us
    # ------------------------------------------------------------------

    def test_autre_type_de_webhook_ofn_repond_200_sans_contenu(self):
        """
        Un webhook OFN mal configuré (par exemple un changement de paiement) est
        reçu mais ignoré. / A misconfigured OFN webhook is received but ignored.
        """
        contenu = _contenu_ofn(changements={"event": "payment.completed"})

        reponse = self._poster_avec_la_cle_dans_l_adresse(contenu)

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.content, b"")
        self._verifier_que_rien_n_a_ete_fait()

    def test_autre_moyen_de_paiement_ofn_repond_200_sans_contenu(self):
        """
        La comparaison avec "TiBillet" est exacte : une autre casse ne passe pas.
        / The comparison with "TiBillet" is exact: another case does not match.
        """
        noms_d_autres_moyens_de_paiement = [
            "Chèque",
            "tibillet",
        ]
        for nom_du_moyen in noms_d_autres_moyens_de_paiement:
            with self.subTest(nom_du_moyen=nom_du_moyen):
                contenu = _contenu_ofn(
                    changements={"data.payment_method.name": nom_du_moyen},
                )

                reponse = self._poster_avec_la_cle_dans_l_adresse(contenu)

                self.assertEqual(reponse.status_code, 200)
                self.assertEqual(reponse.content, b"")
                self._verifier_que_rien_n_a_ete_fait()

    def test_autre_moyen_de_paiement_ofn_et_contenu_invalide_repond_200(self):
        """
        L'ordre des vérifications : une commande qui ne nous concerne pas reçoit
        200 même si sa devise est différente et qu'elle n'a pas d'e-mail. Avec un
        400, OFN la renverrait plusieurs fois pour rien.
        / Check order: an order not for us gets 200 even with invalid content.
        """
        contenu = _contenu_ofn(
            changements={
                "data.payment_method.name": "Chèque",
                "data.order.currency": "AUD",
            },
            champs_a_retirer=["data.order.email"],
        )

        reponse = self._poster_avec_la_cle_dans_l_adresse(contenu)

        self.assertEqual(reponse.status_code, 200)
        self._verifier_que_rien_n_a_ete_fait()

    # ------------------------------------------------------------------
    # 5. Format OFN : le contenu d'une commande TiBillet
    # / OFN format: a TiBillet order's content
    # ------------------------------------------------------------------

    def test_champ_manquant_dans_une_commande_ofn_tibillet_repond_400(self):
        """Un cas par champ manquant. / One case per missing field."""
        champs_obligatoires = [
            "data.order.number",
            "data.order.email",
            "data.order.outstanding_balance",
            "data.order.currency",
            "data.enterprise.name",
        ]
        for champ_retire in champs_obligatoires:
            with self.subTest(champ_retire=champ_retire):
                contenu = _contenu_ofn(champs_a_retirer=[champ_retire])

                reponse = self._poster_avec_la_cle_dans_l_adresse(contenu)

                self.assertEqual(reponse.status_code, 400)
                self._verifier_que_rien_n_a_ete_fait()

    def test_valeur_invalide_dans_une_commande_ofn_tibillet_repond_400(self):
        """Un cas par valeur invalide. / One case per invalid value."""
        changements_invalides = [
            {"data.order.email": "pas-une-adresse"},
            {"data.order.outstanding_balance": "vingt euros"},
            {"data.order.outstanding_balance": "0"},
            {"data.order.outstanding_balance": "-5.00"},
            {"data.order.outstanding_balance": "10000.00"},
            {"data.order.outstanding_balance": "20.005"},
            {"data.order.currency": "AUD"},
        ]
        for changement in changements_invalides:
            with self.subTest(changement=changement):
                contenu = _contenu_ofn(changements=changement)

                reponse = self._poster_avec_la_cle_dans_l_adresse(contenu)

                self.assertEqual(reponse.status_code, 400)
                self._verifier_que_rien_n_a_ete_fait()

    # ------------------------------------------------------------------
    # 6. Format OFN : la commande acceptée / OFN format: the accepted order
    # ------------------------------------------------------------------

    def test_commande_ofn_tibillet_valide_cree_la_demande_et_lance_la_tache(self):
        """
        La référence est le numéro de commande OFN. Le libellé nomme l'entreprise.
        / The reference is the OFN order number; the label names the enterprise.
        """
        reponse = self._poster_avec_la_cle_dans_l_adresse(_contenu_ofn())

        self.assertEqual(reponse.status_code, 201)

        self.assertEqual(self._nombre_de_demandes(), 1)
        demande = DemandeDePaiement.objects.get(reference=NUMERO_DE_COMMANDE_OFN)
        self.assertEqual(demande.montant, Decimal("20.00"))
        self.assertEqual(demande.email, "test@example.com")
        self.assertIn("TEST Enterprise", demande.libelle)
        self.assertIsNone(demande.utilisateur)
        self.assertEqual(demande.statut, DemandeDePaiement.PAYMENT_DUE)
        self.assertIsNone(demande.date_envoi)
        self.assertEqual(demande.cle_api, self.cle_externe_avec_le_droit)

        self.tache_simulee.delay.assert_called_once_with(str(demande.uuid))
        self._verifier_la_reponse_de_la_demande(reponse, demande)

    def test_commande_ofn_creee_cree_sa_ligne_de_paiement_qrcode(self):
        """
        Une commande OFN crée aussi sa ligne de paiement QR, de même uuid, au
        montant du solde dû (20,00 €) en centimes.
        / An OFN order also creates its QR payment line, same uuid, 20.00 €.
        """
        reponse = self._poster_avec_la_cle_dans_l_adresse(_contenu_ofn())

        self.assertEqual(reponse.status_code, 201)
        demande = DemandeDePaiement.objects.get(reference=NUMERO_DE_COMMANDE_OFN)
        self._verifier_la_ligne_de_paiement_qrcode(demande, montant_en_centimes=2000)

    def test_contenu_ofn_avec_la_cle_dans_l_en_tete_cree_la_demande(self):
        """
        Ce qui se passera quand OFN saura envoyer l'en-tête `Authorization` : le
        même contenu, sur l'adresse normale.
        / What will happen once OFN can send the header: same content, normal address.
        """
        reponse = self._poster_avec_la_cle_dans_l_en_tete(_contenu_ofn())

        self.assertEqual(reponse.status_code, 201)
        self.assertEqual(self._nombre_de_demandes(), 1)
        self.assertEqual(self._nombre_de_taches_lancees(), 1)

    # ------------------------------------------------------------------
    # 7. Format OFN : les doublons / OFN format: duplicates
    # ------------------------------------------------------------------

    def test_meme_webhook_ofn_recu_deux_fois_repond_200_avec_la_meme_reponse(self):
        """
        OFN renvoie un webhook en cas d'échec : le second envoi est reconnu.
        / OFN retries on failure: the second delivery is recognised.
        """
        premiere_reponse = self._poster_avec_la_cle_dans_l_adresse(_contenu_ofn())
        seconde_reponse = self._poster_avec_la_cle_dans_l_adresse(_contenu_ofn())

        self.assertEqual(premiere_reponse.status_code, 201)
        self.assertEqual(seconde_reponse.status_code, 200)
        self.assertEqual(seconde_reponse.json(), premiere_reponse.json())
        self.assertEqual(self._nombre_de_demandes(), 1)
        self.assertEqual(self._nombre_de_taches_lancees(), 1)

    def test_meme_commande_ofn_autre_montant_garde_la_demande_et_avertit(self):
        """
        La commande a peut-être été modifiée dans OFN. La demande ne change pas,
        mais on le signale dans les logs.
        / The order may have changed in OFN. The request stays; a warning is logged.
        """
        self._poster_avec_la_cle_dans_l_adresse(_contenu_ofn())
        contenu_avec_un_autre_montant = _contenu_ofn(
            changements={"data.order.outstanding_balance": "35.50"},
        )

        with self.assertLogs(JOURNAL_DE_LA_VUE, level="WARNING"):
            reponse = self._poster_avec_la_cle_dans_l_adresse(contenu_avec_un_autre_montant)

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(self._nombre_de_demandes(), 1)
        demande = DemandeDePaiement.objects.get(reference=NUMERO_DE_COMMANDE_OFN)
        self.assertEqual(demande.montant, Decimal("20.00"))
        self.assertEqual(self._nombre_de_taches_lancees(), 1)

    def test_meme_commande_ofn_autre_email_garde_la_demande_et_avertit(self):
        """Même règle que pour le montant. / Same rule as for the amount."""
        self._poster_avec_la_cle_dans_l_adresse(_contenu_ofn())
        contenu_avec_un_autre_email = _contenu_ofn(
            changements={"data.order.email": "autre@example.com"},
        )

        with self.assertLogs(JOURNAL_DE_LA_VUE, level="WARNING"):
            reponse = self._poster_avec_la_cle_dans_l_adresse(contenu_avec_un_autre_email)

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(self._nombre_de_demandes(), 1)
        demande = DemandeDePaiement.objects.get(reference=NUMERO_DE_COMMANDE_OFN)
        self.assertEqual(demande.email, "test@example.com")
        self.assertEqual(self._nombre_de_taches_lancees(), 1)

    def test_commande_ofn_deja_payee_repond_200_et_ne_relance_rien(self):
        """
        La demande existe déjà et elle est payée : le webhook est un doublon comme
        un autre. La réponse donne le statut payé (PaymentComplete).
        / The request already exists and is paid: just another duplicate.
        """
        DemandeDePaiement.objects.create(
            reference=NUMERO_DE_COMMANDE_OFN,
            montant=Decimal("20.00"),
            email="test@example.com",
            libelle="Votre commande chez TEST Enterprise",
            statut=DemandeDePaiement.PAYMENT_COMPLETE,
        )

        reponse = self._poster_avec_la_cle_dans_l_adresse(_contenu_ofn())

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(self._nombre_de_demandes(), 1)
        demande = DemandeDePaiement.objects.get(reference=NUMERO_DE_COMMANDE_OFN)
        self.assertEqual(demande.statut, DemandeDePaiement.PAYMENT_COMPLETE)
        self.assertEqual(self._nombre_de_taches_lancees(), 0)
        self._verifier_la_reponse_de_la_demande(reponse, demande)


class TestTacheEnvoyerLaDemandeDePaiement(FastTenantTestCase):
    """
    La tâche Celery `envoyer_la_demande_de_paiement`, appelée directement comme une
    fonction : elle tourne tout de suite, dans le lieu de test.
    / The Celery task, called directly as a function, in the test venue.

    Chaque demande est créée directement en base, sans passer par l'API.
    / Each request is created directly in the database, not through the API.
    """

    @classmethod
    def get_test_schema_name(cls):
        # Le même lieu de test que la classe de la vue. / Same test venue as the view class.
        return "test_api_v2_payment_requests"

    @classmethod
    def get_test_tenant_domain(cls):
        return DOMAINE_DU_LIEU_DE_TEST

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test demandes de paiement"

    def setUp(self):
        """
        Le lieu de test, avec une configuration modifiée mais JAMAIS sauvée
        (tests/PIEGES.md 13.5).
        / The test venue, with a modified but NEVER saved configuration.
        """
        # `set_tenant` et pas `schema_context` : le lien de paiement lit le domaine
        # du lieu dans `connection.tenant` (tests/PIEGES.md, FakeTenant).
        # / `set_tenant`, not `schema_context`: the link reads the tenant's domain.
        connection.set_tenant(self.tenant)

        self.configuration = Configuration.get_solo()
        self.configuration.currency_code = "EUR"
        self.configuration.organisation = "Lieu de test des demandes de paiement"
        simulacre_de_la_configuration = patch.object(
            Configuration, "get_solo", return_value=self.configuration,
        )
        simulacre_de_la_configuration.start()
        self.addCleanup(simulacre_de_la_configuration.stop)

        # La boîte de test commence vide. / The test outbox starts empty.
        mail.outbox = []

    # ------------------------------------------------------------------
    # Outils du test / Test helpers
    # ------------------------------------------------------------------

    def _creer_une_demande(self, **changements):
        """
        Une demande neuve, avec une référence et un e-mail uniques.
        Les champs de `changements` remplacent les valeurs par défaut.
        / A new request with a unique reference and e-mail.
        """
        code_unique = identifiant_unique()
        champs_de_la_demande = {
            "reference": f"FACT-{code_unique}",
            "montant": Decimal("20.00"),
            "email": f"client-{code_unique}@example.com",
            "libelle": "Votre commande chez TEST Enterprise",
        }
        for nom_du_champ, valeur in changements.items():
            champs_de_la_demande[nom_du_champ] = valeur
        return DemandeDePaiement.objects.create(**champs_de_la_demande)

    def _creer_un_utilisateur(self, email, adresse_invalide=False):
        """
        Un compte qui existe déjà avant la tâche.
        / An account that exists before the task runs.
        """
        return TibilletUser.objects.create(
            email=email,
            username=email,
            espece=TibilletUser.TYPE_HUM,
            email_error=adresse_invalide,
        )

    def _lancer_la_tache(self, demande):
        """
        Appelle la tâche comme une fonction, avec l'uuid en texte comme le fait la
        vue. / Calls the task as a function, with the uuid as text like the view.
        """
        envoyer_la_demande_de_paiement(str(demande.uuid))

    # ------------------------------------------------------------------
    # Le compte du client / The customer's account
    # ------------------------------------------------------------------

    def test_email_inconnu_cree_le_compte_et_le_rattache_a_la_demande(self):
        """
        Personne n'a cet e-mail : la tâche crée un compte inactif et le rattache.
        Un seul e-mail part : celui de la demande. Pas d'e-mail de validation.
        / Unknown e-mail: an inactive account is created and attached. Only one
        e-mail is sent: the payment one, no validation e-mail.
        """
        demande = self._creer_une_demande()

        self._lancer_la_tache(demande)

        demande.refresh_from_db()
        compte_cree = TibilletUser.objects.get(email=demande.email)
        self.assertEqual(demande.utilisateur, compte_cree)
        self.assertFalse(compte_cree.is_active)
        self.assertEqual(len(mail.outbox), 1)

    def test_email_connu_rattache_le_compte_existant(self):
        """
        Un compte a déjà cet e-mail : c'est lui qui est rattaché. Aucun autre compte
        n'est créé.
        / Known e-mail: the existing account is attached, no new account.
        """
        demande = self._creer_une_demande()
        compte_existant = self._creer_un_utilisateur(demande.email)

        self._lancer_la_tache(demande)

        demande.refresh_from_db()
        self.assertEqual(demande.utilisateur, compte_existant)
        self.assertEqual(TibilletUser.objects.filter(email=demande.email).count(), 1)

    def test_adresse_connue_comme_invalide_n_envoie_rien_et_avertit(self):
        """
        Un envoi précédent vers cette adresse a échoué (`email_error`). La tâche
        n'envoie rien et ne remplit rien. Elle avertit dans les logs, avec le domaine
        seulement : jamais l'adresse entière dans les logs.
        / Address known as invalid: nothing sent, nothing filled. A warning with the
        domain only, never the full address.
        """
        demande = self._creer_une_demande()
        self._creer_un_utilisateur(demande.email, adresse_invalide=True)

        with self.assertLogs(JOURNAL_DE_LA_TACHE, level="WARNING") as journal:
            self._lancer_la_tache(demande)

        demande.refresh_from_db()
        self.assertEqual(len(mail.outbox), 0)
        self.assertIsNone(demande.utilisateur)
        self.assertIsNone(demande.date_envoi)
        self.assertEqual(demande.statut, DemandeDePaiement.PAYMENT_DUE)

        tout_le_journal = "\n".join(journal.output)
        self.assertIn("@example.com", tout_le_journal)
        self.assertNotIn(demande.email, tout_le_journal)

    # ------------------------------------------------------------------
    # L'e-mail / The e-mail
    # ------------------------------------------------------------------

    def test_l_email_part_vers_le_client_avec_le_lien_le_montant_la_reference_et_le_libelle(self):
        """
        L'e-mail part vers l'adresse de la demande. Son sujet nomme le lieu. Son
        contenu HTML donne le lien de paiement, le montant, la devise, la référence et
        le libellé.
        / The e-mail goes to the request's address, names the venue in its subject,
        and shows the link, amount, currency, reference and label.
        """
        demande = self._creer_une_demande()

        self._lancer_la_tache(demande)

        self.assertEqual(len(mail.outbox), 1)
        email_envoye = mail.outbox[0]
        self.assertEqual(email_envoye.to, [demande.email])
        self.assertIn(self.configuration.organisation, email_envoye.subject)

        contenu_html = email_envoye.alternatives[0][0]
        self.assertIn(demande.lien_de_paiement(), contenu_html)
        self.assertIn("20.00", contenu_html)
        self.assertIn("EUR", contenu_html)
        self.assertIn(demande.reference, contenu_html)
        self.assertIn(demande.libelle, contenu_html)

    def test_date_envoi_est_remplie_apres_l_envoi(self):
        """
        Une fois l'e-mail parti, `date_envoi` donne le moment de l'envoi.
        / Once the e-mail is sent, `date_envoi` holds the sending time.
        """
        demande = self._creer_une_demande()
        moment_avant_la_tache = timezone.now()

        self._lancer_la_tache(demande)

        moment_apres_la_tache = timezone.now()
        demande.refresh_from_db()
        self.assertIsNotNone(demande.date_envoi)
        self.assertGreaterEqual(demande.date_envoi, moment_avant_la_tache)
        self.assertLessEqual(demande.date_envoi, moment_apres_la_tache)

    def test_demande_deja_envoyee_n_envoie_rien_de_plus(self):
        """
        `date_envoi` est déjà remplie : la tâche a été relancée. Elle s'arrête tout
        de suite : aucun e-mail, rien ne change, pas même le compte.
        / Already sent (the task was retried): it stops at once, nothing changes.
        """
        date_du_premier_envoi = timezone.now() - timedelta(hours=1)
        demande = self._creer_une_demande(date_envoi=date_du_premier_envoi)

        self._lancer_la_tache(demande)

        demande.refresh_from_db()
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(demande.date_envoi, date_du_premier_envoi)
        self.assertIsNone(demande.utilisateur)

    # ------------------------------------------------------------------
    # Les erreurs / Errors
    # ------------------------------------------------------------------

    def test_demande_introuvable_ne_plante_pas_et_ecrit_une_erreur(self):
        """
        Aucune demande n'a cet uuid : la tâche écrit une erreur et s'arrête.
        / No request with this uuid: the task logs an error and stops.
        """
        uuid_inconnu = str(uuid4())

        with self.assertLogs(JOURNAL_DE_LA_TACHE, level="ERROR"):
            envoyer_la_demande_de_paiement(uuid_inconnu)

        self.assertEqual(len(mail.outbox), 0)

    def test_echec_de_l_envoi_laisse_date_envoi_vide_et_ecrit_une_erreur(self):
        """
        Le serveur d'e-mail refuse l'envoi. La tâche ne plante pas et écrit une
        erreur. Le compte reste rattaché, car il l'est avant l'envoi. `date_envoi`
        reste vide : un nouvel essai pourra envoyer l'e-mail.
        / The mail server fails. No crash, an error is logged. The account stays
        attached; `date_envoi` stays empty so a new attempt can send the e-mail.
        """
        demande = self._creer_une_demande()
        envoi_qui_echoue = patch(
            "BaseBillet.tasks.CeleryMailerClass.send",
            side_effect=smtplib.SMTPException("Serveur d'e-mail indisponible"),
        )

        with envoi_qui_echoue:
            with self.assertLogs(JOURNAL_DE_LA_TACHE, level="ERROR"):
                self._lancer_la_tache(demande)

        demande.refresh_from_db()
        self.assertIsNotNone(demande.utilisateur)
        self.assertIsNone(demande.date_envoi)
