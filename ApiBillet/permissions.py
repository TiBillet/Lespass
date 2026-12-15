import logging

from django.db import connection
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied
from rest_framework.viewsets import ViewSet
from rest_framework_api_key.models import AbstractAPIKey, APIKey

from AuthBillet.models import TibilletUser
from AuthBillet.utils import get_client_ip
from BaseBillet.models import ExternalApiKey

logger = logging.getLogger(__name__)


###

def get_apikey_valid(view: ViewSet) -> AbstractAPIKey or None:
    # Header attendu : "Authorization: Api-Key <clé>". Si le header est absent ou mal
    # formé (pas de clé après le préfixe), on refuse avec un message explicite pour
    # que le client comprenne le problème, plutôt qu'un 403 générique ou une erreur
    # serveur silencieuse. Levé HORS du try/except ci-dessous, sinon le `except
    # Exception` l'avalerait et on retomberait sur un retour None opaque.
    # / Expected header: "Authorization: Api-Key <key>". Missing/malformed → explicit
    # 403 so the client understands the issue. Raised OUTSIDE the try below, otherwise
    # the broad `except Exception` would swallow it into an opaque None.
    parties_authorization = view.request.META.get("HTTP_AUTHORIZATION", "").split()
    if len(parties_authorization) < 2:
        raise PermissionDenied(detail=_(
            "Header « Authorization » manquant ou mal formé. "
            "Format attendu : « Authorization: Api-Key <clé> »."
        ))
    key = parties_authorization[1]

    return verify_api_key(view, key)


def verify_api_key(view: ViewSet, key: str) -> AbstractAPIKey or None:
    """
    Vérifie une clé d'API déjà lue : elle existe dans le lieu, l'IP est la bonne
    (si la clé en déclare une), et la clé a le droit de la route (`view.basename`).
    Rend la clé du lieu (`ExternalApiKey`) si tout est bon, sinon `None` ou `False`.
    / Checks an API key already read: it exists in the venue, the IP matches (if
    the key sets one), and the key has the route's right. Returns the venue key, or
    None / False.

    LOCALISATION : ApiBillet/permissions.py

    Appelée par `get_apikey_valid` (clé lue dans l'en-tête `Authorization`) et par
    `CleApiDansLAdresse` (api_v2/permissions.py, clé lue dans l'adresse).
    / Called with the key from the header, or from the address.
    """
    try:
        # Vérification que la clé existe pour le tenant
        api_key = APIKey.objects.get_from_key(key)
        tenant_apikey = get_object_or_404(ExternalApiKey, key=api_key)

        # Vérification si une ip est déclarée dans la clé :
        ip = get_client_ip(view.request)
        if tenant_apikey.ip:
            if ip != tenant_apikey.ip:
                return False

        logger.info(
            f"is_apikey_valid : "
            f"ip request : {ip} - "
            f"basename : {view.basename} : {tenant_apikey.api_permissions().get(view.basename)}"
        )

        # Vérification des droits donnés lors de la création de la clé
        # view.basename == url.basename
        # avec dict qui liste les basenames (déclarés dans urls) autorisés
        # Renvoi True si basename est dans les permissions de la clé
        if tenant_apikey.api_permissions().get(view.basename):
            return tenant_apikey

    except Exception as e:
        logger.error(f"verify_api_key : {e}")
        return None


### PERMISSIONS pour les routes avec clé API ###

# Pas utilisé
def RootPermissionWithRequest(request):
    user: TibilletUser = request.user
    return all([user.is_authenticated, user.is_superuser])


# Mis à l'extérieur pour pouvoir être utilisé tout seul sans RESTframework
# Par exemple utilisé par l'admin Unfold ( settings.UNFOLD.SIDEBAR )
def TenantAdminPermissionWithRequest(request):
    # Vérifie que l'user existe et est admin du tenant
    if request.user:
        if request.user.is_superuser:
            return True # le super user peut
        elif request.user.is_authenticated:
            return all([
                request.user.is_tenant_admin(connection.tenant),
                # request.user.is_staff, # encore utile ?
                request.user.is_active,
                request.user.espece == TibilletUser.TYPE_HUM
            ])
    return False


class TenantAdminApiPermission(permissions.BasePermission):
    message = 'User no admin in tenant'

    # clé API + admin tenant pour tout

    def has_permission(self, request, view):
        # Vérification de la clé API
        api_key = get_apikey_valid(view)
        if not api_key:
            return False

        # On ajoute l'user de la clé sur request
        request.user = api_key.user

        # Mis à l'extérieur pour pouvoir être utilisé tout seul sans RESTframework
        # Vérifie que l'user de la requête est bien admin du tenant
        return TenantAdminPermissionWithRequest(request)

class TenantAdminPermission(permissions.BasePermission):
    # Pour les routes sans API, principalement pour les viewset
    message = 'User no admin in tenant'
    def has_permission(self, request, view):
        return TenantAdminPermissionWithRequest(request)


# Mis à l'extérieur pour pouvoir être utilisé tout seul sans RESTframework
# Par exemple utilisé par l'admin Unfold ( settings.UNFOLD.SIDEBAR )
def CanInitiatePaymentPermissionWithRequest(request):
    # Vérifie que l'user existe et est admin du tenant ou peut initier des paiements via NFC/QRcode
    if not request.user:
        return False

    if (not request.user.is_active
            or request.user.espece != TibilletUser.TYPE_HUM
            or not request.user.is_authenticated):
        return False

    return any([
        request.user.is_superuser,
        request.user.is_tenant_admin(connection.tenant),
        request.user.can_initiate_payment(connection.tenant),
    ])


class CanInitiatePaymentPermission(permissions.BasePermission):
    message = _("Unauthorized user")
    def has_permission(self, request, view):
        return CanInitiatePaymentPermissionWithRequest(request)




# Mis à l'extérieur pour pouvoir être utilisé tout seul sans RESTframework
# Par exemple utilisé par l'admin Unfold ( settings.UNFOLD.SIDEBAR )
def CanCreateEventPermissionWithRequest(request):
    # Vérifie que l'user existe et est admin du tenant ou peut créer des events
    if not request.user:
        return False

    if (not request.user.is_active
            or request.user.espece != TibilletUser.TYPE_HUM
            or not request.user.is_authenticated):
        return False

    return any([
        request.user.is_superuser,
        request.user.is_tenant_admin(connection.tenant),
        request.user.can_create_event(connection.tenant),
    ])


class CanCreateEventPermission(permissions.BasePermission):
    message = _("Unauthorized user")
    def has_permission(self, request, view):
        return CanCreateEventPermissionWithRequest(request)





"""
class TerminalScanPermission(permissions.BasePermission):
    message = "Termnal must be validated by an admin"

    def has_permission(self, request, view):
        if request.user.is_authenticated:
            return any([
                all([
                    request.user.is_tenant_admin(connection.tenant),
                    request.user.is_active,
                    request.user.user_parent().is_staff,
                    request.user.espece == TibilletUser.TYPE_TERM
                ]),
                # Pour l'user ROOT qui peut tout faire
                all([
                    request.user.client_source.categorie == Client.ROOT,
                    request.user.is_superuser,
                ]),
            ])
        else:
            return False
"""
