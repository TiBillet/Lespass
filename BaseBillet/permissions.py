import logging
import typing

from django.db import connection
from django.http import HttpRequest
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied
from rest_framework_api_key.permissions import BaseHasAPIKey

from BaseBillet.models import ScannerAPIKey, ScanApp, LaBoutikAPIKey
from Customers.models import lieu_en_moteur_legacy

logger = logging.getLogger(__name__)


class HasScanApi(BaseHasAPIKey):
    """
    Permission des routes de l'application Scan (BaseBillet/views_scan.py).
    / Permission of the Scan app routes.

    LOCALISATION : BaseBillet/permissions.py

    L'appareil envoie l'en-tête `Authorization: Api-Key <clé>`. La clé lui a été donnée à
    l'appairage (views_scan.Pair). Si tout va bien, l'appareil (ScanApp) est posé dans
    `request.scan_app`.

    Chaque refus répond 403, au format DRF {"detail": "..."} :
    - en-tête absent ;
    - clé inconnue ou révoquée (get_from_key lève ScannerAPIKey.DoesNotExist) ;
    - clé sans appareil ;
    - appareil archivé dans l'admin.
    L'application Scan propose alors de refaire l'appairage.
    / Every refusal answers 403 (missing header, unknown/revoked key, no device, archived).
    """
    model = ScannerAPIKey

    def has_permission(self, request: HttpRequest, view: typing.Any) -> bool:
        key = self.get_key(request)
        if not key:
            raise PermissionDenied("Missing scan API key.")

        try:
            api_key = ScannerAPIKey.objects.get_from_key(key)
        except ScannerAPIKey.DoesNotExist:
            raise PermissionDenied("Invalid scan API key.")

        try:
            scan_app: ScanApp = api_key.scan_app
        except ScanApp.DoesNotExist:
            raise PermissionDenied("No app associated with this key.")

        if scan_app.archive:
            raise PermissionDenied("App is archived.")

        request.scan_app = scan_app
        return super().has_permission(request, view)


class HasLaBoutikApi(BaseHasAPIKey):
    model = LaBoutikAPIKey

    def has_permission(self, request: HttpRequest, view: typing.Any) -> bool:
        key = self.get_key(request)
        try:
            api_key = LaBoutikAPIKey.objects.get_from_key(key)
        except LaBoutikAPIKey.DoesNotExist:
            raise PermissionDenied("Invalid LaBoutik API key.")

        request.laboutik_api_key = api_key
        return super().has_permission(request, view)


class HasLaBoutikAccess(BaseHasAPIKey):
    """
    Permission souple : accepte une clé API LaBoutik OU un admin tenant connecté.
    Flexible permission: accepts a LaBoutik API key OR a logged-in tenant admin.

    Elle ne lit PAS le moteur de monnaie du lieu : elle sert les routes LaBoutik V1
    (ancien Fedow) et `api/inventaire/` (stock, aucun argent), qui restent ouvertes à
    un lieu legacy (spec 15 §5.7). Le verrou de la caisse V2 est dans
    `HasLaBoutikTerminalAccess`.
    / Does NOT read the engine: serves LaBoutik V1 and api/inventaire/, open to legacy.

    Deux chemins d'accès / Two access paths :
    1. Clé API (header Authorization: Api-Key xxx) → terminal de caisse
       API key (Authorization: Api-Key xxx header) → cash register terminal
    2. Session admin tenant (cookie sessionid) → accès navigateur pour debug/admin
       Tenant admin session (sessionid cookie) → browser access for debug/admin
    """
    model = LaBoutikAPIKey

    def has_permission(self, request: HttpRequest, view: typing.Any) -> bool:
        # Chemin 1 : admin tenant connecté via session navigateur
        # Path 1: tenant admin logged in via browser session
        utilisateur = request.user
        if utilisateur and utilisateur.is_authenticated:
            est_admin_du_tenant = utilisateur.is_tenant_admin(connection.tenant)
            if est_admin_du_tenant:
                return True

        # Chemin 2 : clé API LaBoutik (header Authorization: Api-Key xxx)
        # Path 2: LaBoutik API key (Authorization: Api-Key xxx header)
        key = self.get_key(request)
        if not key:
            raise PermissionDenied("Missing LaBoutik API key or admin session.")

        try:
            api_key = LaBoutikAPIKey.objects.get_from_key(key)
        except LaBoutikAPIKey.DoesNotExist:
            raise PermissionDenied("Invalid LaBoutik API key.")

        # Attacher la clé à la requête pour usage dans les vues
        # Attach the key to the request for use in views
        request.laboutik_api_key = api_key
        return super().has_permission(request, view)


class HasLaBoutikTerminalAccess(permissions.BasePermission):
    """
    Permission V2 : accepte les TermUser authentifiés via le bridge (session),
    avec fallback V1 sur HasLaBoutikAccess (admin session OU header Api-Key).
    / V2 permission: accepts bridge-authenticated TermUsers (session),
    with V1 fallback on HasLaBoutikAccess (admin session OR Api-Key header).

    LOCALISATION : BaseBillet/permissions.py

    Utilisée sur les routes Laboutik V2 qui adoptent le pattern bridge→session.
    Les routes V1 legacy continuent d'utiliser HasLaBoutikAccess directement.
    / Used on V2 Laboutik routes that adopt the bridge→session pattern.
    Legacy V1 routes keep using HasLaBoutikAccess directly.
    """

    def has_permission(self, request, view):
        from AuthBillet.models import TibilletUser
        from BaseBillet.models import Configuration

        # Verrou de moteur : un lieu legacy n'utilise que l'ancien Fedow. La caisse V2
        # lui est fermee, meme si `module_caisse` est reste a vrai en base (spec 15 §5.4).
        # / Engine lock: the V2 POS is closed to a legacy venue, whatever its flag.
        if lieu_en_moteur_legacy():
            return False

        # Garde d'activation : sans module caisse actif sur ce tenant, AUCUNE
        # route POS V2 n'est accessible, meme pour un admin. "Verifie toujours
        # l'activation" : le lien du dashboard est masque ET l'URL directe
        # (/laboutik/caisse/) est refusee (403).
        # / Activation guard: without an active cash register module on this
        # / tenant, NO V2 POS route is reachable, even for an admin. Always check
        # / activation: dashboard link hidden AND direct URL denied (403).
        if not Configuration.get_solo().module_caisse:
            return False

        user = request.user

        # Chemin V2 : TermUser avec rôle LaBoutik lié à ce tenant
        # / V2 path: TermUser with LaBoutik role linked to this tenant
        if user and user.is_authenticated:
            if user.espece == TibilletUser.TYPE_TERM:
                if user.terminal_role == TibilletUser.ROLE_LABOUTIK:
                    if user.client_source_id == connection.tenant.pk:
                        return True

        # Fallback V1 : délègue à HasLaBoutikAccess
        # / V1 fallback: delegate to HasLaBoutikAccess
        return HasLaBoutikAccess().has_permission(request, view)
