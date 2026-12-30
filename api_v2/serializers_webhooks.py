"""
API v2 des webhooks : la représentation schema.org et la validation des entrées.
/ Webhooks API v2: schema.org representation and input validation.

LOCALISATION : api_v2/serializers_webhooks.py
Utilisé par api_v2/views_webhooks.py.

Correspondance schema.org : un Webhook est une SubscribeAction (« s'abonner »).
- object : l'évènement suivi, « membership » ou « reservation ». C'est aussi le mot du
  champ « object » dans le webhook envoyé, et le nom du droit de la clé
- target : l'adresse appelée par TiBillet à chaque évènement
/ `object` is the followed event, `target` the URL called by TiBillet.
"""

from rest_framework import serializers

from Administration.utils import valider_l_adresse_d_un_webhook
from BaseBillet.models import Webhook

from .serializers_benevolat import CONTEXTE_SCHEMA, propriete

# Le mot de l'API pour chaque évènement du modèle, et l'inverse.
# / The API word for each model event, and the other way round.
MOT_DE_L_EVENEMENT = {
    Webhook.MEMBERSHIP_V: "membership",
    Webhook.RESERVATION_V: "reservation",
}
EVENEMENT_DU_MOT = {mot: evenement for evenement, mot in MOT_DE_L_EVENEMENT.items()}


def webhook_en_schema(webhook):
    """
    Un webhook en schema.org/SubscribeAction.
    La dernière réponse reçue (`last_response`) n'est pas donnée : c'est le contenu
    renvoyé par le serveur appelé, réservé à l'admin.
    / `last_response` is left out: it holds the called server's content, admin only.
    """
    return {
        "@context": CONTEXTE_SCHEMA,
        "@type": "SubscribeAction",
        "identifier": str(webhook.pk),
        "object": MOT_DE_L_EVENEMENT[webhook.event],
        "target": webhook.url,
        "additionalProperty": [propriete("active", webhook.active)],
    }


def webhook_avec_son_secret_en_schema(webhook):
    """
    Le webhook, avec le secret qui signe ses envois : la réponse à sa création.
    La liste ne donne pas ce secret : une clé qui a seulement le droit « webhook » n'a pas
    accès aux données envoyées, elle ne doit pas non plus pouvoir imiter un envoi.
    / The webhook with its signing secret: the creation response. The list leaves it out: a
    key with only the "webhook" right must not be able to forge a call.
    """
    schema = webhook_en_schema(webhook)
    secret = propriete("secret", webhook.secret_de_signature())
    schema["additionalProperty"].append(secret)
    return schema


class WebhookEntreeSerializer(serializers.Serializer):
    """
    Création d'un webhook : l'évènement à suivre et l'adresse à appeler.
    / Webhook creation: the event to follow and the URL to call.
    """

    object = serializers.ChoiceField(choices=list(EVENEMENT_DU_MOT))
    # Comme le champ Webhook.url : 200 caractères, et le même contrôle.
    # / Same as Webhook.url: 200 characters, and the same check.
    target = serializers.URLField(
        max_length=200, validators=[valider_l_adresse_d_un_webhook]
    )
