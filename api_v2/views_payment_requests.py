"""
api_v2/views_payment_requests.py

Les demandes de paiement de l'API v2 : `/api/v2/payment-requests/`.
/ API v2 payment requests.

Un outil extérieur demande à Lespass d'encaisser un montant auprès d'un client.
Lespass enregistre la demande et répond avec le lien de paiement.
/ An outside tool asks Lespass to collect an amount from a customer. Lespass stores
the request and answers with the payment link.

QUI ENVOIE LE LIEN AU CLIENT / WHO GIVES THE LINK TO THE CUSTOMER :
- OFN : toujours Lespass, par e-mail (tâche Celery). Un webhook OFN part d'un serveur
  vers un autre serveur : personne d'autre ne peut prévenir le client.
- Format générique : l'outil, par défaut. Il reçoit le lien et redirige son client.
  Lespass envoie l'e-mail seulement si le contenu a `"sendEmail": true`.
/ OFN: always Lespass, by e-mail. Generic: the tool, unless `"sendEmail": true`.

DEUX ADRESSES, LE MÊME TRAVAIL / TWO ADDRESSES, SAME WORK :
- `POST /api/v2/payment-requests/` : clé dans l'en-tête `Authorization: Api-Key <clé>`.
- `POST /api/v2/payment-requests/<clé>/key/` : clé dans l'adresse. Provisoire, pour
  CoopCircuit (OpenFoodNetwork, OFN), qui ne sait pas encore envoyer d'en-tête.

DEUX FORMATS DE CONTENU / TWO CONTENT FORMATS :
- Un contenu qui a `event` ou `data.payment_method` vient d'OFN : il passe par
  l'adaptateur OFN.
- Sinon, il passe par le format générique : un schema.org/Invoice. `@context` et
  `@type` sont acceptés mais pas lus.
Chaque outil reçoit ainsi des erreurs dans son propre format.
/ Content with `event` or `data.payment_method` comes from OFN; anything else uses
the generic format. Each tool gets errors in its own format.

OFN renvoie le webhook dès que la réponse n'est pas 2xx (même un 4xx). Chaque code
de réponse est donc choisi exprès :
/ OFN retries on any non-2xx answer, so each status code is chosen on purpose:
- 403 : clé absente, fausse, ou sans le droit « Demandes de paiement » ;
- 400 : contenu invalide ;
- 200 sans contenu : OFN, webhook qui ne nous concerne pas ;
- 200 avec la demande : doublon (même référence), rien ne change ;
- 201 avec la demande : demande créée (et envoi de l'e-mail lancé si demandé).

Conception : CONCEPTION_DEV.md. Tests : tests/pytest/test_api_v2_payment_requests.py.
"""

import logging

from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from ApiBillet.permissions import get_apikey_valid, verify_api_key
from api_v2.permissions import CleApiDansLAdresse, SemanticApiKeyPermission
from api_v2.serializers_payment_requests import (
    DEBUT_DU_LIBELLE_OFN,
    EVENEMENT_SOLDE_A_PAYER,
    NOM_DU_MOYEN_DE_PAIEMENT_TIBILLET,
    CommandeTiBilletOFNSerializer,
    DemandeDePaiementSerializer,
    EnveloppeWebhookOFNSerializer,
)
from BaseBillet.models import Configuration, DemandeDePaiement
from BaseBillet.services_vente import (
    arrondir_au_centime_demi_haut,
    creer_la_ligne_de_paiement_qrcode,
)
from BaseBillet.tasks import envoyer_la_demande_de_paiement

logger = logging.getLogger(__name__)


