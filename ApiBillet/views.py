# Create your views here.

import json
import logging
from datetime import datetime, timedelta

import stripe
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model

from django.db import connection, transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django_tenants.utils import tenant_context, schema_context
from rest_framework import viewsets, permissions, status, serializers
from rest_framework.decorators import permission_classes, action
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
# from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView
from rest_framework.viewsets import ViewSet

from ApiBillet.permissions import TenantAdminApiPermission, TibilletUser, get_apikey_valid
from ApiBillet.serializers import EventSerializer, EventWriteSerializer, PriceSerializer, ProductSerializer, \
    ConfigurationSerializer, TicketSerializer, \
    OptionsSerializer, ProductCreateSerializer, EmailSerializer
from AuthBillet.models import HumanUser
from AuthBillet.utils import get_or_create_user
from BaseBillet.models import Event, Price, Product, Reservation, Configuration, Ticket, Paiement_stripe, \
    OptionGenerale, Membership, PaymentMethod, LigneArticle
from BaseBillet.tasks import create_ticket_pdf, send_stripe_bank_deposit_to_laboutik, send_payment_refused_user
from BaseBillet.tasks import send_membership_sepa_pending_user
from Customers.models import Client, lieu_en_moteur_legacy
from PaiementStripe.views import new_entry_from_stripe_subscription_invoice
from TiBillet import settings
from TiBillet.identifiants_pour_les_logs import uuid_court
from fedow_connect.fedow_api import FedowAPI
from fedow_connect.utils import rsa_decrypt_string, rsa_encrypt_string, get_public_key, data_to_b64
from root_billet.models import RootConfiguration

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Depreciation de l'API v1 (ApiBillet) -> orienter les clients vers /api/v2/.
# / API v1 (ApiBillet) deprecation -> point consumers to /api/v2/.
# En-tetes HTTP non bloquants : le client continue de fonctionner.
# / Non-breaking HTTP headers: the client keeps working.
# ---------------------------------------------------------------------------
API_V1_DEPRECATION_HEADERS = {
    "Deprecation": "true",                                    # draft IETF Deprecation header
    "Link": '</api/v2/>; rel="successor-version"',            # RFC 8288 : version qui remplace
    "Warning": '299 - "TiBillet API v1 is deprecated, migrate to /api/v2/"',
}


class DeprecatedV1Mixin:
    """
    A placer EN PREMIER dans les bases d'une vue v1 (ViewSet ou APIView).
    Ajoute les en-tetes de depreciation sur chaque reponse, sans rien casser.
    / Put FIRST in a v1 view's bases. Adds deprecation headers to every response.

    Marche pour ViewSet ET APIView : les deux exposent `finalize_response`
    (ViewSet l'herite d'APIView).
    / Works for both ViewSet and APIView (ViewSet inherits it from APIView).
    """

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        for header_name, header_value in API_V1_DEPRECATION_HEADERS.items():
            response[header_name] = header_value
        return response


# class DecimalEncoder(json.JSONEncoder):
#     def default(self, o):
#         if isinstance(o, decimal.Decimal):
#             return str(o)
#         return super(DecimalEncoder, self).default(o)


def get_permission_Api_LR_Any_CU_Admin(self: ViewSet):
    # Si c'est list/retrieve -> pour tout le monde
    # Pour le reste, c'est clé API + admin tenant
    if self.action in ['list', 'retrieve']:
        # Tout le monde peut list et retrieve
        permission_classes = [permissions.AllowAny]
    else:
        api_key = get_apikey_valid(self)
        user = api_key.user if api_key else None
        if not user:
            return False

        # user doit être admin dans tenant
        self.request.user = user
        permission_classes = [TenantAdminApiPermission]

    return [permission() for permission in permission_classes]


def get_permission_Api_LR_Admin_CU_Any(self: ViewSet):
    # Si c'est list/retrieve -> clé API + admin tenant
    # Pour le reste, c'est tout le monde
    if self.action in ['list', 'retrieve']:

        api_key = get_apikey_valid(self)
        user = api_key.user if api_key else None
        if not user:
            return Http404
        # user doit être admin dans tenant
        self.request.user = user
        permission_classes = [TenantAdminApiPermission]

    else:
        permission_classes = [permissions.AllowAny]
    return [permission() for permission in permission_classes]


def get_permission_Api_ALL_Admin(self: ViewSet):
    # clé API + admin tenant pour tout
    api_key = get_apikey_valid(self)
    user = api_key.user if api_key else None
    if not user:
        return Http404
    # user doit être admin dans tenant
    self.request.user = user
    permission_classes = [TenantAdminApiPermission]
    return [permission() for permission in permission_classes]


### END GET PERMISSION ###

class TarifBilletViewSet(DeprecatedV1Mixin, viewsets.ViewSet):

    def list(self, request):
        queryset = Price.objects.filter(archived=False).order_by('prix')
        serializer = PriceSerializer(queryset, many=True, context={'request': request})
        return Response(serializer.data)

    def create(self, request):
        serializer = PriceSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def get_permissions(self):
        return get_permission_Api_LR_Any_CU_Admin(self)


