from rest_framework.permissions import BasePermission
from rest_framework.viewsets import ViewSet

from ApiBillet.permissions import get_apikey_valid, verify_api_key
import logging
logger = logging.getLogger(__name__)


class SemanticApiKeyPermission(BasePermission):
    """
    API v2 semantic permission using ExternalApiKey.
    - Authenticate using Authorization: Api-Key <key>
    - Authorize based on ExternalApiKey.api_permissions()[view.basename]
    On success attaches the key's user to request for downstream logic.
    """

    message = "API key invalid or insufficient permissions for this resource"

    def has_permission(self, request, view: ViewSet) -> bool:
        api_key = get_apikey_valid(view)

        if not api_key:
            return False
        # Attach the key user for later usage
        request.user = api_key.user
        return True


class CleAvecLeDroitDesVentes(BasePermission):
    """
    La clé doit AUSSI avoir le droit « Ventes » : la route des ventes d'une clôture
    publie l'e-mail des acheteurs (spec 06-D, Q7). À poser après
    SemanticApiKeyPermission, qui vérifie le droit de la route (« Comptabilité »).
    / The key must ALSO have the "sale" right: the route publishes buyers' e-mails.

    LOCALISATION : api_v2/permissions.py
    """

    message = "API key lacks the sale permission"

    def has_permission(self, request, view: ViewSet) -> bool:
        api_key = get_apikey_valid(view)
        if not api_key:
            return False
        return bool(api_key.sale)


class CleApiDansLAdresse(BasePermission):
    """
    Pour les outils qui ne savent pas envoyer d'en-tête `Authorization` : la clé
    est dans l'adresse, à la place de l'identifiant (`<clé>/key/`). Fait les mêmes
    vérifications que `SemanticApiKeyPermission` : existence, IP, droit de la route.
    / For tools that cannot send an `Authorization` header: the key is in the
    address. Same checks as SemanticApiKeyPermission.

    LOCALISATION : api_v2/permissions.py

    Utilisée par l'action `key` de PaymentRequestViewSet
    (api_v2/views_payment_requests.py). Provisoire : OFN ne sait pas encore envoyer
    l'en-tête.
    / Used by PaymentRequestViewSet's `key` action. Temporary, for OFN.

    LIMITE : la clé apparaît dans les logs (proxy, outil appelant). Si elle fuit, on
    la remplace dans l'admin.
    / LIMIT: the key shows in logs. If it leaks, replace it in the admin.
    """

    message = "API key invalid or insufficient permissions for this resource"

    def has_permission(self, request, view: ViewSet) -> bool:
        # Le routeur range le morceau d'adresse dans `pk`, comme un identifiant.
        # / The router puts the address part in `pk`, like an identifier.
        key_from_view = view.kwargs.get("pk", "")

        api_key = verify_api_key(view, key_from_view)
        if not api_key:
            return False

        request.user = api_key.user
        return True
