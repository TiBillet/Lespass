from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.signing import SignatureExpired, BadSignature, TimestampSigner
from django.http import HttpResponseRedirect
from django.utils.encoding import force_str, force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.translation import gettext_lazy as _
from rest_framework import status, permissions, viewsets
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_api_key.models import APIKey
from rest_framework_api_key.permissions import HasAPIKey
from rest_framework_simplejwt.views import TokenRefreshView

from AuthBillet.models import TibilletUser
from AuthBillet.serializers import MeSerializer, CreateUserValidator
from AuthBillet.utils import get_or_create_user, sender_mail_connect, get_client_ip
from BaseBillet.models import Configuration, ExternalApiKey
from TiBillet import settings

User = get_user_model()
import logging

logger = logging.getLogger(__name__)

# SSO Communecter (OAuth2) retiré — plus utilisé.
# / Communecter SSO (OAuth2) removed — no longer used.


def encode_uid(pk):
    return force_str(urlsafe_base64_encode(force_bytes(pk)))


def decode_uid(pk):
    return force_str(urlsafe_base64_decode(pk))


'''
from djoser.conf import settings as djoser_settings
from djoser import utils
from djoser.views import UserViewSet, TokenCreateView
EX DJOSER MODEL
class TokenCreateView_custom(TokenCreateView):
    """
    Use this endpoint to obtain user authentication token.
    """

    serializer_class = djoser_settings.SERIALIZERS.token_create
    permission_classes = djoser_settings.PERMISSIONS.token_create

    def _action(self, serializer):
        token = utils.login_user(self.request, serializer.user)
        token_serializer_class = djoser_settings.SERIALIZERS.token

        # on modifie la creation du token pour rajouter access_token dans la réponse pour Postman
        data_response = token_serializer_class(token).data
        data_response['access_token'] = data_response.get('auth_token')
        # import ipdb; ipdb.set_trace()
        print(f'data_response {data_response}')
        return Response(
                data=data_response, status=status.HTTP_200_OK
            )
'''


class TokenRefreshViewCustom(TokenRefreshView):
    def post(self, request, *args, **kwargs):
        super_return = super().post(request, *args, **kwargs)
        '''
        Surclassage de la fonction Refresh
        On s'assure ici que le refresh token d'un terminal provient
        bien de lui avec sa mac_adress et son unique_id
        '''
        # import ipdb; ipdb.set_trace()
        serializer = self.get_serializer(data=request.data)
        refresh = serializer.token_class(self.request.data.get('refresh'))
        # user = TibilletUser.objects.get(pk=refresh['user_id'])
        user = get_object_or_404(TibilletUser, pk=refresh['user_id'])

        if user.espece == TibilletUser.TYPE_TERM:
            try:
                assert user.mac_adress_sended == request.data.get('mac_adress')
                assert user.terminal_uuid == request.data.get('unique_id')
            except AssertionError as e:
                refresh.blacklist()
                raise AuthenticationFailed(
                    _(f"Assertion error"),
                )

        return super_return


'''
class create_api_key(APIView):
    permission_classes = [permissions.IsAuthenticated]
    def get(self, requests):
        pass
'''


class test_api_key(APIView):
    """
    GET /api/user/keytest/ : la clé API est-elle valide, pour quel lieu, avec quels droits ?
    / Is the API key valid, for which venue, with which rights?

    LOCALISATION : AuthBillet/views.py

    Aucun droit particulier n'est demandé. Un outil externe (n8n, par exemple) appelle
    cette route quand on enregistre la clé.
    / No specific right needed. Called by an external tool when a key is saved.

    curl -H "Authorization: Api-Key <clé>" https://<lieu>/api/user/keytest/
    """
    permission_classes = [HasAPIKey]

    def get(self, request):
        key = request.META["HTTP_AUTHORIZATION"].split()[1]
        api_key = APIKey.objects.get_from_key(key)
        tenant_apikey = get_object_or_404(ExternalApiKey, key=api_key)
        ip = get_client_ip(request)

        data = {
            "organisation": Configuration.get_solo().organisation,
            "auth": tenant_apikey.api_permissions(),
            "ip_request": ip,
            # Une clé sans adresse IP marche depuis partout (get_apikey_valid).
            # / A key without an IP address works from anywhere.
            "ip_valid": not tenant_apikey.ip or ip == tenant_apikey.ip,
        }

        return Response(
            data,
            status=status.HTTP_200_OK,
        )


