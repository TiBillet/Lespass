"""
BaseBillet/views_ofn.py

Le webhook OpenFoodNetwork (CoopCircuit) `order.balance_due`.
/ The OpenFoodNetwork (CoopCircuit) `order.balance_due` webhook.

Un client de CoopCircuit commande avec le moyen de paiement « TiBillet ». OFN envoie
alors un POST JSON à l'adresse du lieu : api/webhooks/ofn/<jeton>/. Cette vue vérifie
le contenu, crée un lien de paiement, puis lance la tâche Celery qui l'envoie par
e-mail au client.
/ A CoopCircuit customer orders with the "TiBillet" payment method. OFN POSTs JSON to
the venue's address. This view checks the content, creates a payment link, then
starts the Celery task that e-mails it to the customer.

OFN renvoie le webhook dès que la réponse n'est pas 2xx (même un 4xx). Chaque code
de réponse est donc choisi exprès :
/ OFN retries on any non-2xx answer, so each status code is chosen on purpose:
- 404 : jeton faux, ou webhook désactivé pour le lieu ;
- 400 : contenu invalide ;
- 200 : reçu mais rien à faire (autre événement, autre moyen de paiement, doublon) ;
- 202 : lien créé, envoi de l'e-mail lancé.

Tests : tests/pytest/test_ofn_webhook.py.
"""

import hmac
import logging
from decimal import Decimal

from django.db import transaction
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.response import Response

from BaseBillet.models import Configuration, LienPaiementOFN
from BaseBillet.tasks import envoyer_le_lien_de_paiement_ofn

logger = logging.getLogger(__name__)

# Le seul événement OFN traité ici. / The only OFN event handled here.
EVENEMENT_SOLDE_A_PAYER = "order.balance_due"

# Le nom du moyen de paiement dans OFN. Comparaison exacte, casse comprise.
# Provisoire : le vrai nom reste à confirmer avec CoopCircuit.
# / The payment method name in OFN. Exact, case-sensitive match. Temporary.
NOM_DU_MOYEN_DE_PAIEMENT_TIBILLET = "TiBillet"


# ----------------------------------------------------------------------
# L'enveloppe : ce qu'on lit AVANT de savoir si la commande nous concerne.
# / The envelope: what is read BEFORE knowing whether the order concerns us.
# ----------------------------------------------------------------------


class MoyenDePaiementOFNSerializer(serializers.Serializer):
    name = serializers.CharField()


class DonneesDeLEnveloppeOFNSerializer(serializers.Serializer):
    payment_method = MoyenDePaiementOFNSerializer()


class EnveloppeWebhookOFNSerializer(serializers.Serializer):
    """
    On ne lit ici que le strict nécessaire pour décider si le webhook nous
    concerne. Une commande d'un autre moyen de paiement doit recevoir 200 même si
    le reste de son contenu est invalide : sinon OFN la renverrait pour rien.
    / Only what is needed to decide whether the webhook concerns us. An order with
    another payment method gets 200 even if the rest is invalid.
    """

    id = serializers.CharField()
    event = serializers.CharField()
    at = serializers.CharField()
    data = DonneesDeLEnveloppeOFNSerializer()


# ----------------------------------------------------------------------
# La commande : lue seulement quand elle est payée avec TiBillet.
# / The order: read only when it is paid with TiBillet.
# ----------------------------------------------------------------------


class CommandeOFNSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=50)
    email = serializers.EmailField()

    # Le reste à payer. Les bornes refusent un montant nul, négatif, trop grand ou
    # avec plus de deux décimales. Elles suivent le champ `LienPaiementOFN.montant`.
    # / The amount due. The bounds refuse zero, negative, too large, or more than
    # two decimals. They match the `LienPaiementOFN.montant` field.
    outstanding_balance = serializers.DecimalField(
        max_digits=6,
        decimal_places=2,
        min_value=Decimal("0.01"),
        max_value=Decimal("9999.99"),
    )

    currency = serializers.CharField(max_length=3)


class EntrepriseOFNSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)


class CommandeTiBilletOFNSerializer(serializers.Serializer):
    """
    Le champ `data` d'une commande payée avec TiBillet. Tout ce qui pourrait faire
    échouer la suite est refusé ici, avant de créer le lien.
    Attend `devise_du_lieu` dans le contexte.
    / The `data` field of a TiBillet order. Anything that could break the next
    steps is refused here. Expects `devise_du_lieu` in the context.
    """

    order = CommandeOFNSerializer()
    enterprise = EntrepriseOFNSerializer()

    def validate(self, donnees):
        # Le lieu encaisse dans sa propre devise : on ne convertit pas.
        # / The venue is paid in its own currency: no conversion.
        devise_de_la_commande = donnees["order"]["currency"]
        devise_du_lieu = self.context["devise_du_lieu"]
        if devise_de_la_commande != devise_du_lieu:
            raise serializers.ValidationError(
                f"Devise {devise_de_la_commande} différente de celle du lieu "
                f"({devise_du_lieu})."
            )
        return donnees


# ----------------------------------------------------------------------
# La vue / The view
# ----------------------------------------------------------------------


