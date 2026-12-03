"""
tests/pytest/test_ofn_webhook.py

Teste le webhook OpenFoodNetwork (CoopCircuit) `order.balance_due` : en particulier ce que la vue
répond à OFN.
Test the OpenFoodNetwork (CoopCircuit) `order.balance_due` webhook: especially what the
view answers to OFN.

POURQUOI CE WEBHOOK / WHY THIS WEBHOOK
--------------------------------------
Un client de CoopCircuit passe une commande avec le moyen de paiement « TiBillet ».
OFN prévient alors Lespass par un POST JSON. Lespass crée un lien de paiement, puis
une tâche Celery envoie ce lien par e-mail au client.
/ A CoopCircuit customer orders with the "TiBillet" payment method. OFN POSTs JSON to
Lespass, which creates a payment link; a Celery task e-mails it to the customer.

OFN renvoie le webhook dès que la réponse n'est pas 2xx (même un 4xx). Le code de
réponse est donc une vraie décision, et c'est ce que ces tests vérifient.
/ OFN retries on any non-2xx answer, so the status code is a real decision.

RÈGLES MÉTIER TESTÉES, DANS L'ORDRE DES VÉRIFICATIONS
/ BUSINESS RULES TESTED, IN CHECK ORDER
-----------------------------------------------------
1. Jeton absent, mal formé ou faux (ou lieu sans jeton) → 404.
2. Enveloppe illisible (`id`, `event`, `at`, `data.payment_method.name`) → 400.
3. `event` différent de `order.balance_due` → 200, rien n'est fait.
4. `payment_method.name` différent de "TiBillet" (comparaison exacte) → 200. Une
   commande qui ne nous concerne pas reçoit 200 MÊME si le reste du contenu est
   invalide : sinon OFN la renverrait plusieurs fois.
5. Reste du contenu invalide (champ manquant, e-mail invalide, montant illisible,
   ≤ 0, > 9 999,99 ou avec plus de deux décimales, devise différente de celle du
   lieu) → 400.
6. Commande déjà reçue → 200, le lien ne change pas. Avertissement dans les logs si
   le montant ou l'e-mail diffère.
7. Sinon → lien créé au statut A_ENVOYER, sans utilisateur, tâche lancée une fois
   avec l'uuid du lien → 202.
8. GET → 405.

LE CONTRAT LU PAR CES TESTS (ce code n'existe pas encore : TDD)
/ THE CONTRACT READ BY THESE TESTS (not written yet: TDD)
---------------------------------------------------------------
- Adresse : `api/webhooks/ofn/<uuid:jeton>/` (nom `ofn_webhook`, BaseBillet/urls.py).
- `Configuration.jeton_webhook_ofn` : UUID, vide = fonctionnalité désactivée.
- `BaseBillet.models.LienPaiementOFN` : `uuid`, `numero_de_commande` (unique),
  `montant` (Decimal), `email`, `nom_entreprise`, `utilisateur` (nullable),
  `statut`, avec les constantes `A_ENVOYER`, `ENVOYE`, `PAYE`.
- `BaseBillet/views_ofn.py` : la vue `OFNWebhookViewSet.create()`, son journal
  `logging.getLogger(__name__)`, et la tâche `envoyer_le_lien_de_paiement_ofn`
  importée dans ce module.

LES SIMULACRES / THE FAKES
--------------------------
- `envoyer_le_lien_de_paiement_ofn` : simulée LÀ OÙ la vue la lit
  (`BaseBillet.views_ofn`). On compte ses `.delay(...)` sans l'exécuter : la tâche
  sera testée à part (lot 2).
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
    make test ARGS="tests/pytest/test_ofn_webhook.py"
Un seul test / One test:
    make test ARGS="tests/pytest/test_ofn_webhook.py -k doublon"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django

django.setup()

import copy
import uuid
from decimal import Decimal
from unittest.mock import patch

from django.db import connection
from django_tenants.test.cases import FastTenantTestCase
from rest_framework.test import APIClient

from BaseBillet.models import Configuration, LienPaiementOFN

DOMAINE_DU_LIEU_DE_TEST = "test-ofn-webhook.tibillet.localhost"

# Le jeton secret du lieu de test. Fixe, pour que les adresses se lisent facilement.
# / The test venue's secret token. Fixed, so the addresses are easy to read.
JETON_DU_LIEU = uuid.UUID("0f0f0f0f-1111-4222-8333-444455556666")

# L'endroit où la vue lit la tâche : c'est là qu'on la simule.
# / Where the view looks the task up: that is where it is mocked.
TACHE_LUE_PAR_LA_VUE = "BaseBillet.views_ofn.envoyer_le_lien_de_paiement_ofn"

# Le journal de la vue. / The view's logger.
JOURNAL_DE_LA_VUE = "BaseBillet.views_ofn"

NUMERO_DE_COMMANDE = "R555555555"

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
            "number": NUMERO_DE_COMMANDE,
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


def _contenu_ofn(changements=None, champs_a_retirer=None):
    """
    Une copie du contenu d'exemple, avec quelques champs changés ou retirés.
    Les champs sont désignés par leur chemin : "data.order.currency".
    / A copy of the sample content, with some fields changed or removed.

    Exemple / Example:
        _contenu_ofn(changements={"data.order.currency": "AUD"})
        _contenu_ofn(champs_a_retirer=["data.order.email"])
    """
    contenu = copy.deepcopy(CONTENU_OFN_D_EXEMPLE)

    if changements is not None:
        for chemin, nouvelle_valeur in changements.items():
            parent, nom_du_champ = _trouver_le_parent(contenu, chemin)
            parent[nom_du_champ] = nouvelle_valeur

    if champs_a_retirer is not None:
        for chemin in champs_a_retirer:
            parent, nom_du_champ = _trouver_le_parent(contenu, chemin)
            del parent[nom_du_champ]

    return contenu


def _adresse_du_webhook(jeton):
    return f"/api/webhooks/ofn/{jeton}/"


class TestWebhookOFNReponsesDeLaVue(FastTenantTestCase):
    """
    Le code de réponse de la vue, les liens créés et les tâches lancées.
    / The view's status code, the links created and the tasks started.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_ofn_webhook"

    @classmethod
    def get_test_tenant_domain(cls):
        return DOMAINE_DU_LIEU_DE_TEST

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test webhook OFN"

    def setUp(self):
        """
        Le lieu de test : jeton configuré, devise EUR. La tâche Celery est simulée.
        / The test venue: token set, EUR currency. The Celery task is mocked.
        """
        # Le rollback du test précédent a rendu le `search_path` au public.
        # / The previous test's rollback returned the search_path to public.
        connection.set_tenant(self.tenant)

        # La configuration est modifiée mais JAMAIS sauvée (tests/PIEGES.md 13.5) :
        # chaque appel à `get_solo()` rend cette instance.
        # / Modified but NEVER saved; every `get_solo()` call returns this instance.
        self.configuration = Configuration.get_solo()
        self.configuration.jeton_webhook_ofn = JETON_DU_LIEU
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

        self.client = APIClient()
        self.client.defaults["HTTP_HOST"] = DOMAINE_DU_LIEU_DE_TEST

    # ------------------------------------------------------------------
    # Outils du test / Test helpers
    # ------------------------------------------------------------------

    def _poster(self, contenu, jeton=JETON_DU_LIEU):
        """
        Envoie le webhook comme OFN : un POST JSON. Les `on_commit` de la vue sont
        exécutés, comme après une vraie transaction.
        / Sends the webhook like OFN does. The view's on_commit callbacks run.
        """
        with self.captureOnCommitCallbacks(execute=True):
            reponse = self.client.post(
                _adresse_du_webhook(jeton), data=contenu, format="json",
            )
        return reponse

    def _nombre_de_liens(self):
        return LienPaiementOFN.objects.count()

    def _nombre_de_taches_lancees(self):
        return self.tache_simulee.delay.call_count

    def _verifier_que_rien_n_a_ete_fait(self):
        self.assertEqual(self._nombre_de_liens(), 0)
        self.assertEqual(self._nombre_de_taches_lancees(), 0)

    # ------------------------------------------------------------------
    # 1. Le jeton / The token
    # ------------------------------------------------------------------

    def test_jeton_faux_repond_404_et_ne_fait_rien(self):
        """
        Un UUID valide, mais pas celui du lieu. La réponse ne doit pas révéler que
        l'adresse existe. / A valid UUID, but not the venue's.
        """
        reponse = self._poster(_contenu_ofn(), jeton=uuid.uuid4())

        self.assertEqual(reponse.status_code, 404)
        self._verifier_que_rien_n_a_ete_fait()

    def test_jeton_mal_forme_repond_404_et_ne_fait_rien(self):
        """Le convertisseur `uuid` de l'adresse refuse ce jeton. / Not a UUID."""
        reponse = self._poster(_contenu_ofn(), jeton="pas-un-uuid")

        self.assertEqual(reponse.status_code, 404)
        self._verifier_que_rien_n_a_ete_fait()

    def test_lieu_sans_jeton_configure_repond_404(self):
        """
        Sans jeton, la fonctionnalité est désactivée pour le lieu : même le jeton
        qui marchait avant est refusé.
        / No token: the feature is off for the venue.
        """
        self.configuration.jeton_webhook_ofn = None

        reponse = self._poster(_contenu_ofn())

        self.assertEqual(reponse.status_code, 404)
        self._verifier_que_rien_n_a_ete_fait()

    # ------------------------------------------------------------------
    # 2. L'enveloppe / The envelope
    # ------------------------------------------------------------------

    def test_enveloppe_illisible_repond_400(self):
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

                reponse = self._poster(contenu)

                self.assertEqual(reponse.status_code, 400)
                self._verifier_que_rien_n_a_ete_fait()

    # ------------------------------------------------------------------
    # 3. Les webhooks qui ne nous concernent pas / Webhooks not for us
    # ------------------------------------------------------------------

    def test_autre_type_de_webhook_repond_200_et_ne_fait_rien(self):
        """
        Un webhook OFN mal configuré (par exemple un changement de paiement) est
        reçu mais ignoré. / A misconfigured OFN webhook is received but ignored.
        """
        contenu = _contenu_ofn(changements={"event": "payment.completed"})

        reponse = self._poster(contenu)

        self.assertEqual(reponse.status_code, 200)
        self._verifier_que_rien_n_a_ete_fait()

    def test_autre_moyen_de_paiement_repond_200_et_ne_fait_rien(self):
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

                reponse = self._poster(contenu)

                self.assertEqual(reponse.status_code, 200)
                self._verifier_que_rien_n_a_ete_fait()

    def test_autre_moyen_de_paiement_et_contenu_invalide_repond_200(self):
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

        reponse = self._poster(contenu)

        self.assertEqual(reponse.status_code, 200)
        self._verifier_que_rien_n_a_ete_fait()

    # ------------------------------------------------------------------
    # 4. Le contenu d'une commande TiBillet / A TiBillet order's content
    # ------------------------------------------------------------------

    def test_champ_manquant_dans_une_commande_tibillet_repond_400(self):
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

                reponse = self._poster(contenu)

                self.assertEqual(reponse.status_code, 400)
                self._verifier_que_rien_n_a_ete_fait()

    def test_valeur_invalide_dans_une_commande_tibillet_repond_400(self):
        """
        Tout ce qui pourrait faire échouer le traitement est refusé ici, avant de
        créer le lien. Un cas par valeur invalide.
        / Anything that could break the processing is refused here.
        """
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

                reponse = self._poster(contenu)

                self.assertEqual(reponse.status_code, 400)
                self._verifier_que_rien_n_a_ete_fait()

    # ------------------------------------------------------------------
    # 5. La commande acceptée / The accepted order
    # ------------------------------------------------------------------

    def test_commande_tibillet_valide_cree_le_lien_et_lance_la_tache(self):
        """
        202 : le lien est créé SANS utilisateur (la tâche le trouvera ou le créera),
        au statut A_ENVOYER. La tâche reçoit seulement l'uuid du lien.
        / 202: link created without a user, status A_ENVOYER; task gets the uuid.
        """
        reponse = self._poster(_contenu_ofn())

        self.assertEqual(reponse.status_code, 202)

        self.assertEqual(self._nombre_de_liens(), 1)
        lien = LienPaiementOFN.objects.get(numero_de_commande=NUMERO_DE_COMMANDE)
        self.assertEqual(lien.montant, Decimal("20.00"))
        self.assertEqual(lien.email, "test@example.com")
        self.assertEqual(lien.nom_entreprise, "TEST Enterprise")
        self.assertIsNone(lien.utilisateur)
        self.assertEqual(lien.statut, LienPaiementOFN.A_ENVOYER)

        self.tache_simulee.delay.assert_called_once_with(str(lien.uuid))

    # ------------------------------------------------------------------
    # 6. Les doublons / Duplicates
    # ------------------------------------------------------------------

    def test_meme_webhook_recu_deux_fois_ne_cree_qu_un_lien(self):
        """
        OFN renvoie un webhook en cas d'échec : le second envoi est reconnu.
        / OFN retries on failure: the second delivery is recognised.
        """
        premiere_reponse = self._poster(_contenu_ofn())
        seconde_reponse = self._poster(_contenu_ofn())

        self.assertEqual(premiere_reponse.status_code, 202)
        self.assertEqual(seconde_reponse.status_code, 200)
        self.assertEqual(self._nombre_de_liens(), 1)
        self.assertEqual(self._nombre_de_taches_lancees(), 1)

    def test_meme_commande_autre_montant_garde_le_lien_et_avertit(self):
        """
        La commande a peut-être été modifiée dans OFN. Le lien ne change pas, mais
        on le signale dans les logs.
        / The order may have changed in OFN. The link stays; a warning is logged.
        """
        self._poster(_contenu_ofn())
        contenu_avec_un_autre_montant = _contenu_ofn(
            changements={"data.order.outstanding_balance": "35.50"},
        )

        with self.assertLogs(JOURNAL_DE_LA_VUE, level="WARNING"):
            reponse = self._poster(contenu_avec_un_autre_montant)

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(self._nombre_de_liens(), 1)
        lien = LienPaiementOFN.objects.get(numero_de_commande=NUMERO_DE_COMMANDE)
        self.assertEqual(lien.montant, Decimal("20.00"))
        self.assertEqual(self._nombre_de_taches_lancees(), 1)

    def test_meme_commande_autre_email_garde_le_lien_et_avertit(self):
        """Même règle que pour le montant. / Same rule as for the amount."""
        self._poster(_contenu_ofn())
        contenu_avec_un_autre_email = _contenu_ofn(
            changements={"data.order.email": "autre@example.com"},
        )

        with self.assertLogs(JOURNAL_DE_LA_VUE, level="WARNING"):
            reponse = self._poster(contenu_avec_un_autre_email)

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(self._nombre_de_liens(), 1)
        lien = LienPaiementOFN.objects.get(numero_de_commande=NUMERO_DE_COMMANDE)
        self.assertEqual(lien.email, "test@example.com")
        self.assertEqual(self._nombre_de_taches_lancees(), 1)

    def test_commande_deja_payee_repond_200_et_ne_relance_rien(self):
        """
        Le lien existe déjà et il est payé : le webhook est un doublon comme un
        autre. / The link already exists and is paid: just another duplicate.
        """
        LienPaiementOFN.objects.create(
            numero_de_commande=NUMERO_DE_COMMANDE,
            montant=Decimal("20.00"),
            email="test@example.com",
            nom_entreprise="TEST Enterprise",
            statut=LienPaiementOFN.PAYE,
        )

        reponse = self._poster(_contenu_ofn())

        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(self._nombre_de_liens(), 1)
        lien = LienPaiementOFN.objects.get(numero_de_commande=NUMERO_DE_COMMANDE)
        self.assertEqual(lien.statut, LienPaiementOFN.PAYE)
        self.assertEqual(self._nombre_de_taches_lancees(), 0)

    # ------------------------------------------------------------------
    # 7. La méthode HTTP / The HTTP method
    # ------------------------------------------------------------------

    def test_get_repond_405(self):
        """OFN n'envoie que des POST. / OFN only sends POSTs."""
        reponse = self.client.get(_adresse_du_webhook(JETON_DU_LIEU))

        self.assertEqual(reponse.status_code, 405)
