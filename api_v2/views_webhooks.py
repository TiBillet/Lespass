"""
API v2 des webhooks : lister, créer et supprimer les webhooks du lieu.
/ Webhooks API v2: list, create and delete the venue's webhooks.

LOCALISATION : api_v2/views_webhooks.py
Route : /api/v2/webhooks/ (api_v2/urls.py).
Représentation et entrée : api_v2/serializers_webhooks.py.
Envoi des webhooks : envoyer_au_webhook (BaseBillet/tasks.py).

Un outil d'automatisation (n8n, par exemple) crée ici son webhook quand on active son
déclencheur, et le supprime quand on l'arrête.
/ An automation tool (n8n, for instance) creates and deletes its own webhooks here.
"""

from django.utils.translation import gettext_lazy as _
from rest_framework import status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from ApiBillet.permissions import get_apikey_valid
from BaseBillet.models import Webhook

from .permissions import SemanticApiKeyPermission
from .serializers_webhooks import (
    EVENEMENT_DU_MOT,
    WebhookEntreeSerializer,
    webhook_avec_son_secret_en_schema,
    webhook_en_schema,
)


class WebhookViewSet(viewsets.ViewSet):
    """
    Les webhooks du lieu, y compris ceux créés dans l'admin.
    / The venue's webhooks, including those created in the admin.
    """

    permission_classes = [SemanticApiKeyPermission]
    parser_classes = (JSONParser,)

    def list(self, request):
        """
        Tous les webhooks du lieu, du plus ancien au plus récent.
        / All the venue's webhooks, oldest first.
        """
        webhooks = Webhook.objects.order_by("pk")
        return Response(
            {"results": [webhook_en_schema(webhook) for webhook in webhooks]}
        )

    def create(self, request):
        """
        Crée un webhook, actif tout de suite (201). S'il existe déjà, le réactive (200).
        La réponse donne aussi le secret qui signe ses envois.
        / Creates a webhook, active at once (201). If it exists, turns it back on (200).
        The response also gives the secret that signs its calls.
        """
        entree = WebhookEntreeSerializer(data=request.data)
        entree.is_valid(raise_exception=True)
        mot_de_l_evenement = entree.validated_data["object"]
        evenement = EVENEMENT_DU_MOT[mot_de_l_evenement]
        adresse = entree.validated_data["target"]

        # Le webhook envoie des données du lieu, dont le nom et l'e-mail de la personne.
        # La clé doit donc aussi avoir le droit sur ces données.
        # / The webhook sends venue data: the key also needs the right on that data.
        cle = get_apikey_valid(self)
        if not cle.api_permissions()[mot_de_l_evenement]:
            message = _(
                "Pour créer ce webhook, la clé doit aussi avoir le droit « %(droit)s »."
            )
            raise PermissionDenied(message % {"droit": mot_de_l_evenement})

        # TiBillet désactive un webhook après 4 essais ratés : le redemander le réactive.
        # L'admin accepte les doublons : on prend d'abord celui qui est actif, sinon chaque
        # évènement partirait deux fois.
        # / Asking for the same webhook again turns it back on, the active one first.
        webhook = (
            Webhook.objects.filter(event=evenement, url=adresse)
            .order_by("-active")
            .first()
        )
        if webhook is None:
            webhook = Webhook.objects.create(event=evenement, url=adresse, active=True)
            return Response(
                webhook_avec_son_secret_en_schema(webhook),
                status=status.HTTP_201_CREATED,
            )

        webhook.active = True
        webhook.save(update_fields=["active"])
        return Response(webhook_avec_son_secret_en_schema(webhook))

    def destroy(self, request, pk=None):
        """
        Supprime un webhook (204). S'il n'existe pas, la réponse est 404.
        / Deletes a webhook (204), or answers 404 if there is none.
        """
        webhook = get_object_or_404(Webhook, pk=pk)
        webhook.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