def activate(request, token):
    try:
        signer = signing.TimestampSigner()
        try :
            user_pk = signer.unsign(urlsafe_base64_decode(token).decode('utf8'), max_age=(3600 * 72))  # 3 jours
        except UnicodeDecodeError as e:
            messages.add_message(request, messages.ERROR, _("Invalid token. Please log in again."))
            return False

        user: TibilletUser = User.objects.get(pk=user_pk)
        if user.email_error:
            messages.add_message(request, messages.ERROR, _("Invalid email."))
            return None

        user.is_active = True
        user.email_valid = True
        user.save()

        # Le signal activator_free_reservation (BaseBillet/signals.py) pose ce message
        # quand une reservation gratuite confirmee trop tard a ete annulee.
        # / Set by the activator_free_reservation signal when a late free booking was cancelled.
        message_reservation_annulee = getattr(user, "message_reservation_annulee", None)
        if message_reservation_annulee:
            messages.add_message(request, messages.WARNING, message_reservation_annulee)

        # user déja loggué, on vérifie que c'est le même, sinon, on déconnecte
        if request.user.is_authenticated:
            if request.user == user:
                logger.info("user déja connecté")
                messages.add_message(request, messages.SUCCESS, _("You are fully logged in. Welcome!"))
                return True

            logger.info("user déja connecté, mais pas le même")
            logout(request)

        messages.add_message(request, messages.SUCCESS, _("You are fully logged in. Welcome!"))
        login(request, user)
        return True

    except SignatureExpired :
        messages.add_message(request, messages.ERROR, _("Expired token. Please log in again."))
    except User.DoesNotExist:
        messages.add_message(request, messages.ERROR, _("Error, invalid user."))
    except BadSignature:
        messages.add_message(request, messages.ERROR, _("Invalid token."))
    except Exception as e:
        logger.error(e)
        raise e


class create_user(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        validator = CreateUserValidator(data=request.data)
        if not validator.is_valid():
            return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

        email = validator.validated_data.get('email').lower()
        password = validator.validated_data.get('password')

        user = get_or_create_user(email, password, send_mail=False)

        if user:
            sender_mail_connect(user.email)
            return Response(_('To fully access your account, '
                              'please confirm your email. '
                              'Don\'t forget to check the spam folder!'),
                            status=status.HTTP_200_OK)
        else:
            return Response(_("Invalid email submitted. "
                              "Please check your email address."),
                            status=status.HTTP_406_NOT_ACCEPTABLE)


"""
class create_terminal_user(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        logger.info(f"create_terminal_user request.data : {request.data}")
        validator = CreateTerminalValidator(data=request.data)
        if not validator.is_valid():
            return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

        logger.info(f"create_terminal_user validated_data : {validator.data}")
        return Response(validator.data, status=status.HTTP_200_OK)

class validate_token_terminal(APIView):
    permission_classes = [AllowAny]

    def post(self, request, token):
        logger.info(f"validate_token_terminal : {token}")
        validator = TokenTerminalValidator(data=request.data, context={'request': request, 'token': token})
        if not validator.is_valid():
            return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

        logger.info(f"validate_token_terminal validated_data : {validator.data}")
        return Response(validator.data, status=status.HTTP_200_OK)
"""

class MeViewset(viewsets.ViewSet):

    def list(self, request):
        serializer = MeSerializer(request.user)
        serializer_copy = serializer.data.copy()

        # EX request from cashless :
        # configuration = Configuration.get_solo()
        # if configuration.server_cashless and configuration.key_cashless:
        #     serializer_copy['cashless'] = request_for_data_cashless(request.user)

        return Response(serializer_copy, status=status.HTTP_200_OK)

    def get_permissions(self):
        if self.action in ['list', ]:
            permission_classes = [permissions.IsAuthenticated]
        else:
            permission_classes = [permissions.AllowAny]
        return [permission() for permission in permission_classes]


'''
class SetPassword(viewsets.ViewSet):
    def create(self, request):
        logger.info(f"SetPassword {request.data}")
        return Response('SetPassword',
                        status=status.HTTP_200_OK)

    def get_permissions(self):
        permission_classes = [permissions.IsAuthenticated]
        return [permission() for permission in permission_classes]
'''


class SetPasswordIfEmpty(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        user: TibilletUser = request.user
        if not user.password:
            if request.data.get('password'):
                if len(request.data.get('password')) >= 8:
                    user.set_password(request.data.get('password'))
                    user.save()

                    return Response(_('Password set'),
                                    status=status.HTTP_200_OK)
                else:
                    logger.error(f"Password too short")
                    return Response(_('Password too short'),
                                    status=status.HTTP_405_METHOD_NOT_ALLOWED)

        return Response(_('Not allowed'),
                        status=status.HTTP_405_METHOD_NOT_ALLOWED)


# Vues SSO Communecter (OAauthApi / OAauthCallback) retirées — OAuth plus utilisé.
# / Communecter SSO views (OAauthApi / OAauthCallback) removed — OAuth no longer used.