class OFNWebhookViewSet(viewsets.ViewSet):
    """
    Reçoit le webhook OFN. Seul POST est relié (BaseBillet/urls.py) : un GET
    reçoit 405.
    / Receives the OFN webhook. Only POST is wired: a GET gets 405.
    """

    # Pas de session ni de compte : OFN n'est pas connecté. C'est le jeton de
    # l'adresse qui prouve l'origine de l'appel. Sans authentification par
    # session, DRF ne demande pas non plus de jeton CSRF.
    # / No session or account: OFN is not logged in. The address token proves
    # where the call comes from. Without session auth, DRF asks for no CSRF token.
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def create(self, request, jeton=None):
        configuration = Configuration.get_solo()

        # 1. Le jeton. Le convertisseur `uuid` de l'adresse a déjà refusé un jeton
        # mal formé. `compare_digest` prend le même temps que les jetons se
        # ressemblent ou non : on ne peut pas deviner le jeton en mesurant.
        # / 1. The token. `compare_digest` takes the same time whatever the
        # tokens, so the token cannot be guessed by timing the answers.
        jeton_du_lieu = configuration.jeton_webhook_ofn
        if jeton_du_lieu is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if not hmac.compare_digest(str(jeton_du_lieu), str(jeton)):
            logger.warning("Webhook OFN : jeton faux.")
            return Response(status=status.HTTP_404_NOT_FOUND)

        # 2. L'enveloppe. / 2. The envelope.
        enveloppe = EnveloppeWebhookOFNSerializer(data=request.data)
        if not enveloppe.is_valid():
            logger.warning(f"Webhook OFN : enveloppe invalide : {enveloppe.errors}")
            return Response(enveloppe.errors, status=status.HTTP_400_BAD_REQUEST)

        identifiant_du_webhook = enveloppe.validated_data["id"]

        # 3. Un autre type de webhook : reçu, mais rien à faire.
        # / 3. Another webhook type: received, nothing to do.
        evenement = enveloppe.validated_data["event"]
        if evenement != EVENEMENT_SOLDE_A_PAYER:
            logger.info(
                f"Webhook OFN {identifiant_du_webhook} : événement {evenement} ignoré."
            )
            return Response(status=status.HTTP_200_OK)

        # 4. Un autre moyen de paiement : la commande ne nous concerne pas.
        # / 4. Another payment method: the order is not for us.
        nom_du_moyen_de_paiement = enveloppe.validated_data["data"]["payment_method"]["name"]
        if nom_du_moyen_de_paiement != NOM_DU_MOYEN_DE_PAIEMENT_TIBILLET:
            logger.info(
                f"Webhook OFN {identifiant_du_webhook} : moyen de paiement "
                f"{nom_du_moyen_de_paiement} ignoré."
            )
            return Response(status=status.HTTP_200_OK)

        # 5. Le reste du contenu, maintenant qu'on sait que la commande nous concerne.
        # / 5. The rest of the content, now that the order concerns us.
        commande_tibillet = CommandeTiBilletOFNSerializer(
            data=request.data["data"],
            context={"devise_du_lieu": configuration.currency_code},
        )
        if not commande_tibillet.is_valid():
            logger.warning(
                f"Webhook OFN {identifiant_du_webhook} : commande invalide : "
                f"{commande_tibillet.errors}"
            )
            return Response(commande_tibillet.errors, status=status.HTTP_400_BAD_REQUEST)

        commande = commande_tibillet.validated_data["order"]
        entreprise = commande_tibillet.validated_data["enterprise"]
        numero_de_commande = commande["number"]
        montant = commande["outstanding_balance"]
        email = commande["email"]

        # 6. Un lien par commande. Si OFN renvoie le même webhook, on retrouve le
        # lien existant au lieu d'en créer un second. Le lien ne change pas.
        # / 6. One link per order. A resent webhook finds the existing link.
        lien, lien_cree = LienPaiementOFN.objects.get_or_create(
            numero_de_commande=numero_de_commande,
            defaults={
                "montant": montant,
                "email": email,
                "nom_entreprise": entreprise["name"],
            },
        )

        if not lien_cree:
            # La commande a peut-être été modifiée dans OFN après le premier
            # envoi. On garde le lien tel quel, mais on le signale.
            # / The order may have changed in OFN. The link stays; we warn.
            if lien.montant != montant:
                logger.warning(
                    f"Webhook OFN {identifiant_du_webhook} : commande "
                    f"{numero_de_commande} déjà reçue avec un autre montant "
                    f"({lien.montant} puis {montant}). Lien inchangé."
                )
            if lien.email != email:
                logger.warning(
                    f"Webhook OFN {identifiant_du_webhook} : commande "
                    f"{numero_de_commande} déjà reçue avec un autre e-mail. "
                    f"Lien inchangé."
                )
            return Response(status=status.HTTP_200_OK)

        # 7. Le lien est neuf : on lance l'envoi. `on_commit` attend que le lien
        # soit bien enregistré, sinon la tâche pourrait le chercher trop tôt.
        # / 7. New link: start the sending. `on_commit` waits until the link is
        # saved, or the task could look for it too early.
        uuid_du_lien = str(lien.uuid)
        transaction.on_commit(lambda: envoyer_le_lien_de_paiement_ofn.delay(uuid_du_lien))

        logger.info(
            f"Webhook OFN {identifiant_du_webhook} : lien {uuid_du_lien} créé pour "
            f"la commande {numero_de_commande}."
        )
        return Response(status=status.HTTP_202_ACCEPTED)