def corps_de_la_reponse(demande, devise_du_lieu):
    """
    La réponse à une demande créée ou à un doublon : un `Invoice` schema.org, comme
    le contenu générique reçu. Elle reprend ce que Lespass a enregistré, et ajoute
    le lien de paiement et le statut. Un doublon reçoit la même réponse que la
    création : l'outil retrouve son lien.
    / The answer for a created request or a duplicate: a schema.org Invoice, like the
    generic content received. It gives back what Lespass stored, plus the payment
    link and the status. A duplicate gets the same answer as the creation.

    `paymentStatus` est le `statut` tel quel : ses valeurs sont déjà celles de
    schema.org/PaymentStatusType (`PaymentDue`, `PaymentComplete`).
    / `paymentStatus` is `statut` as is: its values are already schema.org ones.
    """
    return {
        "@context": "https://schema.org",
        "@type": "Invoice",
        "identifier": demande.reference,
        "description": demande.libelle,
        "totalPaymentDue": {
            "@type": "PriceSpecification",
            "price": str(demande.montant),
            "priceCurrency": devise_du_lieu,
        },
        "customer": {
            "@type": "Person",
            "email": demande.email,
        },
        "paymentStatus": demande.statut,
        # Le même lien que dans l'e-mail : une seule fonction le fabrique.
        # / Same link as in the e-mail: one function builds it.
        "url": demande.lien_de_paiement(),
    }


def le_contenu_vient_d_ofn(contenu):
    """
    Un contenu qui a `event` ou `data.payment_method` est traité comme un webhook
    OFN. Même incomplet : un contenu qui ressemble à OFN reçoit des erreurs au
    format OFN.
    / Content with `event` or `data.payment_method` is handled as an OFN webhook,
    even when incomplete.
    """
    if not isinstance(contenu, dict):
        return False

    if "event" in contenu:
        return True

    donnees = contenu.get("data")
    if isinstance(donnees, dict) and "payment_method" in donnees:
        return True

    return False