class ProductViewSet(DeprecatedV1Mixin, viewsets.ViewSet):

    def retrieve(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        serializer = ProductSerializer(product, context={'request': request})
        return Response(serializer.data)

    def list(self, request):
        serializer = ProductSerializer(
            Product.objects.filter(
                publish=True,
            ),
            many=True, context={'request': request})
        return Response(serializer.data)

    def create(self, request):
        # Le sérializer de création prend des listes pour les options en M2M
        serializer = ProductCreateSerializer(data=request.data)
        if serializer.is_valid():
            product = serializer.save()
            if getattr(serializer, 'img_img', None):
                product.img.save(serializer.img_name, serializer.img_img.fp)

            # Le sérializer de création prend des listes pour les options en M2M
            # On utilise le sérializer de liste pour le retour.
            return Response(ProductSerializer(product).data, status=status.HTTP_201_CREATED)
        for error in [serializer.errors[error][0] for error in serializer.errors]:
            if error.code == "unique":
                return Response(serializer.errors, status=status.HTTP_409_CONFLICT)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def get_permissions(self):
        return get_permission_Api_LR_Any_CU_Admin(self)


class TenantViewSet(viewsets.ViewSet):
    def list(self, request):
        places_serialized_with_uuid = []
        configurations = []
        categories = []
        if 'place' in request.get_full_path():
            categories = [Client.SALLE_SPECTACLE, Client.FESTIVAL]
        if 'artist' in request.get_full_path():
            categories = [Client.ARTISTE]

        for tenant in Client.objects.filter(categorie__in=categories):
            with tenant_context(tenant):
                places_serialized_with_uuid.append({"uuid": f"{tenant.uuid}"})
                configurations.append(Configuration.get_solo())

        places_serialized = ConfigurationSerializer(configurations, context={'request': request}, many=True)

        for key, value in enumerate(places_serialized.data):
            places_serialized_with_uuid[key].update(value)

        return Response(places_serialized_with_uuid)

    def retrieve(self, request, pk=None):
        tenant = get_object_or_404(Client.objects.filter(categorie__in=['S', 'F']), pk=pk)
        with tenant_context(tenant):
            place_serialized = ConfigurationSerializer(Configuration.get_solo(), context={'request': request})
            place_serialized_with_uuid = {'uuid': f"{tenant.uuid}"}
            place_serialized_with_uuid.update(place_serialized.data)
        return Response(place_serialized_with_uuid)

    def get_permissions(self):
        if self.action == 'create':
            permission_classes = [permissions.AllowAny]
            return [permission() for permission in permission_classes]
        else:
            return get_permission_Api_LR_Any_CU_Admin(self)
        # permission_classes = [permissions.AllowAny]


class EventsSlugViewSet(DeprecatedV1Mixin, viewsets.ViewSet):
    def retrieve(self, request, pk=None):
        queryset = Event.objects.filter(published=True).order_by('-datetime')
        # import ipdb; ipdb.set_trace()
        # try :
        #     date_slug = re.search(r"\d{6}-\d{4}", pk).group()
        #     date = datetime.strptime(date_slug, '%y%m%d-%H%M')
        #     TODO: Gérer les récurences ?
        # except:
        #     return Response(_("Mauvais format de date"), status=status.HTTP_406_NOT_ACCEPTABLE)
        event = get_object_or_404(queryset, slug=pk)
        serializer = EventSerializer(event)
        return Response(serializer.data)

    def get_permissions(self):
        return get_permission_Api_LR_Any_CU_Admin(self)


class EventsViewSet(DeprecatedV1Mixin, viewsets.ViewSet):
    permission_classes = [permissions.AllowAny]

    def list(self, request):
        only_futur = request.GET.get("only_futur", None)
        filter = request.GET.get("filter", None)

        events = Event.objects.filter(
            published=True,
            parent__isnull=True,
        ).order_by('datetime')

        if only_futur:
            # On part d'HIER : un evenement commence hier soir est encore d'actualite.
            #
            # ATTENTION — NE PAS revenir a `now.replace(day=now.day - 1)` : le 1er du mois,
            # `day - 1` vaut 0 et Python leve `ValueError: day is out of range for month`.
            # L'endpoint plantait donc un jour sur trente. C'est `timedelta` qu'il faut,
            # jamais `replace(day=...)`.
            #
            # `django.utils.timezone.now()` est deja "aware" : le comparer a un
            # DateTimeField suffit. Convertir vers la timezone du tenant ne changeait rien
            # au filtrage (meme instant, seul l'AFFICHAGE differe).
            # / Start from YESTERDAY. NEVER go back to `replace(day=now.day - 1)`: on the
            # 1st of the month day-1 == 0 and Python raises ValueError. Use timedelta.
            hier = timezone.now() - timedelta(days=1)

            events = events.filter(
                Q(datetime__gte=hier) |
                Q(end_datetime__gte=hier)
            )

        if filter:
            # Filter by name and descriptions
            events = events.filter(
                Q(name__icontains=filter) |
                Q(short_description__icontains=filter) |
                Q(long_description__icontains=filter)
            )

        serializer = EventSerializer(events, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'], url_path='future', permission_classes=[permissions.AllowAny])
    def future(self, request):
        """
        Liste uniquement les événements futurs (à partir de la veille de timezone.now()).
        """
        cutoff = timezone.now() - timedelta(days=1)
        events = Event.objects.filter(
            published=True,
            parent__isnull=True,
            datetime__gte=cutoff).order_by('-datetime')
        serializer = EventSerializer(events, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'], url_path='actions', permission_classes=[permissions.AllowAny])
    def actions(self, request):
        """
        Liste les événements de catégorie ACTION ayant un parent non nul.
        """
        events = Event.objects.filter(
            published=True,
            categorie=Event.ACTION,
            parent__isnull=False,
        ).order_by('-datetime')
        serializer = EventSerializer(events, many=True)
        return Response(serializer.data)

    def retrieve(self, request, pk=None):
        event = get_object_or_404(Event, pk=pk)
        serializer = EventSerializer(event)
        return Response(serializer.data)

    def create(self, request):
        validator = EventWriteSerializer(data=request.data)
        if validator.is_valid():
            event = validator.save()
            return Response(EventSerializer(event).data, status=status.HTTP_201_CREATED)
        return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

    def update(self, request, pk=None):
        queryset = Event.objects.all().order_by('-datetime')
        event = get_object_or_404(queryset, pk=pk)
        partial = request.method.lower() == 'patch'
        validator = EventWriteSerializer(event, data=request.data, partial=partial)
        if validator.is_valid():
            event = validator.save()
            return Response(EventSerializer(event).data, status=status.HTTP_200_OK)
        return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

    def partial_update(self, request, pk=None):
        return self.update(request, pk)

    def get_permissions(self):
        return get_permission_Api_LR_Any_CU_Admin(self)

    """
    def create(self, request):
        serializer_create = EventCreateSerializer(data=request.data)
        if serializer_create.is_valid():
            # import ipdb; ipdb.set_trace()
            event: Event = serializer_create.validated_data
            serializer = EventSerializer(event)
            return Response(serializer.data, status=status.HTTP_201_CREATED)

        logger.error(f"EventsViewSet : {serializer_create.errors}")
        return Response(serializer_create.errors, status=status.HTTP_400_BAD_REQUEST)

    def update(self, request, pk=None):
        queryset = Event.objects.all().order_by('-datetime')
        event = get_object_or_404(queryset, pk=pk)
        serializer = EventSerializer(event, data=request.data, partial=True)
        if serializer.is_valid(raise_exception=True):
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def destroy(self, request, pk=None):
        queryset = Event.objects.all().order_by('-datetime')
        event = get_object_or_404(queryset, pk=pk)
        event.delete()
        return Response(('deleted'), status=status.HTTP_200_OK)

    def get_permissions(self):
        return get_permission_Api_LR_Any_CU_Admin(self)
    """


"""
class DetailCashlessCards(viewsets.ViewSet):
    def create(self, request):
        validator = DetailCashlessCardsValidator(data=request.data, context={'request': request})
        if validator.is_valid():
            with schema_context('public'):
                logger.info('Detail valide')
                detailC = validator.save()
                serializer = DetailCashlessCardsSerializer(detailC)
                return Response(serializer.data, status=status.HTTP_201_CREATED)

        return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

    def get_permissions(self):
        permission_classes = [RootPermission]
        return [permission() for permission in permission_classes]
"""

"""
class Loadcardsfromdict(viewsets.ViewSet):
    def create(self, request):
        # logger.info(request.data)

        validator = CashlessCardsValidator(data=request.data, many=True)
        if validator.is_valid():
            prems = validator.data[0]
            detail = Detail.objects.get(uuid=prems.get('detail'))
            for carte in validator.data:
                part = carte.get('url').partition('/qr/')
                base_url = f"{part[0]}{part[1]}"
                uuid_qrcode = uuid.UUID(part[2], version=4)
                if detail.uuid == uuid.UUID(carte.get('detail'), version=4) and base_url == detail.base_url:
                    try:
                        carte, created = CarteCashless.objects.get_or_create(
                            tag_id=carte['tag_id'],
                            uuid=uuid_qrcode,
                            number=carte['number'],
                            detail=detail,
                        )
                        logger.info(f"{created}: {carte}")

                    except Exception as e:
                        logger.error(e)
                        Response(_(f"Erreur d'importation {e}"),
                                 status=status.HTTP_406_NOT_ACCEPTABLE)
                else:
                    Response(_(f"Erreur d'importation : Detail ne correspond pas"),
                             status=status.HTTP_406_NOT_ACCEPTABLE)

            return Response("poulpe", status=status.HTTP_200_OK)

        return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

    def get_permissions(self):
        permission_classes = [RootPermission]
        return [permission() for permission in permission_classes]
"""

"""
class ChargeCashless(viewsets.ViewSet):
    def create(self, request):
        configuration = Configuration.get_solo()
        if not configuration.key_cashless or not configuration.server_cashless:
            return Response(_("Serveur cashless non présent dans configuration"),
                            status=status.HTTP_405_METHOD_NOT_ALLOWED)

        try:
            response = requests.request("GET",
                                        f"{configuration.server_cashless}/api/checkcarteqruuid/{request.data.get('uuid')}/",
                                        headers={"Authorization": f"Api-Key {configuration.key_cashless}"},
                                        )

            if response.status_code != 200:
                return Response(_(f"Requete non comprise : {response.status_code}"),
                                status=status.HTTP_405_METHOD_NOT_ALLOWED)
        except Exception as e:
            return Response(_(f"Serveur cashless ne répond pas : {e}"), status=status.HTTP_408_REQUEST_TIMEOUT)

        validator = ChargeCashlessValidator(data=request.data, context={'request': request})
        if validator.is_valid():
            # serializer.save()
            return Response(validator.data, status=status.HTTP_201_CREATED)
        return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

    def get_permissions(self):
        permission_classes = [permissions.IsAuthenticated]
        return [permission() for permission in permission_classes]
"""


class OptionTicket(DeprecatedV1Mixin, viewsets.ViewSet):
    def list(self, request):
        queryset = OptionGenerale.objects.all()
        serializer = OptionsSerializer(queryset, many=True, context={'request': request})
        return Response(serializer.data)

    def create(self, request):
        validator = OptionsSerializer(data=request.data, context={'request': request})
        if validator.is_valid():
            validator.save()
            return Response(validator.data, status=status.HTTP_201_CREATED)
        else:
            for error in [validator.errors[error][0] for error in validator.errors]:
                if error.code == "unique":
                    return Response(validator.errors, status=status.HTTP_409_CONFLICT)
        return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)

    def get_permissions(self):
        return get_permission_Api_LR_Any_CU_Admin(self)


def borne_temps_4h():
    now = timezone.now()
    jour = now.date()
    tzlocal = Configuration.get_solo().get_tzinfo()

    # Les 4h sont ajoutees APRES avoir pose le fuseau, jamais avant : c'est ce
    # qui permet a l'offset d'etre recalcule pour l'heure d'arrivee. Les deux
    # nuits de bascule, la journee commerciale traverse le changement d'heure
    # (qui a lieu vers 2h-3h du matin). Un fuseau qui figerait l'offset de
    # minuit ferait deriver la borne d'une heure, et le ticket Z couvrirait la
    # mauvaise plage. C'est aussi pour cela que le fuseau vient de
    # `get_tzinfo()` (zoneinfo) et non de pytz.
    # / The 4 hours are added AFTER attaching the timezone, never before: this
    # lets the offset be recomputed for the resulting time. On the two DST
    # nights the business day crosses the transition (around 2-3am). Freezing
    # midnight's offset would drift the bound by an hour and the Z report would
    # cover the wrong range.
    debut_jour = datetime.combine(jour, datetime.min.time()).replace(tzinfo=tzlocal) + timedelta(hours=4)
    lendemain_quatre_heure = datetime.combine(jour, datetime.max.time()).replace(tzinfo=tzlocal) + timedelta(hours=4)

    if now < debut_jour:
        # Alors on demande au petit matin.
        # Les bornes sont ceux de la veille.
        return debut_jour - timedelta(days=1), debut_jour
    else:
        return debut_jour, lendemain_quatre_heure


class CancelSubscriptionInput(serializers.Serializer):
    uuid_membership = serializers.UUIDField(required=True)


class CancelSubscription(DeprecatedV1Mixin, APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        user = request.user
        is_htmx = request.headers.get('HX-Request') == 'true'

        # La carte re-rendue doit etre celle du skin COURANT. En dur sur
        # "classic", un clic depuis le skin V2 remplacait la carte V2 par une
        # carte Bootstrap classic (le bouton HTMX cible #membership-card-<uuid>
        # avec hx-swap="outerHTML"). / The re-rendered card must match the
        # CURRENT skin: hardcoding "classic" broke the V2 layout on click.
        from pages.services import gabarit_skin
        gabarit_carte = gabarit_skin("vues/compte/membership/membership_card.html")
        # Important: we must use the membership UUID here rather than the price UUID.
        # Rationale:
        # - A parent can purchase multiple memberships for several children under the same price.
        #   In that scenario, (user, price) is not unique and cannot safely target a single record.
        # - Exposing membership.uuid is acceptable in this context and avoids ambiguity.
        # - We still enforce ownership by looking up the membership by (uuid, user).
        validator = CancelSubscriptionInput(data=request.data)
        if not validator.is_valid():
            if is_htmx:
                # Can't render a specific card without a valid UUID → keep JSON error
                return HttpResponse(render_to_string(
                    gabarit_carte,
                    {
                        # no membership to render; return a minimal error block instead
                        'message_error': _('Invalid request.'),
                        'membership': None,
                    }
                ), status=400)
            return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)
        membership_uuid = validator.validated_data['uuid_membership']

        membership = None
        try:
            membership = Membership.objects.get(uuid=membership_uuid, user=user)
        except Membership.DoesNotExist:
            if is_htmx:
                # Without membership, we cannot render its card; return a small alert
                html = f"""
                <div class=\"alert alert-danger\" role=\"alert\">{_('Subscription not found for this user')}</div>
                """
                return HttpResponse(html, status=404)
            return Response(_('Subscription not found for this user'), status=status.HTTP_404_NOT_FOUND)

        # Le gabarit de la carte lit `membership.est_valide` et `membership.deadline`,
        # jamais les methodes : un appel depuis le gabarit peut declencher
        # set_deadline(), donc un save(). Ici on est dans le tenant de la requete,
        # le calcul est sur. / The card template reads attributes, never methods.
        membership.est_valide = membership.is_valid()

        # `origin` est le nom du lieu qui a delivre l'adhesion. C'est un attribut
        # pose par la vue, pas un champ du modele : sans lui, la carte re-rendue
        # affiche "Delivree par" suivi du vide. On est dans le tenant de la
        # requete, donc get_solo() renvoie bien le lieu courant.
        # / `origin` is the issuing venue's name, set by the view rather than
        # stored on the model: without it the re-rendered card shows an empty
        # "Issued by". We are in the request's tenant, so get_solo() is correct.
        membership.origin = Configuration.get_solo().organisation

        # Le gabarit affiche la fin d'engagement via un attribut, pas la methode :
        # get_iteration_end_date() lit le fuseau du lieu via get_solo().
        # / The template reads an attribute, not the method, which reads the
        # venue timezone via get_solo().
        membership.date_fin_engagement = membership.get_iteration_end_date()

        if membership.status != Membership.AUTO:
            if is_htmx:
                html = render_to_string(gabarit_carte, {
                    'membership': membership,
                    'message_error': _('No automatic renewal on this.'),
                })
                return HttpResponse(html, status=200)
            return Response(_('No automatic renewal on this.'), status=status.HTTP_406_NOT_ACCEPTABLE)

        if not membership.stripe_id_subscription:
            if is_htmx:
                html = render_to_string(gabarit_carte, {
                    'membership': membership,
                    'message_error': _('Stripe subscription ID missing'),
                })
                return HttpResponse(html, status=200)
            return Response(_('Stripe subscription ID missing'), status=status.HTTP_409_CONFLICT)

        # Use Stripe best practice: cancel at period end instead of immediate deletion
        try:
            stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
            # If using Connect in other places, add account param here as needed.
            sub = stripe.Subscription.modify(
                membership.stripe_id_subscription,
                cancel_at_period_end=True,
                stripe_account=Configuration.get_solo().get_stripe_connect_account(),
            )
        except stripe.error.InvalidRequestError as e:
            logging.getLogger(__name__).exception("Stripe InvalidRequestError while canceling subscription")
            if is_htmx:
                html = render_to_string(gabarit_carte, {
                    'membership': membership,
                    'message_error': _('Stripe error'),
                })
                return HttpResponse(html, status=200)
            return Response({'detail': _('Stripe error'), 'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logging.getLogger(__name__).exception("Unexpected error while canceling subscription")
            if is_htmx:
                html = render_to_string(gabarit_carte, {
                    'membership': membership,
                    'message_error': _('Unexpected error'),
                })
                return HttpResponse(html, status=200)
            return Response({'detail': _('Unexpected error'), 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # Mark as canceled (no more auto-renew). Keep benefits until period end.
        membership.status = Membership.CANCELED
        membership.save(update_fields=['status', 'last_action'])

        # Le statut vient de changer : la carte doit refleter le nouvel etat.
        # / Status just changed: refresh the value the card renders.
        membership.est_valide = membership.is_valid()

        # HTMX response: re-render the updated card with a success message
        success_message = _('Automatic renewal turned off. Your subscription remains active until the end of the current period.')
        if is_htmx:
            html = render_to_string(gabarit_carte, {
                'membership': membership,
                'message_success': success_message,
            })
            return HttpResponse(html, status=200)

        # Fallback JSON API response
        return Response({'detail': str(success_message), 'stripe': {'id': sub.id, 'cancel_at_period_end': sub.cancel_at_period_end}}, status=status.HTTP_200_OK)


@permission_classes([TenantAdminApiPermission])
class Gauge(DeprecatedV1Mixin, APIView):
    # INDISPENSABLE : get_apikey_valid() lit view.basename pour trouver le droit de la clé.
    # Un routeur le pose sur un ViewSet, mais pas path() sur une APIView. Sans cette ligne,
    # toute clé valide reçoit un 403. La route expose des comptes de billets : elle suit
    # donc le droit « ticket ».
    # / REQUIRED: get_apikey_valid() reads view.basename. path() does not set it on an
    # APIView, so without this line every valid key gets a 403.
    basename = "ticket"

    # API pour avoir l'état de la jauge (GAUGE in inglishe) et des billets scannés.
    def get(self, request):
        config = Configuration.get_solo()
        debut_jour, lendemain_quatre_heure = borne_temps_4h()
        queryset = Ticket.objects.filter(
            reservation__event__datetime__gte=debut_jour,
            reservation__event__datetime__lte=lendemain_quatre_heure,
            status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED]
        )

        data = {
            "gauge_max": config.jauge_max,
            "all_tickets": queryset.count(),
            "scanned_tickets": queryset.filter(status=Ticket.SCANNED).count()
        }

        return Response(data, status=status.HTTP_200_OK)


class TicketViewset(DeprecatedV1Mixin, viewsets.ViewSet):
    # Vérifie la clé API et que l'user de la clé est admin du tenant
    permission_classes = [TenantAdminApiPermission]

    def list(self, request):
        debut_jour, lendemain_quatre_heure = borne_temps_4h()

        queryset = Ticket.objects.filter(
            reservation__event__datetime__gte=debut_jour,
            reservation__event__datetime__lte=lendemain_quatre_heure,
            status__in=["K", "S"]
        )

        serializer = TicketSerializer(queryset, many=True, context={'request': request})
        return Response(serializer.data)

    def retrieve(self, request, pk=None):
        queryset = Ticket.objects.all()
        ticket = get_object_or_404(queryset, pk=pk)
        serializer = TicketSerializer(ticket)
        return Response(serializer.data)


class TicketPdf(DeprecatedV1Mixin, APIView):
    permission_classes = [AllowAny]

    def get(self, request, pk_uuid):
        ticket = get_object_or_404(Ticket, uuid=pk_uuid)

        VALID_TICKET_FOR_PDF = [Ticket.NOT_SCANNED, Ticket.SCANNED]
        if ticket.status not in VALID_TICKET_FOR_PDF:
            return Response('Invalid ticket', status=status.HTTP_403_FORBIDDEN)

        pdf_binary = create_ticket_pdf(ticket)
        response = HttpResponse(pdf_binary, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{ticket.pdf_filename()}"'
        return response


# On vérifie que les métatada soient les meme dans la DB et chez Stripe.
def metatadata_valid(paiement_stripe_db: Paiement_stripe, checkout_session):
    metadata_stripe_json = checkout_session.metadata
    metadata_stripe = json.loads(str(metadata_stripe_json))

    metadata_db_json = paiement_stripe_db.metadata_stripe
    metadata_db = json.loads(metadata_db_json)

    try:
        assert metadata_stripe == metadata_db
        assert set(metadata_db.keys()) == set(metadata_stripe.keys())
        for key in set(metadata_stripe.keys()):
            assert metadata_db[key] == metadata_stripe[key]
        return True
    except:
        logger.error(f"{timezone.now()} "
                     f"retour_stripe {paiement_stripe_db.uuid} : "
                     f"metadata ne correspondent pas : {metadata_stripe} {metadata_db}")
        return False


# S'execute juste après un retour Webhook ou redirection une fois le paiement stripe effectué.
# ex : BaseBillet.views.EventMVT.stripe_return
def paiment_stripe_validator(request, paiement_stripe: Paiement_stripe):
    """
    A VIRER, On passe maintenant ( get et post webhook ) par Paiement_stripe.update_checkout_status()
    """

    if paiement_stripe.traitement_en_cours:
        logger.info("    paiment_stripe_validator -> traitement en cours")
        data = {
            "msg": _('Payment confirmed. Tickets being generated and sent by email.'),
        }

        if paiement_stripe.reservation:
            serializer = TicketSerializer(paiement_stripe.reservation.tickets.all().exclude(status=Ticket.SCANNED),
                                          many=True)
            data["tickets"] = serializer.data

        return Response(
            data,
            status=status.HTTP_226_IM_USED
        )

    if paiement_stripe.reservation:
        if paiement_stripe.reservation.status == Reservation.PAID_ERROR:
            return Response(
                _("Email sending error, please check the email address."),
                status=status.HTTP_412_PRECONDITION_FAILED
            )

        if paiement_stripe.status == Paiement_stripe.VALID or paiement_stripe.reservation.status == Reservation.VALID:
            logger.info("    paiment_stripe_validator -> Paiement déja validé")
            serializer = TicketSerializer(paiement_stripe.reservation.tickets.filter(status=Ticket.NOT_SCANNED),
                                          many=True, context=request)

            data = {
                "msg": _('Payment confirmed. Tickets sent by email.'),
                "tickets": serializer.data,
            }

            return Response(
                data,
                status=status.HTTP_208_ALREADY_REPORTED
            )

    stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
    config = Configuration.get_solo()

    # SI c'est une source depuis INVOICE,
    # L'object vient d'être créé, on vérifie que la facture stripe
    # est payée et on met en VALID.
    if paiement_stripe.source == Paiement_stripe.INVOICE:
        paiement_stripe.traitement_en_cours = True
        invoice = stripe.Invoice.retrieve(
            paiement_stripe.invoice_stripe,
            stripe_account=config.get_stripe_connect_account()
        )

        if invoice.status == 'paid':
            paiement_stripe.status = Paiement_stripe.PAID
            paiement_stripe.last_action = timezone.now()
            paiement_stripe.traitement_en_cours = True
            # Le montant réellement encaissé, en centimes, tel que la facture l'annonce.
            # Une facture payée par le solde du client vaut 0 (un montant, pas « vide »).
            # Posé AVANT le save() : ce save() déclenche la transition vers PAID
            # (pre_save), qui doit trouver le montant déjà posé.
            # / The amount really collected, in cents, as the invoice announces it (0
            # when paid by the customer balance). Set BEFORE save(), which triggers the
            # PAID transition (pre_save).
            paiement_stripe.montant_encaisse = invoice.amount_paid
            paiement_stripe.save()

            return Response(
                _('Invoice ok'),
                status=status.HTTP_202_ACCEPTED
            )

        else:
            return Response(
                _(f'Stripe invoice: {invoice.status} - payment: {paiement_stripe.status}'),
                status=status.HTTP_402_PAYMENT_REQUIRED
            )

    # Sinon c'est un paiement stripe checkout pas encore validé
    elif paiement_stripe.status != Paiement_stripe.VALID:
        checkout_session = stripe.checkout.Session.retrieve(
            paiement_stripe.checkout_session_id_stripe,
            stripe_account=config.get_stripe_connect_account()
        )

        paiement_stripe.customer_stripe = checkout_session.customer

        # Vérifie que les metatada soient cohérentes : NTUI
        if metatadata_valid(paiement_stripe, checkout_session):
            logger.info("metadata valide")

            # Paiement foiré ou expiré
            if checkout_session.payment_status == "unpaid":
                paiement_stripe.status = Paiement_stripe.PENDING
                if datetime.now().timestamp() > checkout_session.expires_at:
                    paiement_stripe.status = Paiement_stripe.EXPIRE
                paiement_stripe.save()

                return Response(
                    f'Stripe: {checkout_session.payment_status} - payment: {paiement_stripe.status}',
                    status=status.HTTP_402_PAYMENT_REQUIRED
                )

            elif checkout_session.payment_status == "paid":

                # le .save() lance le process pre_save BaseBillet.models.send_to_cashless
                # qui modifie le status de chaque ligne
                # et envoie les informations au serveur cashless.
                # si validé par le serveur cashless, alors la ligne sera VALID.
                # Si toute les lignes sont VALID, le paiement_stripe sera aussi VALID
                # grace au post_save BaseBillet.models.check_status_stripe

                paiement_stripe.status = Paiement_stripe.PAID
                paiement_stripe.last_action = timezone.now()
                paiement_stripe.traitement_en_cours = True

                # Dans le cas d'un nouvel abonnement
                # On va chercher le numéro de l'abonnement stripe
                # Et sa facture
                if checkout_session.mode == 'subscription':
                    if bool(checkout_session.subscription):
                        paiement_stripe.subscription = checkout_session.subscription
                        subscription = stripe.Subscription.retrieve(
                            checkout_session.subscription,
                            stripe_account=config.get_stripe_connect_account()
                        )
                        paiement_stripe.invoice_stripe = subscription.latest_invoice

                paiement_stripe.save()
                logger.info("*" * 30)
                logger.info(
                    f"{datetime.now()} - paiment_stripe_validator - checkout_session.payment_status : {checkout_session.payment_status}")
                logger.info(
                    f"{datetime.now()} - paiment_stripe_validator - paiement_stripe.save() {paiement_stripe.status}")
                logger.info("*" * 30)

            else:
                paiement_stripe.status = Paiement_stripe.CANCELED
                paiement_stripe.save()
        else:
            return Response(_(f'Meta error'), status=status.HTTP_406_NOT_ACCEPTABLE)

    # on vérifie le changement de status
    paiement_stripe.refresh_from_db()

    # Derniere action : on crée et envoie les billets si besoin
    if paiement_stripe.source == Paiement_stripe.API_BILLETTERIE:
        if paiement_stripe.reservation:
            if paiement_stripe.reservation.status == Reservation.VALID:
                serializer = TicketSerializer(paiement_stripe.reservation.tickets.filter(status=Ticket.NOT_SCANNED),
                                              many=True, context=request)
                # import ipdb; ipdb.set_trace()
                data = {
                    "msg": _('Payment confirmed. Tickets sent by email.'),
                    "tickets": serializer.data,
                }
                return Response(
                    data,
                    status=status.HTTP_208_ALREADY_REPORTED
                )
        if paiement_stripe.status == Paiement_stripe.VALID:
            return Response(
                _('Payment confirmed.'),
                status=status.HTTP_208_ALREADY_REPORTED
            )

        elif paiement_stripe.status == Paiement_stripe.PAID:
            logger.info(f"Paiement_stripe.API_BILLETTERIE  : {paiement_stripe.status}")
            data = {
                "msg": _('Payment confirmed. Tickets being generated and sent by email.'),
            }
            if paiement_stripe.reservation:
                serializer = TicketSerializer(paiement_stripe.reservation.tickets.all().exclude(status=Ticket.SCANNED),
                                              many=True)
                data['tickets'] = serializer.data
            return Response(
                data,
                status=status.HTTP_202_ACCEPTED
            )

    raise Http404(f'{paiement_stripe.status}')


"""
# Déplacé dans Basebillet Tenant

@permission_classes([permissions.AllowAny])
class Onboard_stripe_return(APIView):
    def get(self, request, id_acc_connect):
        # La clé du compte principal stripe connect
        stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
        # Récupération des info lié au lieu via sont id account connect
        info_stripe = stripe.Account.retrieve(id_acc_connect)
        details_submitted = info_stripe.details_submitted

        if details_submitted:
            import ipdb; ipdb.set_trace()


            futur_conf = WaitingConfiguration.objects.get(stripe_connect_account=id_acc_connect)
            logger.info(f"details_submitted : {details_submitted}")
            # create_tenant(futur_conf.pk)
            return Response(f"ok", status=status.HTTP_200_OK)
        else:
            # Si les infos stripe ne sont pas complète, on renvoie l'url onboard pour les completer
            return Response(f"{create_account_link_for_onboard()}", status=status.HTTP_206_PARTIAL_CONTENT)
"""


@permission_classes([permissions.AllowAny])
class Get_user_pub_pem(APIView):
    def post(self, request):
        # Si laboutik est déja configuré sur ce tenant, on envoie bouler
        config = Configuration.get_solo()
        if config.server_cashless or config.key_cashless:
            if not settings.DEBUG:
                logger.error("cashless already config for this tenant")
                return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)

        # un simple return de pub key
        # Utile pour pinger et faire la première co du cahsless laboutik
        # Il faut que l'admin dans le cashless soit le même que l'admin de ce tenant
        User = get_user_model()
        user: TibilletUser = get_object_or_404(User, email=f"{request.data['email']}")
        if not user.is_tenant_admin(connection.tenant):
            return Response(status=status.HTTP_401_UNAUTHORIZED)

        data = {
            'public_pem': f"{user.get_public_pem()}",
        }
        return Response(data=data, status=status.HTTP_200_OK)


@permission_classes([permissions.AllowAny])
class Onboard_laboutik(APIView):
    def post(self, request):
        config = Configuration.get_solo()

        # VERROU DE MOTEUR : un lieu sur le moteur V2 (fedow_core) n'a jamais de caisse
        # LaBoutik V1. La V1 tient la monnaie dans l'ancien Fedow : deux moteurs dans un
        # meme lieu, sans rien pour reconcilier les soldes. Seul un lieu legacy (ancien
        # Fedow) peut appairer une caisse V1. Ce refus passe AVANT le verrou des modules
        # ci-dessous : c'est la regle la plus large. Jamais desarme en DEBUG.
        # / ENGINE LOCK: a V2 venue never pairs a V1 POS (two engines, no reconciliation).
        #   Only a legacy venue may pair one. Checked before the module lock below.
        if not lieu_en_moteur_legacy():
            logger.warning(
                f"Onboard LaBoutik V1 refuse sur le tenant "
                f"{connection.tenant.schema_name} : lieu sur le moteur V2."
            )
            return Response(
                {
                    "detail": _("Ce lieu utilise le moteur de monnaie V2. "
                                "Une caisse LaBoutik V1 ne peut pas s'y connecter."),
                    "code": "lieu_en_moteur_v2",
                },
                status=status.HTTP_409_CONFLICT,
            )

        # VERROU V1/V2 : une caisse LaBoutik V1 (conteneur separe) ne peut PAS
        # s'appairer sur un lieu ou la caisse V2 tourne deja. Les deux tiennent la
        # monnaie dans un moteur different — la V2 dans fedow_core (base locale), la
        # V1 dans le Fedow distant — et rien ne reconcilie les deux soldes.
        # Ce verrou n'est JAMAIS desarme en DEBUG, contrairement au garde juste en
        # dessous : c'est en developpement qu'on monte le banc V1/V2, donc c'est la
        # qu'il doit proteger. Pour brancher une caisse V1 sur un lieu, eteindre
        # d'abord son module "Caisse & restauration".
        # / V1/V2 LOCK: a V1 POS cannot pair with a venue already running the V2 cash
        #   register — each keeps the money in a different engine, with nothing
        #   reconciling the two balances. Never disabled in DEBUG: the V1/V2 bench
        #   lives in development, so that is where the lock must hold.
        # Trois modules, pas seulement la caisse : le handshake V1 pose une cle RSA cashless
        # sur la place Fedow, ce qui retire a Lespass le droit d'appeler Fedow avec sa seule
        # cle de place (Fedow exige alors une signature de place que Lespass ne sait pas
        # produire). Le kiosk et la monnaie locale tombent donc en 403 tout autant que la
        # caisse. Les refuser tous les trois, c'est appliquer la regle a ce qu'elle protege
        # vraiment.
        # / Three modules, not just the POS: the V1 handshake sets a cashless RSA key on the
        #   Fedow place, revoking Lespass' key-only access. Kiosk and local currency break
        #   just as much as the cash register.
        modules_v2_actifs = [
            nom for nom, actif in (
                ("module_caisse", config.module_caisse),
                ("module_kiosk", config.module_kiosk),
                ("module_monnaie_locale", config.module_monnaie_locale),
            ) if actif
        ]
        if modules_v2_actifs:
            logger.warning(
                f"Onboard LaBoutik V1 refuse sur le tenant "
                f"{connection.tenant.schema_name} : modules V2 actifs "
                f"({', '.join(modules_v2_actifs)})."
            )
            return Response(
                {
                    "detail": _("Des fonctions LaBoutik V2 sont actives sur ce lieu. "
                                "Désactivez les modules « Caisse & restauration », "
                                "« Borne kiosk » et « Monnaie locale & cashless » "
                                "avant de connecter une caisse LaBoutik V1."),
                    "code": "modules_v2_actifs",
                    "modules": modules_v2_actifs,
                },
                status=status.HTTP_409_CONFLICT,
            )

        # Si laboutik est déja configuré sur ce tenant, on envoi bouler
        if config.server_cashless or config.key_cashless:
            if not settings.DEBUG:
                return Response(status=status.HTTP_409_CONFLICT)

        # On va demander une liaison cashless <-> place a Fedow :
        email_admin = f"{request.data['email']}"
        user_admin: TibilletUser = connection.tenant.user_admin.get(email=email_admin)
        logger.info(f"Création de la place Fedow avec admin : {user_admin}")
        fedowAPI = FedowAPI(admin=user_admin)

        # Ensure wallet exist for fedow api call
        fedowAPI.wallet.get_or_create_wallet(user_admin)
        # Get the temp key for the laboutik onboard
        temp_key = fedowAPI.place.link_cashless_to_place(admin=user_admin)
        fconfig = fedowAPI.fedow_config
        json_key_to_cashless = {
            "domain": fconfig.fedow_domain(),
            "uuid": f"{fconfig.fedow_place_uuid}",
            "temp_key": temp_key,
        }

        # Onboard du cashless, première connection à l'install !
        config.server_cashless = f"{request.data['server_cashless']}"
        config.laboutik_public_pem = f"{request.data['pum_pem_cashless']}"
        logger.info(f'Onboard Laboutik depuis : {config.server_cashless} pour le tenant : {connection.tenant}')

        # Un premier hello world a été fait précédemment pour envoyer la clé publique du premier admin de ce tenant
        # On tente de déchiffrer la clé api avec la clé privée de l'admin
        cypher_key_cashless = f"{request.data['key_cashless']}"
        config.key_cashless = rsa_decrypt_string(utf8_enc_string=cypher_key_cashless,
                                                 private_key=user_admin.get_private_key())

        logger.info("Serveur LaBoutik onboarded !")

        # La clé rsa ne peux chiffrer que des petites clés,
        # on chiffre alors avec fernet ET rsa (on fait comme TLS!)
        rand_key = Fernet.generate_key()
        cypher_rand_key = rsa_encrypt_string(utf8_string=rand_key.decode('utf8'),
                                             public_key=get_public_key(config.laboutik_public_pem))

        encryptor = Fernet(rand_key)
        cypher_json_key_to_cashless = encryptor.encrypt(data_to_b64(json_key_to_cashless)).decode('utf8')


        adress = f"{config.postal_address.street_address}" if config.postal_address else ""
        city = f"{config.postal_address.address_locality}" if config.postal_address else ""
        country = f"{config.postal_address.address_country}" if config.postal_address else ""
        postal_code = f"{config.postal_address.postal_code}" if config.postal_address else ""

        data = {
            'cypher_rand_key': cypher_rand_key,
            'cypher_json_key_to_cashless': cypher_json_key_to_cashless,
            "organisation_name": config.organisation,
            "adress": adress,
            "city": city,
            "country": country,
            "postal_code": postal_code,
            "tva_number": config.tva_number,
            "siren": config.siren,
            "phone": config.phone,
            "site_web": config.site_web,
        }
        # Tout s'est bien passé, on sauvegarde la configuration
        config.save()
        return Response(data=data, status=status.HTTP_200_OK)


# @permission_classes([permissions.AllowAny])
# class Onboard(APIView):
#     def get(self, request):
#         return Response(f"{create_account_link_for_onboard()}", status=status.HTTP_202_ACCEPTED)


# api check wallet
class Wallet(DeprecatedV1Mixin, viewsets.ViewSet):

    @action(detail=False, methods=['POST'], permission_classes=[TenantAdminApiPermission])
    def get_stripe_checkout_with_email(self, request):
        # Création d'un lien de paiement pour une recharge Stripe.
        # Peut être réalisée par n'importe qui. Valide du moment qu'il y a paiement.
        serializer = EmailSerializer(data=request.data)
        if not serializer.is_valid():
            # success_url = request.data.get('success_url')
            # cancel_url = request.data.get('cancel_url')
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        email = serializer.validated_data['email']
        user: "HumanUser" = get_or_create_user(email)
        if not user:
            return Response(_(f"Invalid user"), status=status.HTTP_406_NOT_ACCEPTABLE)

        fedowAPI = FedowAPI()
        stripe_checkout_url = fedowAPI.wallet.get_federated_token_refill_checkout(user)
        if stripe_checkout_url:
            # Envoi du lien
            data = {
                "stripe_checkout_url": f"{stripe_checkout_url}"
            }
            return Response(data=data, status=status.HTTP_201_CREATED)

        return Response(status=status.HTTP_503_SERVICE_UNAVAILABLE)



@permission_classes([permissions.AllowAny])
class Webhook_stripe(APIView):

    def post(self, request):
        payload = request.data
        # logger.info(f"Webhook_stripe --> {payload}")
        logger.info(f"Webhook_stripe --> {payload.get('type')} - id : {payload.get('id')}")
        try :
            payload_object = payload['data']['object']
            metadata = payload_object['metadata']
            logger.info(f"Webhook_stripe metadata --> {metadata}")
        except KeyError:
            pass


        ##################
        # 4 Type de webhook possible :
        # - Checkout session completed et async completed pour les SEPA
        # - Transfert stripe compte à compte
        # - invoice paid pour un paiement récurrent
        ##################

        # c'est une requete depuis un webhook stripe
        if payload.get('type') == "checkout.session.completed" or payload.get('type') == "checkout.session.async_payment_succeeded":
            if "return_refill_wallet" in payload["data"]["object"]["success_url"]:
                return Response(f"Ce checkout est pour fedow.", status=status.HTTP_205_RESET_CONTENT)

            if not payload["data"]["object"]["metadata"].get('tenant'):
                # Pas le payload entier : il contient l'e-mail et le nom du client.
                # / Not the whole payload: it holds the customer's email and name.
                logger.warning(f"Webhook_stripe Pas de tenant dans metadata --> {payload.get('type')} - id : {payload.get('id')}")
                return Response(f"Pas de tenant dans metadata, pas pour nous ? {payload}",
                                status=status.HTTP_204_NO_CONTENT)

            tenant_uuid_in_metadata = payload["data"]["object"]["metadata"]["tenant"]
            if tenant_uuid_in_metadata == "payment_link" :
                return Response(f"Payment link ? Pas besoin de traitement.",status=status.HTTP_204_NO_CONTENT)

            tenant = Client.objects.get(uuid=tenant_uuid_in_metadata)
            with tenant_context(tenant):
                paiement_stripe = Paiement_stripe.objects.get(
                    checkout_session_id_stripe=payload['data']['object']['id'])
                logger.info(
                    f"Webhook_stripe --> {payload.get('type')} - id : {payload.get('id')} - with tenant_context({tenant}) -> paiment_stripe_validator")

                if paiement_stripe.traitement_en_cours:
                    return Response(f"Traitement en cours : {paiement_stripe.get_status_display()}", status=status.HTTP_208_ALREADY_REPORTED)

                paiement_stripe.update_checkout_status() # mets à jour l'objet stripe.subscription si besoin

                paiement_stripe.refresh_from_db()

                # Si c'est un paiement SEPA en attente, on envoie un mail via Celery pour prévenir
                # Le moyen se lit sur le paiement (`moyen`, posé par
                # update_checkout_status), pas sur une de ses lignes.
                # / The method is read on the payment, not on one of its lines.
                if paiement_stripe.status == Paiement_stripe.PENDING:
                    if paiement_stripe.moyen == PaymentMethod.STRIPE_SEPA_NOFED:
                        # Envoi d'un email FALC pour informer l'utilisateur.
                        # Objectif: dire simplement que la demande est prise en compte
                        # et que l'adhésion sera active après réception du prélèvement SEPA.
                        try:
                            # On peut avoir plusieurs lignes. On cible les lignes d'adhésion.
                            memberships = set()
                            for ligne in paiement_stripe.lignearticles.all():
                                if getattr(ligne, 'membership', None):
                                    memberships.add(ligne.membership)

                            # Envoi un mail par adhésion (en pratique, souvent 1)
                            for membership in memberships:
                                send_membership_sepa_pending_user.delay(str(membership.uuid))
                        except Exception as e:
                            logger.error(f"Erreur envoi email SEPA pending: {e}")

                # FR: Si c'est une contribution Crowds payée via Stripe (direct_debit),
                #     on met à jour la contribution en PAID et on envoie l'email de confirmation.
                #     Cela couvre le cas où l'utilisateur ne revient pas sur le site après Stripe
                #     (navigateur fermé, timeout, etc.).
                # EN: If this is a Crowds contribution paid via Stripe (direct_debit),
                #     update the contribution to PAID and send the confirmation email.
                #     This covers the case where the user doesn't return to the site after Stripe
                #     (browser closed, timeout, etc.).
                contribution_uuid = metadata.get("contribution_uuid")
                if contribution_uuid and paiement_stripe.status in [Paiement_stripe.PAID, Paiement_stripe.VALID]:
                    try:
                        from crowds.models import Contribution
                        from crowds.tasks import email_contribution_paid_user
                        from BaseBillet.tasks import notifier_une_contribution
                        from comptabilite.models import ConfigurationDesRapports
                        contribution = Contribution.objects.select_related(
                            "ligne_article",
                        ).get(pk=contribution_uuid)
                        if contribution.payment_status != Contribution.PaymentStatus.PAID:
                            contribution.payment_status = Contribution.PaymentStatus.PAID
                            contribution.paid_at = timezone.now()
                            contribution.save(update_fields=["payment_status", "paid_at"])
                            logger.info(f"Webhook_stripe: Contribution Crowds {contribution_uuid} marquée PAID")

                            # FR: Passer la LigneArticle en VALID et libérer traitement_en_cours.
                            #     Le produit "crowdfunding" a categorie_article=NONE, pas de trigger automatique.
                            # EN: Set LigneArticle to VALID and release traitement_en_cours flag.
                            if contribution.ligne_article:
                                contribution.ligne_article.status = LigneArticle.VALID
                                contribution.ligne_article.save(update_fields=["status"])
                            paiement_stripe.traitement_en_cours = False
                            paiement_stripe.status = Paiement_stripe.VALID
                            paiement_stripe.save(update_fields=["traitement_en_cours", "status"])

                            # FR: Envoyer l'email de confirmation (async via Celery)
                            # EN: Send confirmation email (async via Celery)
                            email_contribution_paid_user.delay(
                                tenant.schema_name,
                                str(contribution.pk),
                            )

                            # Le mail immédiat à l'équipe, si la case est cochée dans
                            # « Envoi des rapports ». Même appel au retour de Stripe
                            # (crowds/views.py, contribution_stripe_return).
                            # / The team's immediate mail, if ticked. Same call in crowds/views.py.
                            if ConfigurationDesRapports.get_solo().notifier_les_contributions:
                                notifier_une_contribution.delay(str(contribution.pk))
                    except Exception as e:
                        logger.error(f"Webhook_stripe: erreur mise à jour contribution Crowds: {e}")

                return Response(f"Traité par /api/Webhook_stripe : {paiement_stripe.get_status_display()}", status=status.HTTP_200_OK)

        elif payload.get('type') == "checkout.session.async_payment_failed":
            if not payload["data"]["object"]["metadata"].get('tenant'):
                # Pas le payload entier : il contient l'e-mail et le nom du client.
                # / Not the whole payload: it holds the customer's email and name.
                logger.warning(f"Webhook_stripe Pas de tenant dans metadata --> {payload.get('type')} - id : {payload.get('id')}")
                return Response(f"Pas de tenant dans metadata, pas pour nous ? {payload}",
                                status=status.HTTP_204_NO_CONTENT)

            tenant_uuid_in_metadata = payload["data"]["object"]["metadata"]["tenant"]
            if tenant_uuid_in_metadata == "payment_link" :
                return Response(f"Payment link ? Pas besoin de traitement.",status=status.HTTP_204_NO_CONTENT)

            tenant = Client.objects.get(uuid=tenant_uuid_in_metadata)
            with tenant_context(tenant):
                paiement_stripe = Paiement_stripe.objects.get(
                    checkout_session_id_stripe=payload['data']['object']['id'])
                logger.info(
                    f"Webhook_stripe --> {payload.get('type')} - id : {payload.get('id')} - with tenant_context({tenant}) -> paiment_stripe_validator")

                if paiement_stripe.traitement_en_cours:
                    return Response(f"Traitement en cours : {paiement_stripe.get_status_display()}", status=status.HTTP_208_ALREADY_REPORTED)


                paiement_stripe.update_checkout_status() # mets à jour l'objet stripe.subscription si besoin
                paiement_stripe.status = Paiement_stripe.FAILED
                paiement_stripe.lignearticles.all().update(status=LigneArticle.FAILED)
                paiement_stripe.save()

                # Prélèvement SEPA refusé : Stripe a dit non. Le passage à FAILED ne
                # déclenche aucune transition : la vente du paiement est annulée ici,
                # explicitement, si elle est encore en attente (sans numéro).
                # / Refused SEPA debit: the FAILED status fires no transition, so the
                # payment's pending sale is cancelled here, explicitly.
                from BaseBillet.models_vente import Vente
                from BaseBillet.services_vente import annuler_vente

                vente_du_paiement = paiement_stripe.vente
                if vente_du_paiement is not None and vente_du_paiement.statut == Vente.Statut.EN_ATTENTE:
                    # Aucune exception ne sort d'ici, comme pour CANCELED
                    # (BaseBillet/signals.py `annuler_la_vente_du_paiement_stripe`) : le
                    # paiement est déjà « échoué », l'adhésion doit être réarmée et le mail
                    # parti. Une annulation qui échoue laisse la vente telle quelle et est
                    # journalisée (Sentry).
                    # / No exception leaves here (like CANCELED): a failed cancellation
                    # leaves the sale as is and is logged.
                    try:
                        annuler_vente(vente_du_paiement)
                    except Exception as erreur:
                        logger.error(
                            f"Annulation de la vente du paiement Stripe {paiement_stripe.uuid} "
                            f"(SEPA refusé) en échec, vente laissée telle quelle : {erreur!r}"
                        )

                # Échec du prélèvement SEPA : on réarme les adhésions liées qui
                # étaient "paiement soumis, en attente". On les repasse en
                # "validé par admin" pour que l'adhérent puisse relancer un
                # paiement via son lien (sinon il reste bloqué sur un lien inactif).
                # / SEPA debit failed: rearm linked memberships that were
                # "payment pending" back to "admin validated" so the member can
                # pay again via the link (otherwise stuck on a dead link).
                for membership in paiement_stripe.membership.filter(status=Membership.PAYMENT_PENDING):
                    membership.status = Membership.ADMIN_VALID
                    membership.save(update_fields=['status'])

                # envoyer ici le mail d'echec de paiement
                send_payment_refused_user.delay(str(paiement_stripe.uuid))
                return Response(f"Traité par /api/Webhook_stripe : {paiement_stripe.get_status_display()}", status=status.HTTP_200_OK)


        elif payload.get('type') == "transfer.created":

            #TODO: tout mettre dans un celery :
            stripe_connect_account = payload["data"]["object"]["destination"]
            created = datetime.fromtimestamp(payload["data"]["object"]["created"])
            transfer_id = payload["data"]["object"]["id"]

            # Vérification de la requete chez Stripe
            stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
            transfer = stripe.Transfer.retrieve(transfer_id)
            # Un refus renvoie une reponse 400 explicite et une ligne de journal,
            # plutot qu'une exception qui finit en erreur 500 avec une trace serveur.
            # / A refusal returns an explicit 400 and a log line, not a 500 crash.
            if stripe_connect_account != transfer.destination:
                logger.error(f"transfer.created : destinataire contredit par Stripe ({transfer_id})")
                return Response("Transfert stripe illegal", status=status.HTTP_400_BAD_REQUEST)

            # Le montant du payload doit etre celui que Stripe confirme. Le Fedow
            # relit Stripe, mais l'ancien LaBoutik (amount / 100) et
            # Paiement_stripe.total() lisent le payload : un montant qui contredit
            # Stripe afficherait une somme fausse en caisse et dans l'admin.
            # / The payload amount must match what Stripe confirms: legacy LaBoutik
            #   and Paiement_stripe.total() read the payload.
            if payload["data"]["object"]["amount"] != transfer.amount:
                logger.error(f"transfer.created : montant contredit par Stripe ({transfer_id})")
                return Response(
                    "Montant du transfert stripe contredit par Stripe",
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # On est sur le tenant root. Il faut chercher le tenant correspondant.

            #TODO : prendre le tenant dans le metadata ?
            for tenant in Client.objects.all().exclude(categorie__in=[Client.ROOT, Client.WAITING_CONFIG]):
                with tenant_context(tenant): # Comment faire sans itérer dans tout les tenant ?
                    config = Configuration.get_solo()
                    tenant_stripe_connect_account = config.get_stripe_connect_account()
                    if tenant_stripe_connect_account:
                        if tenant_stripe_connect_account == stripe_connect_account:

                            # Le paiement a déja été pris en compte
                            if Paiement_stripe.objects.filter(payment_intent_id=transfer_id).exists():
                                return Response(f"Déja pris en compte", status=status.HTTP_208_ALREADY_REPORTED)

                            try:
                                # Envoi à Fedow
                                fedowAPI = FedowAPI()
                                serializer_transaction = fedowAPI.wallet.global_asset_bank_stripe_deposit(payload)
                                hash = serializer_transaction.fedow_transaction.hash
                                uuid = serializer_transaction.fedow_transaction.uuid
                                payload['fedow_transaction_hash'] = str(hash)
                                payload['fedow_transaction_uuid'] = str(uuid)

                                # Envoie à Laboutik
                                send_stripe_bank_deposit_to_laboutik.delay(payload)
                                # logger.info(f"Envoyé à Laboutik. Création de la ligne comptable :")
                                # logger.info(f"{payload}")

                                # Création du paiement stripe
                                pstripe = Paiement_stripe.objects.create(
                                    detail=_("Versement de monnaie globale"),
                                    payment_intent_id=transfer_id,
                                    metadata_stripe=json.dumps(payload),
                                    order_date=created,
                                    status=Paiement_stripe.VALID,
                                    traitement_en_cours=True,
                                    source=Paiement_stripe.TRANSFERT,
                                    source_traitement=Paiement_stripe.WEBHOOK,
                                )
                                pstripe.fedow_transactions.add(serializer_transaction.fedow_transaction)

                                # La vente « virement reçu » du paiement, encaissée maintenant.
                                # Un échec ne fait pas perdre le virement (paiement, Fedow et
                                # LaBoutik sont déjà passés) : réponse 201 comme avant, ligne
                                # ERROR au journal, et la commande `rattraper_les_virements_recus`
                                # écrira la vente plus tard.
                                # L'import est fait ICI, dans la branche : le nom de la fabrique
                                # est relu dans `BaseBillet.services_vente` à chaque appel. Le test
                                # `test_D_un_echec_de_la_vente_ne_fait_pas_perdre_le_virement` la
                                # remplace dans ce module ; un import en tête de fichier casserait
                                # ce test.
                                # / The "transfer received" sale, settled now. A failure does not
                                # lose the transfer: 201 as before, ERROR log, caught up later.
                                # Imported here so the name is read in services_vente at each call.
                                from BaseBillet.services_vente import (
                                    PREFIXE_DE_LA_CLE_D_UN_VIREMENT_RECU,
                                    ecrire_la_vente_d_un_virement_recu,
                                )
                                try:
                                    ecrire_la_vente_d_un_virement_recu(
                                        pstripe,
                                        payload["data"]["object"]["amount"],
                                        f"{PREFIXE_DE_LA_CLE_D_UN_VIREMENT_RECU}{pstripe.uuid}",
                                    )
                                except Exception as erreur_de_la_vente:
                                    logger.error(
                                        f"transfer.created : vente « virement reçu » non écrite "
                                        f"pour le paiement {pstripe.uuid} "
                                        f"({type(erreur_de_la_vente).__name__} : {erreur_de_la_vente}). "
                                        f"À rattraper : rattraper_les_virements_recus.",
                                        exc_info=True,
                                    )

                                logger.info(
                                    f'transfer.created OK : Paiement_stripe.objects.created : {pstripe.uuid_8()} : hash fedow {hash}')
                                return Response(
                                    f'transfer.created OK : Paiement_stripe.objects.created : {pstripe.uuid_8()} : hash fedow {hash}',
                                    status=status.HTTP_201_CREATED)
                            except Exception as e:
                                logger.error(f"Error processing Stripe transfer for tenant {tenant}: {str(e)}")
                                raise e
            # send_stripe_transfert_to_laboutik(payload)


        elif payload.get('type') == "invoice.paid": # Les abonnements
            # logger.info(f" ")
            # logger.info(payload)
            # logger.info(f" ")

            payload_object = payload['data']['object']
            billing_reason = payload_object['billing_reason']

            # C'est un renouvellement d'abonnement
            if billing_reason == 'subscription_cycle':
                if payload_object.get('paid') or payload_object.get('status') == 'paid' : # premier cas old code, second cas nouvelle api stripe ?
                    logger.info(f"Webhook_stripe invoice.paid. billing_reason : {billing_reason}")
                    # On va chercher le tenant de l'abonnement grâce au metadata inséré au moment de la création du checktout :
                    # BaseBillet.validators.MembershipValidator.get_checkout_stripe
                    try :
                        # les metadata ont été généré lors de la création du checkout
                        try :
                            metadata = payload_object['subscription_details']['metadata']
                        except KeyError: # nouvelle api ? les metadata sont dans l'objet parent
                            metadata = payload_object['parent']['subscription_details']['metadata']

                        try :
                            stripe_id_subscription = payload_object['subscription']
                        except KeyError:
                            stripe_id_subscription = payload_object['parent']['subscription_details']['subscription']

                        logger.info(f"Webhook_stripe metadata --> {metadata}")

                        # Abonnement sans metadata TiBillet : il n'a pas été créé par
                        # Lespass. Avec Stripe Connect, la plateforme reçoit les webhook
                        # de TOUS les comptes connectés, y compris pour les abonnements
                        # que le lieu a créés lui-même dans son dashboard Stripe.
                        # C'est la même garde que checkout.session.completed plus haut.
                        # Niveau ERROR volontaire : Sentry en fait une alerte (un warning
                        # ne créerait qu'un breadcrumb, event_level=ERROR par défaut) et
                        # un gestionnaire va vérifier l'abonnement. Mais on répond 204,
                        # sinon Stripe réessaie pendant 3 jours et chaque essai lève une 500.
                        # / Subscription with no TiBillet metadata: not created by Lespass.
                        # / Connect forwards every connected account's webhooks, including
                        # / subscriptions the venue created itself in its Stripe dashboard.
                        # / ERROR on purpose: Sentry alerts (a warning would only be a
                        # / breadcrumb). 204 so Stripe stops retrying.
                        if not metadata.get('tenant'):
                            logger.error(
                                f"    Webhook_stripe invoice.paid : abonnement sans metadata "
                                f"TiBillet, ignoré. subscription={stripe_id_subscription} "
                                f"invoice={payload_object['id']} "
                                f"compte_stripe={payload_object.get('account_name')}"
                            )
                            return Response(
                                "Abonnement sans metadata TiBillet, ignoré.",
                                status=status.HTTP_204_NO_CONTENT,
                            )

                        tenant_uuid = metadata['tenant']
                        membership_uuid = metadata['membership_uuid']
                        price_uuid = metadata['price_uuid']
                        tenant = Client.objects.get(uuid=tenant_uuid)
                        logger.info(f"Webhook_stripe invoice.paid. tenant : {tenant.name}")
                        with tenant_context(tenant), transaction.atomic():
                            # L'adhésion est relue SOUS VERROU, dans une transaction, AVANT
                            # le contrôle `last_stripe_invoice` : deux `invoice.paid`
                            # simultanés pour la même facture passent l'un après l'autre.
                            # Le second attend la fin du premier, relit la facture déjà
                            # comptée, et ne crée ni paiement ni vente.
                            # `of=("self",)` : seule la ligne de l'adhésion est verrouillée,
                            # pas le tarif joint par le filtre `price__uuid`.
                            # / The membership is read UNDER LOCK, in a transaction, BEFORE
                            # the last_stripe_invoice check: two simultaneous invoice.paid
                            # for the same invoice run one after the other. Only the
                            # membership row is locked, not the joined price.
                            membership = Membership.objects.select_for_update(of=("self",)).get(
                                uuid=membership_uuid,
                                stripe_id_subscription=stripe_id_subscription,
                                price__uuid=price_uuid
                            )

                            # Pas str(membership) : c'est le nom ou l'e-mail de l'adherent.
                            # / Not str(membership): it is the member's name or email.
                            logger.info(f"    get membership uuid : {uuid_court(membership.uuid)}")
                            invoice = payload_object['id']
                            last_stripe_invoice = membership.last_stripe_invoice

                            # Même adhésion, mais facture différente :
                            # C'est alors un renouvellement automatique.
                            if invoice != last_stripe_invoice:
                                logger.info((f'    nouvelle facture arrivée : {invoice}'))

                                # Fabrication de l'objet PaiementStripe en db avec un statu UNPAID
                                paiement_stripe = new_entry_from_stripe_subscription_invoice(
                                    user=membership.user, id_invoice=invoice, membership=membership)

                                # Validation du paiement stripe ( va checker l'api stripe )
                                # renvoie un objet request. TODO: Séparer la validation du renvoi HTTP...
                                ret = paiment_stripe_validator(request, paiement_stripe)

                                # 202 veut dire que la facture a été validée
                                # les triggers ont été lancé :
                                # if ret.status_code == status.HTTP_202_ACCEPTED:
                                # import ipdb; ipdb.set_trace()
                                return ret

                            else:
                                logger.info((f'    facture déja créée et comptabilisée : {invoice}'))

                    except Membership.DoesNotExist:
                        # On releve volontairement l'exception : ce cas ne doit jamais
                        # se produire en production. Sentry en fait une alerte, et le
                        # message porte les trois identifiants necessaires au
                        # diagnostic. Ne PAS logger la variable `invoice` ici : elle
                        # n'est affectee qu'apres le get() ci-dessus, donc elle n'existe
                        # pas quand ce handler s'execute. Le faire levait un
                        # UnboundLocalError qui masquait la vraie cause dans Sentry.
                        # / Deliberately re-raised: this must never happen in production.
                        # Sentry turns it into an alert, and the message carries the
                        # three ids needed to diagnose. Do NOT log `invoice` here: it is
                        # only assigned after the get() above, so it does not exist when
                        # this handler runs.
                        logger.error(
                            f"    Webhook invoice.paid : adhesion introuvable. "
                            f"membership_uuid={membership_uuid} "
                            f"subscription={stripe_id_subscription} "
                            f"invoice={payload_object['id']}"
                        )
                        raise
                    except Client.DoesNotExist:
                        # Le tenant du metadata n'existe pas sur cette instance : ce
                        # webhook n'est pas pour nous (abonnement d'un autre
                        # environnement, ou tenant supprimé). On acquitte avec un 204
                        # pour que Stripe arrête de réessayer, au lieu d'une 500.
                        # / The metadata tenant does not exist on this instance: this
                        # webhook is not for us. Acknowledge with 204 so Stripe stops
                        # retrying, instead of a 500.
                        logger.warning(
                            f"    Webhook_stripe : tenant {tenant_uuid} inconnu sur cette "
                            f"instance, webhook ignoré (pas pour nous)."
                        )
                        return Response("Tenant inconnu, ignoré.", status=status.HTTP_204_NO_CONTENT)
                    except Exception as e:
                        # On loggue l'erreur RÉELLE (et non la classe Exception) puis on
                        # la relaie telle quelle pour que Stripe retente (erreur transitoire).
                        # / Log the REAL error (not the Exception class) then re-raise it
                        # as-is so Stripe retries (transient error).
                        logger.error(
                            f"    erreur dans Webhook_stripe customer.subscription.updated : {e}"
                        )
                        raise

        # Réponse pour l'api stripe qui envoie des webhook pour tout autre que la validation de paiement.
        # Si on renvoie une erreur, ils suppriment le webhook de leur côté.
        # logger.info(f"Webhook stripe bien reçu, mais aucune action lancée. --> {payload}")
        return Response('Webhook stripe bien reçu, mais aucune action lancée.', status=status.HTTP_207_MULTI_STATUS)