class PaymentRequestViewSet(viewsets.ViewSet):
    """
    Reçoit les demandes de paiement. Seul POST est prévu : un GET reçoit 405.
    / Receives payment requests. Only POST: a GET gets 405.

    LOCALISATION : api_v2/views_payment_requests.py
    Routes : api_v2/urls.py, basename `paymentrequest` (droit
    `ExternalApiKey.payment_request`).
    """

    permission_classes = [SemanticApiKeyPermission]
    parser_classes = [JSONParser]

    # Une clé a la forme `préfixe.secret`. Par défaut, le routeur DRF refuse le point
    # dans ce morceau d'adresse et répondrait 404 à toutes les clés.
    # / A key looks like `prefix.secret`; DRF's router refuses dots by default.
    lookup_value_regex = "[^/]+"

    def create(self, request):
        """
        POST /api/v2/payment-requests/ : la clé est dans l'en-tête `Authorization`.
        / The key is in the `Authorization` header.
        """
        # La permission a déjà vérifié la clé. On la relit pour la rattacher à la
        # demande. / The permission already checked the key; read it again to store it.
        cle_api = get_apikey_valid(self)
        return self._traiter_la_demande(request, cle_api)

    @action(
        detail=True,
        methods=["POST"],
        url_path="key",
        permission_classes=[CleApiDansLAdresse],
    )
    def key(self, request, pk=None):
        """
        POST /api/v2/payment-requests/<clé>/key/ : la clé est dans l'adresse.
        Provisoire, pour OFN qui ne sait pas encore envoyer d'en-tête.
        / The key is in the address. Temporary, for OFN.
        """
        cle_api = verify_api_key(self, pk)
        return self._traiter_la_demande(request, cle_api)

    def _traiter_la_demande(self, request, cle_api):
        """
        Le travail commun aux deux adresses.
        / The work shared by both addresses.

        FLUX :
        1. Lire le contenu avec le bon format (OFN ou générique).
        2. Une demande par référence : un doublon est rendu tel quel.
           Une demande neuve reçoit sa ligne de paiement QR, avec le même uuid, dans
           la même transaction : il n'existe jamais de demande sans sa ligne.
        3. Une demande neuve : lancer l'envoi de l'e-mail si le contenu le demande,
           puis répondre 201.
        """
        configuration = Configuration.get_solo()
        devise_du_lieu = configuration.currency_code

        # 1. Le contenu, avec le bon format.
        # / 1. The content, with the right format.
        if le_contenu_vient_d_ofn(request.data):
            reponse_sans_demande, demande_lue = self._lire_le_contenu_ofn(
                request.data, devise_du_lieu,
            )
        else:
            reponse_sans_demande, demande_lue = self._lire_le_contenu_generique(
                request.data, devise_du_lieu,
            )

        # Rien à créer : contenu refusé (400) ou ignoré (200 OFN).
        # / Nothing to create: content refused (400) or ignored (OFN 200).
        if reponse_sans_demande is not None:
            return reponse_sans_demande

        reference = demande_lue["reference"]
        montant = demande_lue["montant"]
        email = demande_lue["email"]

        # 2. Une demande par référence. Si l'outil renvoie la même demande, on
        # retrouve celle qui existe au lieu d'en créer une seconde.
        # / 2. One request per reference. A resent request finds the existing one.
        # Une demande neuve reçoit sa ligne de paiement QR, avec le même uuid : son
        # lien de paiement (`lien_de_paiement`) est celui de cette ligne. Le bloc
        # `atomic` crée les deux ensemble, ou aucun des deux.
        # / A new request gets its QR payment line, with the same uuid. Both are
        # created together, or neither.
        with transaction.atomic():
            demande, demande_creee = DemandeDePaiement.objects.get_or_create(
                reference=reference,
                defaults={
                    "montant": montant,
                    "email": email,
                    "libelle": demande_lue["libelle"],
                    "cle_api": cle_api,
                },
            )
            if demande_creee:
                montant_en_centimes = arrondir_au_centime_demi_haut(montant * 100)
                creer_la_ligne_de_paiement_qrcode(
                    montant_en_centimes,
                    {"demande_de_paiement": reference},
                    uuid_de_la_ligne=demande.uuid,
                )

        if not demande_creee:
            # La commande a peut-être été modifiée chez l'outil après le premier
            # envoi. On garde la demande telle quelle, mais on le signale.
            # / The order may have changed in the tool. The request stays; we warn.
            if demande.montant != montant:
                logger.warning(
                    f"Demande de paiement {reference} déjà reçue avec un autre "
                    f"montant ({demande.montant} puis {montant}). Demande inchangée."
                )
            if demande.email != email:
                logger.warning(
                    f"Demande de paiement {reference} déjà reçue avec un autre "
                    f"e-mail. Demande inchangée."
                )
            return Response(
                corps_de_la_reponse(demande, devise_du_lieu),
                status=status.HTTP_200_OK,
            )

        # 3. La demande est neuve. Si le contenu le demande, on lance l'envoi de
        # l'e-mail. `on_commit` attend que la demande soit bien enregistrée, sinon la
        # tâche pourrait la chercher trop tôt.
        # / 3. New request. If asked, start the e-mail. `on_commit` waits until the
        # request is saved, or the task could look for it too early.
        uuid_de_la_demande = str(demande.uuid)
        il_faut_envoyer_l_email = demande_lue["envoyer_l_email"]
        if il_faut_envoyer_l_email:
            transaction.on_commit(
                lambda: envoyer_la_demande_de_paiement.delay(uuid_de_la_demande)
            )
            logger.info(
                f"Demande de paiement {uuid_de_la_demande} créée pour la référence "
                f"{reference}. Envoi de l'e-mail lancé."
            )
        else:
            logger.info(
                f"Demande de paiement {uuid_de_la_demande} créée pour la référence "
                f"{reference}. Pas d'e-mail demandé : l'outil transmet le lien."
            )
        return Response(
            corps_de_la_reponse(demande, devise_du_lieu),
            status=status.HTTP_201_CREATED,
        )

    def _lire_le_contenu_generique(self, contenu, devise_du_lieu):
        """
        Lit une demande au format générique.
        Rend (réponse 400, None) si le contenu est invalide, sinon (None, demande lue).
        / Reads a generic request. Returns (400 response, None) or (None, request).
        """
        demande_generique = DemandeDePaiementSerializer(
            data=contenu,
            context={"devise_du_lieu": devise_du_lieu},
        )
        if not demande_generique.is_valid():
            logger.warning(
                f"Demande de paiement invalide : {demande_generique.errors}"
            )
            reponse_400 = Response(
                demande_generique.errors, status=status.HTTP_400_BAD_REQUEST,
            )
            return reponse_400, None

        donnees = demande_generique.validated_data
        demande_lue = {
            "reference": donnees["identifier"],
            "montant": donnees["totalPaymentDue"]["price"],
            "email": donnees["customer"]["email"],
            "libelle": donnees["description"],
            # L'outil choisit : `false` par défaut, il transmet lui-même le lien.
            # / The tool chooses: `false` by default, it gives the link itself.
            "envoyer_l_email": donnees["sendEmail"],
        }
        return None, demande_lue

    def _lire_le_contenu_ofn(self, contenu, devise_du_lieu):
        """
        Lit un webhook OFN `order.balance_due`, dans cet ordre :
        1. l'enveloppe → 400 si illisible ;
        2. un autre type de webhook → 200 sans contenu ;
        3. un autre moyen de paiement → 200 sans contenu ;
        4. seulement ensuite, la commande → 400 si invalide.
        CoopCircuit envoie TOUTES les commandes du coordinateur qui ont un solde dû.
        Une commande qui ne nous concerne pas ne doit pas recevoir 400 pour un champ
        que nous n'utiliserons jamais : OFN la renverrait pour rien.
        / Reads an OFN webhook in this order. An order not for us must not get a 400.

        Rend (réponse, None) si rien n'est à créer, sinon (None, demande lue).
        / Returns (response, None) when there is nothing to create, else (None, request).
        """
        # 1. L'enveloppe. / 1. The envelope.
        enveloppe = EnveloppeWebhookOFNSerializer(data=contenu)
        if not enveloppe.is_valid():
            logger.warning(f"Webhook OFN : enveloppe invalide : {enveloppe.errors}")
            reponse_400 = Response(enveloppe.errors, status=status.HTTP_400_BAD_REQUEST)
            return reponse_400, None

        identifiant_du_webhook = enveloppe.validated_data["id"]

        # 2. Un autre type de webhook : reçu, mais rien à faire.
        # / 2. Another webhook type: received, nothing to do.
        evenement = enveloppe.validated_data["event"]
        if evenement != EVENEMENT_SOLDE_A_PAYER:
            logger.info(
                f"Webhook OFN {identifiant_du_webhook} : événement {evenement} ignoré."
            )
            return Response(status=status.HTTP_200_OK), None

        # 3. Un autre moyen de paiement : la commande ne nous concerne pas.
        # / 3. Another payment method: the order is not for us.
        nom_du_moyen_de_paiement = enveloppe.validated_data["data"]["payment_method"]["name"]
        if nom_du_moyen_de_paiement != NOM_DU_MOYEN_DE_PAIEMENT_TIBILLET:
            logger.info(
                f"Webhook OFN {identifiant_du_webhook} : moyen de paiement "
                f"{nom_du_moyen_de_paiement} ignoré."
            )
            return Response(status=status.HTTP_200_OK), None

        # 4. La commande, maintenant qu'on sait qu'elle nous concerne.
        # / 4. The order, now that we know it concerns us.
        commande_tibillet = CommandeTiBilletOFNSerializer(
            data=contenu["data"],
            context={"devise_du_lieu": devise_du_lieu},
        )
        if not commande_tibillet.is_valid():
            logger.warning(
                f"Webhook OFN {identifiant_du_webhook} : commande invalide : "
                f"{commande_tibillet.errors}"
            )
            reponse_400 = Response(
                commande_tibillet.errors, status=status.HTTP_400_BAD_REQUEST,
            )
            return reponse_400, None

        commande = commande_tibillet.validated_data["order"]
        entreprise = commande_tibillet.validated_data["enterprise"]
        demande_lue = {
            "reference": commande["number"],
            "montant": commande["outstanding_balance"],
            "email": commande["email"],
            "libelle": f"{DEBUT_DU_LIBELLE_OFN}{entreprise['name']}",
            # Toujours vrai : OFN ne lit pas notre réponse et ne peut pas rediriger
            # le client. Seul l'e-mail de Lespass lui apporte le lien.
            # / Always true: OFN cannot redirect the customer, only our e-mail can.
            "envoyer_l_email": True,
        }
        return None, demande_lue
