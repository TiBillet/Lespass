import json
import logging
import os
import re
import secrets
import uuid

from Administration.utils import clean_text
from datetime import date as date_type, timedelta, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from urllib.parse import urlencode

import segno
import stripe
from collections import defaultdict
from django.contrib import messages
from django.contrib.auth import logout, login
from django.contrib.messages import MessageFailure
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, IntegrityError, transaction as db_transaction
from django.db.models import Count, Q, Sum, Prefetch
from django.http import HttpResponse, HttpRequest, Http404, HttpResponseRedirect
from django.urls import reverse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.utils.encoding import force_str, force_bytes
from django.utils.html import format_html
from django.utils.crypto import constant_time_compare
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode, url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _, ngettext, get_language
from django.views.decorators.csrf import requires_csrf_token
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django_htmx.http import HttpResponseClientRedirect
from django_tenants.utils import schema_context, tenant_context
from rest_framework import viewsets, permissions, status, serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from ApiBillet.permissions import TenantAdminPermission, CanInitiatePaymentPermission, CanCreateEventPermission, \
    CanInitiatePaymentPermissionWithRequest
from ApiBillet.serializers import get_or_create_price_sold, dec_to_int
from BaseBillet.models import montant_paye_par_les_reservations, reservations_concernees_par_l_annulation
from AuthBillet.models import TibilletUser, Wallet, HumanUser
from AuthBillet.serializers import MeSerializer
from AuthBillet.sso import domaine_du_guichet, lire_un_ticket
from AuthBillet.utils import get_or_create_user, get_client_ip
from fedow_core.exceptions import CarteIntrouvable
from AuthBillet.views import activate
from BaseBillet.models import Configuration, Ticket, Product, Event, Tag, Paiement_stripe, Membership, Reservation, \
    FederatedPlace, Carrousel, LigneArticle, PriceSold, \
    Price, PaymentMethod, PostalAddress, SaleOrigin, ProductFormField, GhostConfig, BrevoConfig, \
    FederationConfiguration, MembershipProduct
from BaseBillet.tasks import create_membership_invoice_pdf, send_membership_invoice_to_email, \
    contact_mailer, send_to_ghost_email, \
    send_payment_success_admin, send_payment_success_user, send_reservation_cancellation_user, \
    send_ticket_cancellation_user, send_email_generique, \
    send_membership_payment_link_user
from BaseBillet.validators import NumeroDeCarteSerializer, MembershipValidator, ReservationValidator, ContactValidator, QrCodeScanPayNfcValidator, PaiementHorsLigneSerializer, WizardPlaceSelectSerializer, WizardPlaceMapSerializer, \
    WizardEventSerializer
from BaseBillet.models_vente import Vente
from BaseBillet.services_libelle_prix import (
    TYPE_ADHESION,
    TYPE_EVENEMENT,
    libelle_prix,
    tarifs_publies_de_l_evenement,
)
from BaseBillet.services_vente import (
    MOYENS_DU_CHAMP_REMBOURSE_PAR,
    ajouter_article,
    ajouter_reglement,
    choix_du_champ_rembourse_par,
    encaisser_vente,
    ligne_payee_en_points,
    ligne_sans_argent_a_rendre,
    moyen_d_origine_de_la_ligne,
    obtenir_ou_creer_produit_vendu,
    ouvrir_vente,
)
from Administration.utils import clean_html as admin_clean_html
from Administration.utils import normaliser_html_editeur, texte_brut_vers_html
from Customers.models import Client, Domain, lieu_en_moteur_legacy
from TiBillet import settings
from TiBillet.maptiler import cle_maptiler_a_exposer
from booking.models import Booking, Resource, ResourceGroup
# Le settings PARESSEUX de Django, sous alias : `TiBillet.settings` ci-dessus est
# le module brut, fige a l'import, qu'un `override_settings()` de test ne touche
# pas. Toute lecture qui doit refleter la configuration REELLE au moment de
# l'execution passe par celui-ci.
# / Django's lazy settings, aliased: the module imported above is frozen at import
# time and ignores `override_settings()` in tests.
from django.conf import settings as django_settings
from crowds.models import CrowdConfig, Initiative
from fedow_connect.fedow_api import FedowAPI
from fedow_connect.models import FedowConfig
from fedow_connect.utils import dround
from fedow_connect.validators import TransactionSimpleValidator
from laboutik.views import _taux_tva_de_la_ligne_de_caisse
from pages.models import ConfigurationSite
from reseaux_sociaux.models import ConfigurationReseauxSociaux, PreparationCommunication
from reseaux_sociaux.textes import textes_depuis_les_modeles
from root_billet.models import RootConfiguration
from django.utils.dateparse import parse_datetime

from TiBillet.identifiants_pour_les_logs import carte_courte, uuid_court

logger = logging.getLogger(__name__)

"""
class SmallAnonRateThrottle(UserRateThrottle):
    # Un throttle pour 10 requetes par jours uniquement
    scope = 'smallanon'
"""


def _contexte_page_erreur(request):
    """
    Contexte pour les pages d'erreur 404/500 : celui de get_context, qui
    résout base_template selon le skin du tenant ET selon HTMX (shell complet
    en navigation normale, fragment headless en réponse HTMX — la page
    d'erreur devient ainsi swappable par le listener htmx:beforeSwap des
    shells). Repli minimal si get_context échoue (tenant cassé, DB down :
    on veut TOUJOURS pouvoir afficher une page d'erreur).
    / Context for the 404/500 error pages: get_context's one, which resolves
    base_template by tenant skin AND by HTMX (full shell on normal navigation,
    headless fragment on HTMX responses — making the error page swappable by
    the shells' htmx:beforeSwap listener). Minimal fallback if get_context
    fails (broken tenant, DB down: an error page must ALWAYS render).

    LOCALISATION : BaseBillet/views.py
    """
    # Sur le schema public, get_context() ne PEUT pas fonctionner : tous ses
    # modeles (Configuration, CrowdConfig, Carrousel, Page) sont des
    # TENANT_APPS, leurs tables n'existent que dans les schemas tenant. Les
    # memes handlers 404/500 sont pourtant declares pour l'URLconf public
    # (TiBillet/urls_public.py), donc chaque 404 du root — les scanners en
    # produisent en continu — passerait ici. On rend le socle directement :
    # sans cette garde, l'appel part quand meme, PostgreSQL journalise un
    # ERROR "relation does not exist" et l'except plus bas le rattrape.
    # / On the public schema get_context() CANNOT work: all its models are
    # TENANT_APPS whose tables only exist in tenant schemas. Yet the same
    # 404/500 handlers are declared for the public URLconf, so every root 404
    # — scanners produce a stream of them — would land here. Render the base
    # skin directly: without this guard the call still fires, PostgreSQL logs
    # a "relation does not exist" ERROR, and the except below catches it.
    # getattr et pas request.htmx : un handler d'erreur tourne AUSSI quand la
    # chaine de middlewares a echoue avant d'arriver au bout. HtmxMiddleware est
    # le 10e de MIDDLEWARE, TenantMainMiddleware le 1er : sur un hostname inconnu
    # (bot sur un sous-domaine wildcard non declare) le 404 part alors que
    # request.htmx n'a jamais ete pose. Une lecture directe leve AttributeError
    # ici, puis a nouveau dans handler500, et le visiteur recoit un 500 nu.
    # / getattr, not request.htmx: an error handler ALSO runs when the middleware
    # chain failed early. HtmxMiddleware is 10th, TenantMainMiddleware 1st, so on
    # an unknown hostname the 404 fires before request.htmx exists.
    # `sans_panneaux_globaux` retire les panneaux connexion et contact du
    # gabarit : ils postent vers /connexion/ et /home/contact/, deux routes de
    # TENANT qui n'existent pas dans l'URLconf public. Les afficher sur le
    # domaine racine offrirait des formulaires qui echouent au premier envoi.
    # / `sans_panneaux_globaux` drops the login and contact panels: they post to
    # tenant-only routes absent from the public URLconf, so on the root domain
    # they would be forms that fail on first submit.
    if connection.schema_name == "public":
        contexte_public = {"main_nav": [], "sans_panneaux_globaux": True}
        if getattr(request, "htmx", False):
            contexte_public["base_template"] = "pages/classic/headless.html"
        else:
            contexte_public["base_template"] = "pages/classic/shell.html"
        return contexte_public

    try:
        return get_context(request)
    except Exception as erreur_contexte:
        logger.warning(f"page erreur : get_context indisponible, repli classic ({erreur_contexte})")
        return {"base_template": "pages/classic/shell.html", "main_nav": []}


# @requires_csrf_token pose le cookie CSRF sur la RÉPONSE : il décore les handlers,
# qui renvoient une réponse HTTP, jamais _contexte_page_erreur, qui renvoie un dict
# (set_cookie sur un dict plante, et la page 500 plante à son tour).
# / The decorator sets the CSRF cookie on the RESPONSE: it belongs on the handlers.
@requires_csrf_token
def handler404(request, exception=None):
    """
    404 personnalisée, consciente du skin et d'HTMX (actif quand DEBUG=0).
    / Custom 404, skin-aware and HTMX-aware (active when DEBUG=0).

    LOCALISATION : BaseBillet/views.py — déclaré dans TiBillet/urls_tenants.py
    """
    template_context = _contexte_page_erreur(request)
    return render(request, '404.html', template_context, status=404)


@requires_csrf_token
def handler500(request, exception=None):
    """
    Custom 500 error handler that passes the exception to the template.
    Enrichi (2026-07-05) : contexte de get_context pour que la page 500 prenne
    le skin du tenant et soit swappable en HTMX (cf. _contexte_page_erreur).
    / Enriched: get_context's context so the 500 page follows the tenant skin
    and is HTMX-swappable.
    """
    import sys
    exc_type, exc_value, exc_traceback = sys.exc_info()

    # Use the passed exception if available, otherwise use the one from sys.exc_info()
    exception_to_use = exception if exception else exc_value

    context = _contexte_page_erreur(request)

    # Le detail de l'exception part dans les LOGS, jamais dans la page.
    # / The exception detail goes to the LOGS, never to the page.
    logger.error(
        f"handler500 sur {request.path} : "
        f"{type(exception_to_use).__name__ if exception_to_use else 'sans exception'} "
        f"— {exception_to_use}",
        exc_info=exception_to_use or True,
    )

    # Le message d'exception n'est transmis au gabarit QUE si DEBUG est actif.
    # Ces handlers ne tournent justement qu'avec DEBUG=0 : sans cette garde, le
    # message brut est affiche a n'importe quel visiteur anonyme, sur le domaine
    # racine compris (urls_public.py declare les memes handlers). Il divulgue
    # alors l'infrastructure — « password authentication failed for user
    # "tibillet" », le nom des tables, l'hote PostgreSQL — et parfois une donnee
    # personnelle : une IntegrityError sur un email renvoie l'adresse en clair a
    # qui a provoque le conflit.
    # Le gabarit 500.html prevoit deja la branche sans exception : il affiche un
    # message neutre.
    # / The exception message reaches the template ONLY under DEBUG. These
    # handlers run precisely when DEBUG=0, so without this guard the raw message
    # is shown to any anonymous visitor — leaking infrastructure details, and
    # sometimes personal data (an IntegrityError on an email echoes the address).
    # 500.html already renders a neutral message when the exception is absent.
    if django_settings.DEBUG and exception_to_use:
        context.update({
            'exception': str(exception_to_use),
            'type_exception': type(exception_to_use).__name__,
        })

    return render(request, '500.html', context, status=500)


def encode_uid(pk):
    return force_str(urlsafe_base64_encode(force_bytes(pk)))


def get_skin_courant():
    """
    Retourne le skin actif du tenant courant, lu sur le singleton
    pages.ConfigurationSite (deplace depuis BaseBillet.Configuration).
    Defaut "reunion" si indisponible (table absente, schema public, etc.).
    / Returns the current tenant's active skin, read from the
    pages.ConfigurationSite singleton (moved from BaseBillet.Configuration).
    Defaults to "reunion" if unavailable (missing table, public schema, etc.).
    """
    try:
        from pages.models import ConfigurationSite
        skin = ConfigurationSite.get_solo().skin
        return skin or "reunion"
    except Exception:
        # Sur le schema public, la table n'existe pas : le repli est normal.
        # Ailleurs, c'est une vraie panne (ex. cache memcached qui repond de
        # travers) : on la journalise, sinon le site change de skin sans
        # aucune trace. / On the public schema the fallback is expected;
        # elsewhere it is a real failure: log it instead of hiding it.
        from django.db import connection

        if connection.schema_name != "public":
            logger.warning(
                "get_skin_courant : lecture du skin impossible, repli sur 'reunion'",
                exc_info=True,
            )
        return "reunion"


# NOTE migration skins (CHANTIER-08) : l'ancien resolver get_skin_template a été
# supprimé. Toute résolution de gabarit passe par pages.services.gabarit_skin()
# (pages/<skin>/… avec fallback pages/classic/). Contrat complet :
# TECH_DOC/SESSIONS/SKINS/CONTRAT-DE-SKIN.md
# / The legacy get_skin_template resolver was removed. All skin template
# resolution goes through pages.services.gabarit_skin().


def skin_preview_de_la_requete(request):
    """
    Le skin a previsualiser, lu dans `?skin_preview=` et verifie ; None sinon.
    / The skin to preview, read from `?skin_preview=` and checked; None otherwise.

    LOCALISATION : BaseBillet/views.py

    L'apercu d'un skin se lance depuis l'admin (`/?skin_preview=V2`). Le <body> des skins
    pose alors `hx-vals` : chaque requete htmx GET renvoie le parametre. Les vues qui ne
    passent pas par get_context (partiels htmx) appellent cette fonction directement.
    Un skin inconnu est ignore : on ne charge rien.
    / Skin preview is started from the admin; htmx partials that skip get_context call this.
    """
    skin_preview = request.GET.get("skin_preview", None)
    if not (any(skin_preview in skin for skin in ConfigurationSite.SKIN_CHOICES)):
        skin_preview = None
    return skin_preview


def get_context(request):
    # context_cached = cache.get(f'get_context_{connection.tenant.uuid}')
    # if context_cached:
    #     return context_cached
    from django.conf import settings

    config = Configuration.get_solo()
    crowd_config = CrowdConfig.get_solo()

    # Récupère skin_preview
    skin_preview = skin_preview_de_la_requete(request)

    # SYSTÈME DE SKIN (CHANTIER-01) : le squelette est résolu par le nouveau
    # resolver unifié pages.services.gabarit_skin(). Si le skin fournit le
    # gabarit (pages/<skin>/shell.html), on l'utilise. Sinon fallback
    # automatique sur le socle pages/classic/.
    # / SKIN SYSTEM: the skeleton is resolved by the unified resolver
    # pages.services.gabarit_skin(), with automatic fallback to pages/classic/.
    from pages.services import gabarit_skin
    if request.htmx:
        base_template = gabarit_skin("headless.html", skin_preview)
    else:
        base_template = gabarit_skin("shell.html", skin_preview)

    serialized_user = MeSerializer(request.user).data if request.user.is_authenticated else None

    # Le lien "Fédération"
    meta_url = cache.get('meta_url')
    if not meta_url:
        meta = Client.objects.filter(categorie=Client.META).first()
        if meta:
            meta_url = f"https://{meta.get_primary_domain().domain}"
            cache.set('meta_url', meta_url, 3600 * 24)

    context = {
        "base_template": base_template,
        "page": request.GET.get('page', 1),
        "tags": request.GET.getlist('tag'),
        "url_name": request.resolver_match.url_name if request.resolver_match else None,
        "user": request.user,
        "profile": serialized_user,
        "config": config,
        "crowd_config": crowd_config,
        "meta_url": meta_url,
        # Cle MapTiler pour les fonds de carte (vide -> repli OSM France HOT).
        # Utilisee par la carte de la page event (geoloc.html), meme fond que la
        # carto federation. / MapTiler key for basemaps (empty -> OSM France HOT
        # fallback). Used by the event page map, same basemap as the federation map.
        "maptiler_key": cle_maptiler_a_exposer(),
        "header": True,
        # "tenant": connection.tenant,
        "mode_test": True if os.environ.get('TEST') == '1' else False,
        # Delai avant l'overlay de chargement, en millisecondes (commun/loading.html).
        # 400 est un seuil de VISIBILITE, pas de confort : une page publique doit
        # repondre sous 400 ms, donc un overlay qui apparait signale une lenteur
        # reelle a corriger. Le monter pour "moins voir le spinner" masquerait le
        # symptome sans traiter la cause — c'est le temps de reponse qu'il faut
        # faire baisser, pas le seuil qu'il faut remonter.
        # / Loading overlay delay in ms. 400 is a VISIBILITY threshold, not a
        # comfort one: a public page should answer under 400 ms, so an overlay
        # showing up flags real slowness. Raising it to "see the spinner less"
        # would hide the symptom instead of fixing the response time.
        "loading_delay": 400,
        "main_nav": [],
        "skin_preview": skin_preview # Valeur du skin, ou None
    }

    # « Le Faire Festival » et « Infos pratiques » NE sont PLUS codes en dur ici :
    # ce sont desormais des Page de l'app pages (ajoutees plus bas via la boucle
    # des pages publiees). La navbar n'a donc plus de hardcode specifique au skin.
    # / "Le Faire Festival" and "Infos pratiques" are NO LONGER hardcoded here: they
    # are now pages-app Page objects (added below via the published-pages loop).

    # ORDRE DE LA NAVBAR, toujours le meme :
    # 1. les pages web de l'app pages ;
    # 2. agenda, puis adhesions (les deux entrees principales) ;
    # 3. les autres modules optionnels (ressources...) ;
    # 4. le reseau (« Autour de nous »), toujours en dernier.
    # Le contact est code dans le gabarit navbar, apres tout le reste.
    # L'assemblage se fait en fin de fonction.
    # / NAVBAR ORDER, always the same: web pages, agenda, memberships, other
    # optional modules (resources...), then the network, always last. Contact
    # lives in the navbar template. Assembled at the end of the function.

    # Activation du menu "Autour de nous" : pilotee UNIQUEMENT par le flag
    # config.module_federation. Le test d'existence de FederatedPlace est
    # devenu superflu depuis le support des entrantes : un tenant sans
    # FederatedPlace sortante peut quand meme avoir des voisins entrants
    # (autres tenants qui le federent), donc afficher /federation/ a du sens.
    # Si jamais le tenant n'a vraiment aucun voisin, la vue affiche le
    # message "Aucune autre place federee pour le moment.".
    # / "Local network" menu activation: driven ONLY by the
    # config.module_federation flag. The existence test on FederatedPlace
    # became superfluous when we added incoming-edge support: a tenant with
    # no outgoing FederatedPlace can still have incoming neighbors, so
    # showing /federation/ makes sense. If the tenant has no neighbor at
    # all, the view shows the "No other federated place" message.
    entrees_reseau: list = []
    if config.module_federation:
        entrees_reseau.append({
            'name': 'federation',
            'url': '/federation/',
            'label': config.federation_menu_name if config.federation_menu_name else _('Autour de nous'),
            'icon': 'diagram-2-fill'
        })

    # Bouton « Contribuez » de l'en-tete du lieu (pages/V2/tenant_header.html).
    # Il s'affiche seulement si les trois conditions sont vraies :
    # - le module financement participatif est active (tableau de bord admin) ;
    # - la fonction est activee dans la config Crowds (champ « Activer ») ;
    # - il existe au moins une initiative non archivee a montrer.
    # / "Contribute" button of the venue header: shown only when the module is
    # on, the Crowds config is active, and at least one initiative is listed.
    afficher_bouton_contribuer = False
    if config.module_crowdfunding and crowd_config.active:
        afficher_bouton_contribuer = Initiative.objects.filter(archived=False).exists()
    context["afficher_bouton_contribuer"] = afficher_bouton_contribuer


    # V2 -> a déterminer - POUR L'INSTANT ACTIVÉ NORMALEMENT
    # Module réservation de ressources — visible seulement si activé dans la config.
    # Et si le module_adhesion est désactiver.
    # Si module_adhesion est activé, les ressources sont sur la page "Ahésions et services"
    # / Resource booking module — visible only when enabled in admin config.
    entrees_optionnelles: list = []
    if config.module_booking:
        entrees_optionnelles.append(
            {'name': 'booking-list', 'url': '/booking/',
             'label': config.booking_menu_name if config.booking_menu_name else _('Ressources'),
             'icon': 'building'}
        )

    # Module bénévolat : la liste des plannings de bénévoles à venir.
    # / Volunteering module: the list of upcoming volunteer plannings.
    if config.module_benevolat:
        entrees_optionnelles.append(
            {'name': 'benevolat-liste', 'url': '/booking/benevolat/',
             'label': config.benevolat_menu_name if config.benevolat_menu_name else _('Bénévolat'),
             'icon': 'people'}
        )

    # Entrees de navigation issues des pages du tenant. La construction vit
    # dans l'app `pages` : c'est elle qui connait l'arbre, la regle
    # d'affichage de chaque racine et la forme des URLs.
    # Import local pour eviter un import circulaire avec pages.views.
    # / Navigation entries coming from the tenant's pages. The construction
    # lives in the `pages` app: it knows the tree, each root's display rule and
    # the shape of the URLs. Local import to avoid a circular import.
    navbar_pages: list = []
    if config.module_pages:
        from pages.models import Page
        from pages.services import construire_navbar_pages

        navbar_pages = construire_navbar_pages(Page)

    # Entrees principales, toujours dans cet ordre : agenda puis adhesions.
    # / Main entries, always in this order: agenda then memberships.
    entrees_principales: list = []
    if config.module_billetterie:
        entrees_principales.append({
            'name': 'event-list',
            'url': '/event/',
            'label': config.event_menu_name if config.event_menu_name else _('Calendar'),
            'icon': 'calendar-date'
        })

    if config.module_adhesion:
        entrees_principales.append({
            'name': 'memberships_mvt',
            'url': '/memberships/',
            'label': config.membership_menu_name if config.membership_menu_name else _('Adhésion'),
            'icon': 'person-badge'
        })

    # Assemblage final : pages web, principales, autres modules, reseau en dernier.
    # / Final assembly: web pages, main entries, other modules, network last.
    context["main_nav"] = (
        navbar_pages + entrees_principales + entrees_optionnelles + entrees_reseau
    )

    # cache.set(f'get_context_{connection.tenant.uuid}', context, 10)
    return context


# S'execute juste après un retour Webhook ou redirection une fois le paiement stripe effectué.
# ex : BaseBillet.views.EventMVT.stripe_return
def paiement_stripe_reservation_validator(request, paiement_stripe):
    reservation = paiement_stripe.reservation

    #### PRE CHECK : On vérifie que le paiement n'a pas déja été traité :

    # Le paiement est en cours de traitement,
    # probablement pas le webhook POST qui arrive depuis Stripe avant le GET de redirection de l'user
    if paiement_stripe.traitement_en_cours:
        messages.success(request, _("Payment confirmed. Tickets are being generated and sent to your email."))
        return paiement_stripe

    # Déja été traité et il est en erreur.
    if reservation.status == Reservation.PAID_ERROR:
        messages.error(request, _("Payment rejected."))
        return False

    # Déja traité et validé.
    if (paiement_stripe.status == Paiement_stripe.VALID or
            reservation.status == Reservation.VALID):
        messages.success(request,
                         _('Payment confirmed. Tickets sent to your email. You can also view your tickets through "My account > Bookings".'))
        return paiement_stripe

    #### END PRE CHECK

    # Si c'est une source depuis INVOICE, c'est un paiement récurent automatique.
    # L'object vient d'être créé, on vérifie que la facture stripe est payée et on met en VALID
    # TODO: Que pour les webhook post stripe. A poser dans le model a coté de update_checkout_status ?
    if paiement_stripe.source == Paiement_stripe.INVOICE:
        paiement_stripe.traitement_en_cours = True
        stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
        invoice = stripe.Invoice.retrieve(
            paiement_stripe.invoice_stripe,
            stripe_account=Configuration.get_solo().get_stripe_connect_account()
        )

        if not invoice.status == 'paid':
            logger.info(
                f"paiement_stripe.source == Paiement_stripe.INVOICE -> stripe invoice : {invoice.status} - paiement : {paiement_stripe.status}")
            messages.error(request, _(f'Stripe invoice : {invoice.status} - payment : {paiement_stripe.status}'))
            return False

        paiement_stripe.status = Paiement_stripe.PAID
        paiement_stripe.last_action = timezone.now()
        paiement_stripe.traitement_en_cours = True
        paiement_stripe.save()

        logger.info("paiement_stripe.source == Paiement_stripe.INVOICE -> Paiement récurent et facture générée.")
        messages.success(request, _("Recurring payment and bill generated."))
        return paiement_stripe

    # C'est un paiement stripe checkout non traité, on tente de le valider
    if paiement_stripe.status != Paiement_stripe.VALID:
        checkout_status = paiement_stripe.update_checkout_status()
        # on vérifie le changement de status
        paiement_stripe.refresh_from_db()

        logger.info("*" * 30)
        logger.info(
            f"{timezone.now()} - paiment_stripe_reservation_validator - checkout_status : {checkout_status}")
        logger.info(
            f"{timezone.now()} - paiment_stripe_reservation_validator - paiement_stripe.save() {paiement_stripe.status}")
        logger.info("*" * 30)

        messages.success(request,
                         _('Payment confirmed. Tickets sent to your email. You can also view your tickets through "My account > Bookings".'))
        return paiement_stripe

    raise Exception('paiment_stripe_reservation_validator : aucune condition remplies ?')


class Ticket_html_view(APIView):
    permission_classes = [AllowAny]

    def get(self, request, pk_uuid):
        ticket = get_object_or_404(Ticket, uuid=pk_uuid)
        qr = segno.make(f"{ticket.qrcode()}", micro=False)

        buffer_svg = BytesIO()
        qr.save(buffer_svg, kind="svg", scale=4.5)

        # CODE128 = barcode.get_barcode_class("code128")
        # buffer_barcode_SVG = BytesIO()
        # bar_secret = encode_uid(f"{ticket.uuid}".split("-")[4])
        #
        # bar = CODE128(f"{bar_secret}")
        # options = {
        #     "module_height": 30,
        #     "module_width": 0.6,
        #     "font_size": 10,
        # }
        # bar.write(buffer_barcode_SVG, options=options)

        context = {
            "ticket": ticket,
            "config": Configuration.get_solo(),
            "img_svg": buffer_svg.getvalue().decode("utf-8"),
            # 'img_svg64': base64.b64encode(buffer_svg.getvalue()).decode('utf-8'),
            # "bar_svg": buffer_barcode_SVG.getvalue().decode("utf-8"),
            # 'bar_svg64': base64.b64encode(buffer_barcode_SVG.getvalue()).decode('utf-8'),
        }

        return render(request, "ticket/ticket.html", context=context)
        # return render(request, 'ticket/qrtest.html', context=context)


@require_POST
def deconnexion(request):
    """
    POST /deconnexion/ (et son alias /logout/) : déconnexion de partout.
    / Logs the person out everywhere.

    LOCALISATION : BaseBillet/views.py

    POST obligatoire, avec le jeton CSRF. En GET, n'importe quelle page d'un
    autre site pourrait déconnecter la personne de partout avec une simple
    image `<img src=".../deconnexion/">`. Un GET reçoit une erreur 405.
    / POST only, with the CSRF token: a GET could be fired by any third-party page.

    `deconnecter_de_partout()` ferme toutes les sessions du compte : tous les
    lieux et le guichet (AuthBillet/models.py). `logout()` vide ensuite la
    session de ce navigateur.
    / Closes every session of the account, then empties this browser's session.
    """
    if request.user.is_authenticated:
        request.user.deconnecter_de_partout()
    logout(request)
    messages.add_message(request, messages.SUCCESS, _("Logout successful"))
    return redirect('index')


@require_GET
def connexion(request):
    """
    GET /connexion/?next=<chemin> : envoie la personne au guichet de connexion.
    / GET /connexion/: sends the user to the shared login desk.

    LOCALISATION : BaseBillet/views.py

    Le guichet vit sur le domaine du schéma `public`. Il est commun à tous les
    lieux : une personne connectée sur le guichet se connecte sur un autre lieu
    d'un seul clic, sans retaper de code.
    / The desk lives on the public domain and is shared by all venues.

    FLUX :
    1. `next` doit être une adresse de CE lieu. Sinon → `/`.
       Il ne passe jamais par le guichet : il reste dans la session du lieu.
    2. Déjà connecté → redirection vers `next`.
    3. Sinon : `state` (au hasard) et `next` dans la session du lieu, puis
       redirection vers `https://<guichet>/sso/?lieu=<domaine>&state=<state>`.
       Au retour, connexion_retour compare le `state` reçu à celui de la
       session : cela empêche de connecter quelqu'un au compte d'un autre
       (« login CSRF »).
    / next must stay on this venue. state + next go in the venue session,
    then redirect to the desk. connexion_retour checks the state back.

    Le domaine envoyé est `request.tenant.domain_url`, jamais
    `request.get_host()` : get_host() garde le port (en dev,
    `lespass.tibillet.localhost:8080`), qui ne correspond à aucun Domain.
    / The domain sent is request.tenant.domain_url (no port), not get_host().
    """
    adresse_de_retour = request.GET.get("next", "/")
    adresse_de_retour_est_sur_ce_lieu = url_has_allowed_host_and_scheme(
        adresse_de_retour,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    )
    if not adresse_de_retour_est_sur_ce_lieu:
        adresse_de_retour = "/"

    if request.user.is_authenticated:
        return redirect(adresse_de_retour)

    state = secrets.token_urlsafe(32)
    request.session["sso_state"] = state
    request.session["sso_next"] = adresse_de_retour

    # Toujours `https://` : en dev aussi, traefik sert `https://*.tibillet.localhost`.
    # / Always https: in dev too, traefik serves https://*.tibillet.localhost.
    parametres_du_guichet = urlencode({"lieu": request.tenant.domain_url, "state": state})
    url_du_guichet = f"https://{domaine_du_guichet()}/sso/?{parametres_du_guichet}"
    return HttpResponseRedirect(url_du_guichet)


@require_GET
def connexion_retour(request):
    """
    GET /connexion/retour/?ticket=<ticket>&state=<state> : retour du guichet.
    / GET /connexion/retour/: back from the login desk.

    LOCALISATION : BaseBillet/views.py

    Le guichet a vérifié l'email de la personne. Il la renvoie ici avec un
    ticket signé (AuthBillet/sso.py). Le lieu vérifie le ticket, puis ouvre
    SA propre session.
    / The desk proved the email and sends a signed ticket; the venue checks
    it and opens its own session.

    FLUX (l'ordre compte) :
    1. `sso_state` et `sso_next` sont retirés de la session TOUT DE SUITE.
       login() vide la session quand un autre compte y était connecté : lus
       plus tard, ils seraient perdus.
    2. `state` reçu différent de celui de la session → refus.
    3. Ticket faux, expiré, prévu pour un autre lieu ou déjà servi → refus.
    4. Compte absent, non activé ou non humain → refus.
    5. Le lieu est ajouté aux lieux du compte (client_achat). Sinon, une
       personne venue d'un autre lieu n'apparaît pas dans l'admin de ce lieu.
    6. Portefeuille Fedow créé s'il manque. Une panne de Fedow ne bloque pas
       la connexion : l'erreur est écrite dans le journal.
    7. login() sur le lieu.
    8. Message d'avertissement du ticket (ancienne réservation annulée), puis
       message de succès.
    9. Redirection vers `sso_next`, ou `/`. Aussi en cas d'échec (étapes 2 à 4).
    / Pop session keys first, check state, ticket and account, attach venue,
    create wallet (non-blocking), log in, show messages, redirect.
    """
    # 1. Lus et retirés tout de suite. / 1. Read and removed at once.
    state_attendu = request.session.pop("sso_state", None)
    adresse_de_retour = request.session.pop("sso_next", "/")

    message_lien_expire = _("Le lien de connexion a expiré. Reconnectez-vous.")

    # En cas d'échec, on renvoie quand même sur la page de départ (déjà contrôlée
    # par connexion() : même hôte), pas à l'accueil : la personne retrouve
    # l'événement ou l'adhésion qu'elle voulait, et un clic la reconnecte.
    # / On failure, back to the starting page (already checked), not the home page.

    # 2. Le state doit être celui posé par connexion() dans CETTE session.
    # / 2. The state must be the one set by connexion() in THIS session.
    state_recu = request.GET.get("state", "")
    if state_attendu is None or not constant_time_compare(state_recu, state_attendu):
        logger.warning("connexion_retour : state absent ou différent de celui de la session.")
        messages.add_message(request, messages.ERROR, message_lien_expire)
        return redirect(adresse_de_retour)

    # 3. Le ticket. / 3. The ticket.
    contenu_du_ticket = lire_un_ticket(request.GET.get("ticket", ""), request.tenant.domain_url)
    if contenu_du_ticket is None:
        messages.add_message(request, messages.ERROR, message_lien_expire)
        return redirect(adresse_de_retour)

    # 4. Le compte. / 4. The account.
    user = TibilletUser.objects.filter(pk=contenu_du_ticket["compte"]).first()
    compte_utilisable = (
        user is not None
        and user.is_active
        and user.email_valid
        and user.espece == TibilletUser.TYPE_HUM
    )
    if not compte_utilisable:
        logger.warning(f"connexion_retour : compte {uuid_court(contenu_du_ticket['compte'])} absent, non activé ou non humain.")
        messages.add_message(request, messages.ERROR, message_lien_expire)
        return redirect(adresse_de_retour)

    # 5. Rattachement au lieu. / 5. Attach the venue.
    user.client_achat.add(connection.tenant)

    # 6. Portefeuille Fedow, sans bloquer la connexion.
    # C'est le seul endroit du parcours de connexion qui le crée.
    # / 6. Fedow wallet, without blocking the login.
    if not user.wallet:
        try:
            fedow_api = FedowAPI()
            fedow_api.wallet.get_or_create_wallet(user)
        except Exception as erreur_fedow:
            logger.error(f"connexion_retour : portefeuille Fedow non créé pour {uuid_court(user.pk)} : {erreur_fedow}")

    # 7. Connexion sur le lieu. / 7. Log in on the venue.
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")

    # 8. Avertissement éventuel du guichet. Pas de toast de succès : la personne
    # revient sur la page qu'elle voulait, avec le formulaire déjà ouvert.
    # / 8. Optional desk warning. No success toast: the person is back where she wanted.
    avertissement = contenu_du_ticket.get("avertissement")
    if avertissement:
        messages.add_message(request, messages.WARNING, avertissement)

    # 9. Retour à la page de départ, contrôlée par connexion().
    # / 9. Back to the starting page, already checked by connexion().
    return redirect(adresse_de_retour)


def emailconfirmation(request, token):
    try:
        activate(request, token)
        next_url = request.GET.get('next', None)
        if next_url:
            while next_url.endswith('/'):
                next_url = next_url[:-1]
            # l'url est signé par Django
            next_url = signing.loads(next_url)
            return HttpResponseRedirect(next_url)
        return redirect('index')
    except Exception as e:
        logger.error(f"emailconfirmation error: {e}")
        raise Http404("Error on email confirmation")


class ScanQrCode(viewsets.ViewSet):  # /qr
    """
    Scan du QR code d'une carte TiBillet.
    / Scanning the QR code of a TiBillet card.

    LOCALISATION : BaseBillet/views.py
    Spec : TECH_DOC/SESSIONS/OTP/CHANTIER-07-qrcode-par-le-guichet.md

    RÈGLE : le scan ne connecte jamais personne. Une personne anonyme part
    d'abord au guichet de connexion (code à 6 chiffres), comme pour réserver
    ou adhérer. Lier une carte demande un clic sur un bouton (POST) : un simple
    lien ou une image ne doit jamais lier une carte à un compte.
    / Scanning never logs anyone in. Anonymous people go to the login desk first.
    Linking a card always needs a button click (POST).

    FLUX :
    1. GET /qr/<uuid>/ (retrieve) : lit la carte chez Fedow, puis
       - anonyme -> /connexion/?next=/qr/<uuid>/ ;
       - carte de la personne -> /my_account/ ;
       - carte d'un autre compte -> message, /my_account/ ;
       - carte vierge, la personne a déjà une carte -> message, /my_account/
         (elle déclare l'ancienne perdue, puis rescanne celle-ci) ;
       - carte vierge -> page de confirmation (fonctionnel/partials/scan_carte_lier.html).
    2. POST /qr/<uuid>/lier/ (lier) : relit la carte chez Fedow, puis la lie
       au compte de la personne connectée.
    / 1. GET reads the card and routes the person. 2. POST links it.

    PERMISSIONS : posées sur chaque action. Ne pas ajouter de get_permissions()
    qui renverrait AllowAny pour tout : il écraserait le IsAuthenticated de `lier`.
    / Permissions are set per action. Never add a get_permissions() returning AllowAny.
    """
    authentication_classes = [SessionAuthentication, ]
    permission_classes = [permissions.AllowAny, ]

    def lire_la_carte_chez_fedow(self, qrcode_uuid):
        """
        Demande la carte à Fedow. 404 si Fedow ne la connaît pas.
        / Asks Fedow for the card. 404 if Fedow does not know it.

        L'appel se fait depuis un lieu qui a déjà échangé avec Fedow (une salle).
        Ce tenant_context ne sert QU'À cette lecture : la liaison, elle, se fait
        toujours sur le lieu d'origine de la carte (voir retrieve, étape 2).
        / Read from a venue known by Fedow. The linking itself never runs in this block.

        :return: dict QrCardValidator (wallet_uuid, is_wallet_ephemere, origin)
        """
        lieu_qui_parle_a_fedow: Client = connection.tenant
        if lieu_qui_parle_a_fedow.categorie != Client.SALLE_SPECTACLE:
            lieu_qui_parle_a_fedow = Client.objects.filter(categorie=Client.SALLE_SPECTACLE).first()

        with tenant_context(lieu_qui_parle_a_fedow):
            carte_chez_fedow = FedowAPI().NFCcard.qr_retrieve(qrcode_uuid)

        if not carte_chez_fedow:
            raise Http404("Unknow qrcode_uuid")
        return carte_chez_fedow

    def retrieve(self, request, pk=None):
        # 1. Le QR code porte un UUID. Autre chose : 404.
        # / 1. The QR code carries a UUID. Anything else: 404.
        try:
            qrcode_uuid = uuid.UUID(pk)
        except ValueError:
            raise Http404()

        carte_chez_fedow = self.lire_la_carte_chez_fedow(qrcode_uuid)

        # 2. La carte se gère sur le domaine principal de son lieu d'origine.
        # On compare l'HÔTE de la requête, jamais une sous-chaîne de l'adresse :
        # `?x=<domaine>` ne doit pas éviter la redirection.
        # / 2. The card is handled on its origin venue's primary domain. Compare the host.
        domaine_du_lieu_d_origine = carte_chez_fedow['origin']['place']['lespass_domain']
        if not domaine_du_lieu_d_origine:
            raise Http404("Origin error")
        domaine = get_object_or_404(Domain, domain=domaine_du_lieu_d_origine)
        domaine_principal = domaine.tenant.get_primary_domain()
        hote_de_la_requete = request.get_host().split(":")[0]
        if hote_de_la_requete != domaine_principal.domain:
            return HttpResponseRedirect(f"https://{domaine_principal.domain}/qr/{qrcode_uuid}/")

        # 3. Anonyme : d'abord le guichet. Il revient ici une fois connecté.
        # / 3. Anonymous: the login desk first. It comes back here once logged in.
        adresse_de_cette_page = f"/qr/{qrcode_uuid}/"
        if not request.user.is_authenticated:
            return redirect("/connexion/?" + urlencode({"next": adresse_de_cette_page}))

        # 4. Connecté. On compare avec le portefeuille de la personne.
        # get_or_create_wallet : le portefeuille peut manquer si Fedow était en
        # panne au moment de la connexion (connexion_retour ne bloque pas).
        # / 4. Logged in. Compare with the person's wallet (created if missing).
        fedow_api = FedowAPI()
        portefeuille_de_la_personne, portefeuille_tout_neuf = fedow_api.wallet.get_or_create_wallet(request.user)

        carte_de_la_personne = f"{carte_chez_fedow['wallet_uuid']}" == f"{portefeuille_de_la_personne.uuid}"
        if carte_de_la_personne:
            return redirect("/my_account/")

        carte_vierge = carte_chez_fedow['is_wallet_ephemere']
        if not carte_vierge:
            # Page d'erreur en pleine page, sur l'écran du scan : une redirection vers
            # « Mon compte » laissait croire que tout s'était bien passé.
            # / Full-page error on the scan screen.
            return self.rendre_la_page_carte_d_un_autre_compte(request, qrcode_uuid)

        # 5. Carte vierge : la page de confirmation. Si la personne a déjà une carte,
        # la même page propose de la REMPLACER par celle-ci (bouton « Remplacer »).
        # / 5. Blank card: the confirmation page. If the person already has a card,
        #   the same page offers to REPLACE it with this one.
        logger.info(f"evenement=carte_scannee_sans_compte qrcode={carte_courte(qrcode_uuid)}")
        numeros_des_cartes_actuelles = []
        if not portefeuille_tout_neuf and self.la_personne_a_deja_une_carte(fedow_api, request.user):
            cartes_actuelles_chez_fedow = fedow_api.NFCcard.retrieve_card_by_signature(request.user)
            for carte_actuelle in cartes_actuelles_chez_fedow:
                numeros_des_cartes_actuelles.append(carte_actuelle['number_printed'])

        if numeros_des_cartes_actuelles:
            titre_de_la_page = _("Remplacer ma carte TiBillet")
        else:
            titre_de_la_page = _("Lier ma carte TiBillet")
        return self.rendre_une_page_de_carte(
            request,
            qrcode_uuid,
            partiel="fonctionnel/partials/scan_carte_lier.html",
            titre_de_la_page=titre_de_la_page,
            numeros_des_cartes_actuelles=numeros_des_cartes_actuelles,
        )

    def rendre_la_page_carte_d_un_autre_compte(self, request, qrcode_uuid):
        """
        Page d'erreur « Cette carte est liée à un autre compte ».
        On ne dit jamais à qui la carte appartient.
        / Error page "This card is linked to another account". Never tell who.

        Elle propose « Me connecter avec un autre e-mail » (ScanQrCode.autre_compte) :
        la personne a peut-être lié sa carte avec une autre adresse.
        / Offers "Log in with another email": the card may be on another address.
        """
        return self.rendre_une_page_de_carte(
            request,
            qrcode_uuid,
            partiel="fonctionnel/partials/scan_carte_d_un_autre_compte.html",
            titre_de_la_page=_("Cette carte est liée à un autre compte"),
        )

    def rendre_une_page_de_carte(self, request, qrcode_uuid, partiel, titre_de_la_page,
                                 numeros_des_cartes_actuelles=None):
        """
        Rend une page du scan de carte dans l'habillage du guichet de connexion :
        mêmes couleurs, même en-tête du lieu, même carte centrée que la page où la
        personne vient de taper son code.
        / Renders a card scan page in the login desk's look (same skin as the code page).

        Le gabarit du guichet (AuthBillet/templates/sso/guichet_<skin>.html) inclut
        `partiel` dans sa carte, sous le titre `titre_de_la_carte`.
        / The desk template includes `partiel` in its card, under `titre_de_la_carte`.

        :param partiel: chemin du partiel à inclure (fonctionnel/partials/scan_carte_*.html)
        :param titre_de_la_page: titre de la carte (texte traduit)
        :param numeros_des_cartes_actuelles: numéros des cartes déjà liées (mode « Remplacer »)
        """
        from AuthBillet.views_sso import choisir_le_gabarit_du_guichet, lire_l_habillage_du_lieu

        habillage = lire_l_habillage_du_lieu(connection.tenant, request.get_host())
        contexte = {
            "habillage": habillage,
            "partiel": partiel,
            "titre_de_la_carte": titre_de_la_page,
            "qrcode_uuid": qrcode_uuid,
            "numeros_des_cartes_actuelles": numeros_des_cartes_actuelles or [],
        }
        return render(request, choisir_le_gabarit_du_guichet(habillage), context=contexte)

    def la_personne_a_deja_une_carte(self, fedow_api, user):
        """
        Fedow fait foi : la personne a-t-elle déjà une carte liée ?
        / Fedow is the source of truth: does the person already have a linked card?
        """
        portefeuille_chez_fedow = fedow_api.wallet.retrieve_by_signature(user)
        return portefeuille_chez_fedow.validated_data['has_user_card']

    @action(detail=True, methods=['POST'], permission_classes=[permissions.IsAuthenticated, ])
    def lier(self, request, pk=None):
        """
        Bouton « Lier cette carte à mon compte » (fonctionnel/partials/scan_carte_lier.html).
        / "Link this card to my account" button.

        La carte est TOUJOURS liée au compte connecté (request.user) : aucun email
        n'est lu dans le formulaire. La carte est relue chez Fedow : elle a pu être
        liée par quelqu'un d'autre entre l'affichage de la page et le clic.
        / Always linked to request.user. The card is read again from Fedow.

        FLUX (le même qu'en caisse ou en admin, sans l'email) :
        1. Fedow fusionne le portefeuille de la carte dans celui de la personne :
           l'argent déjà sur la carte passe sur son compte.
        2. Lespass aligne sa copie locale des cartes sur Fedow, puis lie la carte.
        3. Les adhésions prises en caisse avec ce numéro de carte passent sur le compte.
           La carte d'un responsable de caisse est déclarée carte primaire.
        Les étapes 2 et 3 : QrcodeCashless/services.py, terminer_la_liaison_de_la_carte.
        / Fedow merge, local copy, then memberships and primary card.
        """
        try:
            qrcode_uuid = uuid.UUID(pk)
        except ValueError:
            raise Http404()

        user: TibilletUser = request.user
        carte_chez_fedow = self.lire_la_carte_chez_fedow(qrcode_uuid)
        if not carte_chez_fedow['is_wallet_ephemere']:
            return self.rendre_la_page_carte_d_un_autre_compte(request, qrcode_uuid)

        fedow_api = FedowAPI()
        portefeuille, portefeuille_tout_neuf = fedow_api.wallet.get_or_create_wallet(user)

        # Une seule carte par compte (anti-vol, vérifié aussi chez Fedow et en local).
        # / One card per account (anti-theft, also checked by Fedow and locally).
        if not portefeuille_tout_neuf and self.la_personne_a_deja_une_carte(fedow_api, user):
            messages.add_message(
                request, messages.ERROR,
                _("Vous avez déjà une carte. Pour la remplacer, déclarez-la perdue dans votre compte, "
                  "puis scannez de nouveau la nouvelle carte."),
            )
            return redirect("/my_account/")

        # 1. La fusion chez Fedow. / 1. The merge on Fedow.
        carte_liee_chez_fedow = fedow_api.NFCcard.linkwallet_cardqrcode(user=user, qrcode_uuid=qrcode_uuid)
        if not carte_liee_chez_fedow:
            messages.add_message(request, messages.ERROR,
                                 _("Cette carte n'est pas reconnue. Elle n'est peut-être pas encore activée."))
            return redirect("/my_account/")

        # 2 et 3. La copie locale, les adhésions, la carte primaire d'un responsable de
        # caisse. Rien ne bloque : la fusion chez Fedow a réussi. Les problèmes sont
        # journalisés par le service (logger.error = alerte Sentry), pas montrés ici.
        # / 2 and 3. Local copy, memberships, primary card. Never blocking, only logged.
        from QrcodeCashless.services import terminer_la_liaison_de_la_carte
        terminer_la_liaison_de_la_carte(
            fedow_api, user, carte_liee_chez_fedow, ip=get_client_ip(request),
        )

        logger.info(f"SCAN QRCODE LIER : carte {carte_courte(qrcode_uuid)} liee au portefeuille {uuid_court(portefeuille.uuid)} de {uuid_court(user.pk)}")
        messages.add_message(request, messages.SUCCESS, _("Votre carte est liée à votre compte."))
        return redirect("/my_account/")

    @action(detail=True, methods=['POST'], permission_classes=[permissions.IsAuthenticated, ])
    def remplacer(self, request, pk=None):
        """
        Bouton « Remplacer mon ancienne carte par celle-ci » (fonctionnel/partials/scan_carte_lier.html).
        / "Replace my old card with this one" button.

        Pour une personne connectée qui a déjà une carte et scanne une carte vierge.
        Pas de code à taper : la session suffit, comme pour « carte perdue » dans
        « Mon compte » (le même geste en deux temps).
        / For a logged-in person who already has a card. No extra code: same as
        "lost card" followed by a scan.

        L'argent ne bouge pas : il est sur le compte (portefeuille), pas sur la carte.
        L'ancienne carte ne paie plus. La nouvelle paie avec l'argent du compte.
        / Money stays on the account. The old card stops paying.

        FLUX (ordre obligatoire, CHANTIER-07 §3.3) :
        1. La nouvelle carte est relue chez Fedow AVANT de toucher à l'ancienne :
           si elle n'est plus vierge, on s'arrête, l'ancienne carte marche toujours.
        2. Les anciennes cartes sont lues chez Fedow, jamais dans le formulaire.
           Boucle sur TOUTES : chacune est déclarée perdue (Fedow, puis Lespass).
           Si Fedow refuse une seule d'entre elles, on s'arrête sans rien lier.
        3. La liaison normale de la nouvelle carte (ScanQrCode.lier), qui relit
           encore la carte et vérifie qu'il ne reste aucune carte au compte.
        / 1. New card read again first. 2. ALL old cards read from Fedow and declared
          lost; stop if Fedow refuses one. 3. The normal link (ScanQrCode.lier).
        """
        try:
            qrcode_uuid = uuid.UUID(pk)
        except ValueError:
            raise Http404()

        user: TibilletUser = request.user

        # 1. La nouvelle carte d'abord. / 1. The new card first.
        carte_chez_fedow = self.lire_la_carte_chez_fedow(qrcode_uuid)
        if not carte_chez_fedow['is_wallet_ephemere']:
            return self.rendre_la_page_carte_d_un_autre_compte(request, qrcode_uuid)

        # 2. Les anciennes cartes, lues chez Fedow. / 2. The old cards, read from Fedow.
        fedow_api = FedowAPI()
        anciennes_cartes_chez_fedow = fedow_api.NFCcard.retrieve_card_by_signature(user)
        for ancienne_carte in anciennes_cartes_chez_fedow:
            issue_de_la_declaration = declarer_la_carte_perdue(
                porteur=user,
                numero_carte=ancienne_carte['number_printed'],
                declarant=user,
            )
            if issue_de_la_declaration == CARTE_REFUSEE_PAR_FEDOW:
                messages.add_message(
                    request, messages.ERROR,
                    _("Le remplacement n'a pas pu se faire. Votre ancienne carte marche toujours. "
                      "Réessayez dans quelques minutes."),
                )
                return redirect("/my_account/")

        logger.info(
            f"SCAN QRCODE REMPLACER : {len(anciennes_cartes_chez_fedow)} ancienne(s) carte(s) "
            f"detachee(s) pour {uuid_court(user.pk)}, nouvelle carte {carte_courte(qrcode_uuid)}"
        )

        # 3. La liaison normale. / 3. The normal link.
        return self.lier(request, pk=pk)

    @action(detail=True, methods=['POST'], permission_classes=[permissions.IsAuthenticated, ])
    def autre_compte(self, request, pk=None):
        """
        Bouton « Me connecter avec un autre e-mail » (pages du scan de carte).
        / "Log in with another email" button (card scan pages).

        Déconnexion de PARTOUT, puis retour sur le scan de la carte, qui envoie au
        guichet. Une déconnexion de ce lieu seulement ne suffit pas : le guichet
        est encore connecté et rendrait aussitôt un ticket pour le même compte
        (AuthBillet/views_sso.py, guichet).
        / Logout EVERYWHERE, then back to the card scan, which goes to the desk.
          A local logout is not enough: the desk would hand back the same account.
        """
        try:
            qrcode_uuid = uuid.UUID(pk)
        except ValueError:
            raise Http404()

        request.user.deconnecter_de_partout()
        logout(request)
        return redirect(f"/qr/{qrcode_uuid}/")


class SpecialAdminAction(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication, ]
    permission_classes = [TenantAdminPermission, ]

    @action(detail=True, methods=['POST'])
    def toggle_user_right(self, request, pk):
        user = get_object_or_404(HumanUser, pk=pk)
        tenant = connection.tenant
        referer = request.headers.get('Referer') or f"/admin/AuthBillet/humanuser/{pk}/change/"
        logger.info(f"toggle_user_right : {request.data}")

        if request.GET.get('action') == 'client_admin':
            if user.client_admin.filter(pk=tenant.pk).exists():
                user.client_admin.remove(tenant)
                user.is_staff = False
                user.save(update_fields=['is_staff'])
                messages.info(request, _("Admin right removed"))
            else:
                user.client_admin.add(tenant)
                messages.success(request, _("Admin right granted: with great power comes great responsibility."))

        elif request.GET.get('action') == 'initiate_payment':
            if user.initiate_payment.filter(pk=tenant.pk).exists():
                user.initiate_payment.remove(tenant)
                messages.info(request, _("Right removed: initiate payment"))
            else:
                user.initiate_payment.add(tenant)
                messages.success(request, _("Right granted: initiate payment"))

        elif request.GET.get('action') == 'create_event':
            if user.create_event.filter(pk=tenant.pk).exists():
                user.create_event.remove(tenant)
                messages.info(request, _("Right removed: Event create"))
            else:
                user.create_event.add(tenant)
                messages.success(request, _("Right granted: Event create"))

        elif request.GET.get('action') == 'manage_crowd':
            if user.manage_crowd.filter(pk=tenant.pk).exists():
                user.manage_crowd.remove(tenant)
                messages.info(request, _("Right removed: Manage crowds"))
            else:
                user.manage_crowd.add(tenant)
                messages.success(request, _("Right granted: Manage crowds"))

        else:
            messages.error(request, _("No right selected"))

        return HttpResponseClientRedirect(referer)


class TiBilletLogin(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication, ]

    @action(detail=False, methods=['GET'], permission_classes=[permissions.AllowAny])
    def login_fullpage(self, request):
        """
        GET /login/login_fullpage/?next=<adresse signée> : renvoie vers /connexion/.
        / GET /login/login_fullpage/: redirects to /connexion/.

        LOCALISATION : BaseBillet/views.py

        Appelant : QrCodeScanPay.process_qrcode, qui signe l'adresse de retour
        (`signing.dumps`). On la décode ici. Signature fausse → pas de `next`.
        La connexion se fait ensuite sur le guichet commun (vue `connexion`),
        qui revérifie que `next` reste sur ce lieu.
        / Decodes the signed next (bad signature → no next), then hands over
        to the `connexion` view, which checks next again.
        """
        adresse_signee = request.GET.get('next', '')
        if not adresse_signee:
            return redirect('/connexion/')

        try:
            adresse_de_retour = signing.loads(adresse_signee)
        except signing.BadSignature:
            logger.warning("login_fullpage : adresse de retour mal signée, ignorée.")
            return redirect('/connexion/')

        return redirect(f"/connexion/?{urlencode({'next': adresse_de_retour})}")

    @action(detail=True, methods=['GET'], permission_classes=[permissions.IsAuthenticated])
    def redirect_session_to_another_tenant(self, request, pk):
        """
        Cross-tenant session handoff.
        pk is a base64url-encoded absolute URL (the original QR code URL on another tenant).
        We verify the current session is authenticated, ensure the target domain exists in our multi-tenant Domains,
        then redirect the browser to the target tenant's emailconfirmation endpoint with a one-time token and a
        signed "next" back to the requested QR code URL. The login will be transparent for the user.
        """
        # 1) Decode base64url-encoded target URL
        import base64
        from urllib.parse import urlparse

        def b64url_decode(data: str) -> str:
            # restore padding
            padding = '=' * ((4 - len(data) % 4) % 4)
            data_padded = (data + padding).encode('utf-8')
            return base64.urlsafe_b64decode(data_padded).decode('utf-8')

        try:
            target_url = b64url_decode(pk)
        except Exception as e:
            logger.error(f"redirect_session_to_another_tenant: invalid encoded URL: {e}")
            messages.add_message(request, messages.ERROR, _("Invalid redirect target"))
            return redirect('/')

        # 2) Validate URL and domain
        parsed = urlparse(target_url)
        if not parsed.scheme or not parsed.netloc:
            messages.add_message(request, messages.ERROR, _("Invalid redirect target"))
            return redirect('/')
        # remove potential port when comparing with Domain.domain
        host = parsed.netloc.split(':')[0]

        if not Domain.objects.filter(domain=host).exists():
            logger.warning(f"redirect_session_to_another_tenant: domain not managed: {host}")
            messages.add_message(request, messages.ERROR, _("Unknown destination domain"))
            return redirect('/')

        # 3) Generate a one-time token for the current user
        user: TibilletUser = request.user
        try:
            token = user.get_connect_token()
        except Exception as e:
            logger.error(f"redirect_session_to_another_tenant: cannot generate token: {e}")
            messages.add_message(request, messages.ERROR, _("Unable to prepare login on destination"))
            return redirect('/')

        # 4) Sign the next URL so that emailconfirmation accepts it
        try:
            signed_next = signing.dumps(target_url)
        except Exception as e:
            logger.error(f"redirect_session_to_another_tenant: cannot sign next URL: {e}")
            messages.add_message(request, messages.ERROR, _("Unable to prepare redirection"))
            return redirect('/')

        # 5) Redirect to the destination tenant's emailconfirmation with the token and next
        redirect_url = f"https://{host}/emailconfirmation/{token}?next={signed_next}"
        return HttpResponseRedirect(redirect_url)


def _agreger_tokens_locaux(tokens, user, config):
    """
    Ajoute les tokens LOCAUX (fedow_core) d'un user a la liste des tokens distants.
    / Appends a user's LOCAL tokens (fedow_core) to the remote tokens list.

    LOCALISATION : BaseBillet/views.py

    Utilise par deux vues du compte : MyAccount.tokens_table (user connecte) et
    MyAccount.admin_my_cards (fiche admin d'un user). En V1
    (module_monnaie_locale=False) ou si l'user n'a pas de wallet, ne fait rien :
    les soldes vivent alors uniquement sur le Fedow distant.
    / Used by tokens_table and admin_my_cards. No-op for V1 tenants or no wallet.

    Chaque Token local est converti au format dict attendu par token_table.html
    (meme forme que les tokens distants), avec un marqueur is_local. On deduplique
    par asset.uuid : un asset peut etre a la fois local et federe distant, on garde
    alors la version distante deja presente.
    / Each local Token is mapped to the template dict shape, flagged is_local,
    deduplicated by asset.uuid (keep the remote one if already present).
    """
    if not config.module_monnaie_locale or not user.wallet:
        return tokens

    from fedow_core.services import WalletService
    # On note les assets deja affiches (distants) pour ne pas les remettre en double.
    # / Track already-shown (remote) assets to avoid duplicates.
    uuids_deja_affiches = {token['asset'].get('uuid') for token in tokens}
    for token_local in WalletService.obtenir_tous_les_soldes(user.wallet):
        if token_local.value <= 0:
            continue
        if token_local.asset.category in ['SUB', 'BDG']:
            continue
        if str(token_local.asset.uuid) in uuids_deja_affiches:
            continue
        # Format dict identique aux tokens distants ; rattache a l'organisation
        # courante pour ne pas etre grise, marque is_local pour le badge.
        # / Same dict shape as remote tokens; tied to the current org, flagged local.
        tokens.append({
            "value": token_local.value,
            "name": token_local.asset.name,
            "asset_category": token_local.asset.category,
            "asset": {
                "uuid": str(token_local.asset.uuid),
                "category": token_local.asset.category,
                "is_stripe_primary": False,
                "place_origin": None,
                "place_uuid_federated_with": [],
                "names_of_place_federated": [config.organisation],
                "logo_url": None,
            },
            "is_local": True,
        })
    return tokens

# Cache des lieux Fedow : nom et logo de chaque lieu, par identifiant Fedow.
# Il sert a la table des jetons du compte (lieu d'origine, lieux federes).
# La cle est posee dans le schema PUBLIC : sans cela, django-tenants prefixe la cle
# par le schema du lieu courant, et chacun des ~500 lieux aurait sa propre copie,
# reconstruite par un visiteur (6 s en prod).
# La duree depasse la periode du beat (4 h) : le cache ne doit jamais expirer
# avant d'etre rafraichi.
# / Instance-wide cache of venue names and logos, keyed by Fedow place uuid.
# Stored under the PUBLIC schema so all venues share one copy. Outlives the 4 h beat.
CLE_CACHE_DES_LIEUX_FEDOW = "infos_des_lieux_par_uuid_fedow"
DUREE_CACHE_DES_LIEUX_FEDOW = 5 * 3600


def lire_le_cache_des_lieux_fedow():
    """
    Rend le dict {uuid_fedow (str): {"organisation", "logo_url"}}, ou None s'il manque.
    / Returns the venues dict, or None if missing.
    """
    with schema_context("public"):
        return cache.get(CLE_CACHE_DES_LIEUX_FEDOW)


def construire_le_cache_des_lieux_fedow():
    """
    Parcourt tous les lieux et met en cache leur nom et l'adresse de leur logo.
    / Walks all venues and caches their name and logo URL.

    LOCALISATION : BaseBillet/views.py

    Appele par seo.tasks.refresh_seo_cache (beat 4 h), et par
    MyAccount.get_place_cached_info si le cache manque.
    Lent : deux lectures de configuration par lieu (~500 lieux en prod).
    On ne garde que des textes : un objet fichier (config.logo) embarquerait
    toute la Configuration du lieu dans le cache.
    / Called by the 4 h beat, and on cache miss. Slow. Stores plain strings only.

    :return: dict {uuid_fedow (str): {"organisation": str, "logo_url": str|None}}
    """
    infos_des_lieux = {}
    for tenant in Client.objects.filter(categorie=Client.SALLE_SPECTACLE):
        with tenant_context(tenant):
            uuid_fedow_du_lieu = FedowConfig.get_solo().fedow_place_uuid
            # Un lieu pas encore relie a Fedow n'a pas d'identifiant : on le saute.
            # / A venue not yet linked to Fedow has no uuid: skipped.
            if not uuid_fedow_du_lieu:
                continue

            config = Configuration.get_solo()
            adresse_du_logo = None
            if config.logo:
                try:
                    adresse_du_logo = config.logo.thumbnail.url
                except Exception as erreur_logo:
                    logger.warning(f"Logo illisible pour {tenant.schema_name} : {erreur_logo}")

            infos_des_lieux[str(uuid_fedow_du_lieu)] = {
                "organisation": config.organisation,
                "logo_url": adresse_du_logo,
            }

    with schema_context("public"):
        cache.set(CLE_CACHE_DES_LIEUX_FEDOW, infos_des_lieux, DUREE_CACHE_DES_LIEUX_FEDOW)
    return infos_des_lieux


def get_distant_fedow_tokens(request, config):

    # Lecture des tokens DISTANTS (Fedow). Encadree : si le Fedow distant est
    # indisponible ou lent, on n'echoue pas — on affichera au moins les tokens
    # locaux (fedow_core) plus bas, au lieu de bloquer ou casser la page.
    # / Remote tokens (Fedow), wrapped: if the remote Fedow is down/slow, we
    # still show the local tokens below instead of breaking the page.
    tokens = []
    try:
        fedowAPI = FedowAPI()
        wallet = fedowAPI.wallet.cached_retrieve_by_signature(request.user).validated_data
        # On retire les adhésions, on les affiche dans l'autre table
        tokens = [token for token in wallet.get('tokens', []) if token.get('asset_category') not in ['SUB', 'BDG']]
    except Exception as erreur_fedow_distant:
        logger.error(f"tokens_table : Fedow distant indisponible : {erreur_fedow_distant}")

    for token in tokens:
        names_of_place_federated = []
        # Recherche du logo du lieu d'origin de l'asset
        if token['asset']['place_origin']:
            # L'asset fédéré n'a pas d'origin
            place_uuid_origin = token['asset']['place_origin']['uuid']
            place_info = MyAccount.get_place_cached_info(place_uuid_origin) or {}
            token['asset']['logo_url'] = place_info.get('logo_url')
            names_of_place_federated.append(place_info.get('organisation'))
        # Recherche des noms des lieux fédérés

        for place_federated in token['asset']['place_uuid_federated_with']:
            place = MyAccount.get_place_cached_info(place_federated)
            if place:
                names_of_place_federated.append(place.get('organisation'))
        token['asset']['names_of_place_federated'] = names_of_place_federated

        # Recherche de la dernière action du token fédéré
        # if token['asset']['category'] == 'FED':
        #     last_federated_transaction: datetime = token['last_transaction']['datetime']

        # Agrege les tokens LOCAUX (fedow_core) si tenant V2 (cf. helper module).
        # Lecture pure (pas d'ecriture, vue GET, pas d'atomic) : encadree pour que,
        # si la base locale plante, on continue avec les tokens distants deja recuperes
        # plutot que de casser la page.
        # / Aggregate local tokens (fedow_core) for V2 tenants. Pure read (no write,
        # GET view, no atomic): wrapped so that if the local DB fails we keep the
        # already-fetched remote tokens instead of breaking the page.
    # Un lieu legacy n'utilise que l'ancien Fedow : ses tokens viennent tous du Fedow
    # distant, on n'ajoute aucun token local fedow_core (spec 15 §5.4). La garde est
    # ici, pas dans _agreger_tokens_locaux : des tests l'appellent hors requete, sur un
    # FakeTenant dont le moteur ne se lit pas.
    # / A legacy venue only uses the old Fedow: no local fedow_core tokens added.
    if not lieu_en_moteur_legacy():
        try:
            tokens = _agreger_tokens_locaux(tokens, request.user, config)
        except Exception as erreur_tokens_locaux:
            logger.error(
                f"tokens_table : agregation tokens locaux (fedow_core) indisponible "
                f"pour {request.user} : {erreur_tokens_locaux}"
            )

    # Tri les tokens pour avoir le Primary asset en premier
    tokens.sort(key=lambda token: token['asset']['is_stripe_primary'], reverse=True)

    return tokens


# Les trois issues possibles d'une declaration de perte.
# / The three possible outcomes of a loss report.
CARTE_DETACHEE = "detachee"
CARTE_DEJA_DETACHEE_CHEZ_FEDOW = "deja_detachee_chez_fedow"
CARTE_REFUSEE_PAR_FEDOW = "refusee_par_fedow"


def declarer_la_carte_perdue(porteur, numero_carte, declarant):
    """
    Detache une carte NFC de son porteur : chez Fedow, PUIS dans la base Lespass.
    / Detaches an NFC card from its holder: on Fedow, THEN in the Lespass database.

    LOCALISATION : BaseBillet/views.py

    Appelee par les deux boutons « carte perdue » :
    - MyAccount.lost_my_card : l'usager, depuis son espace (porteur = declarant) ;
    - MyAccount.admin_lost_my_card : un admin du lieu, depuis la fiche de l'usager.
    Les DROITS se verifient dans chaque vue, pas ici : cette fonction fait seulement
    l'operation, et la fait de la meme facon pour les deux.
    / Rights are checked in each view; this function only performs the operation.

    POURQUOI LES DEUX REGISTRES : le lien carte <-> porteur existe chez Fedow (`Card.user`)
    ET dans Lespass (`CarteCashless.user`). La caisse V2 lit d'abord celui de Lespass
    (`laboutik.views._obtenir_ou_creer_wallet`) sans demander a Fedow. Si on ne detache que
    chez Fedow, la caisse V2 ouvre encore le portefeuille de l'ancien porteur : qui trouve
    la carte depense l'argent de qui l'a perdue. Et le porteur ne peut plus lier de nouvelle
    carte cote Lespass (`UserADejaCarte`).
    / Both registries hold the link; the V2 POS reads the Lespass one first.

    FLUX :
    1. Fedow, qui fait foi.
       - Accepte : la carte est detachee chez Fedow.
       - 404 (carte pas, ou plus, a ce porteur : double clic, caisse V1, autre client
         Fedow) : ce n'est pas une panne. On aligne quand meme Lespass sur Fedow.
       - Autre refus (panne, 403...) : on ne touche a RIEN en local. La carte reste
         utilisable partout, comme avant la demande.
    2. La base Lespass : detache la carte de CE porteur (le filtre porte sur lui :
       on ne peut pas detacher la carte de quelqu'un d'autre).
    3. Une carte primaire est la carte du compte d'un responsable de caisse
       (laboutik.ResponsableCaisse) : detachee de son porteur, elle n'ouvre plus aucune
       caisse, sans rien a supprimer. Fedow retire de son cote le lien primaire
       (`primary_places.clear()`).
    Le detachement local ne bloque jamais : une incoherence locale est journalisee
    (logger.error = alerte Sentry), pas montree a l'usager.
    / Fedow first; a 404 still aligns Lespass; any other refusal changes nothing locally.

    :param porteur: TibilletUser a qui la carte appartient
    :param numero_carte: str, numero imprime de la carte (8 caracteres hexadecimaux)
    :param declarant: TibilletUser qui declare la perte (le porteur ou un admin)
    :return: CARTE_DETACHEE, CARTE_DEJA_DETACHEE_CHEZ_FEDOW ou CARTE_REFUSEE_PAR_FEDOW
    """
    from fedow_connect.fedow_api import CarteNonLieeAuPorteurChezFedow
    from fedow_core.services import CarteService
    from QrcodeCashless.models import CarteCashless

    # Fedow et Lespass stockent les numeros en majuscules et comparent la casse exacte.
    # / Both store numbers uppercase and compare exact case.
    numero_carte = numero_carte.strip().upper()

    # --- 1. Fedow / Fedow ---
    try:
        FedowAPI().NFCcard.lost_my_card_by_signature(porteur, number_printed=numero_carte)
        issue_de_la_declaration = CARTE_DETACHEE
    except CarteNonLieeAuPorteurChezFedow:
        logger.warning(
            f"Carte perdue : carte {carte_courte(numero_carte)} deja detachee de {uuid_court(porteur.pk)} chez Fedow "
            f"(demande par {uuid_court(declarant.pk)}). On aligne la base Lespass."
        )
        issue_de_la_declaration = CARTE_DEJA_DETACHEE_CHEZ_FEDOW
    except Exception as erreur_fedow:
        logger.error(
            f"Carte perdue : Fedow refuse de detacher la carte {carte_courte(numero_carte)} de "
            f"{uuid_court(porteur.pk)} (demande par {uuid_court(declarant.pk)}) : {erreur_fedow}"
        )
        return CARTE_REFUSEE_PAR_FEDOW

    # --- 2. La base Lespass, lue en premier par la caisse V2 / Lespass database ---
    try:
        CarteService.declarer_perdue(
            user=porteur, number_printed=numero_carte,
        )
    except CarteIntrouvable:
        # Deux cas tres differents derriere la meme exception.
        # / Two very different cases behind the same exception.
        carte_liee_a_quelqu_un_d_autre = CarteCashless.objects.filter(
            number=numero_carte, user__isnull=False,
        ).exclude(user=porteur).exists()
        if carte_liee_a_quelqu_un_d_autre:
            # INCOHERENCE : Lespass lie la carte a une autre personne. La caisse V2 ouvrira
            # le portefeuille de cette autre personne. A traiter a la main.
            # / INCONSISTENCY: Lespass links the card to someone else. Fix by hand.
            logger.error(
                f"Divergence Fedow/Lespass sur la carte {carte_courte(numero_carte)} : perte declaree pour "
                f"{uuid_court(porteur.pk)}, mais la carte est liee a un AUTRE usager dans Lespass."
            )
        else:
            # ATTENDU : la carte n'est pas dans cette base (lieu V1), ou n'y est deja plus
            # liee. Rien a reparer.
            # / EXPECTED: the card is not here (V1 venue) or already unlinked.
            logger.warning(
                f"Carte perdue : carte {carte_courte(numero_carte)} absente ou deja libre dans la base "
                f"Lespass pour {uuid_court(porteur.pk)}."
            )
    except Exception as erreur_detachement_local:
        # INCOHERENCE : Fedow a detache la carte, Lespass n'y arrive pas. La caisse V2
        # ouvrira encore le portefeuille de l'ancien porteur.
        # / INCONSISTENCY: Fedow detached it, Lespass could not.
        logger.error(
            f"Divergence Fedow/Lespass sur la carte {carte_courte(numero_carte)} : detachee chez Fedow "
            f"pour {uuid_court(porteur.pk)}, TOUJOURS liee dans Lespass ({erreur_detachement_local}). "
            f"Carte perdue encore depensable en caisse V2."
        )

    logger.info(
        f"Carte perdue : carte {carte_courte(numero_carte)} de {uuid_court(porteur.pk)}, declaree par "
        f"{uuid_court(declarant.pk)} : {issue_de_la_declaration}."
    )
    return issue_de_la_declaration


class MyAccount(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication, ]
    permission_classes = [permissions.IsAuthenticated, ]

    def dispatch(self, request, *args, **kwargs):
        """
        Vérifie si l'utilisateur est authentifié avant d'accéder à la page "My Account".
        Si l'utilisateur n'est pas authentifié, il est envoyé au guichet de connexion,
        avec le retour sur la page du compte demandée.
        Cela évite l'erreur 403 Forbidden pour les utilisateurs anonymes.

        Cette méthode est appelée pour chaque requête avant d'exécuter la méthode spécifique (list, wallet, etc.).
        Elle sert de point de contrôle d'authentification centralisé pour toutes les actions de cette vue.
        """
        if not request.user.is_authenticated:
            # Direction le guichet de connexion, avec le retour sur la page du compte
            # demandée (lien « voir mes billets » d'un mail, session expirée...).
            # / Off to the login desk, back to the requested account page.
            #
            # Session expirée pendant une navigation HTMX (onglets du compte en
            # hx-get) : un redirect() classique serait suivi EN SILENCE par le
            # XHR et le guichet serait swappé DANS l'onglet. HX-Redirect fait
            # faire au navigateur une vraie navigation. On revient alors sur
            # /my_account/, pas sur l'adresse htmx de l'onglet.
            # / During an HTMX navigation, HX-Redirect forces a real navigation;
            # return to /my_account/, not the tab's htmx URL.
            if request.htmx:
                adresse_de_connexion = "/connexion/?" + urlencode({"next": "/my_account/"})
                return HttpResponseClientRedirect(adresse_de_connexion)
            adresse_de_connexion = "/connexion/?" + urlencode({"next": request.get_full_path()})
            return redirect(adresse_de_connexion)

        # Note : les terminaux (espece=TE) sont deja bloques en amont par
        # AuthBillet.middleware.TerminalSessionGuardMiddleware (garde central),
        # qui les redirige vers leur interface. Pas de check specifique ici.
        # / Note: terminals (espece=TE) are already blocked upstream by the central
        # TerminalSessionGuardMiddleware, which redirects them to their interface.

        # check que le wallet existe bien :
        if not request.user.wallet:
            fedowAPI = FedowAPI()
            fedowAPI.wallet.get_or_create_wallet(request.user)
        return super().dispatch(request, *args, **kwargs)

    def list(self, request: HttpRequest):
        template_context = get_context(request)
        # Pas de header sur cette page
        template_context['header'] = False
        template_context['account_tab'] = 'index'

        # Liste des tenants que l'utilisateur peut administrer
        # / List of tenants the user can administer
        user = request.user
        current_tenant = connection.tenant

        if user.is_superuser:
            # Superuser : ses client_admin + le tenant courant (toujours present)
            # / Superuser: their client_admin + current tenant (always included)
            admin_pks = set(user.client_admin.values_list('pk', flat=True))
            admin_pks.add(current_tenant.pk)
            tenants_admin = Client.objects.filter(
                pk__in=admin_pks
            ).prefetch_related('domains')
        else:
            tenants_admin = user.client_admin.prefetch_related('domains').all()

        template_context['tenants_admin'] = tenants_admin

        # Le bouton « Initier un paiement » suit EXACTEMENT la regle de la permission
        # des routes du generateur (CanInitiatePaymentPermission), superuser compris.
        # Recalculer la regle dans le gabarit la ferait diverger de la permission.
        # / The "Initiate a payment" button follows EXACTLY the route permission rule.
        template_context['peut_initier_un_paiement'] = CanInitiatePaymentPermissionWithRequest(request)

        if not user.email_valid:
            logger.warning("User email not active")
            messages.add_message(request, messages.WARNING,
                                 _("Please validate your email to access all the features of your profile area."))


        # Les cartes de la personne chez Fedow, qui fait foi pour le lien carte <-> personne.
        # On en profite pour réparer la copie locale : la caisse V1 peut détacher une carte
        # chez Fedow (VOID) sans prévenir Lespass. Fedow injoignable : la page s'affiche
        # quand même, sans rien toucher en local.
        # / The person's cards on Fedow, which is authoritative for the card <-> person
        #   link. Also repairs the local copy. Fedow down: the page still renders.
        cartes_chez_fedow = None
        try:
            cartes_chez_fedow = FedowAPI().NFCcard.retrieve_card_by_signature(user)
        except Exception as erreur_fedow:
            logger.warning(f"Mon compte : cartes de {uuid_court(user.pk)} illisibles chez Fedow : {erreur_fedow}")

        if cartes_chez_fedow is not None:
            try:
                from QrcodeCashless.services import aligner_les_cartes_locales_sur_fedow

                aligner_les_cartes_locales_sur_fedow(
                    user, cartes_chez_fedow, ip=get_client_ip(request),
                )
            except Exception as erreur_alignement:
                logger.error(
                    f"Divergence Fedow/Lespass sur les cartes de {uuid_court(user.pk)} : "
                    f"alignement local impossible ({erreur_alignement})."
                )

        if get_skin_courant() == "V2":

            # La première carte de la personne chez Fedow, lue plus haut.
            # / The person's first card on Fedow, read above.
            card = None
            if cartes_chez_fedow:
                card = cartes_chez_fedow[0]
            # card = {"number_printed":"hiii"}
            tokens = get_distant_fedow_tokens(request, template_context["config"])

            # SOLDE DE LA CARTE, en centimes. On ne compte que les jetons UTILISABLES
            # DANS CE LIEU. C'est la règle du tableau des monnaies (token_table.html) :
            # une ligne non grisée = le jeton primaire Stripe, ou le lieu courant est
            # parmi les lieux fédérés de l'asset.
            # - solde en euros : FED (euros fédérés) + TLF (monnaie locale fiduciaire) ;
            # - solde cadeau : TNF (monnaie cadeau), affiché à part, en plus petit.
            # Le temps (TIM) et les points de fidélité (FID) ne sont pas des euros.
            # / Card balance in cents, only tokens usable in this venue:
            # FED + TLF for euros, TNF shown apart as gift.
            organisation_du_lieu_courant = template_context["config"].organisation
            solde_euros_en_centimes = 0
            solde_cadeau_en_centimes = 0
            for token in tokens:
                lieux_federes_de_l_asset = token["asset"].get("names_of_place_federated") or []
                jeton_utilisable_ici = (
                    token["asset"].get("is_stripe_primary")
                    or organisation_du_lieu_courant in lieux_federes_de_l_asset
                )
                if not jeton_utilisable_ici:
                    continue

                categorie_de_l_asset = token.get("asset_category")
                if categorie_de_l_asset in ("FED", "TLF"):
                    solde_euros_en_centimes += token["value"]
                elif categorie_de_l_asset == "TNF":
                    solde_cadeau_en_centimes += token["value"]

            now = timezone.now()

            # Get reservations info
            reservations = Reservation.objects.filter(
                user_commande=user,
                status__in=[
                    Reservation.FREERES,
                    Reservation.FREERES_USERACTIV,
                    Reservation.PAID,
                    Reservation.PAID_ERROR,
                    Reservation.PAID_NOMAIL,
                    Reservation.VALID,
                ],
                event__datetime__gte=timezone.localtime(),
            )

            # Adhesions de l'utilisateur dans tous les lieux ou il a achete.
            # On lit chaque lieu dans son propre schema (tenant_context).
            # On note le nom du lieu d'origine sur chaque adhesion pour l'afficher.
            # / User memberships across all venues where they bought something.
            memberships = []
            for tenant in user.client_achat.exclude(schema_name='public'):
                with tenant_context(tenant):
                    memberships_all = Membership.objects.filter(
                        last_contribution__isnull=False,
                        user=user,
                    ).select_related('price', 'price__product').prefetch_related("option_generale").order_by('deadline')

                    # Le nom du lieu est lu une seule fois par lieu, pas a chaque adhesion.
                    # / Venue name read once per venue, not once per membership.
                    nom_du_lieu_d_origine = Configuration.get_solo().organisation

                    # La boucle doit tourner DANS le tenant_context :
                    # c'est elle qui execute la requete sur le bon schema.
                    # / The loop must run INSIDE tenant_context: it executes the query.
                    for membership in memberships_all:
                        membership.origin = nom_du_lieu_d_origine

                        # is_valid() doit etre appele ICI, dans le tenant_context.
                        # Si la deadline est vide, is_valid() la calcule et fait un
                        # self.save() : hors du with, cet UPDATE partirait sur le
                        # schema du lieu courant (PK entiere) et ecraserait
                        # l'adhesion d'un autre membre. Le template lit
                        # `membership.est_valide`, jamais `membership.is_valid`.
                        # / is_valid() MUST be called here, inside tenant_context:
                        # it may save() and would write to the wrong schema outside.
                        membership.est_valide = membership.is_valid()

                        # Meme raison : get_iteration_end_date() lit
                        # Configuration.get_solo() pour le fuseau du lieu. Hors
                        # du with, ce serait le fuseau du lieu AFFICHE, pas celui
                        # qui a delivre l'adhesion — la fin d'engagement peut
                        # alors basculer d'un jour (Reunion/metropole). Un seul
                        # appel ici, contre trois au rendu du gabarit.
                        # / Same reason: it reads the venue timezone via
                        # get_solo(). Outside the with, that is the DISPLAYED
                        # venue's timezone. One call here instead of three.
                        membership.date_fin_engagement = membership.get_iteration_end_date()

                        memberships.append(membership)


            # Get booking info (only upcoming, more detail on booking specific page)
            bookings = (
                Booking.objects
                .filter(user=user, status__in=[Booking.PAID_BY_USER, Booking.ADMIN_VALID, Booking.ADMIN_WAITING, Booking.FREERES,
                                  Booking.FREERES_USERACTIV], end_datetime__gt=now)
                .select_related('resource')
                .order_by('start_datetime')
            )

            template_context.update({
                "card":card,
                "tokens":tokens,
                "solde_euros_en_centimes": solde_euros_en_centimes,
                "solde_cadeau_en_centimes": solde_cadeau_en_centimes,
                "memberships": memberships,
                "reservations": reservations,
                "bookings" : bookings
            })


        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/index.html", template_context["skin_preview"])

        return render(request, template_path, context=template_context)

    @action(detail=False, methods=['GET'])
    def balance(self, request: HttpRequest):
        template_context = get_context(request)
        # Pas de header sur cette page
        template_context['header'] = False
        template_context['account_tab'] = 'balance'

        # Meme regle que la permission des routes du generateur (voir MyAccount.list).
        # / Same rule as the generator route permission (see MyAccount.list).
        template_context['peut_initier_un_paiement'] = CanInitiatePaymentPermissionWithRequest(request)

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/balance.html", template_context["skin_preview"])

        return render(request, template_path, context=template_context)

    @action(detail=False, methods=['GET'])
    def my_cards(self, request):
        fedowAPI = FedowAPI()
        cards = fedowAPI.NFCcard.retrieve_card_by_signature(request.user)
        context = {
            'cards': cards
        }

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/partials/card_table.html", skin_preview_de_la_requete(request))

        return render(request, template_path, context=context)

    @action(detail=True, methods=['GET'], permission_classes=[TenantAdminPermission])
    def admin_my_cards(self, request, pk):
        """
        Bouton « tirelire » de la fiche d'une personne, dans l'admin.
        / "Wallet" button on a person's page, in the admin.

        LOCALISATION : BaseBillet/views.py
        Appelée par : Administration/templates/admin/human_user/right_and_wallet_info.html.
        """
        user = get_object_or_404(HumanUser, pk=pk)
        return self.rendre_la_tirelire_pour_l_admin(request, user)

    def rendre_la_tirelire_pour_l_admin(self, request, user, message_de_reussite=None,
                                        avertissements=None, message_d_erreur=None):
        """
        Rend les cartes, les soldes et les transactions d'une personne, pour sa fiche admin.
        Sans carte, le gabarit affiche le formulaire « Lier une carte ».
        / Renders a person's cards, balances and transactions; without a card, the
        template shows the "link a card" form.

        LOCALISATION : BaseBillet/views.py
        Gabarit : Administration/templates/admin/membership/wallet_info.html
        Appelée par : admin_my_cards et admin_lier_une_carte.

        Les trois messages disent le résultat d'une liaison. Ils sont dans le HTML rendu :
        les django.messages ne s'affichent pas sur une page de modification de l'admin.
        / Results are in the rendered HTML: django.messages do not show on admin pages.
        """
        # Import ici : Administration.admin_tenant importe beaucoup de modules.
        # / Local import: Administration.admin_tenant pulls many modules.
        from Administration.admin_tenant import CardNumberQrScanWidget

        config = Configuration.get_solo()
        fedowAPI = FedowAPI()

        # Lecture distante (Fedow) encadree : si le Fedow distant tombe, on affiche
        # au moins les tokens locaux (fedow_core) plutot que de casser la fiche.
        # / Remote read (Fedow) wrapped: if it fails, still show local tokens.
        cards = []
        tokens = []
        # Sans réponse de Fedow, on ne sait pas si la personne a une carte : le gabarit
        # n'affiche alors pas le formulaire pour en lier une.
        # / Without an answer we cannot tell whether a card exists: no link form.
        fedow_a_repondu = False
        try:
            cards = fedowAPI.NFCcard.retrieve_card_by_signature(user)
            fedow_a_repondu = True
            wallet = fedowAPI.wallet.cached_retrieve_by_signature(user).validated_data
            tokens = [token for token in wallet.get('tokens', []) if token.get('asset_category') not in ['SUB', 'BDG']]
        except Exception as erreur_fedow_distant:
            logger.error(f"admin_my_cards : Fedow distant indisponible pour user {uuid_court(user.pk)} : {erreur_fedow_distant}")

        # Agrege les tokens LOCAUX (fedow_core) si tenant V2 (cf. helper module).
        # Lecture pure (pas d'ecriture, vue GET, pas d'atomic) : encadree pour que,
        # si la base locale plante, on continue avec les tokens distants deja recuperes
        # plutot que de casser la page.
        # / Aggregate local tokens (fedow_core) for V2 tenants. Pure read (no write,
        # GET view, no atomic): wrapped so that if the local DB fails we keep the
        # already-fetched remote tokens instead of breaking the page.
        # Un lieu legacy n'utilise que l'ancien Fedow : aucun token local fedow_core
        # sur la fiche (spec 15 §5.4).
        # / A legacy venue only uses the old Fedow: no local fedow_core tokens.
        if not lieu_en_moteur_legacy():
            try:
                tokens = _agreger_tokens_locaux(tokens, user, config)
            except Exception as erreur_tokens_locaux:
                logger.error(
                    f"admin_my_cards : agregation tokens locaux (fedow_core) indisponible "
                    f"pour {user} : {erreur_tokens_locaux}"
                )

        # TOUTES les transactions du wallet, via la signature de l'user de la fiche.
        # La signature retrouve tout l'historique du wallet, y compris les fusions (FUS)
        # d'une ancienne carte anonyme. Les fusions sont retirees dans la boucle plus bas.
        # Fedow pagine (plus recentes d'abord) : on lit les pages de 100 jusqu'a la derniere.
        # On encadre l'appel Fedow : s'il echoue, on n'affiche rien plutot que de casser la page.
        # / ALL wallet transactions via the profile user's signature, wallet merges (FUS)
        # included; merges are removed in the loop below.
        # Fedow paginates (newest first): we read pages of 100 until the last one.
        # The Fedow call is wrapped: on failure we show nothing instead of breaking the page.
        transactions_recentes = []
        try:
            toutes_les_transactions = []
            numero_de_page = 1
            while True:
                transactions_paginees = fedowAPI.transaction.paginated_list_by_wallet_signature(
                    user, page=numero_de_page, page_size=100,
                ).validated_data
                toutes_les_transactions.extend(transactions_paginees.get('results', []))
                if not transactions_paginees.get('next'):
                    break
                numero_de_page += 1

            for transaction in toutes_les_transactions:
                # Une fusion de wallet n'est pas un mouvement d'argent pour la personne :
                # c'est le solde de sa carte anonyme qui rejoint son compte. On ne l'affiche pas.
                # / A wallet merge is not a money movement for the person: not shown.
                transaction_est_une_fusion_de_wallet = (
                    transaction.get('action') == TransactionSimpleValidator.FUSION
                )
                if transaction_est_une_fusion_de_wallet:
                    continue

                # On exclut les transactions d'adhesion (asset de categorie SUBSCRIPTION),
                # comme on exclut deja les adhesions du solde de tokens plus haut.
                # / Skip membership transactions (SUBSCRIPTION asset category), as we
                # already exclude memberships from the token balance above.
                asset_transaction = transaction.get('serialized_asset') or {}
                if asset_transaction.get('category') == 'SUB':
                    continue
                transactions_recentes.append(transaction)
        except Exception as erreur_fedow:
            logger.error(f"admin_my_cards : transactions Fedow indisponibles pour user {uuid_court(user.pk)} : {erreur_fedow}")

        context = {
            'cards': cards,
            'tokens': tokens,
            'transactions': transactions_recentes,
            'actions_choices': TransactionSimpleValidator.TYPE_ACTION,
            'user_pk': user.pk,
            'fedow_a_repondu': fedow_a_repondu,
            # L'id est obligatoire : le script du champ en dérive tous les siens.
            # / The id is required: the field's script derives all its ids from it.
            'champ_numero_de_carte': CardNumberQrScanWidget().render(
                "numero_de_carte", "",
                attrs={
                    "id": "lier-carte-numero",
                    "maxlength": "8",
                    "autocomplete": "off",
                    "data-testid": "lier-carte-numero",
                },
            ),
            'message_de_reussite': message_de_reussite,
            'avertissements': avertissements or [],
            'message_d_erreur': message_d_erreur,
            # Le wallet de l'user de la fiche (pas celui de l'admin connecte) : le gabarit
            # en deduit l'autre partie de chaque transaction (le lieu).
            # / The profile user's wallet (not the logged-in admin's): the template uses it
            #   to find the other party of each transaction (the venue).
            'wallet_uuid_de_la_fiche': user.wallet.uuid if user.wallet else None,
        }
        return render(request, "admin/membership/wallet_info.html", context=context)

    @action(detail=False, methods=['GET'])
    def my_reservations(self, request):
        reservations = Reservation.objects.filter(
            user_commande=request.user,
            status__in=[
                Reservation.FREERES,
                Reservation.FREERES_USERACTIV,
                Reservation.PAID,
                Reservation.PAID_ERROR,
                Reservation.PAID_NOMAIL,
                Reservation.VALID,
            ]
        )
        context = get_context(request)
        context['reservations'] = reservations
        context['account_tab'] = 'reservations'

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/reservations.html", context["skin_preview"])

        return render(request, template_path, context=context)

    @action(detail=False, methods=['GET'])
    def my_bookings(self, request):
        now = timezone.now()

        upcoming_bookings = (
            Booking.objects
            .filter(user=request.user, status__in=[Booking.PAID_BY_USER, Booking.ADMIN_VALID, Booking.ADMIN_WAITING, Booking.FREERES,
                                  Booking.FREERES_USERACTIV], end_datetime__gt=now)
            .select_related('resource')
            .order_by('start_datetime')
        )
        past_bookings = (
            Booking.objects
            .filter(user=request.user, status__in=[Booking.PAID_BY_USER, Booking.ADMIN_VALID, Booking.ADMIN_WAITING, Booking.FREERES,
                                  Booking.FREERES_USERACTIV], end_datetime__lte=now)
            .select_related('resource')
            .order_by('-start_datetime')
        )

        # Clé GET optionnelle pour mettre en évidence la nouvelle réservation.
        # / Optional GET key to highlight the newly created booking.
        highlighted_booking_pk = request.GET.get('new')
        if highlighted_booking_pk:
            try:
                highlighted_booking_pk = int(highlighted_booking_pk)
            except (TypeError, ValueError):
                highlighted_booking_pk = None


        context = get_context(request)
        context.update({
            'upcoming_bookings':      upcoming_bookings,
            'past_bookings':          past_bookings,
            'highlighted_booking_pk': highlighted_booking_pk,
        })

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/bookings.html", context["skin_preview"])


        return render(request, template_path, context=context)


    @action(detail=False, methods=['GET'])
    def my_volunteering(self, request):
        """
        GET /my_account/my_volunteering/ : « Mes créneaux bénévoles ».
        / "My volunteer shifts".

        Les inscriptions à venir de la personne sur les plannings de bénévoles du lieu,
        triées par date, avec « Me retirer » (ou « Je ne peux plus venir » après le délai).
        Le retrait poste sur la vue du planning (booking/views_benevolat.py, retirer) avec
        depuis=mes_creneaux : la ligne disparaît.
        Spec : TECH_DOC/SESSIONS/TODO/BENEVOLAT-planning-besoins.md (§5.5)
        """
        from booking.benevolat import mes_creneaux_a_venir
        from pages.services import gabarit_skin

        context = get_context(request)
        context['creneaux'] = mes_creneaux_a_venir(request.user)
        template_path = gabarit_skin("vues/compte/benevolat.html", context["skin_preview"])
        return render(request, template_path, context=context)

    @action(detail=False, methods=['GET'])
    def openbadges(self, request):
        """
        GET /my_account/openbadges/ : « Mes groupes » (app openbadge : un Badge s'appelle
        « groupe » à l'écran).
        / "My groups" (openbadge app).

        Deux blocs : les groupes rejoints, puis les groupes où la personne peut demander
        une reconnaissance (case « Ouvert aux demandes de reconnaissance », pas encore rejoints).
        N'existe que si le module est actif.
        Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.5)
        """
        from openbadge.models import AttributionDeBadge, Badge, DemandeDeBadge
        from openbadge.services import le_module_openbadge_est_actif
        from pages.services import gabarit_skin

        if not le_module_openbadge_est_actif():
            raise Http404

        badges_recus = AttributionDeBadge.objects.filter(user=request.user).select_related("badge")

        uuids_des_badges_recus = []
        for attribution in badges_recus:
            uuids_des_badges_recus.append(attribution.badge.uuid)
        uuids_des_badges_deja_demandes = list(
            DemandeDeBadge.objects.filter(
                user=request.user, statut=DemandeDeBadge.EN_ATTENTE
            ).values_list("badge__uuid", flat=True)
        )

        badges_a_demander = []
        badges_reclamables_pas_encore_recus = Badge.objects.filter(peut_etre_reclame=True).exclude(
            uuid__in=uuids_des_badges_recus
        )
        for badge in badges_reclamables_pas_encore_recus:
            badges_a_demander.append({
                "badge": badge,
                "demande_envoyee": badge.uuid in uuids_des_badges_deja_demandes,
            })

        context = get_context(request)
        context['account_tab'] = 'openbadges'
        context['badges_recus'] = badges_recus
        context['badges_a_demander'] = badges_a_demander
        template_path = gabarit_skin("vues/compte/openbadges.html", context["skin_preview"])
        return render(request, template_path, context=context)

    @action(detail=True, methods=['POST'])
    def demander_openbadge(self, request, pk):
        """
        POST /my_account/<uuid_du_badge>/demander_openbadge/ : « Je veux ce badge ».
        / "I want this badge".

        FLUX :
        1. Clic sur le bouton (openbadge/templates/openbadge/partials/bouton_de_demande.html)
        2. Validation (openbadge/serializers.py, DemandeDeBadgeSerializer)
        3. Création de la DemandeDeBadge
        4. Mail immédiat aux admins, après le commit (openbadge/tasks.py)
        5. Réponse : le bouton devient « Demande envoyée » (swap outerHTML)
        En cas de refus : le même bouton avec le message d'erreur, en 422.
        Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.5, §5.7)
        """
        from openbadge.models import Badge, DemandeDeBadge
        from openbadge.serializers import DemandeDeBadgeSerializer
        from openbadge.services import le_module_openbadge_est_actif
        from openbadge.tasks import envoyer_le_mail_de_demande_aux_admins

        if not le_module_openbadge_est_actif():
            raise Http404

        badge = get_object_or_404(Badge, pk=pk)
        serializer_de_la_demande = DemandeDeBadgeSerializer(
            data={}, context={"badge": badge, "user": request.user}
        )
        if not serializer_de_la_demande.is_valid():
            message_d_erreur = serializer_de_la_demande.errors["non_field_errors"][0]
            context = {"badge": badge, "demande_envoyee": False, "erreur": message_d_erreur}
            return render(request, "openbadge/partials/bouton_de_demande.html", context, status=422)

        demande = DemandeDeBadge.objects.create(badge=badge, user=request.user)
        uuid_de_la_demande = str(demande.uuid)
        db_transaction.on_commit(lambda: envoyer_le_mail_de_demande_aux_admins.delay(uuid_de_la_demande))

        context = {"badge": badge, "demande_envoyee": True}
        return render(request, "openbadge/partials/bouton_de_demande.html", context)

    @action(detail=True, methods=['POST'])
    def cancel_reservation(self, request, pk):
        resa = get_object_or_404(Reservation, pk=pk, user_commande=request.user)
        # Prevent cancel if any ticket already scanned
        if resa.tickets.filter(status=Ticket.SCANNED).exists():
            messages.add_message(request, messages.ERROR, _("You cannot cancel a reservation with scanned tickets."))
            return HttpResponseClientRedirect('/my_account/my_reservations/')
        # Mark reservation as canceled
        try:
            # Ce que l'annulation a vraiment rendu, pour le mail, sur toutes les réservations
            # touchées (un pass annule aussi ses autres événements).
            # / What was actually refunded, over every touched reservation (a pass too).
            reservations_concernees = reservations_concernees_par_l_annulation(resa)
            montant_paye_avant_l_annulation = montant_paye_par_les_reservations(reservations_concernees)
            cancel_text = resa.cancel_and_refund_resa()
            montant_rembourse_en_centimes = dec_to_int(
                montant_paye_avant_l_annulation - montant_paye_par_les_reservations(reservations_concernees)
            )
            messages.add_message(request, messages.SUCCESS,
                                 _("Your reservation has been cancelled.") + f" {cancel_text}")
            # Trigger email notification to the user via Celery
            try:
                send_reservation_cancellation_user.delay(str(resa.uuid), montant_rembourse_en_centimes)
            except Exception as ce:
                logger.error(f"Failed to queue cancellation email for reservation {resa.uuid}: {ce}")

            return HttpResponseClientRedirect('/my_account/my_reservations/')
        except Exception as e:
            logger.error(f"Error canceling reservation {pk}: {e}")
            messages.add_message(request, messages.ERROR,
                                 _("An error occurred while cancelling your reservation.") + f" : {e}")

            return HttpResponseClientRedirect('/my_account/my_reservations/')

    @action(detail=True, methods=['POST'])
    def cancel_ticket(self, request, pk):
        ticket = get_object_or_404(Ticket, pk=pk, reservation__user_commande=request.user)
        try:
            # Ce que l'annulation a vraiment rendu, pour le mail, sur toutes les réservations
            # touchées (un billet de pass annule tout le pass).
            # / What was actually refunded, over every touched reservation (a pass too).
            reservations_concernees = reservations_concernees_par_l_annulation(ticket.reservation, ticket)
            montant_paye_avant_l_annulation = montant_paye_par_les_reservations(reservations_concernees)
            msg = ticket.reservation.cancel_and_refund_ticket(ticket)
            montant_rembourse_en_centimes = dec_to_int(
                montant_paye_avant_l_annulation - montant_paye_par_les_reservations(reservations_concernees)
            )
            messages.add_message(request, messages.SUCCESS,
                                 _("Your ticket has been cancelled.") + (f" {msg}" if msg else ""))
            # Trigger email notification to the user via Celery
            try:
                send_ticket_cancellation_user.delay(str(ticket.uuid), montant_rembourse_en_centimes)
            except Exception as ce:
                logger.error(f"Failed to queue cancellation email for ticket {ticket.uuid}: {ce}")

            return HttpResponseClientRedirect('/my_account/my_reservations/')
        except Exception as e:
            logger.error(f"Error canceling ticket {pk}: {e}")
            messages.add_message(request, messages.ERROR,
                                 _("An error occurred while cancelling your ticket.") + f" : {e}")

            return HttpResponseClientRedirect('/my_account/my_reservations/')

    @action(detail=False, methods=['GET'])
    def resend_activation_email(self, request):
        user = request.user
        email = request.user.email
        user = get_or_create_user(email, force_mail=True)
        messages.add_message(request, messages.SUCCESS,
                             _("Mail sent, please check spam too!"))
        return HttpResponseClientRedirect('/my_account/')

    @action(detail=False, methods=['GET'], permission_classes=[TenantAdminPermission])
    def admin_numero_de_la_carte(self, request):
        """
        Le numéro imprimé d'une carte, d'après l'uuid de son QR code. Texte brut.
        / A card's printed number, from its QR code uuid. Plain text.

        LOCALISATION : BaseBillet/views.py
        Appelée par : le bouton « Flasher » (Administration/templates/admin/widgets/
        card_number_qr_scan.html), sur la fiche d'une personne et dans l'adhésion admin.

        Le numéro imprimé n'est pas toujours le début de l'uuid : cela dépend du lot de
        cartes. On le lit dans la copie locale. Carte absente d'ici : 404, et le script
        garde le début de l'uuid. Fedow ne sait pas rendre un numéro d'après un uuid.
        / The printed number is not always the uuid's start. Unknown here: 404.
        """
        from QrcodeCashless.models import CarteCashless

        try:
            qrcode_uuid = uuid.UUID(request.GET.get("qrcode_uuid", ""))
        except ValueError:
            return HttpResponse(status=400)
        carte = CarteCashless.objects.filter(uuid=qrcode_uuid).first()
        if carte is None:
            return HttpResponse(status=404)
        return HttpResponse(carte.number, content_type="text/plain")

    @action(detail=True, methods=['POST'], permission_classes=[TenantAdminPermission])
    def admin_verifier_une_carte(self, request, pk):
        """
        Bouton « Vérifier la carte » de la fiche d'une personne : contrôle le numéro et
        demande une confirmation. Ne lie rien.
        / "Check the card" button: checks the number and asks to confirm. Links nothing.

        LOCALISATION : BaseBillet/views.py
        Appelée par : Administration/templates/admin/membership/wallet_info.html (hx-post).
        Rend : admin/membership/lier_carte_confirmation.html, dans #lier-carte-confirmation.

        Un refus répond 200 : htmx n'affiche pas le HTML d'une réponse 4xx.
        / A refusal answers 200: htmx does not swap 4xx responses.

        :param pk: uuid de la personne
        """
        from QrcodeCashless.services import CarteNonLiable, FedowInjoignable

        personne = get_object_or_404(HumanUser, pk=pk)
        gabarit = "admin/membership/lier_carte_confirmation.html"
        try:
            _fedow_api, carte_verifiee = self.verifier_la_carte_postee(request, personne)
        except (CarteNonLiable, FedowInjoignable) as refus:
            return render(request, gabarit, {"message_d_erreur": refus.message_pour_l_ecran})

        return render(request, gabarit, {
            "personne": personne,
            "numero": carte_verifiee["numero"],
            "lieu_d_origine": carte_verifiee["lieu_d_origine"],
        })

    @action(detail=True, methods=['POST'], permission_classes=[TenantAdminPermission])
    def admin_lier_une_carte(self, request, pk):
        """
        Bouton « Lier cette carte » : lie la carte à la personne de la fiche.
        / "Link this card" button: links the card to the person.

        LOCALISATION : BaseBillet/views.py
        Appelée par : Administration/templates/admin/membership/lier_carte_confirmation.html.
        Rend : la tirelire à jour, avec le résultat, à la place de #fiche-tirelire.

        Toutes les vérifications sont refaites : la carte a pu être liée ailleurs entre
        l'affichage de la confirmation et le clic.
        / All checks run again: the card may have been linked elsewhere meanwhile.

        :param pk: uuid de la personne
        """
        from QrcodeCashless.services import (
            CarteNonLiable,
            FedowInjoignable,
            lier_la_carte_par_numero,
        )

        personne = get_object_or_404(HumanUser, pk=pk)
        try:
            fedow_api, carte_verifiee = self.verifier_la_carte_postee(request, personne)
            avertissements = lier_la_carte_par_numero(
                fedow_api, personne, carte_verifiee["numero"],
                admin=request.user, ip=get_client_ip(request),
            )
        except (CarteNonLiable, FedowInjoignable) as refus:
            return self.rendre_la_tirelire_pour_l_admin(
                request, personne, message_d_erreur=refus.message_pour_l_ecran,
            )

        return self.rendre_la_tirelire_pour_l_admin(
            request, personne,
            message_de_reussite=_("La carte %(numero)s est liée à %(email)s.") % {
                "numero": carte_verifiee["numero"],
                "email": personne.email,
            },
            avertissements=avertissements,
        )

    def verifier_la_carte_postee(self, request, personne):
        """
        Lit le numéro posté, déclare le portefeuille de la personne chez Fedow, puis
        vérifie la carte.
        / Reads the posted number, declares the person's wallet, then checks the card.

        LOCALISATION : BaseBillet/views.py
        Appelée par : admin_verifier_une_carte et admin_lier_une_carte.

        :return: (FedowAPI, dict rendu par verifier_la_carte_a_lier)
        :raises CarteNonLiable: numéro absent, ou carte refusée
        :raises FedowInjoignable: Fedow ne répond pas
        """
        from QrcodeCashless.services import (
            CarteNonLiable,
            FedowInjoignable,
            verifier_la_carte_a_lier,
        )

        serializer = NumeroDeCarteSerializer(data=request.data)
        if not serializer.is_valid():
            raise CarteNonLiable(serializer.errors["numero_de_carte"][0])

        fedow_api = FedowAPI()
        try:
            fedow_api.wallet.get_or_create_wallet(personne)
        except Exception as erreur_de_fedow:
            logger.error(
                f"Lier une carte : portefeuille de {uuid_court(personne.pk)} non déclaré "
                f"chez Fedow : {erreur_de_fedow}"
            )
            raise FedowInjoignable(str(erreur_de_fedow))

        carte_verifiee = verifier_la_carte_a_lier(
            fedow_api, personne, serializer.validated_data["numero_de_carte"],
        )
        return fedow_api, carte_verifiee

    @action(detail=True, methods=['POST'], permission_classes=[TenantAdminPermission])
    def admin_lost_my_card(self, request, pk, *args, **kwargs):
        """
        Bouton « carte perdue » de la fiche d'un usager, dans l'admin.
        / "Lost card" button on a user's page, in the admin.

        LOCALISATION : BaseBillet/views.py
        Appelee par : Administration/templates/admin/membership/wallet_info.html (hx-post).
        POST obligatoire : un GET a effet de bord se declenche par un simple lien ou une image.
        / POST only: a GET with side effects fires from a plain link or image.

        DROITS : les memes que l'admin (TenantAdminPermission : admin du lieu ou superuser).
        DRF repond 403 avant d'entrer ici si l'appelant n'a pas ces droits.
        / Same rights as the admin; DRF answers 403 before reaching here otherwise.

        :param pk: « <uuid du porteur>:<numero de carte> »
        """
        # L'identifiant vient de l'URL : on le verifie avant de s'en servir.
        # / The identifier comes from the URL: check it before using it.
        uuid_du_porteur, separateur, numero_carte = pk.partition(':')
        try:
            uuid.UUID(uuid_du_porteur)
        except ValueError:
            return HttpResponse(status=400)
        if not separateur or not numero_carte:
            return HttpResponse(status=400)

        porteur = get_object_or_404(HumanUser, pk=uuid_du_porteur)

        issue_de_la_declaration = declarer_la_carte_perdue(
            porteur=porteur, numero_carte=numero_carte, declarant=request.user,
        )
        if issue_de_la_declaration == CARTE_DETACHEE:
            messages.add_message(request, messages.SUCCESS,
                                 _("La carte a été détachée du portefeuille de cette personne. "
                                   "Elle peut maintenant en lier une nouvelle."))
        elif issue_de_la_declaration == CARTE_DEJA_DETACHEE_CHEZ_FEDOW:
            messages.add_message(request, messages.INFO,
                                 _("Cette carte n'est pas, ou plus, liée à cette personne."))
        else:
            messages.add_message(request, messages.ERROR,
                                 _("Le détachement de la carte a échoué. Réessayez dans un instant."))
        return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

    @action(detail=True, methods=['POST'])
    def lost_my_card(self, request, pk):
        """
        Bouton « carte perdue » de l'espace de l'usager (/my_account/).
        / "Lost card" button in the user's own space.

        LOCALISATION : BaseBillet/views.py

        DROITS : l'usager connecte, avec un email valide, sur SA carte (le porteur est
        toujours request.user : on ne peut pas viser la carte de quelqu'un d'autre).
        / The logged-in user, with a valid email, on THEIR card only.

        POST obligatoire : un GET a effet de bord se declenche par un simple lien ou une
        image. Detacher la carte, puis faire ouvrir /qr/<carte vierge>/, donnerait sinon
        la nouvelle carte a l'attaquant. / POST only: a GET fires from a plain link.

        :param pk: numero imprime de la carte
        """
        if request.user.email_valid:
            issue_de_la_declaration = declarer_la_carte_perdue(
                porteur=request.user, numero_carte=pk, declarant=request.user,
            )
            if issue_de_la_declaration == CARTE_DETACHEE:
                messages.add_message(request, messages.SUCCESS,
                                     _("Your wallet has been detached from this card. You can scan a new one to link it again."))
            elif issue_de_la_declaration == CARTE_DEJA_DETACHEE_CHEZ_FEDOW:
                messages.add_message(request, messages.INFO,
                                     _("Cette carte n'est plus liée à votre compte."))
            else:
                messages.add_message(request, messages.ERROR,
                                     _("Error when detaching your card. Contact an administrator."))
            return HttpResponseClientRedirect('/my_account/')
        else:
            logger.warning(_("User email not active"))
            return HttpResponseClientRedirect('/my_account/')

    # POST obligatoire : cette action rembourse le portefeuille. En GET, une simple
    # image <img src=".../refund_online/"> posée sur la page d'un autre lieu (même site
    # *.tibillet.coop, cookies envoyés) la déclencherait. En POST, le jeton CSRF est
    # exigé (SessionAuthentication).
    # / POST required: a GET could be triggered by an <img> on another venue's page.
    @action(detail=False, methods=['POST'])
    def refund_online(self, request):
        user = request.user
        fedowAPI = FedowAPI()
        wallet = fedowAPI.wallet.cached_retrieve_by_signature(user).validated_data
        token_fed = [token for token in wallet.get('tokens') if token['asset']['is_stripe_primary'] == True]
        if len(token_fed) != 1:
            messages.add_message(request, messages.ERROR,
                                 _("You do not have a federated wallet. Maybe you loaded money directly at a register?"))
            return HttpResponseClientRedirect('/my_account/')

        value = token_fed[0]['value']
        if value < 1:
            messages.add_message(request, messages.ERROR,
                                 _("Your wallet is already empty."))
            return HttpResponseClientRedirect('/my_account/')

        status_code, result = fedowAPI.wallet.refund_fed_by_signature(user)
        if status_code == 202:
            # On clear le cache du wallet
            cache.delete(f"wallet_user_{user.wallet.uuid}")
            messages.add_message(request, messages.SUCCESS,
                                 _("A refund has been made to the provided account. Thank you!"))
            # Send confirmation email to the user via Celery
            amount_eur = dround(value)
            context = {
                'username': user.full_name() or user.email,
                'title': f"Remboursement de {amount_eur} € initié",
                'sub_title': "TiBillet",
                'main_text': f"La demande de remboursement de la somme {amount_eur} € a été envoyée à notre prestataire bancaire (Stripe).",
                'main_text_2': "Il apparaitra sur votre relevé sous 10 jours. Passé ce délai sans remboursement, veuillez nous contacter sur contact@tibillet.re, nous pourrons vérifier ensemble.",
                'table_info': {'Montant remboursé': f'{amount_eur} €'},
                'end_text': "À bientôt !",
                'signature': "Marvin, le robot TiBillet",
            }
            send_email_generique.delay(context=context, email=user.email)
            return HttpResponseClientRedirect('/my_account/')
        else:
            messages.add_message(request, messages.WARNING,
                                 _("Apologies, it seems you need to manually request a refund. You can go to one of the collective's register, or send ar email to: contact@tibillet.re ."))
            return HttpResponseClientRedirect('/my_account/')

    @staticmethod
    def get_place_cached_info(place_uuid):
        """
        Nom et logo du lieu qui porte cet identifiant Fedow.
        / Name and logo of the venue with this Fedow place uuid.

        LOCALISATION : BaseBillet/views.py

        Lit le cache partage par toute l'instance (rempli toutes les 4 h par
        seo.tasks.refresh_seo_cache). S'il manque, on le reconstruit ici : c'est
        lent (tous les lieux sont parcourus), mais cela n'arrive plus qu'une fois
        pour toute l'instance.
        / Reads the instance-wide cache (filled every 4 h). Rebuilt here if missing.

        :param place_uuid: UUID ou str (fedow_place_uuid du lieu)
        :return: dict {"organisation", "logo_url"} ou None
        """
        infos_des_lieux = lire_le_cache_des_lieux_fedow()
        if infos_des_lieux is None:
            infos_des_lieux = construire_le_cache_des_lieux_fedow()
        return infos_des_lieux.get(str(place_uuid))

    @action(detail=False, methods=['GET'])
    def tokens_table(self, request):
        config = Configuration.get_solo()

        tokens = get_distant_fedow_tokens(request, config)

        # On fait la liste des lieux fédérés pour les pastilles dans le tableau html
        context = {
            'config': config,
            'tokens': tokens,
        }

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/partials/token_table.html", skin_preview_de_la_requete(request))

        return render(request, template_path, context=context)

    @action(detail=False, methods=['GET'])
    def transactions_table(self, request):
        context = get_context(request)

        fedowAPI = FedowAPI()
        # On utilise ici .data plutot que validated_data pour executer les to_representation (celui du WalletSerializer)
        # et les serializer.methodtruc
        paginated_list_by_wallet_signature = fedowAPI.transaction.paginated_list_by_wallet_signature(
            request.user).validated_data

        transactions_de_la_page = paginated_list_by_wallet_signature.get('results') or []
        next_url = paginated_list_by_wallet_signature.get('next')
        previous_url = paginated_list_by_wallet_signature.get('previous')

        # Une fusion de wallet n'est pas un mouvement d'argent pour la personne :
        # c'est le solde de sa carte anonyme qui rejoint son compte. On ne l'affiche pas.
        # Le filtre passe apres la pagination de Fedow : une page qui contient une
        # fusion montre donc une ligne de moins.
        # / A wallet merge is not a money movement for the person: not shown.
        # Filtered after Fedow's pagination, so such a page shows one row less.
        transactions_a_afficher = []
        for transaction in transactions_de_la_page:
            transaction_est_une_fusion_de_wallet = (
                transaction.get('action') == TransactionSimpleValidator.FUSION
            )
            if transaction_est_une_fusion_de_wallet:
                continue
            transactions_a_afficher.append(transaction)

        context.update({
            'actions_choices': TransactionSimpleValidator.TYPE_ACTION,
            'transactions': transactions_a_afficher,
            'next_url': next_url,
            'previous_url': previous_url,
        })

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/partials/transaction_history.html", context["skin_preview"])

        return render(request, template_path, context=context)

    ### ONGLET ADHESION
    @action(detail=False, methods=['GET'])
    def membership(self, request: HttpRequest) -> HttpResponse:
        context = get_context(request)
        context['account_tab'] = 'memberships'  # l'onglet de la page admin
        user: TibilletUser = request.user

        # Classement par valid / not valid
        # On utilise des booléans pour que sur le template, on fasse for is_valid, membership_list in memberships_dict.items.
        # On peut alors conditionner simplement sur le if is_valid :)
        memberships_dict = {True: [], False: []}

        # On exclut le schema public : il ne contient pas les tables des TENANT_APPS
        # (BaseBillet_membership n'y existe pas). Si le Client public se retrouve dans
        # client_achat (cas du root/staff), l'iterer ferait planter toute la page
        # avec "relation BaseBillet_membership does not exist".
        # / Skip the public schema: it has no TENANT_APPS tables.
        for tenant in user.client_achat.exclude(schema_name='public'):
            with tenant_context(tenant):
                memberships = Membership.objects.filter(
                    last_contribution__isnull=False,
                    user=user,
                ).select_related('price', 'price__product').prefetch_related("option_generale").order_by('deadline')

                # Le nom du lieu est lu une seule fois par lieu, pas a chaque
                # adhesion. / Venue name read once per venue, not per membership.
                nom_du_lieu_d_origine = Configuration.get_solo().organisation

                for membership in memberships:
                    membership.origin = nom_du_lieu_d_origine

                    # Calcule ICI, dans le tenant_context : is_valid() peut appeler
                    # set_deadline(), qui fait un self.save(). Hors du with, cet
                    # UPDATE partirait sur le schema du lieu courant. Le gabarit lit
                    # `membership.est_valide`, jamais `membership.is_valid`.
                    # / Computed inside tenant_context: is_valid() may save().
                    membership.est_valide = membership.is_valid()

                    # Idem : get_iteration_end_date() lit le fuseau du lieu via
                    # Configuration.get_solo(). Au rendu, ce serait celui du lieu
                    # affiche. / Same: it reads the venue timezone via get_solo().
                    membership.date_fin_engagement = membership.get_iteration_end_date()

                    if membership.est_valide:
                        memberships_dict[True].append(membership)
                    else:
                        memberships_dict[False].append(membership)

        context['memberships_dict'] = memberships_dict

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/membership/memberships.html", context["skin_preview"])

        return render(request, template_path, context=context)

    @action(detail=False, methods=['GET'])
    def card(self, request: HttpRequest) -> HttpResponse:
        context = get_context(request)
        context['account_tab'] = 'card'

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/card.html", context["skin_preview"])

        return render(request, template_path, context=context)

    @action(detail=False, methods=['GET'])
    def profile(self, request: HttpRequest) -> HttpResponse:
        context = get_context(request)
        context['account_tab'] = 'profile'


        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/preferences.html", context["skin_preview"])

        return render(request, template_path, context=context)

    #### REFILL STRIPE PRIMARY ####

    @action(detail=False, methods=['GET'])
    def refill_wallet(self, request):
        user = request.user
        fedowAPI = FedowAPI()
        # C'est fedow qui génère la demande de paiement à Stripe.
        # Il ajoute dans les metadonnée les infos du wallet, et le signe.
        # Lors du retour du paiement, la signature est vérifiée pour être sur que la demande de paiement vient bien de Fedow.
        stripe_checkout_url = fedowAPI.wallet.get_federated_token_refill_checkout(user)
        if stripe_checkout_url:
            # Redirection du client vers le lien stripe demandé par Fedow
            return HttpResponseClientRedirect(stripe_checkout_url)
        else:
            messages.add_message(request, messages.ERROR, _("Not available. Contact an admin."))
            return HttpResponseClientRedirect('/my_account/')

    @action(detail=True, methods=['GET'])
    def return_refill_wallet(self, request, pk=None):
        # On demande confirmation à Fedow qui a du recevoir la validation en webhook POST
        # Fedow vérifie la signature du paiement dans les metada Stripe
        # C'est Fedow entré le metadata signé, c'est lui qui vérifie.
        user = request.user
        fedowAPI = FedowAPI()

        try:
            wallet = fedowAPI.wallet.retrieve_from_refill_checkout(user, pk)
            if wallet:
                messages.add_message(request, messages.SUCCESS, _("Refilled wallet"))
            else:
                messages.add_message(request, messages.ERROR, _("Payment verification error"))
        except Exception:
            messages.add_message(request, messages.ERROR, _("Payment verification error"))

        return redirect('/my_account/')


# Les types de monnaie qu'un paiement par QR code accepte.
# / The currency types a QR code payment accepts.
#
# Ce sont les libelles du formulaire du generateur, pas les categories Fedow.
# « EURO » couvre les deux monnaies adossees a l'euro que les vues de paiement
# savent traduire en moyen de paiement comptable : la monnaie federee du reseau
# (categorie FED) et les tokens locaux fiduciaires (categorie TLF).
#
# « CADEAU » et « TEMPS » figurent dans le formulaire mais y sont desactives :
# les vues ne sauraient pas quoi en faire, et le Fedow les debiterait sans
# qu'aucune vente ne puisse etre enregistree.
#
# / These are the generator form's labels, not Fedow categories. "EURO" covers
# the two euro-backed currencies the payment views can map to an accounting
# payment method. "CADEAU" and "TEMPS" appear in the form but are disabled.
TYPES_DE_MONNAIE_ENCAISSABLES_PAR_QRCODE = ['EURO', 'EUR']


class QrCodeScanPay(viewsets.ViewSet):
    """
    Paiement d'une demande (QR code) avec la monnaie de l'ancien Fedow.
    / Paying a request (QR code) with the old Fedow's currency.

    LOCALISATION : BaseBillet/views.py

    FLUX D'UN PAIEMENT (`valid_payment` par QR code, `process_with_nfc` par carte) :
    1. La demande (ligne CREATED, née à `generate_qrcode`) est réservée : CREATED →
       UNPAID. Une seule requête gagne : c'est l'anti-rejeu.
    2. Débit sur l'ancien Fedow (`to_place_from_qrcode`). Erreur → demande FAILED.
    3. Les autres appels réseau, AVANT la base : la catégorie de chaque monnaie débitée
       (`_moyens_des_monnaies_debitees`). Erreur → demande FAILED, aucune vente.
    4. Une seule transaction de base (`_ecrire_la_vente_payee`) : la demande est
       remplacée par une vente encaissée : un article au montant demandé, un règlement
       par transaction, et un article d'écart si Fedow a débité un autre montant.
       Erreur → demande FAILED (le débit est fait : on ne le rejoue jamais).
    5. Après la validation en base : les deux mails (lieu, payeur), avec l'argent
       réellement débité.
    / Reserve, debit, every other network call, one database transaction, then mails.
    """
    authentication_classes = [SessionAuthentication, ]

    @staticmethod
    def _moyens_des_monnaies_debitees(fedow_api, transactions):
        """
        Lit sur l'ancien Fedow la catégorie de chaque monnaie débitée, et la traduit en
        moyen de paiement. Un seul appel par monnaie, même si elle revient plusieurs
        fois dans les transactions.
        / Reads each debited currency's category on the old Fedow and maps it to a
        payment method. One call per currency.

        LOCALISATION : BaseBillet/views.py (QrCodeScanPay)

        Appel réseau : il se fait AVANT la transaction de base, jamais dedans.
        Seules deux catégories s'encaissent ici :
        - FED (monnaie fédérée, gérée par la coopérative) → STRIPE_FED ;
        - TLF (monnaie locale d'un lieu, fiduciaire) → LOCAL_EURO.
        Toute autre catégorie lève une exception : la vue ne sait pas l'encaisser.
        / Network call, BEFORE the database transaction. Only FED and TLF; anything
        else raises.

        APPELÉ PAR : process_with_nfc, valid_payment

        :param fedow_api: le client de l'ancien Fedow (`FedowAPI`)
        :param transactions: les transactions rendues par le débit
        :return: dict {uuid de la monnaie (texte): PaymentMethod}
        """
        moyens_par_monnaie = {}
        for transaction_fedow in transactions:
            uuid_texte_de_la_monnaie = str(transaction_fedow['asset'])
            monnaie_deja_lue = uuid_texte_de_la_monnaie in moyens_par_monnaie
            if monnaie_deja_lue:
                continue

            fiche_de_la_monnaie = fedow_api.asset.retrieve(uuid_texte_de_la_monnaie)
            categorie_de_la_monnaie = fiche_de_la_monnaie['category']
            if categorie_de_la_monnaie == 'FED':
                moyen_de_paiement = PaymentMethod.STRIPE_FED
            elif categorie_de_la_monnaie == 'TLF':
                moyen_de_paiement = PaymentMethod.LOCAL_EURO
            else:
                raise Exception(f"Unknown asset category : {categorie_de_la_monnaie}")
            moyens_par_monnaie[uuid_texte_de_la_monnaie] = moyen_de_paiement
        return moyens_par_monnaie

    @staticmethod
    def _ecrire_la_vente_payee(
            demande,
            transactions,
            moyens_par_monnaie,
            metadata,
            origine,
            client,
            carte,
    ):
        """
        Remplace la demande payée par une vente encaissée, en une seule transaction de
        base : tout est écrit, ou rien.
        / Replaces the paid request by a settled sale, in one database transaction.

        LOCALISATION : BaseBillet/views.py (QrCodeScanPay)

        FLUX (dans `atomic`) :
        1. La demande est supprimée.
        2. `ouvrir_vente` : une vente de nature VENTE, au nom du payeur, avec sa carte
           si elle est connue. Ni point de vente (le QR code naît sur une page web), ni
           opérateur.
        3. UN article (`ajouter_article`), quel que soit le nombre de monnaies
           débitées : `qty` 1, `amount` = le montant DEMANDÉ (celui de la demande), le
           tarif vendu de la demande, les métadonnées recopiées, et l'uuid de la
           demande : l'écran de l'encaisseur (`check_payment`) interroge cet uuid. La
           ligne ne porte ni moyen, ni monnaie, ni carte, ni portefeuille (Q-H2) : les
           règlements les portent.
        4. Un règlement par transaction de l'ancien Fedow (`ajouter_reglement`) :
           moyen, montant et monnaie copiés, la carte, et l'uuid de la transaction
           distante dans `reference_externe` (`fedow_transaction_uuid` est réservé aux
           transactions `fedow_core` locales). Pas de portefeuille : comme les
           règlements de l'ancien Fedow à la caisse.
        5. Fedow a débité un autre montant que la demande : la différence devient un
           article « Écart d'encaissement » (reçu en moins ou reçu en plus, D26). Le
           débit ne s'annule pas : l'article garde son prix, l'écart fait tenir les
           deux égalités.
        6. `encaisser_vente` EN DERNIER : il pose le verrou du lieu jusqu'au commit.
        Aucun appel réseau ici : ils sont tous faits avant.
        / Delete the request, open the sale, ONE item at the requested amount with the
        request uuid, one payment per remote transaction, a gap item if Fedow debited
        another amount, settle LAST. No network.

        APPELÉ PAR : process_with_nfc, valid_payment

        :param demande: la `LigneArticle` de la demande, réservée (UNPAID)
        :param transactions: les transactions rendues par le débit
        :param moyens_par_monnaie: sortie de `_moyens_des_monnaies_debitees`
        :param metadata: les métadonnées de la demande (dict), recopiées sur l'article
        :param origine: `SaleOrigin.QRCODE_MA` ou `SaleOrigin.NFC_MA`
        :param client: le payeur (`TibilletUser`)
        :param carte: la `CarteCashless` locale du tag lu, ou None
        :return: la vente encaissée
        """
        # Imports faits à l'appel, INDISPENSABLES : les tests du paiement QR
        # (tests/pytest/test_qrcode_ecrit_la_vente.py) remplacent `encaisser_vente` par
        # `mock.patch("BaseBillet.services_vente.encaisser_vente")`. Ce patch ne change
        # que le module `services_vente` : un import en tête de ce fichier garderait la
        # vraie fonction, et le test ne verrait plus son échec simulé.
        # / Imported at call time on purpose: the QR payment tests patch
        # `BaseBillet.services_vente.encaisser_vente`; a module-top import would keep the
        # real function.
        from BaseBillet.models_vente import Vente
        from BaseBillet.services_vente import (
            ajouter_article,
            ajouter_l_article_d_ecart_d_encaissement,
            ajouter_reglement,
            encaisser_vente,
            ouvrir_vente,
        )
        from laboutik.views import _taux_tva_de_la_ligne_de_caisse

        pricesold_de_la_demande = demande.pricesold
        produit_vendu = pricesold_de_la_demande.productsold.product
        uuid_de_la_demande = demande.uuid
        montant_demande = demande.amount
        # Les métadonnées vont dans un `JSONField` sous forme de DICTIONNAIRE (jamais
        # un texte JSON : l'avoir les recopie avec `dict.update`). L'aller-retour par
        # `DjangoJSONEncoder` rend les uuid et les dates des transactions en texte, que
        # le `JSONField` sait écrire.
        # / Metadata goes into a JSONField as a DICT (never JSON text: the credit note
        # copies it with dict.update). The DjangoJSONEncoder round trip turns the
        # transactions' uuids and dates into text.
        metadonnees_de_la_ligne = json.loads(json.dumps(metadata, cls=DjangoJSONEncoder))

        # Taux de TVA : celui du produit, sinon le taux par défaut du lieu. Aucun moyen
        # n'est passé : la ligne n'en porte pas, et le QR ne débite que de la monnaie
        # fédérée (SF) ou locale (LE), jamais de jetons ni de points.
        # / VAT rate: the product's, otherwise the venue default; no method on the line.
        taux_tva_de_l_article = _taux_tva_de_la_ligne_de_caisse(produit_vendu, None)

        with db_transaction.atomic():
            demande.delete()

            vente = ouvrir_vente(
                origine=origine,
                nature=Vente.Nature.VENTE,
                client=client,
                carte=carte,
            )

            ajouter_article(
                vente,
                pricesold=pricesold_de_la_demande,
                quantite=Decimal("1"),
                prix_unitaire=montant_demande,
                taux_tva=taux_tva_de_l_article,
                uuid=uuid_de_la_demande,
                status=LigneArticle.VALID,
                metadata=metadonnees_de_la_ligne,
            )

            argent_debite = 0
            for transaction_fedow in transactions:
                moyen_de_paiement = moyens_par_monnaie[str(transaction_fedow['asset'])]
                montant_debite_dans_cette_monnaie = transaction_fedow['amount']
                argent_debite += montant_debite_dans_cette_monnaie

                ajouter_reglement(
                    vente,
                    moyen=moyen_de_paiement,
                    montant=montant_debite_dans_cette_monnaie,
                    asset=transaction_fedow['asset'],
                    carte=carte,
                    reference_externe=str(transaction_fedow['uuid']),
                )

            # Écart = argent débité − montant demandé : négatif (reçu en moins) ou
            # positif (reçu en plus). Rien si Fedow a débité exactement la demande.
            # / Gap = money debited − requested amount; nothing when equal.
            ecart_en_centimes = argent_debite - montant_demande
            ajouter_l_article_d_ecart_d_encaissement(vente, ecart_en_centimes)

            vente_encaissee = encaisser_vente(vente)

        return vente_encaissee

    @action(detail=True, methods=['GET'], permission_classes=[CanInitiatePaymentPermission, ])
    def check_payment(self, request: HttpRequest, pk=None):
        user = request.user

        la_uuid = uuid.UUID(pk)
        is_valid = False
        try:
            is_valid = LigneArticle.objects.filter(uuid=la_uuid, status=LigneArticle.VALID).exists()
        except Exception:
            pass

        context = {
            "is_valid": is_valid,
            "ligne_article_uuid_hex": la_uuid.hex,
        }
        return render(request, "fonctionnel/qrcode_scan_pay/fragments/check_payment.html", context=context)

    @action(detail=False, methods=['GET'], permission_classes=[CanInitiatePaymentPermission, ])
    def get_generator(self, request: HttpRequest):

        user = request.user
        # GET de la route /qrcodegenerator
        # On livre le template qui permet de générer un qrcode
        template_context = get_context(request)
        return render(request, "fonctionnel/qrcode_scan_pay/generator.html", context=template_context)

    @action(detail=False, methods=['POST'], permission_classes=[CanInitiatePaymentPermission, ])
    def generate_qrcode(self, request: HttpRequest):
        # POST de la route /qrcodegenerator qui génère le qrcode
        data = request.POST
        logger.info(f"QRCODEGENERATOR POST : {data}")
        user = request.user

        # Get the form data
        montant_saisi = data.get('amount')
        asset_type = data.get('asset_type', 'EUR')

        # Seules les monnaies adossees a l'euro sont encaissables par QR code :
        # la monnaie federee du reseau et les tokens locaux fiduciaires. Les
        # deux vues de paiement ne savent traduire que ces categories-la en
        # moyen de paiement comptable ; toute autre monnaie serait debitee par
        # le Fedow sans qu'aucune vente ne puisse etre enregistree en face.
        #
        # Le formulaire ne propose deja que « EURO » (les autres options sont
        # desactivees), mais un POST se falsifie : la garde est donc ici.
        #
        # / Only euro-backed currencies can be collected by QR code. The two
        # payment views can translate no other category into an accounting
        # payment method: any other currency would be debited by the Fedow with
        # no sale recorded against it. The form already offers only EURO, but a
        # POST can be forged, so the guard lives here.
        if asset_type not in TYPES_DE_MONNAIE_ENCAISSABLES_PAR_QRCODE:
            messages.add_message(
                request, messages.ERROR,
                _("Seuls les paiements en euros sont acceptes par QR code."),
            )
            return redirect('qrcodescanpay-get-generator')

        # La conversion vient APRES la verification : `Decimal(None)` leve une
        # `TypeError`, et `Decimal("abc")` une `InvalidOperation`. Convertir
        # d'abord ferait repondre 500 a une simple saisie vide.
        # / The conversion comes AFTER the check: Decimal(None) raises TypeError
        # and Decimal("abc") raises InvalidOperation. Converting first would
        # answer 500 to a plain empty input.
        if not montant_saisi or not asset_type:
            messages.add_message(request, messages.ERROR, _("Amount and asset type are required"))
            return redirect('qrcodescanpay-get-generator')

        try:
            amount = int(dround(Decimal(montant_saisi)) * 100)
        except (TypeError, ValueError, InvalidOperation):
            messages.add_message(request, messages.ERROR, _("Amount and asset type are required"))
            return redirect('qrcodescanpay-get-generator')

        if not amount:
            messages.add_message(request, messages.ERROR, _("Amount and asset type are required"))
            return redirect('qrcodescanpay-get-generator')

        # `get_or_create` convient au produit : la contrainte
        # `unique_product_non_archive_par_categorie_et_nom` empeche un doublon, et
        # `get_or_create` rattrape l'`IntegrityError` d'une creation concurrente.
        # / get_or_create fits the product: a unique constraint prevents duplicates.
        product = Product.objects.get_or_create(name=_('Sale via QR code link'), categorie_article=Product.QRCODE_MA)[0]
        product_sold = obtenir_ou_creer_produit_vendu(produit=product, evenement=None)

        # Le tarif et le tarif vendu sont lus avec `filter().order_by("uuid").first()`,
        # JAMAIS avec `get_or_create`. Ces deux tables n'ont pas de contrainte
        # d'unicite. Deux POST qui arrivent en meme temps (double appui sur un
        # telephone lent) creent chacun leur ligne. Avec `get_or_create`, le `get()`
        # suivant trouve alors deux lignes et leve `MultipleObjectsReturned` : ce
        # montant ne peut plus jamais etre encaisse dans ce lieu. Avec `.first()`,
        # un doublon est sans effet : on prend toujours le meme, celui qui a le
        # plus petit uuid.
        # / Price and PriceSold: filter().order_by("uuid").first(), NEVER
        # get_or_create. No unique constraint, so concurrent POSTs can create
        # duplicates, and get_or_create would then raise MultipleObjectsReturned.
        price =Price.objects.filter(
            name=f"{dround(amount)}€",
            product=product,
            prix=dround(amount),
        ).order_by("uuid").first()
        if price is None:
            price = Price.objects.create(
                name=f"{dround(amount)}€",
                product=product,
                prix=dround(amount),
            )

        price_sold = PriceSold.objects.filter(
            productsold=product_sold,
            price=price,
            prix=dround(amount),
        ).order_by("uuid").first()
        if price_sold is None:
            price_sold = PriceSold.objects.create(
                productsold=product_sold,
                price=price,
                prix=dround(amount),
            )

        # Create LigneArticle with metadata containing admin email
        ligne_article = LigneArticle.objects.create(
            pricesold=price_sold,
            qty=1,
            amount=amount,
            payment_method=PaymentMethod.QRCODE_MA,
            status=LigneArticle.CREATED,
            metadata=json.dumps({"admin": str(request.user.email)}),
            sale_origin=SaleOrigin.QRCODE_MA,
        )

        # Use the UUID directly in the QR code
        qr_data = ligne_article.uuid.hex

        # Generate QR code
        base_url = connection.tenant.get_primary_domain().domain
        qr_code_content = f"https://{base_url}/qrcodescanpay/{qr_data}/process_qrcode"

        # Prepare context for template
        template_context = get_context(request)
        template_context['qrcode_generated'] = True
        template_context['amount'] = amount
        template_context['asset_type'] = asset_type
        template_context['qrcode_content'] = qr_code_content
        template_context['ligne_article_uuid_hex'] = qr_data

        return render(request, "fonctionnel/qrcode_scan_pay/generator.html", context=template_context)

    @action(detail=False, methods=['GET'], permission_classes=[permissions.IsAuthenticated, ])
    def get_scanner(self, request: HttpRequest):
        if request.method == 'GET':  # On demande le scanner
            user = request.user
            if not user.email_valid:
                messages.add_message(request, messages.ERROR, _("Please validate your email address."))
                return redirect('/my_account/')

            # GET de la route /qrcodescanpay
            # On livre le template qui lance la caméra pour scanner un qrcode
            template_context = get_context(request)
            return render(request, "fonctionnel/qrcode_scan_pay/scanner.html", context=template_context)

        # if request.method == 'POST' : # C'est le résultat du scanner
        #     import ipdb; ipdb.set_trace()

    @action(methods=['POST'], detail=False, permission_classes=[CanInitiatePaymentPermission, ])
    def process_with_nfc(self, request):
        nfc_validator = QrCodeScanPayNfcValidator(data=request.data, context={'request': request})
        if not nfc_validator.is_valid():
            # Ligne d'evenement : une ligne par refus, cherchable dans la supervision avec
            # str_match(message, 'evenement=paiement_nfc'). Le validateur s'arrete a la
            # premiere erreur : la carte, le wallet ou le solde peuvent manquer.
            # / Event line: one per refusal, searchable in the monitoring. The validator
            #   stops at the first error: card, wallet or balance may be missing.
            erreurs_du_validateur = nfc_validator.errors
            if 'tagSerial' in erreurs_du_validateur:
                raison_du_refus = 'carte'
            elif 'ligne_article_uuid_hex' in erreurs_du_validateur:
                raison_du_refus = 'paiement_introuvable'
            else:
                raison_du_refus = 'solde_insuffisant'

            tag_lu = getattr(nfc_validator, 'tag_id', None) or str(request.data.get('tagSerial', '')).replace(':', '')
            wallet_lu = getattr(nfc_validator, 'wallet', None)
            user_du_wallet_lu = wallet_lu.user if wallet_lu else None
            ligne_lue = getattr(nfc_validator, 'ligne_article', None)
            montant_demande = ligne_lue.amount if ligne_lue else 'inconnu'
            solde_lu = getattr(nfc_validator, 'user_balance', 'inconnu')
            logger.info(
                f"evenement=paiement_nfc resultat=refuse raison={raison_du_refus} "
                f"carte={carte_courte(tag_lu)} user={uuid_court(user_du_wallet_lu.pk if user_du_wallet_lu else None)} "
                f"wallet={uuid_court(wallet_lu.uuid if wallet_lu else None)} "
                f"montant_centimes={montant_demande} solde_centimes={solde_lu} "
                f"lecteur={uuid_court(request.user.pk)} erreurs={dict(erreurs_du_validateur)}"
            )
            return Response(nfc_validator.errors, status=status.HTTP_400_BAD_REQUEST)

        # Si c'est valid, alors tout est passé, même la vérification du solde du portefeuille.
        ligne_article: LigneArticle = nfc_validator.ligne_article
        tag_id = nfc_validator.tag_id
        wallet = nfc_validator.wallet

        # Le validateur a lu la ligne en CREATED, mais sans rien bloquer : deux
        # lectures de carte simultanees passent toutes les deux. On reserve la
        # ligne (CREATED -> UNPAID, une seule requete gagne) avant de debiter.
        # La demande se reconnait a son origine QR code (`sale_origin`).
        # / The validator read the line as CREATED without locking it: two
        #   simultaneous card reads both pass. Reserve it before debiting.
        nombre_de_lignes_reservees = LigneArticle.objects.filter(
            uuid=ligne_article.uuid,
            status=LigneArticle.CREATED,
            sale_origin=SaleOrigin.QRCODE_MA,
        ).update(status=LigneArticle.UNPAID)
        if nombre_de_lignes_reservees == 0:
            logger.info(
                f"evenement=paiement_nfc resultat=refuse raison=deja_traite "
                f"carte={carte_courte(tag_id)} user={uuid_court(wallet.user.pk)} "
                f"ligne={uuid_court(ligne_article.uuid)} lecteur={uuid_court(request.user.pk)}"
            )
            return Response(
                {'detail': _("This payment has already been processed")},
                status=status.HTTP_409_CONFLICT,
            )

        # Attache les infos NFC et la carte sur la ligne article
        # metadata peut être déjà un dict (JSONField) ou une chaîne JSON
        if isinstance(ligne_article.metadata, dict):
            metadata = ligne_article.metadata
        else:
            metadata = json.loads(ligne_article.metadata) if ligne_article.metadata else {}

        # La carte locale du tag lu, si le lieu la connait. Son numero imprime va dans
        # les metadata : il permet de retrouver la carte a l'oeil.
        # / The local card, if known. Its printed number goes into the metadata.
        from QrcodeCashless.models import CarteCashless
        carte_du_tag_lu = CarteCashless.objects.filter(tag_id=tag_id).first()
        numero_imprime_de_la_carte = carte_du_tag_lu.number if carte_du_tag_lu else None

        metadata['nfc'] = {
            'tag_id': tag_id,
            'numero_imprime': numero_imprime_de_la_carte,
            'read_at': timezone.now().isoformat(),
            'reader': request.user.email,
            'user': wallet.user.email,
        }
        ligne_article.metadata = json.dumps(metadata, cls=DjangoJSONEncoder) if not isinstance(metadata,
                                                                                               dict) else metadata
        ligne_article.save(update_fields=['metadata'])

        # lancement de la transaction via Fedow api
        fedowAPI = nfc_validator.fedowAPI
        try:
            transactions = fedowAPI.transaction.to_place_from_qrcode(
                metadata=metadata,
                amount=ligne_article.amount,
                asset_type="EURO",
                user=wallet.user,
            )
        except Exception as erreur_fedow:
            # On ne sait pas si Fedow a debite : la ligne passe en echec et n'est
            # plus jamais payable. Le lieu verifie dans Fedow.
            # / We do not know whether Fedow debited: the line fails for good.
            logger.error(
                f"evenement=paiement_nfc resultat=echec raison=debit_incertain carte={carte_courte(tag_id)} "
                f"Paiement NFC : debit Fedow incertain, ligne {ligne_article.uuid} en echec "
                f"(montant {ligne_article.amount}, payeur {uuid_court(wallet.user.pk)}) : {erreur_fedow}"
            )
            LigneArticle.objects.filter(uuid=ligne_article.uuid).update(status=LigneArticle.FAILED)
            return Response(
                {'detail': _(
                    "Le paiement n'a pas pu être confirmé. Demandez au lieu de vérifier votre portefeuille avant de réessayer."
                )},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Le debit est fait. Tous les autres appels reseau passent AVANT la base :
        # la categorie de chaque monnaie debitee. En cas d'erreur (reseau, categorie
        # inconnue), la ligne passe en echec, aucune vente n'est ecrite, et le
        # caissier lit le meme message que pour un debit incertain.
        # / The debit is done. Every other network call happens BEFORE the database.
        #   On error: the line fails, no sale, same message as an uncertain debit.
        try:
            assert transactions is not None
            assert type(transactions) is list
            moyens_par_monnaie = self._moyens_des_monnaies_debitees(fedowAPI, transactions)
        except Exception as erreur_apres_le_debit:
            logger.error(
                f"evenement=paiement_nfc resultat=echec raison=monnaies_illisibles carte={carte_courte(tag_id)} "
                f"Paiement NFC : debit fait, monnaies illisibles, ligne {ligne_article.uuid} "
                f"en echec (montant {ligne_article.amount}, payeur {uuid_court(wallet.user.pk)}, "
                f"transactions {transactions}) : {erreur_apres_le_debit}"
            )
            LigneArticle.objects.filter(uuid=ligne_article.uuid).update(status=LigneArticle.FAILED)
            return Response(
                {'detail': _(
                    "Le paiement n'a pas pu être confirmé. Demandez au lieu de vérifier votre portefeuille avant de réessayer."
                )},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        ex_ligne_article_uuid = ligne_article.uuid
        try:
            metadata['transactions'] = transactions

            # L'argent réellement débité, toutes monnaies : les mails et la réponse
            # l'annoncent. La vente garde le montant demandé, et une différence devient
            # un article d'écart (`_ecrire_la_vente_payee`).
            # / The money really debited: announced by the mails and the response.
            total_amount = 0
            for transaction_fedow in transactions:
                total_amount += transaction_fedow['amount']
            if total_amount != ligne_article.amount:
                # Fedow repartit le montant entier sur les monnaies. Une somme
                # differente signale un debit partiel (ou en trop) : on le trace.
                # / Fedow allocates the full amount; a different sum means a partial debit.
                logger.error(
                    f"Paiement QR/NFC : argent debite {total_amount} "
                    f"!= montant demande {ligne_article.amount} (ligne {ex_ligne_article_uuid})"
                )

            self._ecrire_la_vente_payee(
                demande=ligne_article,
                transactions=transactions,
                moyens_par_monnaie=moyens_par_monnaie,
                metadata=metadata,
                origine=SaleOrigin.NFC_MA,
                client=wallet.user,
                carte=carte_du_tag_lu,
            )

        except Exception as e:
            # Le debit est fait mais l'enregistrement de la vente a echoue (rien
            # n'est ecrit : une seule transaction de base). La ligne passe en echec :
            # le debit ne se rejoue jamais, le lieu verifie a la main.
            # / The debit went through but recording the sale failed (nothing is
            #   written). The line fails: the debit is never replayed.
            logger.error(
                f"evenement=paiement_nfc resultat=echec raison=vente_non_ecrite carte={carte_courte(tag_id)} "
                f"Error validating payment: {str(e)} (ligne {ex_ligne_article_uuid}, "
                f"payeur {uuid_court(wallet.user.pk)}, transactions {transactions})"
            )
            LigneArticle.objects.filter(uuid=ex_ligne_article_uuid).update(status=LigneArticle.FAILED)
            return Response(
                {'detail': _("Error validating payment")},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Les mails partent APRES la validation en base : jamais un mail pour une
        # vente qui n'existe pas.
        # / Mails are sent AFTER the commit: never a mail for a sale that does not exist.
        nom_du_lieu = connection.tenant.name
        email_du_lecteur = request.user.email
        email_du_payeur = wallet.user.email

        def envoyer_les_mails_de_confirmation():
            try:
                send_payment_success_admin.delay(total_amount, timezone.now(), nom_du_lieu, email_du_lecteur)
                send_payment_success_user.delay(email_du_payeur, total_amount, timezone.now(), nom_du_lieu)
            except Exception as e_mail:
                logger.error(f"Error sending payment confirmation emails: {e_mail}")

        db_transaction.on_commit(envoyer_les_mails_de_confirmation)

        # Ligne d'evenement du paiement accepte : meme cles que les refus, pour
        # comparer dans la supervision. / Accepted payment event line, same keys.
        solde_apres_paiement = nfc_validator.user_balance - total_amount
        logger.info(
            f"evenement=paiement_nfc resultat=accepte "
            f"carte={carte_courte(tag_id)} user={uuid_court(wallet.user.pk)} wallet={uuid_court(wallet.uuid)} "
            f"ligne={uuid_court(ex_ligne_article_uuid)} montant_centimes={ligne_article.amount} "
            f"debite_centimes={total_amount} solde_apres_centimes={solde_apres_paiement} "
            f"lecteur={uuid_court(request.user.pk)}"
        )

        # C'est un retour vers une swal alert -> on fait pas de HTML pour une fois
        return Response({
            'status': 'Paiement OK',
            'user_email': wallet.user.email,
            'amount_paid': dround(total_amount),
            'balance': dround(nfc_validator.user_balance - total_amount),
        }, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['GET'], permission_classes=[
        permissions.AllowAny, ])  # on permet a tout le monde de scanner un qrcode, mais si tu n'es pas loggué, on te redirige
    def process_qrcode(self, request: HttpRequest, pk):
        user = request.user
        if not user.is_authenticated:
            # On redirige vers la page de login full page avec un next vers ici
            signed_next_url = signing.dumps(request.get_full_path())
            logger.info(f"process_qrcode no auth, need redirect. signed_next_url : {signed_next_url}")
            return redirect(f'/login/login_fullpage?next={signed_next_url}')

        if not user.email_valid:
            messages.add_message(request, messages.ERROR, _("Please validate your email address."))
            return redirect('/my_account/')

        ligne_article_uuid_hex = pk
        template_context = get_context(request)

        if not ligne_article_uuid_hex:
            messages.add_message(request, messages.ERROR, _("No QR code content received"))
            return render(request, "fonctionnel/qrcode_scan_pay/scanner.html", context=template_context)

        # Process the QR code content
        try:
            from uuid import UUID
            ligne_article_uuid = UUID(ligne_article_uuid_hex)
            ligne_article = LigneArticle.objects.get(uuid=ligne_article_uuid)
            logger.info(f"Found LigneArticle: {ligne_article}")

            # Get payment information from LigneArticle
            amount = ligne_article.amount
            asset_type = "EURO"  # Default to EURO

            # Set the payment details in the template context
            tenant = connection.tenant
            template_context['payment_location'] = tenant.name
            template_context['amount'] = amount
            template_context['asset_type'] = asset_type
            template_context['ligne_article_uuid_hex'] = ligne_article_uuid_hex

            # Seule une ligne en attente (CREATED) se paie : en cours de paiement,
            # payee ou en echec, on s'arrete AVANT d'ecrire quoi que ce soit.
            # / Only a pending line can be paid; stop BEFORE writing anything.
            if ligne_article.status != LigneArticle.CREATED:
                template_context['error_message'] = _("This payment has already been processed")
                return render(request, "fonctionnel/qrcode_scan_pay/payment_error.html", context=template_context)

            # Update metadata with user email and uuid hex for Fedow.
            # update_fields : on n'ecrit que les metadonnees, jamais le statut.
            # / update_fields: only the metadata is written, never the status.
            metadata = json.loads(ligne_article.metadata) if ligne_article.metadata else {}
            metadata["scanner_email"] = user.email
            metadata["ligne_article_uuid_hex"] = ligne_article_uuid_hex
            ligne_article.metadata = json.dumps(metadata, cls=DjangoJSONEncoder)
            ligne_article.save(update_fields=['metadata'])

            logger.info(f"Processed LigneArticle: {ligne_article_uuid}")

        except LigneArticle.DoesNotExist:
            logger.error(f"No LigneArticle found with UUID: {ligne_article_uuid_hex}")
            template_context['error_message'] = _("Invalid QR code: payment not found")
            return render(request, "fonctionnel/qrcode_scan_pay/payment_error.html", context=template_context)

        except Exception as e:
            logger.error(f"Error processing QR code: {str(e)}")
            messages.add_message(request, messages.ERROR, _("Invalid QR code format"))
            return render(request, "fonctionnel/qrcode_scan_pay/scanner.html")

        # Check the wallet on fedow
        user = request.user
        from fedow_connect.fedow_api import FedowAPI
        fedow_api = FedowAPI()
        fedow_api.wallet.get_or_create_wallet(user)
        user_balance = fedow_api.wallet.get_total_fiducial_and_all_federated_token(user)
        template_context['user_balance'] = user_balance
        template_context['insufficient_funds'] = amount > user_balance

        # Render the payment validation template
        return render(request, "fonctionnel/qrcode_scan_pay/payment_validation.html", context=template_context)

    @action(detail=False, methods=['POST'], permission_classes=[permissions.IsAuthenticated, ])
    def valid_payment(self, request: HttpRequest):
        user = request.user
        if not user.email_valid:
            messages.add_message(request, messages.ERROR, _("Please validate your email address."))
            return redirect('/my_account/')

        # Process the payment validation
        data = request.POST

        template_context = get_context(request)

        ligne_article_uuid_hex = data.get('ligne_article_uuid_hex')
        try:
            from uuid import UUID
            ligne_article_uuid = UUID(ligne_article_uuid_hex)
            ligne_article = LigneArticle.objects.get(uuid=ligne_article_uuid)
            logger.info(f"Found LigneArticle: {ligne_article}")

        except LigneArticle.DoesNotExist:
            logger.error(f"No LigneArticle found with UUID: {ligne_article_uuid_hex}")
            template_context['error_message'] = _("Invalid QR code: payment not found")
            return render(request, "fonctionnel/qrcode_scan_pay/payment_error.html", context=template_context)

        except Exception as e:
            logger.error(f"Error processing QR code: {str(e)}")
            messages.add_message(request, messages.ERROR, _("Invalid QR code format"))
            return render(request, "fonctionnel/qrcode_scan_pay/scanner.html")

        if not ligne_article_uuid_hex:
            messages.add_message(request, messages.ERROR, _("Missing QR code content"))
            return redirect('qrcodescanpay-list')

        # Get payment information from LigneArticle
        amount = ligne_article.amount
        asset_type = "EURO"  # Default to EURO

        # Les métadonnées de la ligne : un texte JSON pour une demande en attente, un
        # dictionnaire pour une ligne déjà payée (un rejeu, refusé plus bas par la
        # réservation). Les deux formes se lisent.
        # / The line's metadata: JSON text for a pending request, a dict for an already
        #   paid line (a replay, refused below by the reservation). Both are read.
        if isinstance(ligne_article.metadata, dict):
            metadata = dict(ligne_article.metadata)
        else:
            metadata = json.loads(ligne_article.metadata) if ligne_article.metadata else {}
        # Check the wallet on fedow
        user = request.user
        from fedow_connect.fedow_api import FedowAPI
        fedow_api = FedowAPI()
        wallet, created = fedow_api.wallet.get_or_create_wallet(user)
        user_balance = fedow_api.wallet.get_total_fiducial_and_all_federated_token(user)

        if user_balance < amount:
            # Ligne d'evenement, cherchable avec str_match(message, 'evenement=paiement_qr').
            # / Event line, searchable in the monitoring.
            logger.info(
                f"evenement=paiement_qr resultat=refuse raison=solde_insuffisant "
                f"user={uuid_court(user.pk)} wallet={uuid_court(wallet.uuid)} ligne={uuid_court(ligne_article.uuid)} "
                f"montant_centimes={amount} solde_centimes={user_balance}"
            )
            # Insufficient funds scenario
            # Set the payment details in the template context
            tenant = connection.tenant
            template_context['payment_location'] = tenant.name
            template_context['amout'] = amount
            template_context['user_balance'] = user_balance  # Example balance
            return render(request, "fonctionnel/qrcode_scan_pay/insufficient_funds.html", context=template_context)

        # On reserve la ligne AVANT de debiter : une seule requete passe de
        # CREATED a UNPAID (« paiement en cours »). Fedow debite a chaque appel :
        # un second ecran de validation ou un rejeu trouve 0 ligne a reserver
        # et s'arrete sans appeler Fedow. Le filtre sur l'origine QR code
        # (`sale_origin`) refuse tout uuid qui n'est pas une demande de paiement QR.
        # / Reserve the line BEFORE debiting: only one request moves it from
        #   CREATED to UNPAID. Fedow debits on every call: a replay finds
        #   nothing to reserve and stops. Only QR payment requests qualify.
        nombre_de_lignes_reservees = LigneArticle.objects.filter(
            uuid=ligne_article.uuid,
            status=LigneArticle.CREATED,
            sale_origin=SaleOrigin.QRCODE_MA,
        ).update(status=LigneArticle.UNPAID)
        if nombre_de_lignes_reservees == 0:
            logger.info(
                f"evenement=paiement_qr resultat=refuse raison=deja_traite "
                f"user={uuid_court(user.pk)} ligne={uuid_court(ligne_article.uuid)}"
            )
            template_context['error_message'] = _("This payment has already been processed")
            return render(request, "fonctionnel/qrcode_scan_pay/payment_error.html", context=template_context)

        # lancement de la transaction via Fedow api
        try:
            transactions = fedow_api.transaction.to_place_from_qrcode(
                metadata=metadata,
                amount=amount,
                asset_type=asset_type,
                user=user,
            )
        except Exception as erreur_fedow:
            # On ne sait pas si Fedow a debite (reseau, delai, refus) : la ligne
            # passe en echec et n'est plus jamais payable. Le lieu verifie dans
            # Fedow et genere un nouveau QR code si besoin.
            # / We do not know whether Fedow debited: the line fails for good.
            #   The venue checks Fedow and generates a new QR code if needed.
            logger.error(
                f"evenement=paiement_qr resultat=echec raison=debit_incertain "
                f"Paiement QR : debit Fedow incertain, ligne {ligne_article.uuid} en echec "
                f"(montant {amount}, payeur {uuid_court(user.pk)}) : {erreur_fedow}"
            )
            LigneArticle.objects.filter(uuid=ligne_article.uuid).update(status=LigneArticle.FAILED)
            template_context['error_message'] = _(
                "Le paiement n'a pas pu être confirmé. Demandez au lieu de vérifier votre portefeuille avant de réessayer."
            )
            return render(request, "fonctionnel/qrcode_scan_pay/payment_error.html", context=template_context)

        # Le debit est fait. Tous les autres appels reseau passent AVANT la base :
        # la categorie de chaque monnaie debitee. En cas d'erreur (reseau, categorie
        # inconnue), la ligne passe en echec, aucune vente n'est ecrite, et
        # l'adherent lit le meme message que pour un debit incertain.
        # / The debit is done. Every other network call happens BEFORE the database.
        #   On error: the line fails, no sale, same message as an uncertain debit.
        try:
            assert transactions is not None
            assert type(transactions) is list
            moyens_par_monnaie = self._moyens_des_monnaies_debitees(fedow_api, transactions)
        except Exception as erreur_apres_le_debit:
            logger.error(
                f"evenement=paiement_qr resultat=echec raison=monnaies_illisibles "
                f"Paiement QR : debit fait, monnaies illisibles, ligne {ligne_article.uuid} "
                f"en echec (montant {amount}, payeur {uuid_court(user.pk)}, "
                f"transactions {transactions}) : {erreur_apres_le_debit}"
            )
            LigneArticle.objects.filter(uuid=ligne_article.uuid).update(status=LigneArticle.FAILED)
            template_context['error_message'] = _(
                "Le paiement n'a pas pu être confirmé. Demandez au lieu de vérifier votre portefeuille avant de réessayer."
            )
            return render(request, "fonctionnel/qrcode_scan_pay/payment_error.html", context=template_context)

        ex_ligne_article_uuid = ligne_article.uuid
        try:
            metadata['transactions'] = transactions

            # L'argent réellement débité, toutes monnaies : les mails et le solde
            # affiché l'utilisent. La vente garde le montant demandé, et une
            # différence devient un article d'écart (`_ecrire_la_vente_payee`).
            # / The money really debited: used by the mails and the shown balance.
            total_amount = 0
            for transaction_fedow in transactions:
                total_amount += transaction_fedow['amount']
            if total_amount != ligne_article.amount:
                # Fedow repartit le montant entier sur les monnaies. Une somme
                # differente signale un debit partiel (ou en trop) : on le trace.
                # / Fedow allocates the full amount; a different sum means a partial debit.
                logger.error(
                    f"Paiement QR/NFC : argent debite {total_amount} "
                    f"!= montant demande {ligne_article.amount} (ligne {ex_ligne_article_uuid})"
                )

            # Pas de carte ici : l'adherent paie depuis son telephone.
            # / No card here: the member pays from their phone.
            self._ecrire_la_vente_payee(
                demande=ligne_article,
                transactions=transactions,
                moyens_par_monnaie=moyens_par_monnaie,
                metadata=metadata,
                origine=SaleOrigin.QRCODE_MA,
                client=user,
                carte=None,
            )

        except Exception as e:
            # Le debit est fait mais l'enregistrement de la vente a echoue (rien
            # n'est ecrit : une seule transaction de base). La ligne passe en echec :
            # le debit ne se rejoue jamais, le lieu verifie a la main.
            # / The debit went through but recording the sale failed (nothing is
            #   written). The line fails: the debit is never replayed.
            logger.error(
                f"evenement=paiement_qr resultat=echec raison=vente_non_ecrite "
                f"Error validating payment: {str(e)} (ligne {ex_ligne_article_uuid}, "
                f"payeur {uuid_court(user.pk)}, transactions {transactions})"
            )
            LigneArticle.objects.filter(uuid=ex_ligne_article_uuid).update(status=LigneArticle.FAILED)
            template_context['error_message'] = _("Error validating payment")
            return render(request, "fonctionnel/qrcode_scan_pay/payment_error.html", context=template_context)

        # La page du payeur affiche l'argent reellement debite, comme les mails et les
        # reponses de la lecture de carte. Le solde affiche apres le paiement est
        # calcule (solde lu avant le debit, moins ce qui a ete debite) : aucun appel
        # reseau apres l'ecriture de la vente.
        # / The payer page shows the money really debited, like the mails. The balance
        #   shown is computed: no network call after the sale is written.
        logger.info(
            f"evenement=paiement_qr resultat=accepte "
            f"user={uuid_court(user.pk)} wallet={uuid_court(wallet.uuid)} ligne={uuid_court(ex_ligne_article_uuid)} "
            f"montant_centimes={amount} debite_centimes={total_amount} "
            f"solde_apres_centimes={user_balance - total_amount}"
        )
        tenant = connection.tenant
        template_context['payment_location'] = tenant.name
        template_context['amount'] = total_amount
        template_context['payment_time'] = timezone.now().strftime("%d/%m/%Y %H:%M")
        template_context['user_balance'] = user_balance - total_amount

        # Les mails partent APRES la validation en base : jamais un mail pour une
        # vente qui n'existe pas. Ils portent l'argent réellement débité (D26).
        # / Mails are sent AFTER the commit, with the money really debited.
        payment_time_str = template_context['payment_time']
        nom_du_lieu = tenant.name
        email_du_payeur = user.email

        def envoyer_les_mails_de_confirmation():
            try:
                send_payment_success_admin.delay(total_amount, payment_time_str, nom_du_lieu, email_du_payeur)
                send_payment_success_user.delay(email_du_payeur, total_amount, payment_time_str, nom_du_lieu)
            except Exception as e_mail:
                logger.error(f"Error sending payment confirmation emails: {e_mail}")

        db_transaction.on_commit(envoyer_les_mails_de_confirmation)

        return render(request, "fonctionnel/qrcode_scan_pay/payment_confirmation.html", context=template_context)

    '''
    def get_permissions(self):
        if self.action in [ # Action de création et de vérification du lien de paiement, reservé a un admin de lieu
            'check_payment',
            'get_generator',
            'generate_qrcode',
        ]:
            permission_classes = [TenantAdminPermission,]
        elif self.action in [
            "list"
        ]:
            permission_classes = [permissions.IsAuthenticated]
        # else:
        return [permission() for permission in permission_classes]
    '''


# HEAD autorise en plus de GET : moniteurs de disponibilite, valideurs de
# liens et crawlers l'utilisent, et `require_GET` leur renvoyait un 405.
# / HEAD allowed too: uptime monitors, link checkers and crawlers use it.
@require_http_methods(["GET", "HEAD"])
def index(request):
    # On redirige vers la page d'adhésion en attendant que les events soient disponibles
    tenant: Client = connection.tenant
    if tenant.categorie in [Client.WAITING_CONFIG, Client.ROOT]:
        return HttpResponseRedirect('https://tibillet.coop/')

    # Si le module pages est actif et qu'une page d'accueil (app pages) est
    # definie ET publiee, elle est servie sur la racine "/" a la place de la
    # home par defaut. Import local pour eviter un import circulaire.
    # / If the pages module is active and a published home page (pages app) is
    # set, it is served on the root "/" instead of the default home.
    # Local import to avoid a circular import.
    if Configuration.get_solo().module_pages:
        from pages.models import Page
        page_accueil = Page.objects.filter(est_accueil=True, publie=True).first()
        if page_accueil:
            from pages.views import rendre_page
            return rendre_page(request, page_accueil)

    template_context = get_context(request)

    # Slugs des pages CMS publiées : la vieille home ff (gabarit de repli)
    # conditionne ses boutons « Infos pratiques » / « Le Faire Festival » sur
    # cette liste — leurs routes en dur n'existent plus, seules les pages CMS
    # publiées répondent sur /<slug>/. Liste vide si le module est éteint.
    # / Published CMS page slugs: the legacy ff home (fallback template) shows
    # its buttons only when the matching CMS page is published — the hardcoded
    # routes are gone, only published CMS pages answer on /<slug>/.
    slugs_pages_publiees = []
    if Configuration.get_solo().module_pages:
        from pages.models import Page
        slugs_pages_publiees = list(Page.objects.filter(publie=True).values_list('slug', flat=True))
    template_context['slugs_pages_publiees'] = slugs_pages_publiees

    # Résolution du gabarit par le resolver unifié (CHANTIER-05).
    # / Unified skin resolver (skins migration).
    from pages.services import gabarit_skin
    template_path = gabarit_skin("vues/accueil.html", template_context["skin_preview"])

    events_a_afficher = []

    dated_events, paginated_info, all_dates_list, all_tags_list, all_thematiques_list = EventMVT.federated_events_filter()
    for date_key, events in dated_events.items():
        for event in events:
            events_a_afficher.append(event)

    # Tri les évènements par datetime
    events_a_afficher.sort(key=lambda event: event.datetime)

    # Le libelle de prix des cartes (event.libelle_prix) est DEJA pose par
    # federated_events_filter, dans le tenant_context de chaque evenement
    # (BaseBillet/services_libelle_prix.py). Ne pas le recalculer ici : hors de ce
    # contexte, les tarifs d'un evenement federe seraient lus dans le schema du
    # lieu courant, et il s'afficherait toujours « Entré libre ».
    # / libelle_prix is ALREADY set by federated_events_filter inside each event's
    # tenant_context. Recomputing it here would read a federated event's prices
    # from the current schema ("Entré libre" every time).

    template_context["events"] = events_a_afficher

    # Accueil sans evenement, sans image et sans description du lieu : la page
    # passe en noindex (lu par vues/accueil.html). Meme regle que le sitemap.
    # / Empty home (no event, image or description): noindex. Same rule as the sitemap.
    from TiBillet.seo_indexing import accueil_par_defaut_est_vide
    template_context["accueil_est_vide"] = accueil_par_defaut_est_vide(
        Configuration.get_solo(),
        il_y_a_des_evenements=len(events_a_afficher) > 0,
    )

    return render(request, template_path, context=template_context)


# NOTE nettoyage 2026-07-05 : les vues infos_pratiques() et le_faire_festival()
# ont été SUPPRIMÉES. Leurs routes avaient déjà été retirées de BaseBillet/urls.py :
# ces contenus sont des pages CMS de l'app pages (seedées par
# charger_site_faire_festival), servies par le catch-all /<slug>/.
# / Cleanup note: the infos_pratiques() and le_faire_festival() views were
# REMOVED. Their routes were already gone from BaseBillet/urls.py: these
# contents are pages-app CMS pages served by the /<slug>/ catch-all.


def _distance_km_haversine(latitude_a, longitude_a, latitude_b, longitude_b):
    """
    Distance a vol d'oiseau entre deux points GPS, en kilometres.
    / Straight-line distance between two GPS points, in kilometers.

    LOCALISATION : BaseBillet/views.py

    Formule de haversine : la terre est une sphere, on mesure l'arc entre
    les deux points. Suffisant pour afficher "a X km" sur une carte de
    lieux federes (l'erreur reste bien sous le kilometre a ces echelles).

    :param latitude_a: latitude du point A (decimal ou float)
    :param longitude_a: longitude du point A
    :param latitude_b: latitude du point B
    :param longitude_b: longitude du point B
    :return: distance en kilometres (float)
    """
    from math import asin, cos, radians, sin, sqrt

    rayon_de_la_terre_en_km = 6371.0

    # La formule travaille en radians, pas en degres
    # / The formula works in radians, not degrees
    lat_a_en_radians = radians(float(latitude_a))
    lng_a_en_radians = radians(float(longitude_a))
    lat_b_en_radians = radians(float(latitude_b))
    lng_b_en_radians = radians(float(longitude_b))

    ecart_de_latitude = lat_b_en_radians - lat_a_en_radians
    ecart_de_longitude = lng_b_en_radians - lng_a_en_radians

    terme_central = (
        sin(ecart_de_latitude / 2) ** 2
        + cos(lat_a_en_radians) * cos(lat_b_en_radians) * sin(ecart_de_longitude / 2) ** 2
    )
    return rayon_de_la_terre_en_km * 2 * asin(sqrt(terme_central))


def _enrichir_explorer_data_avec_distance(explorer_data, config):
    """
    Ajoute la distance a chaque point de explorer_data.
    / Adds the distance to each explorer_data point.

    LOCALISATION : BaseBillet/views.py — appelee par FederationViewset.list

    - points[]  : + "distance_km" (float arrondi a 0,1 km, ou None si le
                    point n'a pas de coordonnees ou si le tenant courant
                    n'a pas d'adresse geocodee)

    Seule la page Reseau appelle cette fonction. Le JS de l'explorer ne rend
    la distance QUE si la cle existe : la page publique /explorer/ n'est pas
    impactee.
    / Only the Network page calls this. The explorer JS renders the distance
    ONLY when the key exists: /explorer/ is unaffected.

    Le type de lieu (Client.categorie) n'est plus enrichi : ni le filtre ni le
    badge de type n'existent plus cote front. Tous les lieux sont de meme
    nature, seul le tenant racine "public" differe et il n'apparait pas dans
    l'explorer. La requete sur Client a donc ete supprimee avec eux.
    / Venue type is no longer enriched: neither the filter nor the type badge
    exist in the front end anymore, so the Client query went away with them.

    :param explorer_data: dict {"points": [...], "tenants": [...]}
    :param config: Configuration du tenant courant (adresse = origine des distances)
    :return: le meme dict, enrichi en place
    """
    # Origine des distances : l'adresse principale du tenant courant.
    # Si elle n'a pas de coordonnees GPS, aucune distance n'est calculee.
    # / Distance origin: the current tenant's main address. Without GPS
    # coordinates, no distance is computed.
    adresse_du_tenant_courant = getattr(config, "postal_address", None)
    origine_latitude = getattr(adresse_du_tenant_courant, "latitude", None)
    origine_longitude = getattr(adresse_du_tenant_courant, "longitude", None)
    origine_est_geocodee = origine_latitude is not None and origine_longitude is not None

    for point_data in explorer_data.get("points", []):
        # La cle "distance_km" n'existe QUE si l'origine est geocodee. Sans
        # origine, la cle est absente : le JS n'affiche alors ni distance ni
        # "sans lieu fixe" (sinon tous les lieux seraient marques "sans lieu
        # fixe" a tort). / The "distance_km" key only exists when the origin
        # is geocoded. Otherwise the key is absent: the JS shows neither the
        # distance nor "no fixed venue".
        if origine_est_geocodee:
            latitude_du_point = point_data.get("latitude")
            longitude_du_point = point_data.get("longitude")
            point_est_geocode = latitude_du_point is not None and longitude_du_point is not None

            if point_est_geocode:
                point_data["distance_km"] = round(_distance_km_haversine(
                    origine_latitude, origine_longitude,
                    latitude_du_point, longitude_du_point,
                ), 1)
            else:
                # Point sans coordonnees = lieu sans adresse fixe
                # / Point without coordinates = venue with no fixed address
                point_data["distance_km"] = None

    return explorer_data


class FederationViewset(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication, ]
    permission_classes = [permissions.AllowAny]

    def list(self, request):
        """
        Affiche l'explorer (carte + liste) restreint au tenant courant
        et a ses lieux federes via FederatedPlace.
        / Renders the explorer (map + list) restricted to the current tenant
        and its federated places via FederatedPlace.

        LOCALISATION : BaseBillet/views.py — FederationViewset.list

        Reprend la meme source de donnees que le public /explorer/
        (SEOCache via build_explorer_data_for_tenants) en filtrant
        sur les UUIDs des FederatedPlace + le tenant courant.

        Reuses the same data source as the public /explorer/
        (SEOCache via build_explorer_data_for_tenants) by filtering
        on FederatedPlace UUIDs + the current tenant.
        """
        from seo.services import build_explorer_data_for_tenants, appliquer_options_federation
        from seo.models import SEOCache
        from seo.views_common import (
            get_seo_cache,
            build_json_ld_federation,
            build_json_ld_breadcrumb,
            json_for_html,
        )

        config = Configuration.get_solo()
        current_uuid = str(connection.tenant.uuid)

        # Options d'affichage du tenant (singleton FederationConfiguration).
        # / Tenant display options (FederationConfiguration singleton).
        from BaseBillet.models import FederationConfiguration
        config_federation = FederationConfiguration.get_solo()

        # Arretes SORTANTES : les FederatedPlace dans le schema du tenant courant.
        # = "les lieux avec lesquels JE federe (declaration de mon cote)".
        # / OUTGOING edges: FederatedPlace in current tenant's schema.
        # = "places I federate with (my declaration)".
        outgoing_uuids = {
            str(fp.tenant.uuid)
            for fp in FederatedPlace.objects.select_related('tenant').all()
        }

        # Arretes ENTRANTES : les FederatedPlace d'AUTRES tenants pointant vers moi.
        # Pre-calcule par le Celery task refresh_seo_cache (UNION ALL cross-schema).
        # = "les lieux qui federent AVEC moi (declaration de leur cote)".
        # / INCOMING edges: FederatedPlace from OTHER tenants pointing to me.
        # Pre-computed by refresh_seo_cache Celery task (cross-schema UNION ALL).
        # = "places that federate WITH me (their declaration)".
        # Seulement si l'option du tenant est activee (afficher_lieux_entrants).
        # / Only if the tenant option is enabled (afficher_lieux_entrants).
        incoming_uuids = set()
        if config_federation.afficher_lieux_entrants:
            incoming_data = get_seo_cache(SEOCache.FEDERATION_INCOMING) or {}
            incoming_uuids = set(
                incoming_data.get("by_tenant", {}).get(current_uuid, [])
            )

        # Federation automatique par tags : les lieux de TOUT le reseau ayant un
        # event futur public portant un des tags choisis dans la config. Lecture
        # 100% cache (AGGREGATE_EVENTS, veto private inclus). S'ajoute aux voisins.
        # / Tag-based auto federation: venues from the WHOLE network with a public
        # future event carrying one of the chosen tags. Cache-only read.
        from seo.services import get_tenant_uuids_with_event_tags
        tags_federation_slugs = [t.slug for t in config_federation.tags_federation.all()]
        thematic_uuids = get_tenant_uuids_with_event_tags(tags_federation_slugs)

        # Union : voisins directs (graphe) + abonnements thematiques (cache).
        # / Union: direct neighbors (graph) + thematic subscriptions (cache).
        other_federated_uuids = (outgoing_uuids | incoming_uuids | thematic_uuids)
        other_federated_uuids.discard(current_uuid)

        # Ensemble final pour l'explorer : voisins + tenant courant.
        # / Final set for the explorer: neighbors + current tenant.
        all_uuids = other_federated_uuids | {current_uuid}
        sorted_uuids = sorted(all_uuids)
        explorer_data = build_explorer_data_for_tenants(sorted_uuids)

        # Filtre "event a venir" + tri des lieux selon la config du tenant.
        # / "Upcoming event" filter + venue sort according to tenant config.
        explorer_data = appliquer_options_federation(
            explorer_data,
            afficher_seulement_avec_event=config_federation.afficher_seulement_lieux_avec_event,
            tri_des_lieux=config_federation.tri_des_lieux,
            afficher_lieux_sans_adresse=config_federation.afficher_lieux_sans_adresse,
        )

        # Enrichissement pour la page Reseau (skin V2) : distance a vol
        # d'oiseau depuis l'adresse du tenant courant. Le type de lieu n'est
        # plus enrichi (ni filtre ni badge cote front). Le JS ne rend la
        # distance que si la cle existe : /explorer/ n'est pas impactee.
        # / Enrichment for the Network page (V2 skin): straight-line distance
        # only. Venue type is no longer enriched. The JS renders it when present:
        # the public /explorer/ page is unaffected.
        explorer_data = _enrichir_explorer_data_avec_distance(explorer_data, config)

        # Etat vide : a-t-on AUTRE chose que le tenant courant sur la carte ?
        # / Empty state: do we have something OTHER than the current tenant on the map?
        has_other_federated_places = bool(other_federated_uuids)

        # JSON-LD federation : declare la structure du reseau pour les LLMs et
        # les moteurs de recherche. Le tenant courant = racine, les autres lieux
        # de la liste = subOrganization. memberOf pointe vers le reseau TiBillet.
        # / Federation JSON-LD: declares the network structure to LLMs and
        # search engines. Current tenant = root, other lieux = subOrganization.
        # memberOf points to the global TiBillet network.
        federation_members = []
        self_lieu_data = None
        for lieu in explorer_data.get("tenants", []):
            domain = lieu.get("domain", "")
            member_url = f"https://{domain}/" if domain else ""
            member_dict = {
                "name": lieu.get("name", ""),
                "url": member_url,
                "short_description": lieu.get("short_description", ""),
                "locality": lieu.get("locality", ""),
                "country": lieu.get("country", ""),
                "logo_url": lieu.get("logo_url") or "",
            }
            if lieu.get("tenant_id") == current_uuid:
                self_lieu_data = member_dict
            else:
                federation_members.append(member_dict)

        # Racine du JSON-LD = tenant courant. Si le SEOCache n'a pas encore
        # de donnees pour le tenant courant (refresh non encore lance), on
        # utilise les valeurs courantes de config en fallback.
        # / JSON-LD root = current tenant. If SEOCache has no data yet for
        # current tenant, fall back to current config values.
        root_url = request.build_absolute_uri("/")
        if self_lieu_data:
            root_name = self_lieu_data["name"] or config.organisation
            root_description = self_lieu_data.get("short_description") or ""
            root_address = {}
            if self_lieu_data.get("locality"):
                root_address["addressLocality"] = self_lieu_data["locality"]
            if self_lieu_data.get("country"):
                root_address["addressCountry"] = self_lieu_data["country"]
        else:
            # Fallback : config.organisation peut etre une chaine vide.
            # / Fallback: config.organisation can be an empty string.
            root_name = config.organisation or connection.tenant.name
            root_description = (config.short_description or "")
            root_address = {}

        federation_json_ld_dict = build_json_ld_federation(
            root_name=root_name,
            root_url=root_url,
            federation_members=federation_members,
            root_description=root_description,
            root_address=root_address or None,
            member_of={
                "name": "TiBillet — Réseau coopératif de lieux culturels",
                "url": "https://tibillet.coop/",
            },
        )
        federation_json_ld = json_for_html(federation_json_ld_dict)

        # Nom de la page : celui choisi dans Configuration, sinon « Autour de nous ».
        # Sert au titre, aux balises Open Graph et au fil d'Ariane.
        # / Page name: the one set in Configuration, else "Autour de nous".
        if config.federation_menu_name:
            nom_de_la_page_reseau = config.federation_menu_name
        else:
            nom_de_la_page_reseau = _('Autour de nous')

        # BreadcrumbList : Accueil > Reseau local. Pour les rich snippets SERP.
        # / BreadcrumbList: Home > Local network. For SERP rich snippets.
        breadcrumb_json_ld_dict = build_json_ld_breadcrumb([
            {"name": str(config.organisation), "url": root_url},
            {"name": str(nom_de_la_page_reseau), "url": request.build_absolute_uri()},
        ])
        breadcrumb_json_ld = json_for_html(breadcrumb_json_ld_dict)

        # Contexte standard du skin + variables specifiques a l'explorer
        # / Standard skin context + explorer-specific variables
        template_context = get_context(request)
        template_context.update({
            'explorer_data': explorer_data,
            'current_tenant_uuid': current_uuid,
            'maptiler_key': cle_maptiler_a_exposer(),
            'has_other_federated_places': has_other_federated_places,
            'federation_json_ld': federation_json_ld,
            'breadcrumb_json_ld': breadcrumb_json_ld,
            'page_title': nom_de_la_page_reseau,
            'nom_de_la_page_reseau': nom_de_la_page_reseau,
            'texte_introduction': config_federation.texte_introduction,
        })

        # Résolution du gabarit par le resolver unifié (CHANTIER-05).
        # / Unified skin resolver (skins migration).
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/reseau.html")
        return render(request, template_path, context=template_context)


class HomeViewset(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication, ]

    @action(detail=False, methods=['POST'])
    def contact(self, request):
        logger.info(request.data)

        # Réservé aux personnes connectées : le lieu répond à l'adresse vérifiée du compte.
        # Aucune adresse saisie à la main, donc le formulaire ne peut plus relayer du spam.
        # / Logged-in people only: the venue replies to the account's verified address.
        # No hand-typed address, so the form can no longer relay spam.
        if not request.user.is_authenticated:
            messages.add_message(
                request, messages.ERROR,
                _("Connectez-vous pour écrire à l'équipe du lieu. Elle vous répondra à l'adresse de votre compte."),
            )
            return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

        validator = ContactValidator(data=request.data, context={'request': request})
        if not validator.is_valid():
            for error in validator.errors:
                messages.add_message(request, messages.ERROR, f"{error} : {validator.errors[error][0]}")
            return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

        contact_mailer.delay(
            sender=request.user.email,
            subject=validator.validated_data['subject'],
            message=validator.validated_data['message'],
        )

        messages.add_message(request, messages.SUCCESS, _("Message sent, you have been sent a copy. Thank you!"))
        return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

    def get_permissions(self):
        # if self.action in ['create']:
        #     permission_classes = [permissions.IsAuthenticated]
        # else:
        permission_classes = [permissions.AllowAny]
        return [permission() for permission in permission_classes]


class EventMVT(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication, ]

    def get_permissions(self):
        # La fiche de détail admin d'un évènement montre les billets et les réponses
        # des acheteurs (noms, emails) : elle est réservée aux admins du lieu.
        # Cette méthode écrase le permission_classes de @action : le contrôle se fait ici.
        # / The admin event detail shows buyers' personal data: tenant admins only.
        if self.action == 'admin_show_event_detail':
            return [TenantAdminPermission()]

        # Réserver exige d'être connecté. Le contrôle se fait sur le NOM de l'action,
        # jamais sur la méthode HTTP : partial_list est un POST public (filtres).
        # / Booking requires login. Checked by action name, never by HTTP method:
        # partial_list is a public POST (filters).
        if self.action in ['reservation', 'action_reservation']:
            return [permissions.IsAuthenticated()]

        # Les autres vues d'EventMVT sont publiques (list/retrieve).
        # Les actions admin de creation d'evenement vivent dans EventWizardAdmin (S3).
        # / Other EventMVT views are public. Admin create actions live in EventWizardAdmin.
        return [permissions.AllowAny()]

    def federated_events_get(self, slug):
        for place in FederatedPlace.objects.all().select_related('tenant'):
            tenant = place.tenant
            with tenant_context(tenant):
                try:
                    event = Event.objects.select_related(
                        'postal_address',
                    ).prefetch_related(
                        'tag', 'products', 'products__prices',
                    ).get(slug=slug)
                    event.img = event.get_img()
                    # Texte du prix, calcule ici : on est dans le tenant_context du lieu
                    # / Price label, computed here inside the place's tenant_context
                    event.libelle_prix = libelle_prix(
                        tarifs_publies_de_l_evenement(event), TYPE_EVENEMENT,
                    )
                    return event
                except Event.DoesNotExist:
                    continue

        return None

    def federated_events_get_hex8(self, hex8):
        for place in FederatedPlace.objects.all().select_related('tenant'):
            tenant = place.tenant
            with tenant_context(tenant):
                try:
                    event = Event.objects.select_related(
                        'postal_address',
                    ).prefetch_related(
                        'tag', 'products', 'products__prices',
                    ).get(uuid__startswith=hex8)
                    event.img = event.get_img()
                    # Texte du prix, calcule ici : on est dans le tenant_context du lieu
                    # / Price label, computed here inside the place's tenant_context
                    event.libelle_prix = libelle_prix(
                        tarifs_publies_de_l_evenement(event), TYPE_EVENEMENT,
                    )
                    return event
                except Event.DoesNotExist:
                    continue

        return None

    @staticmethod
    def federated_events_filter( tags=None, search=None, page=1, thematique=None, date_filter=None):
        # Cache : on cache les deux cas les plus fréquents sur un gros agenda (festival) :
        #   1) la page principale (page 1, aucun filtre)
        #   2) une page filtrée par date seule (un jour précis, sans autre filtre)
        # Les filtres combinés (tags, recherche, thématique) restent NON cachés : ils sont rares.
        # La clé inclut un jeton de version par tenant, réécrit à chaque Event.save().
        # Quand le jeton change, la page principale ET toutes les pages par date sont
        # invalidées d'un coup (les anciennes clés ne sont plus lues et expirent via le TTL).
        # / Cache the two frequent cases (main page + single-date page). Combined filters stay
        # / uncached. Keys embed a per-tenant version token, rewritten in Event.save().
        page_principale = (page == 1 and not tags and not search and not thematique and not date_filter)
        date_seule = bool(date_filter) and not tags and not search and not thematique

        cache_key = None
        if page_principale or date_seule:
            # Jeton de version du cache liste pour ce tenant (défaut 'v0' si jamais écrit)
            # / List-cache version token for this tenant (default 'v0' if never written)
            version = cache.get(f'event_list_version_{connection.tenant.uuid}', 'v0')
            # La langue fait partie de la cle : le resultat contient le prix
            # deja traduit (event.libelle_prix, ex : « De 10 à 25 € »).
            # Sans elle, tous les visiteurs verraient la langue du premier.
            # / Language is part of the key: the result holds translated price labels.
            langue = get_language()
            if date_seule:
                cache_key = f'event_list_v2_{connection.tenant.uuid}_{version}_{langue}_date_{date_filter.isoformat()}'
            else:
                cache_key = f'event_list_v2_{connection.tenant.uuid}_{version}_{langue}'
            cached = cache.get(cache_key)
            if cached:
                return cached

        dated_events = {}
        all_dates_set = set()       # Toutes les dates disponibles (avant pagination)
        all_tags_by_slug = {}       # slug -> Tag object (dédupliqué par slug entre tenants)
        all_thematiques_by_slug = {}  # slug -> Tag object (thématiques des events visibles)
        paginated_info = {
            'page': page,
            'has_next': False,
            'has_previous': False,
        }

        # Création d'un dictionnaire pour mélanger les objets FederatedPlace et la place actuelle.
        tenants = [
            {
                "tenant": place.tenant,
                "tag_exclude": [tag.slug for tag in place.tag_exclude.all()],
                "tag_filter": [tag.slug for tag in place.tag_filter.all()],
            }
            for place in FederatedPlace.objects.all().prefetch_related("tag_filter", "tag_exclude")
        ]
        # Le tenant actuel
        this_tenant = connection.tenant
        tenants.append(
            {
                "tenant": this_tenant,
                "tag_filter": [],
                "tag_exclude": [],
            }
        )

        # Fédération automatique par tags : on ajoute les tenants de TOUT le
        # réseau TiBillet qui ont un évènement futur public portant un des tags
        # choisis dans FederationConfiguration.tags_federation. L'identification
        # est 100% cache (AGGREGATE_EVENTS, veto private inclus) ; le rendu réutilise
        # le moteur ci-dessous (objets Event, private=False appliqué d'office car
        # tenant != this_tenant). Liste vide -> rien d'ajouté (comportement actuel).
        # / Tag-based auto federation: add network tenants having a public future
        # event carrying one of the chosen tags. Cache-only identification, then
        # rendered by the same engine. Empty list -> nothing added.
        from seo.services import get_tenant_uuids_with_event_tags
        tags_federation_slugs = [
            tag.slug for tag in FederationConfiguration.get_solo().tags_federation.all()
        ]
        if tags_federation_slugs:
            uuids_deja_presents = {str(t["tenant"].uuid) for t in tenants}
            uuids_thematiques = get_tenant_uuids_with_event_tags(tags_federation_slugs)
            uuids_a_ajouter = uuids_thematiques - uuids_deja_presents
            for client_thematique in Client.objects.filter(uuid__in=uuids_a_ajouter):
                tenants.append({
                    # tag_filter = n'afficher QUE ces tags. Ce tenant n'est pas un
                    # voisin choisi a la main : on ne veut de lui que les events qui
                    # portent un des tags de la federation thematique, rien d'autre.
                    # / tag_filter = show ONLY these tags. This tenant was not hand-picked:
                    # we only want its events carrying one of the thematic federation tags.
                    "tenant": client_thematique,
                    "tag_filter": tags_federation_slugs,
                    "tag_exclude": [],
                })

        # Récupération de tous les évènements de la fédération
        for tenant in tenants:
            with ((tenant_context(tenant['tenant']))):
                events = Event.objects.select_related(
                    'postal_address',
                ).prefetch_related(
                    'tag', 'products', 'products__prices', 'artists', 'artists__artist',
                ).filter(
                    # À venir (à partir d'hier) OU en cours : un événement commencé
                    # (ex : une expo de plusieurs semaines) reste dans l'agenda tant
                    # que sa date de fin n'est pas passée.
                    # / Upcoming (from yesterday) OR ongoing: a started event stays
                    # listed until its end date has passed.
                    Q(datetime__gte=timezone.localtime() - timedelta(days=1))
                    | Q(end_datetime__gte=timezone.localtime()),
                    published=True,
                    # Un event ARCHIVE est un event retiré de l'agenda. Il ne doit plus
                    # y apparaitre, meme s'il reste publié. Le cache SEO (carte,
                    # explorateur) applique déjà ce filtre partout : sans lui ici,
                    # l'agenda était le SEUL endroit où un event archivé restait visible.
                    # / An ARCHIVED event is one removed from the agenda. The SEO cache
                    # already filters it everywhere; without this, the agenda was the only
                    # place where an archived event stayed visible.
                    archived=False,
                ).exclude(
                    categorie=Event.ACTION
                )  # Les Actions sont affichés dans la page de l'evenement parent

                if tenant['tenant'] != this_tenant:  # on est pas sur le tenant d'origine, on filtre le bool private
                    events = events.filter(
                        private=False
                    )

                # Les deux filtres de tags d'un lieu federe, dans le sens annonce par
                # les libelles de l'admin (FederatedPlace.tag_filter / tag_exclude).
                # Le matching se fait par SLUG : les objets Tag appartiennent au schema
                # de CHAQUE tenant, comparer les pk ne marcherait pas.
                # Un tag_filter non vide restreint : on ne garde QUE ces tags.
                # / A tenant's two tag filters, matching the admin labels.
                # / Slug-based matching: Tag objects live in each tenant's own schema.
                if len(tenant['tag_filter']) > 0:
                    events = events.filter(
                        tag__slug__in=tenant['tag_filter'])

                # Un tag_exclude non vide retire : on jette les events portant ces tags.
                # / A non-empty tag_exclude drops events carrying any of these tags.
                if len(tenant['tag_exclude']) > 0:
                    events = events.exclude(
                        tag__slug__in=tenant['tag_exclude'])
                if tags:
                    # Utiliser une annotation pour compter les tags correspondants
                    events = events.filter(tag__slug__in=tags).annotate(
                        tag_count=Count('tag', filter=Q(tag__slug__in=tags))
                    ).filter(tag_count=len(tags))

                elif search:
                    # On recherche dans nom, description et tag
                    events = events.filter(
                        Q(name__icontains=search) |
                        Q(postal_address__name__icontains=search) |
                        Q(postal_address__address_locality__icontains=search) |
                        Q(postal_address__postal_code__icontains=search) |
                        Q(short_description__icontains=search) |
                        Q(long_description__icontains=search) |
                        Q(tag__slug__icontains=search) |
                        Q(tag__name__icontains=search),
                    )

                if thematique:
                    events = events.filter(thematique__slug=thematique)

                # Collecte de TOUTES les dates et tags avant pagination
                # Requêtes légères : dates() et values_list() évitent les subqueries lourdes
                # / Collect ALL dates and tags before pagination (lightweight queries)
                # Les jours du menu « Trier par date » : le jour de début de chaque
                # événement. Un événement en cours, commencé avant aujourd'hui, compte
                # pour aujourd'hui : son jour de début est passé, mais il a lieu aujourd'hui.
                # / Dropdown days: each event's start day. An ongoing event that
                # started before today counts for today.
                aujourd_hui = timezone.localdate()
                maintenant = timezone.now()
                for debut_de_l_evenement, fin_de_l_evenement in events.order_by().values_list('datetime', 'end_datetime'):
                    jour_de_debut = timezone.localdate(debut_de_l_evenement)
                    commence_avant_aujourd_hui_et_toujours_en_cours = (
                        jour_de_debut < aujourd_hui
                        and fin_de_l_evenement is not None
                        and fin_de_l_evenement >= maintenant
                    )
                    if commence_avant_aujourd_hui_et_toujours_en_cours:
                        all_dates_set.add(aujourd_hui)
                    else:
                        all_dates_set.add(jour_de_debut)
                tag_pks = set(events.order_by().values_list('tag__pk', flat=True))
                tag_pks.discard(None)
                for tag in Tag.objects.filter(pk__in=tag_pks):
                    if tag.slug not in all_tags_by_slug:
                        all_tags_by_slug[tag.slug] = tag
                thematique_pks = set(events.order_by().values_list('thematique__pk', flat=True))
                thematique_pks.discard(None)
                for th in Tag.objects.filter(pk__in=thematique_pks):
                    if th.slug not in all_thematiques_by_slug:
                        all_thematiques_by_slug[th.slug] = th

                # Filtre par date : on restreint les évènements affichés au jour choisi.
                # Important : on filtre APRÈS la collecte des dates/tags ci-dessus,
                # pour que les menus déroulants restent complets (changer de jour reste possible).
                # / Date filter: restrict displayed events to the chosen day.
                # / Applied AFTER collecting dates/tags so dropdowns stay complete.
                events_a_afficher = events
                if date_filter:
                    # Le jour choisi : les événements qui commencent ce jour-là, et ceux
                    # qui ont commencé avant et durent jusqu'à ce jour (une expo).
                    # / The chosen day: events starting that day, and earlier ones
                    # still running that day (an exhibition).
                    events_a_afficher = events_a_afficher.filter(
                        Q(datetime__date=date_filter)
                        | Q(datetime__date__lt=date_filter, end_datetime__date__gte=date_filter)
                    )

                events_tries = events_a_afficher.order_by('datetime').distinct()

                if date_filter:
                    # Un jour précis est sélectionné : on affiche TOUS les évènements de ce jour,
                    # sans pagination (un festival a rarement plus de 100 évènements sur une journée).
                    # / A specific day is selected: show ALL its events, no pagination.
                    paginated_events = events_tries
                    paginated_info['page'] = page
                    paginated_info['has_next'] = False
                    paginated_info['has_previous'] = False
                else:
                    # Pagination : 200 évènements par page par tenant
                    # / Pagination: 200 events per page per tenant
                    paginator = Paginator(events_tries, 200)
                    paginated_events = paginator.get_page(page)
                    paginated_info['page'] = page
                    paginated_info['has_next'] = paginated_events.has_next()
                    paginated_info['has_previous'] = paginated_events.has_previous()

                for event in paginated_events:
                    # On va chercher les urls d'images :
                    event.img = event.get_img()

                    # Texte du prix affiche sur la carte de l'agenda
                    # / Price label shown on the agenda card
                    event.libelle_prix = libelle_prix(
                        tarifs_publies_de_l_evenement(event), TYPE_EVENEMENT,
                    )

                    # Un jour est choisi : tout est rangé sous ce jour, y compris une
                    # expo commencée avant. Sinon : sous le jour de début.
                    # / A day is chosen: everything goes under it, ongoing events included.
                    if date_filter:
                        date = date_filter
                    else:
                        date = event.datetime.date()
                    # setdefault pour éviter de faire un if date exist dans le dict
                    dated_events.setdefault(date, []).append(event)

        # Classement du dictionnaire : TODO: mettre en cache
        sorted_dict_by_date = {
            k: sorted(v, key=lambda obj: obj.datetime) for k, v in sorted(dated_events.items())
        }

        # Toutes les dates triées (pour le dropdown filtre)
        # / All dates sorted (for filter dropdown)
        sorted_all_dates = sorted(all_dates_set)

        # Tous les tags triés par nom (pour le dropdown filtre)
        # / All tags sorted by name (for filter dropdown)
        sorted_all_tags = sorted(all_tags_by_slug.values(), key=lambda t: t.name.lower())

        # Toutes les thématiques triées par nom (pour le dropdown filtre)
        # / All thematiques sorted by name (for filter dropdown)
        sorted_all_thematiques = sorted(all_thematiques_by_slug.values(), key=lambda t: t.name.lower())

        result = (sorted_dict_by_date, paginated_info, sorted_all_dates, sorted_all_tags, sorted_all_thematiques)

        # On met en cache la page principale OU la page filtrée par date seule
        # (cache_key n'est défini que dans ces deux cas, voir le haut de la méthode).
        # Durée : 1 heure. Invalidé dans Event.save() via le jeton de version.
        # / Cache the main page OR the single-date page (cache_key set only in those cases).
        # / Duration: 1 hour. Invalidated in Event.save() via the version token.
        if cache_key:
            cache.set(cache_key, result, 3600)

        return result

    def _parse_date_filter(self, raw_date):
        """
        Convertit un paramètre date ISO ("2025-03-15") en objet date.
        Retourne None si le paramètre est absent ou invalide.
        / Parse an ISO date param into a date object. None if missing/invalid.

        LOCALISATION : BaseBillet/views.py — EventMVT
        Utilisé par list() et partial_list() pour le filtre par jour.
        """
        if not raw_date:
            return None
        try:
            return date_type.fromisoformat(raw_date)
        except (ValueError, TypeError):
            # Paramètre invalide : on ignore et on affiche tout
            # / Invalid param: ignore and show everything
            return None

    def _querystring_filtres(self, search=None, tags=None, thematique=None):
        """
        Construit la querystring des filtres actifs (recherche, tags, thématique)
        pour les conserver dans le bouton "charger plus".
        / Build active-filters querystring to keep them in the "load more" button.

        LOCALISATION : BaseBillet/views.py — EventMVT

        Le filtre par date est volontairement exclu : quand une date est choisie,
        on affiche tous les évènements du jour sans pagination, donc pas de bouton.
        / Date filter is excluded on purpose: a chosen day shows everything, no button.
        """
        from urllib.parse import urlencode

        filtres_actifs = {}
        if search:
            filtres_actifs['search'] = search
        if thematique:
            filtres_actifs['thematique'] = thematique
        if tags:
            filtres_actifs['tag'] = tags
        # doseq=True : gère la liste de tags (tag=a&tag=b)
        # / doseq=True: handles the list of tags (tag=a&tag=b)
        return urlencode(filtres_actifs, doseq=True)

    @action(detail=False, methods=['POST', 'GET'])
    def partial_list(self, request):
        logger.info(f"request.data : {request.data}")

        search = request.data.get('search')  # on s'assure que c'est bien une string. Todo : Validator !
        if not search:  # Pour le get réalisé par le clic sur l'adresse
            search = request.GET.get('search')

        if search:
            search = str(search)

        tags = request.GET.getlist('tag')
        page = int(request.GET.get('page') or 1)

        logger.info(f"request.GET : {request.GET}")

        thematique_slug = request.GET.get('thematique')
        # Filtre par date (format ISO "2025-03-15") — None si absent/invalide
        # / Date filter (ISO format) — None if missing/invalid
        date_filter = self._parse_date_filter(request.GET.get('date'))

        ctx = {}  # le dict de context pour template
        ctx['dated_events'], ctx['paginated_info'], _dates, _tags, _thematiques = self.federated_events_filter(
            tags=tags, search=search, page=page, thematique=thematique_slug, date_filter=date_filter
        )

        # On conserve les filtres actifs (recherche, tags, thématique) dans le bouton "charger plus"
        # / Keep active filters in the "load more" button
        ctx['querystring_filtres'] = self._querystring_filtres(
            search=search, tags=tags, thematique=thematique_slug
        )

        # Get the total number of events
        ctx['event_count'] = sum([len(events) for events in ctx['dated_events'].values()])

        # Résolution du gabarit par le resolver unifié (CHANTIER-03) :
        # pages/<skin>/vues/…, sinon fallback pages/classic/.
        # Si page > 1, on utilise le gabarit « suite » (sans header RSS).
        # / Unified skin resolver: pages/<skin>/vues/…, fallback pages/classic/.
        from pages.services import gabarit_skin
        if page > 1:
            template_path = gabarit_skin("vues/agenda_liste_suite.html", skin_preview_de_la_requete(request))
        else:
            template_path = gabarit_skin("vues/agenda_liste.html", skin_preview_de_la_requete(request))

        return render(request, template_path, context=ctx)

    # La page get /
    def list(self, request: HttpRequest):
        # TODO pour pouvoir sauvegader l'url de recherche :
        # - tout passer en GET ( et non pas le partial_list POST plus haut )
        # - passer sur du partial render avec HTMX
        context = get_context(request)
        # Reglages d'agenda participatif (sur FederationConfiguration) : pilotent
        # l'affichage du bouton "Proposer un evenement" sur la page agenda.
        # / Participatory-agenda settings (on FederationConfiguration): drive the
        # "Propose an event" button on the agenda page.
        context['federation_config'] = FederationConfiguration.get_solo()
        tags = request.GET.getlist('tag')
        search = request.GET.get('search')
        if search:
            search = str(search)
        page = request.GET.get('page', 1)
        thematique_slug = request.GET.get('thematique')
        # Paramètre de filtre par date (format ISO : "2025-03-15"), validé en objet date.
        # Le filtrage se fait en base (SQL), pas après la pagination.
        # / Date filter param (ISO), validated to a date object. Filtered in SQL, not after pagination.
        date_filter = self._parse_date_filter(request.GET.get('date'))

        # Données pour les filtres (tags, thématiques, recherche, date)
        # / Data for filter UI (tags, thematiques, search, date)
        context['active_tag'] = Tag.objects.filter(slug=tags[0]).first() if tags else None
        context['tags'] = tags
        context['search'] = search
        context['active_thematique'] = thematique_slug
        # active_date : string ISO (URL/affichage) ; active_date_obj : objet date (libellé du dropdown)
        # / active_date: ISO string (URL/display) ; active_date_obj: date object (dropdown label)
        context['active_date'] = date_filter.isoformat() if date_filter else None
        context['active_date_obj'] = date_filter

        # federated_events_filter applique le filtre date en SQL et désactive la pagination ce jour-là.
        # Il retourne aussi TOUTES les dates et tags (menus déroulants complets).
        # / federated_events_filter applies the date filter in SQL and disables pagination for that day.
        # / It also returns ALL dates and tags (complete dropdowns).
        context['dated_events'], context['paginated_info'], all_dates_list, all_tags_list, all_thematiques_list = self.federated_events_filter(
            tags=tags, search=search, page=page, thematique=thematique_slug, date_filter=date_filter
        )

        # Get the total number of events
        context['event_count'] = sum([len(events) for events in context['dated_events'].values()])

        # Toutes les dates disponibles pour le dropdown filtre (pas limité à la pagination)
        # / All available dates for filter dropdown (not limited to pagination)
        context['all_dates'] = all_dates_list

        # Tous les tags des events visibles (publiés, futurs) pour le dropdown filtre
        # / All tags from visible events (published, future) for filter dropdown
        context['all_tags'] = all_tags_list

        # Toutes les thématiques des events visibles
        # / All thematiques from visible events
        context['all_thematiques'] = all_thematiques_list

        # On conserve les filtres actifs (recherche, tags, thématique) dans le bouton "charger plus"
        # / Keep active filters in the "load more" button
        context['querystring_filtres'] = self._querystring_filtres(
            search=search, tags=tags, thematique=thematique_slug
        )

        # Résolution du gabarit par le resolver unifié (CHANTIER-03).
        # / Unified skin resolver (skins migration).
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/agenda.html", context["skin_preview"])

        # On renvoie la page en entier
        return render(request, template_path, context=context)

    @action(detail=False, methods=['GET'])
    def embed(self, request):
        template_context = get_context(request)
        template_context['dated_events'], template_context['paginated_info'], all_dates_list, all_tags_list, all_thematiques_list = self.federated_events_filter()
        template_context['embed'] = True

        # Même contexte que list() pour ce que le gabarit lit.
        # Sans event_count, le gabarit V2 plantait en 500 :
        # `{% blocktrans count compteur=event_count %}` exige un nombre.
        # / Same context as list() for what the template reads. Without
        # event_count, the V2 template raised a 500 (blocktrans count needs a number).
        template_context['event_count'] = sum([len(events) for events in template_context['dated_events'].values()])
        template_context['all_dates'] = all_dates_list
        template_context['all_tags'] = all_tags_list
        template_context['all_thematiques'] = all_thematiques_list
        # CHANTIER-03 : l'embed suivait TOUJOURS le look reunion (chemin en dur).
        # Il suit désormais le skin du tenant, comme la page agenda normale
        # (les guards {% if not embed %} des squelettes masquent navbar/footer).
        # / The embed iframe now follows the tenant skin instead of a hardcoded
        # reunion path. The shells' embed guards still hide navbar/footer.
        from pages.services import gabarit_skin
        response = render(
            request, gabarit_skin("vues/agenda.html", template_context["skin_preview"]),
            context=template_context,
        )
        # Pour rendre la page dans un iframe, on vide le header X-Frame-Options pour dire au navigateur que c'est ok.
        response['X-Frame-Options'] = ''
        return response

    def retrieve(self, request, pk=None, **kwargs):
        slug = pk
        hex8 = None
        match = re.search(r'([0-9a-fA-F]{8})(?:/)?$', pk)
        if match:
            hex8 = match.group(1)

        # Si False, alors le bouton reserver renvoi vers la page event du tenant.
        event_in_this_tenant = False
        # Defaults to prevent UnboundLocalError when event is retrieved from federation
        products = []
        prices = []
        product_max_per_user_reached = []
        price_max_per_user_reached = []
        event_max_per_user_reached = False
        # Reste a None pour un evenement venu de la federation : il n'existe pas dans
        # le schema courant, ses compteurs de jauge n'ont donc aucun sens ici.
        # / Stays None for a federated event: it does not live in the current schema,
        # so its capacity counters are meaningless here.
        places_restantes = None
        event_payant = None

        try:
            if hex8:
                event = Event.objects.select_related('postal_address', ).prefetch_related('tag', 'products',
                                                                                          'products__prices').get(
                    uuid__startswith=hex8)
            else:
                event = Event.objects.select_related('postal_address', ).prefetch_related('tag', 'products',
                                                                                          'products__prices').get(
                    slug__startswith=slug)

            # selection et mise en cache des images
            event.img = event.get_img()

            # Récupération des produits et des prix pour :
            # - afficher le libelle de prix
            # - vérifier le max par user

            # Précharger les prix en même temps que les produits
            event_products = event.products.prefetch_related("prices")
            products = list(event_products)

            # Récupération des prix. Un tarif archivé (« supprimé ») n'est jamais affiché.
            # / Get prices. An archived ("deleted") price is never shown.
            prices = [price for product in products for price in product.prices.all() if not price.archived and price.publish]

            # Si l'user est connecté, on vérifie qu'il n'a pas déja reservé
            product_max_per_user_reached = []
            price_max_per_user_reached = []
            event_max_per_user_reached = False

            if request.user.is_authenticated:
                for product in products:
                    if product.max_per_user_reached(user=request.user, event=event):
                        logger.info(
                            f"product.max_per_user_reached : {product.name} {product.max_per_user_reached(user=request.user, event=event)}")
                        product_max_per_user_reached.append(product)
                for price in prices:
                    logger.info(
                        f"price.max_per_user_reached : {price.name} {price.max_per_user_reached(user=request.user, event=event)}")
                    if price.max_per_user_reached(user=request.user, event=event):
                        price_max_per_user_reached.append(price)

                event_max_per_user_reached = event.max_per_user_reached_on_this_event(request.user)

            # Places encore disponibles (Event.places_restantes : jauge, moins les
            # billets valides, moins les paniers ouverts depuis moins de 15 minutes).
            # C'est la quantite maximale que le validator acceptera. Calcule UNE seule
            # fois ici : chaque appel declenche deux COUNT SQL, il ne doit jamais
            # tomber dans la boucle des tarifs.
            # / Seats still available (Event.places_restantes). Computed ONCE: each
            # call costs two COUNT queries, it must never run inside the price loop.
            places_restantes = event.places_restantes()


            tarifs_publies = tarifs_publies_de_l_evenement(event)
            # Texte du prix lu par partials/reservation_declencheur.html
            # / Price label read by partials/reservation_declencheur.html
            event.libelle_prix = libelle_prix(
                tarifs_publies, TYPE_EVENEMENT,
            )

            # Un flag pour déterminer si un event est payant
            event_payant = False
            for tarif in tarifs_publies:
                if tarif.prix > 0 or tarif.free_price:
                    event_payant = True
                    break

            event_in_this_tenant = True

        except Event.DoesNotExist:
            # L'évent n'est pas
            logger.info("Event.DoesNotExist on tenant, check to federation")
            if hex8:
                event = self.federated_events_get_hex8(hex8)
            else:
                event = self.federated_events_get(slug)

        except Event.MultipleObjectsReturned:
            logger.info("Url de lien mal formé, plusieurs events ?")
            return redirect("/event/")

        if not event:  # Event pas trouvé, on redirige vers la page d'évènement complète
            logger.info("Event.DoesNotExist on federation, redirect")
            return redirect("/event/")

        template_context = get_context(request)
        # Attribution directe à l'event (en mémoire, pas en base)
        event.prices = prices
        template_context['product_max_per_user_reached'] = product_max_per_user_reached
        template_context['price_max_per_user_reached'] = price_max_per_user_reached
        template_context['event'] = event
        template_context['event_in_this_tenant'] = event_in_this_tenant
        template_context['event_payant'] = event_payant
        template_context['event_max_per_user_reached'] = event_max_per_user_reached
        template_context['places_restantes'] = places_restantes
        # Lu par le gabarit du skin faire_festival (vues/evenement.html).
        # / Read by the faire_festival skin template (vues/evenement.html).
        event.remaining_seats = places_restantes

        # On prépare les prix publiés pour le template (utilisé par le sélecteur de billet)
        # On s'assure que price.name n'est jamais None pour éviter les "undefined" en JS
        # Tri par poids du produit parent, puis par ordre du tarif, puis par prix
        # Sort by parent product weight, then by rate display order, then by price
        event.published_prices = Price.objects.filter(
            product__event=event,
            product__categorie_article__in=[Product.BILLET, Product.FREERES],
            publish=True,
            archived=False,
        ).order_by('product__poids', 'order', 'prix')
        for p in event.published_prices:
            if p.name is None:
                p.name = ""

            # Plafond du compteur de billets, affiche dans l'attribut `max`.
            # On prend le plus petit des plafonds qui s'appliquent vraiment :
            #   - les places encore disponibles sur l'evenement,
            #   - le maximum par personne du tarif,
            #   - le maximum par personne de l'evenement.
            # Les deux `max_per_user` sont facultatifs en base (null=True) et
            # `places_restantes` est None pour un evenement federe : on n'ajoute donc
            # que les plafonds reellement definis. Si aucun ne l'est, on laisse None,
            # et le gabarit n'ecrit alors aucun attribut `max`. Ne jamais laisser le
            # gabarit ecrire la chaine "None" : le composant bs-counter la lit comme
            # un plafond illimite (Number("None") vaut NaN).
            # / Ceiling for the ticket counter, rendered in the `max` attribute: the
            # smallest of the caps that actually apply. Only defined caps are
            # collected; None means no `max` attribute at all. The string "None"
            # must never be rendered: bs-counter reads it as unlimited (NaN).
            plafonds = []
            if places_restantes is not None:
                plafonds.append(places_restantes)
            if p.max_per_user:
                plafonds.append(p.max_per_user)
            if event.max_per_user:
                plafonds.append(event.max_per_user)
            p.max_billets = min(plafonds) if plafonds else None

        # L'evènement possède des sous évènement.
        # Pour l'instant : uniquement des ACTIONS
        if event.children.exists():
            template_context['action_total_jauge'] = event.children.all().aggregate(total_value=Sum('jauge_max'))[
                                                         'total_value'] or 0
            template_context['inscrits'] = Ticket.objects.filter(reservation__event__parent=event).count()

        # Bouton « Je veux être bénévole sur cet évènement » : un par planning bénévole
        # actif qui a un besoin à venir le jour de l'événement. Seulement pour un événement
        # du lieu (les plannings sont dans le schéma du lieu), module bénévolat activé,
        # et case cochée sur la fiche de l'événement.
        # / One "I want to volunteer" button per active planning with a need that day.
        plannings_benevoles_de_l_evenement = []
        invitation_benevolat_possible = (
            event_in_this_tenant
            and template_context["config"].module_benevolat
            and event.afficher_invitation_benevolat
        )
        if invitation_benevolat_possible:
            from booking.benevolat import plannings_qui_cherchent_du_monde_pour_l_evenement
            plannings_benevoles_de_l_evenement = plannings_qui_cherchent_du_monde_pour_l_evenement(event)
        template_context['plannings_benevoles_de_l_evenement'] = plannings_benevoles_de_l_evenement

        events_a_afficher = []
        dated_events, paginated_info, all_dates_list, all_tags_list, all_thematiques_list = EventMVT.federated_events_filter()
        for date_key, events in dated_events.items():
            for _event in events:
                if len(events_a_afficher)>=3:
                    break
                if event.pk == _event.pk:
                    continue
                events_a_afficher.append(_event)


        # event_a_venir = Event.objects.filter(archived=False, published=True).exclude(pk=event.pk)[:3]
        template_context["event_a_venir"] = events_a_afficher


        # Résolution du gabarit par le resolver unifié (CHANTIER-03).
        # / Unified skin resolver (skins migration).
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/evenement.html", template_context["skin_preview"])

        return render(request, template_path, context=template_context)

    @action(detail=True, methods=['POST'])
    def action_reservation(self, request, pk=None):
        event = get_object_or_404(Event, pk=pk)

        user = request.user
        action = get_object_or_404(Event, pk=request.data.get('action'), categorie=Event.ACTION)

        if Ticket.objects.filter(reservation__user_commande=user, reservation__event__in=event.children.all()).exists():
            messages.add_message(request, messages.ERROR,
                                 _("You have already checked for an action on this event."))
            return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

        if not user:
            messages.add_message(request, messages.ERROR, _("Please log in first."))
            return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

        validator = ReservationValidator(data={
            "email": user.email,
            "event": action.pk,
        }, context={'request': request})

        if not validator.is_valid():
            # Refus metier (jauge atteinte, quota par personne depasse, adhesion
            # manquante...) : ce n'est PAS une erreur applicative. En warning, la
            # LoggingIntegration de Sentry n'en fait qu'un breadcrumb au lieu d'une
            # alerte (event_level=ERROR par defaut). La personne est deja prevenue
            # par les messages ci-dessous. Meme arbitrage que pour l'API v1.
            # / Business refusal, not an app error. At warning level Sentry only
            # records a breadcrumb instead of raising an alert. Same call as API v1.
            logger.warning(f"ReservationViewset CREATE : validation refusee : {validator.errors}")
            for error in validator.errors:
                messages.add_message(request, messages.ERROR, f"{validator.errors[error][0]}")
            return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

        messages.add_message(request, messages.SUCCESS, _("Thank you! You are going to receive a validation email.."))
        return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

    @action(detail=True, methods=['POST'])
    def reservation(self, request, pk):
        # Vérification que l'évent existe bien sur ce tenant.
        # event = get_object_or_404(Event, slug=pk)
        logger.debug(f"Event Reservation : {request.data}")

        # La personne réserve toujours pour elle-même : l'email posté est remplacé
        # par celui du compte connecté (get_permissions exige IsAuthenticated).
        # .copy() garde les listes du QueryDict : extract_products lit la copie avec getlist.
        # / The person always books for themselves: the posted email is replaced
        # by the logged-in account's. .copy() keeps the QueryDict lists.
        donnees_de_la_reservation = request.data.copy()
        donnees_de_la_reservation["email"] = request.user.email
        validator = ReservationValidator(data=donnees_de_la_reservation, context={'request': request})

        if not validator.is_valid():
            # Meme arbitrage que dans action_reservation ci-dessus : un refus metier
            # n'est pas une erreur applicative, donc warning et pas d'alerte Sentry.
            # / Same call as in action_reservation above: a business refusal is not an
            # app error, so warning level and no Sentry alert.
            logger.warning(f"ReservationViewset CREATE : validation refusee : {validator.errors}")

            # Les erreurs s'affichent DANS le formulaire, sans recharger la page : la
            # personne garde tout ce qu'elle a saisi (e-mail, quantités, réponses).
            # HX-Retarget / HX-Reswap : htmx ne remplace que la zone #reservation-erreurs
            # du formulaire (commun/formulaires/reservation.html), pas le formulaire entier.
            # Statut 200 : htmx ignore le contenu d'une réponse 4xx.
            # / Errors are shown INSIDE the form, no reload: filled fields are kept.
            # Status 200: htmx ignores 4xx bodies.
            messages_d_erreur = []
            for liste_d_erreurs_du_champ in validator.errors.values():
                for erreur in liste_d_erreurs_du_champ:
                    messages_d_erreur.append(str(erreur))

            reponse_avec_les_erreurs = render(
                request,
                "commun/formulaires/reservation_erreurs.html",
                context={"messages_d_erreur": messages_d_erreur},
            )
            reponse_avec_les_erreurs["HX-Retarget"] = "#reservation-erreurs"
            reponse_avec_les_erreurs["HX-Reswap"] = "innerHTML"
            return reponse_avec_les_erreurs

        # Le formulaire est valide.
        # SI on a un besoin de paiement, on redirige vers :
        if validator.checkout_link:
            logger.debug("validator reservation OK, get checkout link -> redirect")
            return HttpResponseClientRedirect(validator.checkout_link)

        # Réservation sans paiement : elle est validée tout de suite.
        # La personne est connectée, son compte est donc activé.
        # / No payment needed: the booking is validated right away.
        messages.success(request, _("Réservation validée ! Vous pouvez accéder à vos billets depuis cette page."))
        return HttpResponseClientRedirect(reverse("my_account-my-reservations"))

    @action(detail=True, methods=['GET'])
    def stripe_return(self, request, pk, *args, **kwargs):
        # Le retour de stripe des users.
        # Il est possible que le update_checkout_status soit déja fait en post
        # par /api/webhook_stripe de ApiBillet.views.Webhook_stripe
        paiement_stripe = get_object_or_404(Paiement_stripe, uuid=pk)
        paiement_stripe.update_checkout_status()
        paiement_stripe.refresh_from_db()

        try:
            if paiement_stripe.status == Paiement_stripe.VALID or paiement_stripe.traitement_en_cours:
                messages.success(request,
                                 _('Payment confirmed. Tickets sent to your email. You can also view your tickets through "My account > Bookings".'))
            # Déja traité et validé.
            elif paiement_stripe.status == Paiement_stripe.PENDING:
                messages.add_message(request, messages.WARNING, _("Your payment is awaiting validation."))
            else:
                messages.add_message(request, messages.WARNING,
                                     _("An error has occurred, please contact the administrator."))
        except MessageFailure:
            # Surement un test unitaire, les messages plantent a travers la Factory Request
            pass
        except Exception as e:
            raise e

        # ex new method
        # paiement_stripe_refreshed = paiement_stripe_reservation_validator(request, paiement_stripe)

        if request.user.is_authenticated:
            return redirect('/my_account/')
        return redirect('/event/')

    @action(detail=True, methods=['GET'])
    def admin_show_event_detail(self, request, pk=None):
        """
        Fiche de détail d'un évènement dans l'admin : billets, formulaires dynamiques, filtres
        / Admin event detail: tickets, dynamic form answers, filters

        LOCALISATION : BaseBillet/views.py

        FLUX :
        1. Clic sur « Voir » dans la liste des évènements de l'admin
           (EventAdmin.event_detail_page_button, Administration/admin_tenant.py)
           ou sur le bouton en haut de la fiche d'un évènement (admin/event/change_form_before.html)
        2. Lien classique vers GET /event/<pk>/admin_show_event_detail/ : la vue rend la page
           complète admin/reservation/event_detail_page.html (gabarit de l'admin Unfold).
           Le bouton « retour » du navigateur ramène à la page précédente.
        3. Quand on change un filtre, le formulaire de filtres rappelle CETTE vue
           avec les filtres en paramètres GET, et l'en-tête HX-Target = "event-detail-results".
           On ne rend alors que le partial des résultats (les deux tableaux).

        FILTRES (tous facultatifs) :
        - email : « contient », sur l'email de la personne qui réserve
        - ticket_status : statut du billet (Ticket.SCAN_CHOICES)
        - question_<index> : réponse à une question du formulaire (voir _event_detail_form_questions)
        Les filtres email et questions choisissent des RÉSERVATIONS.
        Le filtre statut choisit des BILLETS. Les compteurs restent ceux de tout l'évènement.

        Les tableaux utilisent le composant Unfold unfold/components/table.html.
        Ce composant échappe chaque cellule : le HTML (liens, badges) est construit ici
        avec format_html ou render_to_string, qui échappent les données des acheteurs.

        DROITS : admin du lieu uniquement (voir get_permissions).
        """
        from unfold.widgets import INPUT_CLASSES, SELECT_CLASSES

        event = get_object_or_404(Event, pk=pk)

        # Toutes les réservations, avec leurs billets et leurs tarifs.
        # Prefetch évite une requête par ligne de tableau.
        # / All reservations with tickets and prices, without N+1 queries.
        tickets_with_price = Ticket.objects.select_related('pricesold__price__product')
        all_reservations_of_the_event = list(
            event.reservation.select_related('user_commande').prefetch_related(
                Prefetch('tickets', queryset=tickets_with_price),
            ).order_by('-datetime')
        )

        # Compteurs de tout l'évènement (ils ne dépendent pas des filtres).
        # / Counters for the whole event (they do not depend on filters).
        number_of_valid_tickets = 0
        number_of_scanned_tickets = 0
        number_of_canceled_tickets = 0
        number_of_pending_tickets = 0
        # Somme payée pour les billets valides (scannés ou non). Un billet offert compte 0.
        # / Amount paid for valid tickets (scanned or not). A free ticket counts 0.
        total_amount_of_valid_tickets = Decimal("0")
        for reservation in all_reservations_of_the_event:
            for ticket in reservation.tickets.all():
                if ticket.status in [Ticket.NOT_SCANNED, Ticket.SCANNED]:
                    number_of_valid_tickets += 1
                    total_amount_of_valid_tickets += ticket.paid()
                if ticket.status == Ticket.SCANNED:
                    number_of_scanned_tickets += 1
                if ticket.status == Ticket.CANCELED:
                    number_of_canceled_tickets += 1
                if ticket.status in [Ticket.CREATED, Ticket.NOT_ACTIV]:
                    number_of_pending_tickets += 1

        valid_tickets_percent = 0
        if event.jauge_max:
            valid_tickets_percent = min(100, round(number_of_valid_tickets * 100 / event.jauge_max))

        # Les questions du formulaire : une colonne et un filtre chacune.
        # / Form questions: one column and one filter each.
        form_questions = _event_detail_form_questions(event, all_reservations_of_the_event)

        # Lecture des filtres. Un filtre invalide est ignoré, la page s'affiche quand même.
        # / Read filters. An invalid filter is ignored, the page still renders.
        email_filter = ""
        ticket_status_filter = ""
        filters_serializer = EventDetailFiltersSerializer(data=request.GET)
        if filters_serializer.is_valid():
            email_filter = filters_serializer.validated_data.get('email', '').strip().lower()
            ticket_status_filter = filters_serializer.validated_data.get('ticket_status', '')
        question_filters = _read_question_filters(request, form_questions)

        filters_are_active = bool(email_filter or ticket_status_filter or question_filters)

        # Au premier chargement de la page, si aucun filtre n'est actif, on affiche seulement les billets actif et non scanné.
        if not request.htmx and not filters_are_active:
            ticket_status_filter=Ticket.NOT_SCANNED

        # Les réservations qui passent les filtres email et questions.
        # / Reservations matching the email and question filters.
        matching_reservations = []
        for reservation in all_reservations_of_the_event:
            if _reservation_matches_filters(reservation, email_filter, question_filters):
                matching_reservations.append(reservation)

        # Les billets de ces réservations, filtrés par statut si demandé.
        # / Tickets of these reservations, filtered by status if asked.
        matching_tickets = []
        for reservation in matching_reservations:
            for ticket in reservation.tickets.all():
                if ticket_status_filter and ticket.status != ticket_status_filter:
                    continue
                matching_tickets.append(ticket)

        # Seules les réservations qui ont répondu vont dans le tableau des réponses.
        # / Only reservations with answers go in the answers table.
        matching_reservations_with_answers = []
        for reservation in matching_reservations:
            answers_are_a_dict = isinstance(reservation.custom_form, dict)
            if answers_are_a_dict and reservation.custom_form:
                matching_reservations_with_answers.append(reservation)

        ticket_status_choices = []
        for status_code, status_label in Ticket.SCAN_CHOICES:
            ticket_status_choices.append({
                "value": status_code,
                "label": status_label,
                "selected": status_code == ticket_status_filter,
            })

        context = {
            "event": event,
            "number_of_valid_tickets": number_of_valid_tickets,
            "number_of_scanned_tickets": number_of_scanned_tickets,
            "number_of_canceled_tickets": number_of_canceled_tickets,
            "number_of_pending_tickets": number_of_pending_tickets,
            "total_amount_of_valid_tickets": total_amount_of_valid_tickets,
            "valid_tickets_percent": valid_tickets_percent,
            "form_questions": form_questions,
            "email_filter": filters_serializer.initial_data.get('email', ''),
            "ticket_status_choices": ticket_status_choices,
            "filters_are_active": filters_are_active,
            "number_of_matching_reservations": len(matching_reservations),
            "number_of_matching_tickets": len(matching_tickets),
            "tickets_table": _build_tickets_table(matching_tickets),
            "form_answers_table": _build_form_answers_table(form_questions, matching_reservations_with_answers),
            # Classes CSS des champs de formulaire d'Unfold : les filtres ont l'allure native.
            # / Unfold form field CSS classes: filters look native.
            "unfold_input_classes": " ".join(INPUT_CLASSES),
            "unfold_select_classes": " ".join(SELECT_CLASSES),
        }

        # Requête d'un filtre : on ne renvoie que la zone des résultats.
        # / Filter request: only the results area is returned.
        request_comes_from_filters = request.headers.get('HX-Target') == 'event-detail-results'
        if request_comes_from_filters:
            return render(request, "admin/reservation/partials/event_detail_results.html", context=context)

        # Navigation classique : la page complète, dans le gabarit de l'admin Unfold.
        # each_context remplit la barre latérale et l'en-tête de l'admin.
        # / Normal navigation: the full page, in the Unfold admin layout.
        from Administration.admin.site import staff_admin_site
        full_page_context = {
            **staff_admin_site.each_context(request),
            "title": event.name,
            **context,
        }
        return render(request, "admin/reservation/event_detail_page.html", context=full_page_context)


# ---------------------------------------------------------------------------
# Fiche de détail admin d'un évènement : fonctions d'aide de admin_show_event_detail
# / Admin event detail page: helpers of admin_show_event_detail
# ---------------------------------------------------------------------------

class EventDetailFiltersSerializer(serializers.Serializer):
    """
    Valide les filtres fixes de la fiche de détail admin d'un évènement.
    Les filtres de questions (question_<index>) dépendent de l'évènement :
    ils sont validés par _read_question_filters.
    / Validates the fixed filters. Question filters are validated by _read_question_filters.
    """
    email = serializers.CharField(required=False, allow_blank=True, max_length=200)
    ticket_status = serializers.ChoiceField(choices=Ticket.SCAN_CHOICES, required=False, allow_blank=True)


# Types de questions filtrées par une liste de choix.
# / Question types filtered with a choice list.
FORM_FIELD_TYPES_WITH_CHOICES = ['SS', 'SR', 'MS']
FORM_FIELD_TYPE_BOOLEAN = 'BL'


def _event_detail_form_questions(event, reservations):
    """
    Liste les questions du formulaire des produits de l'évènement, dans l'ordre d'affichage.
    / Lists the form questions of the event's products, in display order.

    Chaque question est un dict :
    - index : sa position (sert au nom du filtre « question_<index> »)
    - label : le libellé affiché
    - keys : les clés possibles dans le JSON des réponses (libellé ET slug)
    - filter_kind : "choice" (liste d'options), "boolean" (oui/non) ou "text" (contient)
    - options : les options pour un filtre "choice"

    Les réponses sont rangées sous le LIBELLÉ de la question
    (build_custom_form_from_request, BaseBillet/validators.py), ou sous sa clé (slug)
    pour les anciennes réponses : on accepte les deux.
    Une réponse à une question supprimée depuis garde sa question, à la fin, en filtre texte.
    """
    form_questions = []
    known_answer_keys = set()

    products_of_the_event = event.products.prefetch_related('form_fields')
    for product in products_of_the_event:
        for form_field in product.form_fields.all().order_by('order'):
            question_label = (form_field.label or '').strip() or form_field.name
            if question_label in known_answer_keys:
                continue

            filter_kind = "text"
            options = []
            if form_field.field_type in FORM_FIELD_TYPES_WITH_CHOICES and form_field.options:
                filter_kind = "choice"
                for option in form_field.options:
                    options.append(str(option))
            if form_field.field_type == FORM_FIELD_TYPE_BOOLEAN:
                filter_kind = "boolean"

            form_questions.append({
                "index": len(form_questions),
                "label": question_label,
                "keys": [question_label, form_field.name],
                "filter_kind": filter_kind,
                "options": options,
                "selected_value": "",
            })
            known_answer_keys.add(question_label)
            known_answer_keys.add(form_field.name)

    # Questions supprimées depuis : leurs clés existent encore dans les réponses.
    # / Deleted questions: their keys still exist in the answers.
    for reservation in reservations:
        if not isinstance(reservation.custom_form, dict):
            continue
        for answer_key in reservation.custom_form.keys():
            if answer_key in known_answer_keys:
                continue
            form_questions.append({
                "index": len(form_questions),
                "label": answer_key,
                "keys": [answer_key],
                "filter_kind": "text",
                "options": [],
                "selected_value": "",
            })
            known_answer_keys.add(answer_key)

    return form_questions


def _read_question_filters(request, form_questions):
    """
    Lit les filtres « question_<index> » envoyés en GET.
    / Reads the "question_<index>" GET filters.

    Une valeur qui n'est pas une option de la question est ignorée.
    Le paramètre d'une question inconnue n'est jamais lu.
    La valeur gardée est aussi posée dans question["selected_value"] pour réafficher le filtre.

    :return: liste de (question, valeur_du_filtre)
    """
    question_filters = []
    for question in form_questions:
        parameter_name = f"question_{question['index']}"
        filter_value = request.GET.get(parameter_name, '').strip()[:200]
        if not filter_value:
            continue

        if question["filter_kind"] == "choice" and filter_value not in question["options"]:
            continue
        if question["filter_kind"] == "boolean" and filter_value not in ["oui", "non"]:
            continue

        question["selected_value"] = filter_value
        question_filters.append((question, filter_value))
    return question_filters


def _reservation_matches_filters(reservation, email_filter, question_filters):
    """
    Vrai si la réservation passe le filtre email ET tous les filtres de questions.
    / True if the reservation matches the email filter AND every question filter.
    """
    from BaseBillet.templatetags.tibitags import format_answer

    if email_filter:
        buyer_email = (reservation.user_commande.email or '').lower()
        if email_filter not in buyer_email:
            return False

    answers = reservation.custom_form
    if not isinstance(answers, dict):
        answers = {}

    for question, filter_value in question_filters:
        # Cherche la réponse sous le libellé, puis sous le slug.
        # / Looks for the answer under the label, then under the slug.
        answer = None
        for answer_key in question["keys"]:
            if answer_key in answers:
                answer = answers[answer_key]
                break
        if answer is None:
            return False

        if question["filter_kind"] == "choice":
            # Choix multiple : la réponse est une liste, l'option doit en faire partie.
            # / Multiple choice: the answer is a list, the option must be in it.
            if isinstance(answer, list):
                answers_as_text = []
                for one_answer in answer:
                    answers_as_text.append(str(one_answer))
                if filter_value not in answers_as_text:
                    return False
            elif str(answer) != filter_value:
                return False

        elif question["filter_kind"] == "boolean":
            wanted_answer = filter_value == "oui"
            if bool(answer) != wanted_answer:
                return False

        else:
            answer_as_text = str(format_answer(answer)).lower()
            if filter_value.lower() not in answer_as_text:
                return False

    return True


# Couleur du badge Unfold (unfold/helpers/label.html) pour chaque statut de billet.
# / Unfold badge color for each ticket status.
TICKET_STATUS_TO_UNFOLD_LABEL_TYPE = {
    Ticket.SCANNED: "success",
    Ticket.NOT_SCANNED: "info",
    Ticket.CANCELED: "danger",
    Ticket.CREATED: "warning",
    Ticket.NOT_ACTIV: "warning",
}


def _build_tickets_table(tickets):
    """
    Données du tableau des billets, au format du composant unfold/components/table.html.
    / Tickets table data, in the unfold/components/table.html format.

    Pas de colonne « nom » : si un lieu a besoin du nom des personnes,
    c'est une question de son formulaire personnalisé.
    """
    from django.template.loader import render_to_string
    from django.utils.formats import date_format

    headers = [_("Email"), _("Tarif"), _("Statut"), _("Moyen de paiement"), _("Montant"), _("Réservé le"), _("Scan")]
    rows = []
    for ticket in tickets:
        ticket_admin_url = reverse("staff_admin:BaseBillet_ticket_change", args=[ticket.pk])
        email_cell = format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500" data-testid="admin-event-detail-ticket-link">{}</a>',
            ticket_admin_url,
            ticket.reservation.user_commande.email,
        )

        price_cell = "—"
        if ticket.pricesold:
            price_cell = f"{ticket.pricesold.price.product.name} — {ticket.pricesold.price.name}"

        status_cell = render_to_string("unfold/helpers/label.html", {
            "text": ticket.get_status_display(),
            "type": TICKET_STATUS_TO_UNFOLD_LABEL_TYPE.get(ticket.status, ""),
        })

        payment_method_cell = ticket.get_payment_method_display() or "—"
        booking_date_cell = date_format(timezone.localtime(ticket.reservation.datetime), "d/m/Y H:i")

        rows.append({
            "cols": [
                email_cell, price_cell, status_cell, payment_method_cell, ticket.paid(), booking_date_cell,
                _build_scan_buttons_cell(ticket),
            ],
            "attrs": {"data-testid": "admin-event-detail-ticket-row"},
        })
    return {"headers": headers, "rows": rows}


def _build_scan_buttons_cell(ticket):
    """
    Cellule « Scan » du tableau des billets : les mêmes boutons que la colonne « Scan »
    de la liste des billets (TicketAdmin.scan, Administration/admin_tenant.py).
    / "Scan" cell of the tickets table: same buttons as the ticket list's "Scan" column.

    - « SCAN 1 » scanne ce billet.
    - « SCAN N » scanne tous les billets de la réservation. Il n'apparaît que si
      la réservation a plusieurs billets.
    Un billet déjà scanné, annulé ou en attente n'a pas de bouton.

    FLUX : clic -> GET staff_admin:ticket-scann (TicketAdmin.scanner) -> le billet
    passe en « scanné » -> retour à la page précédente (HTTP_REFERER), donc à la
    fiche avec ses filtres.
    / Flow: click -> TicketAdmin.scanner -> ticket scanned -> back to the detail page.

    reservation.tickets.all() est préchargé par la vue : pas de requête par ligne.
    / reservation.tickets.all() is prefetched by the view: no query per row.
    """
    if ticket.status != Ticket.NOT_SCANNED:
        return "—"

    scan_url = reverse("staff_admin:ticket-scann", args=[ticket.pk])
    button_classes = "bg-primary-600 rounded-default px-3 py-1 text-sm font-medium whitespace-nowrap"

    scan_one_button = format_html(
        '<a href="{}" class="{}" style="color: #ffffff;" data-testid="admin-event-detail-scan-one">{}</a>',
        scan_url,
        button_classes,
        _("SCAN 1"),
    )

    number_of_tickets_in_reservation = len(ticket.reservation.tickets.all())
    if number_of_tickets_in_reservation <= 1:
        return scan_one_button

    scan_all_button = format_html(
        '<a href="{}?all=True" class="{}" style="color: #ffffff;" data-testid="admin-event-detail-scan-all">{} {}</a>',
        scan_url,
        button_classes,
        _("SCAN"),
        number_of_tickets_in_reservation,
    )
    return format_html('<span class="flex flex-row gap-2">{} {}</span>', scan_one_button, scan_all_button)


def _build_form_answers_table(form_questions, reservations_with_answers):
    """
    Données du tableau des réponses : une colonne par question, une ligne par réservation.
    / Answers table data: one column per question, one row per reservation.
    """
    from BaseBillet.templatetags.tibitags import format_answer

    headers = [_("Réservation"), _("Billets")]
    for question in form_questions:
        headers.append(question["label"])

    rows = []
    for reservation in reservations_with_answers:
        reservation_admin_url = reverse("staff_admin:BaseBillet_reservation_change", args=[reservation.pk])
        reservation_cell = format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500" data-testid="admin-event-detail-reservation-link">{}</a>',
            reservation_admin_url,
            reservation.user_commande.email,
        )
        cells = [reservation_cell, len(reservation.tickets.all())]

        for question in form_questions:
            answer = None
            for answer_key in question["keys"]:
                if answer_key in reservation.custom_form:
                    answer = reservation.custom_form[answer_key]
                    break

            if answer is True:
                cells.append(_("Oui"))
            elif answer is False:
                cells.append(_("Non"))
            elif answer is None or answer == "" or answer == []:
                cells.append("—")
            else:
                cells.append(format_answer(answer))

        rows.append({
            "cols": cells,
            "attrs": {"data-testid": "admin-event-detail-form-answer-row"},
        })
    return {"headers": headers, "rows": rows}


class Badge(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication, ]

    def list(self, request: HttpRequest):
        template_context = get_context(request)
        template_context["badges"] = Product.objects.filter(categorie_article=Product.BADGE, publish=True)
        template_context["account_tab"] = "punchclock"


        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/punchclock.html", template_context["skin_preview"])

        return render(request, template_path, context=template_context)

    @action(detail=True, methods=['GET'])
    def badge_in(self, request: HttpRequest, pk):
        product = get_object_or_404(Product, uuid=pk)
        user = request.user
        fedowAPI = FedowAPI()
        transaction = fedowAPI.badge.badge_in(user, product)

        messages.add_message(request, messages.SUCCESS, _("Check in registered!"))

        # Résolution du gabarit par le resolver unifié.
        # / Unified skin resolver.
        from pages.services import gabarit_skin
        template_path = gabarit_skin("vues/compte/partials/badge_switch.html")

        # Le produit sert à rendre un id unique par badge (V2 : "badgeOut-<pk>").
        # Le partial classic n'utilise pas la clé : sans effet pour les autres skins.
        # / The product gives each badge a unique id (V2); classic ignores the key.
        return render(request, template_path, context={'product': product})

    @action(detail=False, methods=['GET'])
    def check_out(self, request: HttpRequest):
        template_context = get_context(request)
        fedowAPI = FedowAPI()
        messages.add_message(request, messages.SUCCESS, _("Check out registered!"))
        return HttpResponseClientRedirect(request.headers.get('Referer', '/'))

    def get_permissions(self):
        if self.action in ['retrieve']:
            permission_classes = [permissions.IsAuthenticated]
        else:
            permission_classes = [permissions.AllowAny]
        return [permission() for permission in permission_classes]


class AnnulationAdhesionSerializer(serializers.Serializer):
    """
    Valide le POST du formulaire « Annuler l'adhésion » de l'admin.
    / Validates the POST of the admin "Cancel membership" form.

    LOCALISATION : BaseBillet/views.py (utilisé par MembershipMVT.cancel)

    CHAMPS :
    - `with_credit_note` : le bouton cliqué, « Annuler avec avoir » (1) ou « sans
      avoir » (0) ;
    - `moyen_rembourse` : « Remboursé par » (espèces, CB, chèque, virement), ou vide ;
    - `resilier_abonnement_stripe` : la case « Résilier aussi l'abonnement Stripe ».

    CONTEXTE : `moyen_rembourse_obligatoire` vaut True quand le formulaire affiche le
    champ « Remboursé par » (dernier paiement hors Stripe, avec de l'argent à rendre).
    Le moyen est alors exigé pour « Annuler avec avoir », jamais pour « sans avoir ».
    / The method is required for "with credit note" only when the form shows the field.
    """

    with_credit_note = serializers.BooleanField(required=False, default=False)
    moyen_rembourse = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    resilier_abonnement_stripe = serializers.BooleanField(required=False, default=False)

    def validate_moyen_rembourse(self, moyen_recu):
        if moyen_recu == "":
            return moyen_recu
        if moyen_recu not in MOYENS_DU_CHAMP_REMBOURSE_PAR:
            raise serializers.ValidationError(_("Moyen de remboursement inconnu."))
        return moyen_recu

    def validate(self, donnees):
        moyen_obligatoire = self.context.get("moyen_rembourse_obligatoire", False)
        moyen_manquant = donnees["moyen_rembourse"] == ""
        if donnees["with_credit_note"] and moyen_obligatoire and moyen_manquant:
            raise serializers.ValidationError(
                {
                    "moyen_rembourse": _(
                        "Choisissez le moyen par lequel l'argent est rendu."
                    )
                }
            )
        return donnees


class MembershipMVT(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication, ]

    def create(self, request):
        # Seulement les noms des champs : les valeurs contiennent l'e-mail et le nom.
        # / Field names only: the values hold the email and the name.
        logger.info(f"new membership : champs {list(request.data.keys())}")

        # La personne adhère toujours pour elle-même : l'email posté est remplacé
        # par celui du compte connecté (get_permissions exige IsAuthenticated).
        # / The person always joins for themselves: the posted email is replaced
        # by the logged-in account's.
        donnees_de_l_adhesion = request.data.copy()
        donnees_de_l_adhesion["email"] = request.user.email
        membership_validator = MembershipValidator(data=donnees_de_l_adhesion, context={'request': request})
        if not membership_validator.is_valid():
            # Validation d'entree echouee (souvent un bot qui POST le formulaire vide ou partiel).
            # Ce n'est pas une erreur serveur : on logge en info, pas en warning, pour ne pas
            # generer de bruit dans Sentry sur une soumission invalide attendue.
            # / Failed input validation (often a bot posting an empty/partial form). Not a server error.
            logger.info(f"Membership create — validation refusee : {membership_validator.errors}")

            # Les erreurs s'affichent DANS le formulaire, sans recharger la page : la
            # personne garde sa saisie. HX-Retarget envoie le partiel dans la zone
            # #adhesion-erreurs du pied du formulaire (commun/adhesion/form.html).
            # / Errors are shown inside the form, without reloading: input is kept.
            messages_d_erreur = []
            for liste_d_erreurs_du_champ in membership_validator.errors.values():
                for erreur in liste_d_erreurs_du_champ:
                    messages_d_erreur.append(str(erreur))
            reponse_avec_les_erreurs = render(
                request,
                "commun/formulaires/reservation_erreurs.html",
                context={"messages_d_erreur": messages_d_erreur},
            )
            reponse_avec_les_erreurs["HX-Retarget"] = "#adhesion-erreurs"
            reponse_avec_les_erreurs["HX-Reswap"] = "innerHTML"
            return reponse_avec_les_erreurs

        # Le formulaire est valide.
        if membership_validator.price.manual_validation:
            # Dans le cas d'une validation manuelle, on affiche un message dans l'offcanvas via un template partiel
            membership: Membership = membership_validator.membership
            context = {'membership': membership}
            return render(request, "commun/adhesion/pending_manual_validation.html", context=context)

        # Le lien de paiement a été généré, on envoi sur Stripe
        elif membership_validator.checkout_stripe_url:
            return HttpResponseClientRedirect(membership_validator.checkout_stripe_url)

        # Adhésion gratuite (montant 0€) : validée directement sans passer par Stripe
        # Free membership (0€ amount): validated directly, no Stripe redirect
        elif membership_validator.membership.status == Membership.ONCE:
            membership: Membership = membership_validator.membership
            context = {'membership': membership}
            return render(request, "commun/adhesion/free_confirmed.html", context=context)

        else:
            msg = "Une erreur lors de la gestion de vos adhésion est survenue, merci de contacter un administrateur."
            logger.error(f"MembershipViewset ERROR {msg} : {uuid_court(membership_validator.membership.pk)}")
            raise ValueError(msg)

    def list(self, request: HttpRequest):
        template_context = get_context(request)

        # Récupération de tout les produits adhésions de la fédération
        tenants = [fed.tenant for fed in FederatedPlace.objects.filter(membership_visible=True)]
        federated_tenant_dict = []
        for tenant in tenants:
            with tenant_context(tenant):
                config = Configuration.get_solo()
                federated_tenant_dict.append({
                    'name': config.organisation,
                    'short_description': config.short_description,
                    'domain': tenant.get_primary_domain().domain,
                    'img_url': config.img.hdr.url if config.img else None,
                })

        template_context['federated_tenants'] = federated_tenant_dict
        products = MembershipProduct.objects.filter(
            publish=True,
            prices__publish=True
        ).distinct().prefetch_related('tag')

        for product in products:
            # Les tarifs en points ou en temps se vendent a la caisse seulement :
            # ils ne comptent pas dans le prix affiche en euros.
            # / Points or time prices are sold at the POS only: not an euro price.
            # libelle_prix() les met de cote lui-meme.
            # / libelle_prix() sets them aside itself.
            prices = product.prices.filter(archived=False, publish=True)
            product.libelle_prix = libelle_prix(prices, TYPE_ADHESION)

        template_context['products'] = products

        # On utilise le template par "défaut" adhésion, sauf si le module booking est activé, dans ce cas là on change de template
        template_path = "vues/adhesions.html"
        config = Configuration.get_solo()

        # Le paramètre GET "open" (optionnel) contient l'uuid d'un produit d'adhésion à ouvrir directement au chargement de la page
        # On vérifie que le produit adhésion exist, puis c'est le JS qui gère l'ouverture
        # On renvoie l'uuid LU EN BASE, jamais la valeur reçue : elle est écrite dans
        # un sélecteur JavaScript (commun/partials/ouvrir_adhesion_demandee.html).
        # / Return the uuid read from the database, never the received value.
        open_membership = None
        uuid_demande = request.GET.get('open', '')
        try:
            uuid_valide = uuid.UUID(uuid_demande)
        except ValueError:
            uuid_valide = None
        if uuid_valide is not None:
            produit_demande = MembershipProduct.objects.filter(pk=uuid_valide).first()
            if produit_demande is not None:
                open_membership = str(produit_demande.uuid)

        template_context["open_membership"] = open_membership

        # Résolution du gabarit par le resolver unifié (CHANTIER-04).
        # / Unified skin resolver (skins migration).
        from pages.services import gabarit_skin
        template_path_skin = gabarit_skin(template_path, template_context["skin_preview"])

        return render(
            request,
            template_path_skin,
            context=template_context,
        )

    @action(detail=False, methods=['GET'])
    def embed(self, request):
        template_context = get_context(request)
        template_context['products'] = MembershipProduct.objects.filter(publish=True).prefetch_related('tag')
        template_context['embed'] = True
        # CHANTIER-04 : l'embed suivait TOUJOURS le look reunion (chemin en dur).
        # Il suit désormais le skin du tenant, comme la page adhésions normale.
        # / The embed iframe now follows the tenant skin instead of a hardcoded path.
        from pages.services import gabarit_skin
        response = render(
            request, gabarit_skin("vues/adhesions.html", template_context["skin_preview"]),
            context=template_context,
        )
        # Pour rendre la page dans un iframe, on vide le header X-Frame-Options pour dire au navigateur que c'est ok.
        response['X-Frame-Options'] = ''
        return response

    def get_federated_membership_url(self, uuid=uuid):
        config = Configuration.get_solo()
        # Récupération de tous les évènements de la fédération
        tenants = [tenant for tenant in config.federated_with.all()]
        tenants.append(connection.tenant)
        for tenant in set(tenants):
            with tenant_context(tenant):
                try:
                    product = MembershipProduct.objects.get(uuid=uuid, publish=True)
                    url = f"https://{tenant.get_primary_domain().domain}/memberships/{product.uuid}"
                    return url
                except Product.DoesNotExist:
                    continue

        return False

    def retrieve(self, request, pk):
        '''
        La fonction qui va chercher le formulaire d'inscription.
        - Redirige vers le bon tenant si il faut
        - Renvoie une page 404 personnalisée si le produit n'existe pas
        '''
        try:
            # On essaye sur ce tenant :
            product = MembershipProduct.objects.get(uuid=pk, publish=True)
            context = get_context(request)
            context['product'] = product

            # On prépare les prix publiés pour le template.
            # Un tarif en points ou en temps se vend a la caisse seulement : le
            # site ne le propose pas (il serait paye en euros par Stripe).
            # / Published prices. A points or time price is POS-only: never online.
            published_prices = product.prices.filter(
                publish=True, archived=False, asset__isnull=True, non_fiduciaire=False
            ).order_by('order', 'prix')
            context['published_prices'] = published_prices
            context['published_prices_count'] = published_prices.count()

            # On check que l'user n'a pas déja prix un abonnement limité
            price_max_per_user_reached = []
            if request.user.is_authenticated:
                if product.max_per_user_reached(user=request.user):
                    return render(request, "commun/adhesion/already_has_membership.html", context=context)

                # Vérification des limites par tarif (Price)
                # / Check per-rate (Price) limits
                for price in published_prices:
                    if price.max_per_user_reached(user=request.user):
                        price_max_per_user_reached.append(price)

            context['price_max_per_user_reached'] = price_max_per_user_reached

            # Pré-remplissage du formulaire dynamique si l'user a déjà une adhésion avec custom_form
            # Pre-fill dynamic form if user already has a membership with custom_form data
            prefill = {}
            if request.user.is_authenticated:
                # On cherche la dernière adhésion de cet user pour ce produit qui a un custom_form rempli
                # Find the most recent membership for this product that has custom_form data
                last_membership = (
                    Membership.objects
                    .filter(
                        user=request.user,
                        price__product=product,
                        custom_form__isnull=False,
                    )
                    .exclude(custom_form={})
                    .order_by('-date_added')
                    .first()
                )
                if last_membership:
                    # On construit un dict name → valeur pour le template
                    # Le JSON stocke avec le label comme clé, mais le template utilise field.name
                    # Build a name → value mapping for the template
                    # JSON stores with label as key, but template inputs use field.name
                    stored_data = last_membership.custom_form
                    for field in product.form_fields.all():
                        label_key = (field.label or '').strip() or field.name
                        if label_key in stored_data:
                            prefill[field.name] = stored_data[label_key]

            context['prefill'] = prefill

            # On teste la presence reelle d'une cle (truthiness) et pas "is not None" :
            # un CharField vide via le form admin vaut '' (pas None), ce qui passerait
            # "is not None" a tort et afficherait le switch newsletter sans config.
            # / Truthiness check: an empty CharField is '' (not None) when blanked via admin.
            context["newsletter_active"] = bool(GhostConfig.get_solo().ghost_key) or bool(BrevoConfig.get_solo().api_key)

            return render(request, "commun/adhesion/form.html", context=context)

        except Product.DoesNotExist:
            try:
                # Il est possible que ça soit sur un autre tenant ?
                url = self.get_federated_membership_url(uuid=pk)
                if url:
                    return HttpResponseClientRedirect(url)
                else:
                    # Si le produit n'existe pas dans les tenants fédérés, on affiche la page 404 personnalisée
                    context = get_context(request)
                    return render(request, "commun/adhesion/404.html", context=context, status=404)
            except Exception:
                # En cas d'erreur lors de la recherche dans les tenants fédérés, on affiche la page 404 personnalisée
                context = get_context(request)
                return render(request, "commun/adhesion/404.html", context=context, status=404)
        except Exception:
            # Pour toute autre erreur, on affiche la page 404 personnalisée
            context = get_context(request)
            return render(request, "commun/adhesion/404.html", context=context, status=404)

    @action(detail=True, methods=['GET'])
    def get_checkout_for_membership(self, request, pk):
        """
        Redirige l'utilisateur vers le checkout Stripe pour payer son adhesion.
        Lien recu par email apres validation manuelle par un admin.
        / Redirects user to Stripe checkout for membership payment.

        LOCALISATION : BaseBillet/views.py

        Protection contre les doubles paiements :
        - Si une session Stripe est encore ouverte, on reutilise l'URL existante.
        - Si l'utilisateur a deja valide son prelevement (SEPA en cours),
          on affiche une page d'information au lieu de creer un nouveau checkout.
        - Sinon, on cree un nouveau checkout normalement.

        FLUX :
        1. Recoit GET depuis le lien email envoye par send_membership_payment_link_user
        2. Cherche un Paiement_stripe existant lie a cette adhesion
        3. Si trouve : verifie le statut de la session Stripe
        4. Redirige vers Stripe ou affiche une page d'info
        """
        # On récupère l'adhésion SANS filtrer sur le statut. Cela permet
        # d'afficher un message clair selon l'état de l'adhésion, au lieu du
        # 404 JSON brut renvoyé auparavant par get_object_or_404.
        # / Fetch the membership WITHOUT a status filter, so we can show a clear
        # message depending on its state, instead of the previous raw JSON 404.
        try:
            membership = Membership.objects.get(uuid=uuid.UUID(pk))
        except (Membership.DoesNotExist, ValueError):
            context = get_context(request)
            return render(
                request,
                "fonctionnel/adhesion/payment_link_invalid.html",
                context=context,
                status=404,
            )

        context = get_context(request)
        context['membership'] = membership

        # Adhésion déjà payée (CB) ou active (abonnement) : plus rien à payer.
        # / Membership already paid (card) or active (subscription): nothing to pay.
        if membership.status in [Membership.ONCE, Membership.AUTO]:
            return render(
                request,
                "fonctionnel/adhesion/payment_already_done.html",
                context=context,
            )

        # Paiement déjà soumis, débit en cours (SEPA jusqu'à 14 jours).
        # On ne recrée surtout PAS de checkout : ce serait un 2e prélèvement.
        # / Payment already submitted, debit pending (SEPA up to 14 days).
        # We must NOT recreate a checkout: it would be a 2nd debit.
        if membership.status == Membership.PAYMENT_PENDING:
            return render(
                request,
                "fonctionnel/adhesion/payment_already_pending.html",
                context=context,
            )

        # Adhésion annulée, ou lien reçu avant validation admin : lien inactif.
        # / Cancelled membership, or link used before admin validation: dead link.
        if membership.status != Membership.ADMIN_VALID:
            return render(
                request,
                "fonctionnel/adhesion/payment_link_invalid.html",
                context=context,
                status=409,
            )

        # À partir d'ici : statut ADMIN_VALID, on peut créer/réutiliser un checkout.
        # / From here: ADMIN_VALID status, we can create/reuse a checkout.

        # Chercher un paiement Stripe deja en cours pour cette adhesion
        # On filtre sur PENDING et OPEN : ce sont les statuts avant encaissement
        # / Look for an existing pending Stripe payment for this membership
        paiement_stripe_existant = membership.stripe_paiement.filter(
            status__in=[Paiement_stripe.PENDING, Paiement_stripe.OPEN],
            checkout_session_id_stripe__isnull=False,
        ).order_by('-order_date').first()

        if paiement_stripe_existant:
            try:
                # Interroger l'API Stripe pour connaitre l'etat reel de la session
                # / Query Stripe API to get the real session status
                stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
                config = Configuration.get_solo()
                session_stripe = stripe.checkout.Session.retrieve(
                    paiement_stripe_existant.checkout_session_id_stripe,
                    stripe_account=config.get_stripe_connect_account(),
                )

                # Cas 1 : Session encore ouverte — on reutilise l'URL
                # L'utilisateur n'a pas encore rempli le formulaire de paiement
                # / Case 1: Session still open — reuse the URL
                if session_stripe.status == 'open' and session_stripe.url:
                    logger.info(
                        f"get_checkout_for_membership : reutilisation session existante {session_stripe.id}")
                    return redirect(session_stripe.url)

                # Cas 2 : Session "complete" — l'utilisateur a deja valide son paiement
                # Pour le SEPA, le prelevement peut prendre jusqu'a 14 jours.
                # On ne doit PAS creer un nouveau checkout.
                # / Case 2: Session "complete" — user already submitted payment (SEPA pending)
                if session_stripe.status == 'complete':
                    logger.info(
                        f"get_checkout_for_membership : session {session_stripe.id} deja completee, "
                        f"paiement en cours de traitement")
                    context = get_context(request)
                    context['membership'] = membership
                    return render(
                        request,
                        "fonctionnel/adhesion/payment_already_pending.html",
                        context=context,
                    )

                # Cas 3 : Session expiree cote Stripe — on marque et on repart
                # / Case 3: Session expired on Stripe side — mark and create new one
                logger.info(
                    f"get_checkout_for_membership : session {session_stripe.id} "
                    f"status={session_stripe.status}, on en cree une nouvelle")
                paiement_stripe_existant.status = Paiement_stripe.EXPIRE
                paiement_stripe_existant.save(update_fields=['status'])

            except Exception as e:
                # Erreur API Stripe : en cas de doute, on NE recrée PAS de
                # checkout (cela pourrait générer un 2e prélèvement). On affiche
                # la page "paiement en cours". L'adhérent réessaiera plus tard si
                # le paiement n'avait pas abouti ; aucun risque de doublon.
                # / Stripe API error: when in doubt, do NOT recreate a checkout
                # (risk of a 2nd debit). Show the "payment pending" page instead.
                logger.warning(
                    f"get_checkout_for_membership : erreur recuperation session Stripe, "
                    f"affichage page paiement en cours (pas de nouveau checkout) : {e}")
                return render(
                    request,
                    "fonctionnel/adhesion/payment_already_pending.html",
                    context=context,
                )

        # Aucun paiement existant ou session expiree : on cree un nouveau checkout
        # / No existing payment or expired session: create a new checkout
        checkout_url = MembershipValidator.get_checkout_stripe(membership)
        logger.info(f"get_checkout_for_membership : nouveau checkout {checkout_url}")
        return redirect(checkout_url)
        # return HttpResponseClientRedirect(checkout_url)

    @action(detail=True, methods=['POST'])
    def admin_accept(self, request, pk):
        """
        Valide une adhésion en attente et envoie le lien de paiement par email.
        / Validates a pending membership and sends the payment link by email.

        LOCALISATION : BaseBillet/views.py — MembershipMVT

        FLUX :
        - Statut AW (1re validation) : passe en ADMIN_VALID + envoie le mail de paiement
        - Statut AV (renvoi)         : ne change pas le statut, renvoie juste le mail
        - Autres statuts             : avertissement + redirection

        Utilise uuid comme pk (non standard — historique). Ne pas modifier.
        / Uses uuid as pk (non-standard — legacy). Do not modify.

        DROITS : vérifiés par get_permissions (TenantAdminPermission), avant la vue.
        / Rights: checked by get_permissions (TenantAdminPermission), before the view.

        DÉPENDANCES :
        - Celery : send_membership_payment_link_user (BaseBillet/tasks.py)
        - Template : admin/membership/partials/admin_accept_success.html
        """
        membership = get_object_or_404(Membership, uuid=uuid.UUID(pk))

        # Première validation : statut AW → AV
        # / First validation: status AW → AV
        if membership.status == Membership.ADMIN_WAITING:
            membership.status = Membership.ADMIN_VALID
            membership.save(update_fields=["status"])

        # Renvoi du mail : statut déjà AV, pas de changement de statut
        # / Resend email: status already AV, no status change
        elif membership.status == Membership.ADMIN_VALID:
            pass

        # Statut incompatible avec cette action
        # / Status incompatible with this action
        else:
            messages.add_message(request, messages.WARNING, _("Cette adhésion n'est pas en attente de validation."))
            referer = request.headers.get('Referer') or f"/admin/BaseBillet/membership/{membership.pk}/change/"
            return HttpResponseClientRedirect(referer)

        # Envoie le lien de paiement par email (tâche de fond Celery)
        # / Send payment link by email (Celery background task)
        try:
            send_membership_payment_link_user.delay(str(membership.uuid))
        except Exception as e:
            logger.error(f"Erreur d'enqueue send_membership_payment_link_user: {e}")

        try:
            messages.add_message(request, messages.SUCCESS,
                                 _("L'adhésion a été acceptée. Un email de paiement a été envoyé."))
        except Exception:
            pass

        # Réponse HTMX : retourne le partial de succès pour la zone #response-accept
        # / HTMX response: return success partial for the #response-accept zone
        if request.headers.get('HX-Request'):
            return render(request, "admin/membership/partials/admin_accept_success.html",
                          context={"membership": membership})

        referer = request.headers.get('Referer') or f"/admin/BaseBillet/membership/{membership.pk}/change/"
        return HttpResponseClientRedirect(referer)

    @action(detail=True, methods=['GET'])
    def stripe_return(self, request, pk, *args, **kwargs):
        # Le retour de stripe des users.
        # Il est possible que le update_checkout_status soit déja fait en post
        # par /api/webhook_stripe de ApiBillet.views.Webhook_stripe
        paiement_stripe = get_object_or_404(Paiement_stripe, uuid=pk)
        paiement_stripe.update_checkout_status()
        paiement_stripe.refresh_from_db()

        try:
            if paiement_stripe.traitement_en_cours:
                messages.add_message(request, messages.SUCCESS,
                                     _("Your payment has been validated and is being processed. Thank you very much!"))
            elif paiement_stripe.status == Paiement_stripe.VALID:
                messages.add_message(request, messages.SUCCESS,
                                     _("Your subscription has been validated. You will receive a confirmation email. Thank you very much!"))
            elif paiement_stripe.status == Paiement_stripe.PENDING:
                messages.add_message(request, messages.WARNING, _("Your payment is awaiting validation."))
            else:
                messages.add_message(request, messages.WARNING,
                                     _("An error has occurred, please contact the administrator."))
        except MessageFailure:
            # Surement un test unitaire, les messages plantent a travers la Factory Request
            pass
        except Exception as e:
            raise e

        return redirect('/memberships/')

    @action(detail=True, methods=['GET'])
    def invoice(self, request, pk):
        '''
        Renvoie le reçu PDF d'une adhésion.
        / Returns the PDF receipt of a membership.

        APPELANTS :
        - lien "REQUEST RECEIPT" du mail de confirmation (BaseBillet/tasks.py)
        - bouton "Reçu PDF" de la fiche adhésion (admin/membership/actions_panel.html)

        La route est publique : l'adhérent ouvre le lien du mail sans être connecté.
        Le seul verrou est donc l'uuid, impossible à deviner. Ne JAMAIS chercher
        l'adhésion par sa clé primaire : c'est un entier qui se suit (1, 2, 3...),
        n'importe qui parcourrait les reçus (nom, e-mail, montant) de tous les adhérents.
        / Public route: the uuid is the only lock. Never look up by the integer pk.
        '''
        try:
            uuid_de_l_adhesion = uuid.UUID(pk)
        except ValueError:
            raise Http404()
        membership = get_object_or_404(Membership, uuid=uuid_de_l_adhesion)
        pdf_binary = create_membership_invoice_pdf(membership)
        if not pdf_binary:
            return HttpResponse(_('PDF generation error'), status=500)

        response = HttpResponse(pdf_binary, content_type='application/pdf')
        response['Content-Disposition'] = 'inline; filename="facture.pdf"'
        return response

    @action(detail=True, methods=['GET'])
    def invoice_to_mail(self, request, pk):
        '''
        - Bouton action "Envoyer une facture par mail" dans admin adhésion
        '''
        membership = get_object_or_404(Membership, pk=pk)
        send_membership_invoice_to_email.delay(str(membership.uuid))
        return Response("sended", status=status.HTTP_200_OK)

    def _build_form_fields_for_membership(self, membership, values_override=None):
        """
        Construit la structure de données des champs du formulaire pour une adhésion.
        Build form fields data structure for a membership.

        Utilise label_key (le label du champ) comme clé, car c'est ainsi que
        les valeurs sont stockées dans membership.custom_form (cf. validators.py:63).
        Uses label_key (the field label) as key, because that's how values
        are stored in membership.custom_form (see validators.py:63).

        Si values_override est fourni (ex: request.POST), les valeurs viennent de là.
        If values_override is provided (e.g. request.POST), values come from there.
        """
        form_fields = {}

        # Vérification que l'adhésion a un prix ET un produit
        # Check that membership has a price AND a product
        membership_has_price = membership.price is not None
        if membership_has_price:
            membership_has_product = membership.price.product is not None
        else:
            membership_has_product = False

        if not (membership_has_price and membership_has_product):
            return form_fields

        product = membership.price.product
        product_form_fields = ProductFormField.objects.filter(product=product).order_by('order')

        for field in product_form_fields:
            # Calcul de label_key : même logique que validators.py:63
            # Compute label_key: same logic as validators.py:63
            label_key = (field.label or '').strip() or field.name

            # Récupération de la valeur
            # Get the value
            if values_override is not None:
                # Valeurs depuis POST (on utilise label_key comme name des inputs)
                # Values from POST (we use label_key as input name)
                field_is_boolean = field.field_type == ProductFormField.FieldType.BOOLEAN
                if field_is_boolean:
                    current_value = values_override.get(label_key) == 'true'
                elif field.field_type == ProductFormField.FieldType.MULTI_SELECT:
                    current_value = values_override.getlist(label_key)
                else:
                    current_value = values_override.get(label_key, "")
            else:
                # Valeurs depuis le JSON custom_form existant
                # Values from existing custom_form JSON
                current_value = ""
                if membership.custom_form:
                    current_value = membership.custom_form.get(label_key, "")

            # Préparation des options : field.options est un JSONField (déjà une liste Python)
            # Prepare options: field.options is a JSONField (already a Python list)
            options_list = []
            field_is_single_select = field.field_type == ProductFormField.FieldType.SINGLE_SELECT
            field_is_radio_select = field.field_type == ProductFormField.FieldType.RADIO_SELECT
            field_is_multi_select = field.field_type == ProductFormField.FieldType.MULTI_SELECT
            field_has_options = field_is_single_select or field_is_radio_select or field_is_multi_select

            if field_has_options and field.options:
                # field.options est déjà une liste (JSONField), on filtre les vides
                # field.options is already a list (JSONField), filter out empties
                if isinstance(field.options, list):
                    for option in field.options:
                        option_str = str(option).strip()
                        if option_str:
                            options_list.append(option_str)
                else:
                    # Fallback si c'est une chaîne (ne devrait pas arriver)
                    # Fallback if it's a string (should not happen)
                    for option in str(field.options).split(','):
                        option_stripped = option.strip()
                        if option_stripped:
                            options_list.append(option_stripped)

            form_fields[label_key] = {
                'label': field.label,
                'field_type': field.field_type,
                'value': current_value,
                'required': field.required,
                'options': options_list,
            }

        # Ajout des champs "orphelins" : présents dans le JSON mais pas dans ProductFormField
        # Add "orphan" fields: present in JSON but not defined in ProductFormField
        # (par exemple les champs ajoutés manuellement via "Ajouter un champ")
        # (e.g. fields added manually via "Add a field")
        if membership.custom_form:
            for json_key, json_value in membership.custom_form.items():
                # Si cette clé est déjà couverte par un ProductFormField, on passe
                # If this key is already covered by a ProductFormField, skip
                if json_key in form_fields:
                    continue

                # Valeur depuis POST si disponible, sinon depuis le JSON
                # Value from POST if available, otherwise from JSON
                if values_override is not None:
                    current_value = values_override.get(json_key, "")
                else:
                    current_value = json_value if json_value is not None else ""

                # Champ libre = texte court, pas obligatoire, pas d'options
                # Free-form field = short text, not required, no options
                form_fields[json_key] = {
                    'label': json_key,
                    'field_type': 'ST',
                    'value': current_value,
                    'required': False,
                    'options': [],
                }

        return form_fields

    @action(detail=True, methods=['GET'])
    def admin_edit_json_form(self, request, pk):
        """
        Point d'entrée HTMX pour afficher le formulaire d'édition des champs JSON custom_form.
        HTMX endpoint to display the edit form for custom_form JSON fields.
        """
        membership_uuid = uuid.UUID(pk)
        membership = get_object_or_404(Membership, uuid=membership_uuid)

        form_fields = self._build_form_fields_for_membership(membership)

        context = {
            'membership': membership,
            'form_fields': form_fields,
            'errors': None,
        }
        return render(request, "admin/membership/partials/custom_form_edit.html", context)

    @action(detail=True, methods=['GET'])
    def admin_cancel_edit(self, request, pk):
        """
        Point d'entrée HTMX pour annuler l'édition et retourner à la vue en lecture seule.
        HTMX endpoint to cancel editing and return to read-only view.
        """
        membership_uuid = uuid.UUID(pk)
        membership = get_object_or_404(Membership, uuid=membership_uuid)

        context = {
            'membership': membership
        }
        return render(request, "admin/membership/partials/custom_form_edit_success.html", context)

    @action(detail=True, methods=['POST'])
    def admin_change_json_form(self, request, pk):
        """
        Point d'entrée HTMX pour sauvegarder les modifications du custom_form.
        HTMX endpoint to save changes to custom_form JSON fields.
        """
        membership_uuid = uuid.UUID(pk)
        membership = get_object_or_404(Membership, uuid=membership_uuid)

        if not membership.price or not membership.price.product:
            return HttpResponse(_("Produit non trouvé"), status=400)

        product = membership.price.product
        product_form_fields = ProductFormField.objects.filter(product=product).order_by('order')

        # Validation et traitement des données du formulaire
        # Validate and process form data
        errors = []
        updated_data = dict(membership.custom_form) if membership.custom_form else {}

        for field in product_form_fields:
            # Calcul de label_key : même logique que validators.py:63
            # Compute label_key: same logic as validators.py:63
            label_key = (field.label or '').strip() or field.name

            # Récupération de la valeur envoyée via POST (les inputs utilisent label_key comme name)
            # Get value sent via POST (inputs use label_key as name)
            # Sanitisation des valeurs pour éviter l'injection HTML/XSS
            # Sanitize values to prevent HTML/XSS injection
            field_is_boolean = field.field_type == ProductFormField.FieldType.BOOLEAN
            if field_is_boolean:
                value_from_post = request.POST.get(label_key) == 'true'
            elif field.field_type == ProductFormField.FieldType.MULTI_SELECT:
                raw_list = request.POST.getlist(label_key)
                value_from_post = [clean_text(v) for v in raw_list]
            else:
                value_from_post = clean_text(request.POST.get(label_key, ""))

            # Validation des champs obligatoires
            # Validate required fields
            field_is_required = field.required
            value_is_empty = not value_from_post

            if field_is_required and value_is_empty:
                error_message = _(f"Le champ '{field.label}' est obligatoire.")
                errors.append(error_message)
                continue

            # Mise à jour avec label_key (pas field.name) pour rester cohérent avec le JSON
            # Update with label_key (not field.name) to stay consistent with JSON
            updated_data[label_key] = value_from_post

        # Collecte des label_keys des ProductFormField pour identifier les orphelins
        # Collect ProductFormField label_keys to identify orphan fields
        known_label_keys = set()
        for field in product_form_fields:
            known_label_keys.add((field.label or '').strip() or field.name)

        # Mise à jour des champs orphelins (ajoutés manuellement, pas dans ProductFormField)
        # Update orphan fields (added manually, not in ProductFormField)
        if membership.custom_form:
            for json_key in membership.custom_form:
                if json_key in known_label_keys:
                    continue
                # Sanitisation de la valeur orpheline / Sanitize orphan value
                value_from_post = clean_text(request.POST.get(json_key, ""))
                updated_data[json_key] = value_from_post

        # Si il y a des erreurs, on retourne le formulaire avec les valeurs POST
        # If there are errors, return form with POST values
        if errors:
            form_fields = self._build_form_fields_for_membership(membership, values_override=request.POST)
            context = {
                'membership': membership,
                'form_fields': form_fields,
                'errors': errors,
            }
            return render(request, "admin/membership/partials/custom_form_edit.html", context)

        # Pas d'erreurs : sauvegarde
        # No errors: save
        try:
            membership.custom_form = updated_data
            membership.save(update_fields=['custom_form'])

            logger.info(f"Admin {uuid_court(request.user.pk)} a modifié le custom_form de l'adhésion {membership.uuid}")

        except Exception as e:
            logger.error(f"Erreur sauvegarde custom_form pour adhésion {membership.uuid}: {e}")

            error_message = _(f"Erreur lors de l'enregistrement : {str(e)}")
            errors.append(error_message)

            form_fields = self._build_form_fields_for_membership(membership, values_override=request.POST)
            context = {
                'membership': membership,
                'form_fields': form_fields,
                'errors': errors,
            }
            return render(request, "admin/membership/partials/custom_form_edit.html", context)

        # Succès : retour à la vue lecture seule
        # Success: return to read-only view
        context = {
            'membership': membership
        }
        return render(request, "admin/membership/partials/custom_form_edit_success.html", context)

    @action(detail=True, methods=['GET'])
    def admin_add_custom_field_form(self, request, pk):
        """
        Point d'entrée HTMX pour afficher le mini-formulaire d'ajout d'un champ libre.
        HTMX endpoint to display the form for adding a free-form custom field.
        """
        membership_uuid = uuid.UUID(pk)
        membership = get_object_or_404(Membership, uuid=membership_uuid)

        context = {
            'membership': membership,
            'errors': None,
        }
        return render(request, "admin/membership/partials/custom_form_add_field.html", context)

    @action(detail=True, methods=['POST'])
    def admin_add_custom_field(self, request, pk):
        """
        Point d'entrée HTMX pour ajouter un champ libre au custom_form JSON.
        HTMX endpoint to add a free-form field to the custom_form JSON.

        Permet d'ajouter une paire clé/valeur qui n'est pas définie dans ProductFormField.
        Allows adding a key/value pair not defined in ProductFormField.
        """
        membership_uuid = uuid.UUID(pk)
        membership = get_object_or_404(Membership, uuid=membership_uuid)

        # Récupération et sanitisation des valeurs du formulaire
        # Get and sanitize form values
        field_label = clean_text(request.POST.get('new_field_label', '')).strip()
        field_value = clean_text(request.POST.get('new_field_value', '')).strip()

        # Validation : le label est obligatoire
        # Validation: label is required
        errors = []
        if not field_label:
            errors.append(_("Le nom du champ est obligatoire."))

        # Vérification que la clé n'existe pas déjà
        # Check that the key doesn't already exist
        current_data = dict(membership.custom_form) if membership.custom_form else {}
        if field_label in current_data:
            errors.append(_(f"Le champ '{field_label}' existe déjà."))

        if errors:
            context = {
                'membership': membership,
                'errors': errors,
            }
            return render(request, "admin/membership/partials/custom_form_add_field.html", context)

        # Ajout du champ dans le JSON
        # Add the field to JSON
        current_data[field_label] = field_value
        membership.custom_form = current_data
        membership.save(update_fields=['custom_form'])

        logger.info(f"Admin {uuid_court(request.user.pk)} a ajouté le champ '{field_label}' au custom_form de {membership.uuid}")

        # Retour à la vue lecture seule avec message de succès
        # Return to read-only view with success message
        context = {
            'membership': membership,
        }
        return render(request, "admin/membership/partials/custom_form_edit_success.html", context)

    @action(detail=True, methods=['POST'])
    def send_invoice(self, request, pk=None):
        """
        Envoie le reçu PDF par email à l'adhérent.
        / Sends the PDF receipt by email to the member.

        LOCALISATION : BaseBillet/views.py — MembershipMVT

        FLUX :
        1. Reçoit POST depuis le panneau HTMX admin (actions_panel.html)
        2. Récupère l'adhésion par pk (entier Django)
        3. Lance la tâche Celery send_membership_invoice_to_email
        4. Retourne un partial HTML de confirmation

        DÉPENDANCES :
        - Celery : send_membership_invoice_to_email (BaseBillet/tasks.py)
        - Template : admin/membership/partials/send_invoice_success.html
        """
        membership = get_object_or_404(
            Membership.objects.select_related('user'),
            pk=pk,
        )
        # Lance l'envoi du PDF par email en tâche de fond
        # / Sends the PDF by email as a background task
        send_membership_invoice_to_email.delay(str(membership.uuid))

        return render(request, "admin/membership/partials/send_invoice_success.html", {
            "membership": membership,
        })

    @action(detail=True, methods=['GET', 'POST'])
    def ajouter_paiement(self, request, pk=None):
        """
        Enregistre un paiement hors-ligne sur une adhésion en attente.
        / Records an offline payment on a pending membership.

        LOCALISATION : BaseBillet/views.py — MembershipMVT

        FLUX :
        GET  : retourne le formulaire de paiement (partial HTMX)
        POST :
          1. Valide avec PaiementHorsLigneSerializer
          2. Dans une transaction : met à jour l'adhésion (contribution_value,
             payment_method, status → ONCE), ouvre la vente ADMIN, y ajoute la ligne
             CREATED puis la passe PAID → déclenche trigger_A (deadline, email),
             ajoute un règlement au moyen choisi et encaisse la vente en dernier
          3. Retourne un partial de succès

        DÉPENDANCES :
        - PaiementHorsLigneSerializer (BaseBillet/validators.py)
        - get_or_create_price_sold, dec_to_int (ApiBillet/serializers.py)
        - ouvrir_vente, ajouter_article, ajouter_reglement, encaisser_vente
          (BaseBillet/services_vente.py)
        - Signal pre_save sur LigneArticle → trigger_A (BaseBillet/signals.py)
        - Templates : admin/membership/partials/ajouter_paiement_form.html
                      admin/membership/partials/ajouter_paiement_success.html
        """
        membership = get_object_or_404(
            Membership.objects.select_related('price', 'price__product', 'price__fedow_reward_asset', 'user'),
            pk=pk,
        )

        # Garde : uniquement pour les adhésions en attente de paiement
        # / Guard: only for memberships awaiting payment
        statuts_autorises = [Membership.WAITING_PAYMENT, Membership.ADMIN_WAITING, Membership.ADMIN_VALID]
        if membership.status not in statuts_autorises:
            return render(request, "admin/membership/partials/ajouter_paiement_form.html", {
                "membership": membership,
                "error": _("Cette adhésion n'est pas en attente de paiement."),
                "moyens_de_paiement": PaymentMethod.classic(),
            })

        if request.method == 'GET':
            # Retourne le formulaire avec le montant par défaut pré-rempli
            # / Returns the form with the default amount pre-filled
            montant_par_defaut = membership.price.prix if membership.price else ""
            return render(request, "admin/membership/partials/ajouter_paiement_form.html", {
                "membership": membership,
                "montant_par_defaut": montant_par_defaut,
                "moyens_de_paiement": PaymentMethod.classic(),
            })

        # POST : validation avec serializer (stack-ccc : jamais de try/except inline)
        # / POST: validate with serializer (stack-ccc: never inline try/except)
        serializer_paiement = PaiementHorsLigneSerializer(data=request.POST)
        if not serializer_paiement.is_valid():
            # Retourne le formulaire avec les erreurs inline
            # / Returns the form with inline errors
            return render(request, "admin/membership/partials/ajouter_paiement_form.html", {
                "membership": membership,
                "montant_par_defaut": request.POST.get("amount", ""),
                "moyens_de_paiement": PaymentMethod.classic(),
                "errors": serializer_paiement.errors,
            })

        montant_valide = serializer_paiement.validated_data['amount']
        moyen_paiement_valide = serializer_paiement.validated_data['payment_method']

        # Adhésion, ligne, vente et encaissement sont écrits ensemble, ou pas du tout.
        # CONTRAINTE : une erreur SQL dans `trigger_A` casse cette transaction (la
        # machine à états avale l'exception, sans point de sauvegarde) ; l'encaissement
        # échoue alors et TOUT est annulé : rien n'est perdu, le paiement est à refaire.
        # / Membership, line, sale and settlement are all-or-nothing. A SQL error inside
        #   trigger_A breaks this transaction: everything is rolled back, nothing is lost.
        with db_transaction.atomic():
            # 1. Mise à jour de l'adhésion AVANT la création de LigneArticle
            #    trigger_A a besoin de last_contribution pour calculer la deadline
            # / Update membership BEFORE creating LigneArticle (trigger_A needs last_contribution)
            membership.contribution_value = dround(montant_valide)
            membership.payment_method = moyen_paiement_valide
            if not membership.first_contribution:
                membership.first_contribution = timezone.localtime()
            membership.last_contribution = timezone.localtime()
            membership.status = Membership.ONCE
            membership.save()

            # 2. La vente de l'admin (client = l'adhérent, opérateur vide) et sa ligne,
            #    écrite CREATED par le service de vente.
            # / The admin sale (client = the member, no operator) and its line, CREATED.
            pricesold = get_or_create_price_sold(membership.price)
            vente_de_l_admin = ouvrir_vente(
                origine=SaleOrigin.ADMIN,
                nature=Vente.Nature.VENTE,
                client=membership.user,
            )
            ligne_article_paiement = ajouter_article(
                vente_de_l_admin,
                pricesold=pricesold,
                quantite=1,
                prix_unitaire=dec_to_int(membership.contribution_value),
                taux_tva=_taux_tva_de_la_ligne_de_caisse(
                    membership.price.product, moyen_paiement_valide
                ),
                membership=membership,
                payment_method=moyen_paiement_valide,
                status=LigneArticle.CREATED,
                sale_origin=SaleOrigin.ADMIN,
            )

            # 3. CREATED → PAID déclenche trigger_A via le signal pre_save
            #    (échéance, mails, récompense ; la ligne passe VALID).
            # / CREATED → PAID runs trigger_A through the pre_save signal.
            ligne_article_paiement.status = LigneArticle.PAID
            ligne_article_paiement.save()

            # 4. Un règlement au moyen choisi, puis l'encaissement, EN DERNIER. La vente
            #    est encaissée même si trigger_A a échoué (la ligne reste alors PAID) :
            #    l'argent est déclaré reçu par le gestionnaire.
            # / One payment at the chosen method, then settle LAST, even if trigger_A
            #   failed: the money is declared received.
            ajouter_reglement(
                vente_de_l_admin,
                moyen=moyen_paiement_valide,
                montant=ligne_article_paiement.total_catalogue,
            )
            encaisser_vente(vente_de_l_admin)

        # La vente écrite est passée au partiel : son lien ouvre sa fiche dans l'admin.
        # / The written sale is passed to the partial: its link opens its admin page.
        return render(request, "admin/membership/partials/ajouter_paiement_success.html", {
            "membership": membership,
            "vente_de_l_admin": vente_de_l_admin,
        })

    def _contexte_du_formulaire_d_annulation(
        self, membership, ligne_du_dernier_paiement, valeurs_postees=None, erreurs=None
    ):
        """
        Le contexte du formulaire « Annuler l'adhésion » (cancel_form.html).
        / The context of the "Cancel membership" form.

        LOCALISATION : BaseBillet/views.py — MembershipMVT (utilisé par `cancel`)

        Le formulaire ne parle que du DERNIER paiement de l'adhésion : c'est lui, et lui
        seul, qui reçoit l'avoir (décision D30). Quatre cas :
        - il n'y a aucun paiement : simple annulation ;
        - le dernier paiement a déjà un avoir ou un remboursement : pas d'option « avec
          avoir », une phrase le dit ;
        - le dernier paiement est en points ou en temps (`ligne_payee_en_points`) : pas
          d'option « avec avoir » (un avoir rendrait de l'argent pour des points), une
          phrase le dit : les points ne sont pas rendus sur la carte ;
        - sinon : le dernier paiement est listé, avec l'option « avec avoir ». Le champ
          « Remboursé par » n'est affiché que s'il y a de l'argent à rendre hors Stripe.
          Il est pré-rempli avec le moyen d'origine (le seul moyen d'argent des
          règlements nets de la vente de la ligne) s'il est dans la liste. Une ligne
          payée par Stripe affiche à la place « Remboursez cette somme depuis votre
          tableau de bord Stripe. ».
        / Only the latest payment is shown and credited (D30): no payment, already
        refunded, paid in points (no credit note), or the "with credit note" option with
        the "Refunded by" field.

        :param membership: l'adhésion à annuler
        :param ligne_du_dernier_paiement: la `LigneArticle` du dernier paiement, ou None
        :param valeurs_postees: les données du POST refusé, pour garder le choix, ou None
        :param erreurs: les erreurs du serializer, ou None
        :return: le dictionnaire de contexte
        """

        dernier_paiement_deja_rembourse = (
            ligne_du_dernier_paiement is not None
            and ligne_du_dernier_paiement.credit_notes.exists()
        )
        dernier_paiement_en_points = (
            ligne_du_dernier_paiement is not None
            and not dernier_paiement_deja_rembourse
            and ligne_payee_en_points(ligne_du_dernier_paiement)
        )
        avoir_possible = (
            ligne_du_dernier_paiement is not None
            and not dernier_paiement_deja_rembourse
            and not dernier_paiement_en_points
        )

        # Le champ « Remboursé par » : seulement s'il y a de l'argent à rendre hors Stripe.
        # / The "Refunded by" field: only when money is owed outside Stripe.
        ligne_payee_par_stripe = False
        champ_rembourse_par_affiche = False
        if avoir_possible:
            ligne_payee_par_stripe = ligne_du_dernier_paiement.paiement_stripe_id is not None
            # Ligne entièrement offerte ou payée en jetons cadeau : aucun argent.
            # / Fully offered or paid in gift tokens: no money.
            la_ligne_n_a_pas_d_argent_a_rendre = ligne_sans_argent_a_rendre(
                ligne_du_dernier_paiement
            )
            champ_rembourse_par_affiche = (
                not ligne_payee_par_stripe and not la_ligne_n_a_pas_d_argent_a_rendre
            )

        # Le moyen affiché : celui du POST refusé, sinon le moyen d'origine s'il est
        # dans la liste. Le moyen d'origine est le seul moyen d'argent des règlements
        # nets de la vente de la ligne (`moyen_d_origine_de_la_ligne`, la même règle
        # que les écrans d'avoir de l'admin).
        # / The shown method: the refused POST's one, else the original one (read
        # from the sale's payments) if listed.
        moyen_affiche = ""
        if valeurs_postees is not None:
            moyen_affiche = valeurs_postees.get("moyen_rembourse", "")
        elif champ_rembourse_par_affiche:
            moyen_d_origine = moyen_d_origine_de_la_ligne(ligne_du_dernier_paiement)
            if moyen_d_origine in MOYENS_DU_CHAMP_REMBOURSE_PAR:
                moyen_affiche = moyen_d_origine

        lignes_payees_affichees = []
        if avoir_possible:
            lignes_payees_affichees.append(ligne_du_dernier_paiement)

        return {
            "membership": membership,
            "membership_email": membership.user.email if membership.user else "—",
            "has_paid_lines": avoir_possible,
            "lignes_payees": lignes_payees_affichees,
            "dernier_paiement_deja_rembourse": dernier_paiement_deja_rembourse,
            "dernier_paiement_en_points": dernier_paiement_en_points,
            "ligne_payee_par_stripe": ligne_payee_par_stripe,
            "champ_rembourse_par_affiche": champ_rembourse_par_affiche,
            "choix_du_champ_rembourse_par": choix_du_champ_rembourse_par(),
            "moyen_rembourse_affiche": moyen_affiche,
            "erreurs": erreurs,
            # La case « resilier l'abonnement » n'a de sens que sur une
            # adhesion en prelevement automatique. On se fie au statut AUTO,
            # pose par le trigger en meme temps que stripe_id_subscription :
            # se fier au seul identifiant afficherait la case sur des
            # abonnements deja clos chez Stripe, et chaque annulation
            # declencherait une alerte Sentry pour rien.
            # / The checkbox only makes sense on an auto-renewing membership.
            # We rely on the AUTO status, set together with the subscription id.
            "abonnement_stripe_resiliable": membership.est_renouvellement_auto,
        }

    @action(detail=True, methods=['GET', 'POST'])
    def cancel(self, request, pk=None):
        """
        Annule une adhésion, avec ou sans avoir comptable.
        / Cancels a membership, with or without a credit note.

        LOCALISATION : BaseBillet/views.py — MembershipMVT

        LA RÈGLE (décision D30) : UN SEUL avoir, sur le DERNIER paiement de l'adhésion,
        c'est-à-dire sa ligne VALID / PAID la plus récente (par date). Les paiements
        passés (renouvellements des années précédentes) ne sont jamais touchés. Si ce
        dernier paiement a déjà un avoir ou un remboursement, aucun avoir n'est écrit :
        on ne remonte pas à la période précédente.
        / ONE credit note, on the latest payment only; none if it is already credited.

        FLUX :
        GET  : le formulaire de confirmation (partiel HTMX, cancel_form.html).
        POST :
          1. Valide le formulaire avec AnnulationAdhesionSerializer. Refusé (moyen
             « Remboursé par » manquant) : le formulaire revient (200), rien n'est annulé.
             « Avec avoir » sur un dernier paiement en points ou en temps : refusé de
             même, le formulaire revient avec la raison.
          2. Dans UNE transaction (tout ou rien) : l'adhésion passe ADMIN_CANCELED, puis,
             si « avec avoir », l'avoir du dernier paiement est écrit par
             `ecrire_la_vente_d_avoir_d_une_ligne` (vente AVOIR liée, origine ADMIN,
             encaissée, puis CREDIT_NOTE). Un refus du service (ValueError) : le
             formulaire revient avec la raison, rien n'est annulé.
          3. APRÈS la transaction : la résiliation de l'abonnement Stripe, si demandée.
          4. HX-Redirect vers la liste des adhésions.
        Aucun appel de remboursement à Stripe : pour une ligne payée par Stripe, l'admin
        rembourse depuis son tableau de bord Stripe (décision D27).

        DÉPENDANCES :
        - AnnulationAdhesionSerializer (ce fichier)
        - BaseBillet/services_vente.py : ecrire_la_vente_d_avoir_d_une_ligne
        - Template : admin/membership/partials/cancel_form.html
        """
        from BaseBillet.services_vente import ecrire_la_vente_d_avoir_d_une_ligne

        membership = get_object_or_404(
            Membership.objects.select_related('user', 'price', 'price__product'),
            pk=pk,
        )

        # Le dernier paiement : la ligne VALID / PAID la plus récente de l'adhésion.
        # Une ligne d'avoir n'est jamais VALID / PAID : elle n'est pas candidate.
        # / The latest payment: the most recent VALID / PAID line of the membership.
        ligne_du_dernier_paiement = (
            LigneArticle.objects.filter(
                membership=membership,
                status__in=[LigneArticle.VALID, LigneArticle.PAID],
            )
            .select_related('pricesold', 'pricesold__productsold', 'paiement_stripe', 'vente')
            .order_by('-datetime')
            .first()
        )

        if request.method == 'GET':
            contexte_du_formulaire = self._contexte_du_formulaire_d_annulation(
                membership, ligne_du_dernier_paiement
            )
            return render(
                request,
                "admin/membership/partials/cancel_form.html",
                contexte_du_formulaire,
            )

        # POST : validation par le serializer.
        # / POST: validation by the serializer.
        contexte_du_formulaire = self._contexte_du_formulaire_d_annulation(
            membership, ligne_du_dernier_paiement
        )
        serializer_annulation = AnnulationAdhesionSerializer(
            data=request.POST,
            context={
                "moyen_rembourse_obligatoire": contexte_du_formulaire[
                    "champ_rembourse_par_affiche"
                ],
            },
        )
        if not serializer_annulation.is_valid():
            contexte_avec_erreurs = self._contexte_du_formulaire_d_annulation(
                membership,
                ligne_du_dernier_paiement,
                valeurs_postees=request.POST,
                erreurs=serializer_annulation.errors,
            )
            return render(
                request,
                "admin/membership/partials/cancel_form.html",
                contexte_avec_erreurs,
            )

        avoir_demande = serializer_annulation.validated_data["with_credit_note"]

        # Dernier paiement en points ou en temps : « avec avoir » est refusé, même envoyé
        # à la main (le bouton n'est pas affiché). Sans ce refus, l'adhésion serait
        # annulée SANS avoir, en silence, alors que l'avoir était demandé.
        # / Points payment: "with credit note" is refused, even when posted by hand;
        # otherwise the membership would be cancelled without the requested credit note.
        if avoir_demande and contexte_du_formulaire["dernier_paiement_en_points"]:
            contexte_avec_erreurs = self._contexte_du_formulaire_d_annulation(
                membership,
                ligne_du_dernier_paiement,
                valeurs_postees=request.POST,
                erreurs={
                    "non_field_errors": [
                        _(
                            "Adhésion payée en points ou en temps : aucun avoir n'est "
                            "possible, et les points ne sont pas rendus sur la carte."
                        )
                    ]
                },
            )
            return render(
                request,
                "admin/membership/partials/cancel_form.html",
                contexte_avec_erreurs,
            )

        avoir_a_ecrire = avoir_demande and contexte_du_formulaire["has_paid_lines"]
        ligne_payee_par_stripe = contexte_du_formulaire["ligne_payee_par_stripe"]

        # Le moyen « Remboursé par », seulement si le champ est affiché. Une ligne Stripe
        # ou entièrement offerte n'en a pas : le service prend le moyen Stripe d'origine,
        # ou n'écrit aucun règlement d'argent.
        # / The chosen method, only when the field is shown; otherwise the service decides.
        moyen_choisi = None
        if contexte_du_formulaire["champ_rembourse_par_affiche"]:
            moyen_choisi = serializer_annulation.validated_data["moyen_rembourse"]

        # L'annulation et l'avoir : tout ou rien.
        # / Cancellation and credit note: all or nothing.
        nombre_avoirs_crees = 0
        try:
            with db_transaction.atomic():
                membership.archiver = True
                # La date d'annulation sert au récap du matin.
                # / The cancellation date feeds the morning recap.
                membership.annulee_le = timezone.now()
                membership.status = Membership.ADMIN_CANCELED
                membership.save()

                if avoir_a_ecrire:
                    ecrire_la_vente_d_avoir_d_une_ligne(
                        ligne_du_dernier_paiement,
                        quantite=ligne_du_dernier_paiement.qty,
                        moyen_rembourse=moyen_choisi,
                        origine=SaleOrigin.ADMIN,
                    )
                    nombre_avoirs_crees = 1
        except ValueError as erreur:
            # Une règle du service refuse l'avoir : la transaction est annulée, l'adhésion
            # n'est pas annulée. Le formulaire revient avec la raison.
            # / A service rule refuses the credit note: nothing is cancelled.
            logger.error(f"Annulation de l'adhésion {membership.uuid} refusée : {erreur}")
            membership.refresh_from_db()
            contexte_avec_erreurs = self._contexte_du_formulaire_d_annulation(
                membership,
                ligne_du_dernier_paiement,
                valeurs_postees=request.POST,
                erreurs={
                    "non_field_errors": [
                        _("L'avoir n'a pas pu être émis : %(raison)s") % {"raison": erreur}
                    ]
                },
            )
            return render(
                request,
                "admin/membership/partials/cancel_form.html",
                contexte_avec_erreurs,
            )

        # Resiliation de l'abonnement Stripe, si le gestionnaire l'a demandee.
        # Elle vient APRES la transaction : l'appel reseau ne tient pas le verrou du
        # lieu pris par l'encaissement de l'avoir.
        #
        # L'appel reseau ne doit JAMAIS faire echouer l'annulation, qui vient
        # d'etre enregistree : meme parti pris que BaseBillet.triggers quand il
        # resilie en fin d'engagement. En cas d'echec, niveau ERROR pour que
        # Sentry alerte — un humain doit aller resilier dans le tableau de bord
        # Stripe, sinon le prelevement continue.
        # `get_stripe_connect_account()` est dans le try a dessein : sans compte
        # Connect enregistre, il en CREE un chez Stripe et peut lever.
        # Le filet de securite si tout cela echoue est la garde ADMIN_CANCELED
        # de BaseBillet.triggers : un prelevement ne reactivera pas la fiche.
        # / Stripe subscription cancellation, AFTER the transaction. The network call
        # must NEVER fail the cancellation just recorded. On failure: ERROR level so
        # Sentry alerts, a human must cancel the subscription in the Stripe dashboard.
        # The safety net is the ADMIN_CANCELED guard in BaseBillet.triggers.
        resiliation_demandee = serializer_annulation.validated_data[
            "resilier_abonnement_stripe"
        ]
        if resiliation_demandee and membership.stripe_id_subscription:
            try:
                stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
                stripe.Subscription.modify(
                    membership.stripe_id_subscription,
                    cancel_at_period_end=True,
                    stripe_account=Configuration.get_solo().get_stripe_connect_account(),
                )
                logger.info(
                    f"Abonnement Stripe {membership.stripe_id_subscription} resilie "
                    f"en fin de periode (adhesion {membership.uuid})"
                )
            except Exception as erreur_stripe:
                logger.error(
                    f"Resiliation Stripe impossible pour l'abonnement "
                    f"{membership.stripe_id_subscription} (adhesion {membership.uuid}) : "
                    f"{erreur_stripe}. L'adhesion EST annulee cote TiBillet, mais le "
                    f"prelevement continue : resilier a la main dans Stripe."
                )

        # Le message de fin : le nombre d'avoirs (0 ou 1) quand l'avoir était demandé.
        # / The closing message: the number of credit notes (0 or 1) when requested.
        if avoir_demande:
            messages.success(
                request,
                _("Adhésion annulée. %(count)d avoir(s) créé(s).") % {"count": nombre_avoirs_crees}
            )
            if nombre_avoirs_crees == 1 and ligne_payee_par_stripe:
                # Le rappel reste affiché après l'action : l'argent n'est pas encore rendu.
                # / The reminder stays after the action: the money is not given back yet.
                messages.warning(
                    request,
                    _("Remboursez cette somme depuis votre tableau de bord Stripe."),
                )
        else:
            messages.success(request, _("Adhésion annulée."))

        # Redirige vers la liste des adhésions (HX-Redirect pour HTMX)
        # / Redirects to the membership list (HX-Redirect for HTMX)
        url_liste_adhesions = reverse('staff_admin:BaseBillet_membership_changelist')
        response = HttpResponse(status=204)
        response['HX-Redirect'] = url_liste_adhesions
        return response

    @action(detail=True, methods=['GET'])
    def cancel_reset(self, request, pk=None):
        """
        Vide la zone de réponse #response-cancel (utilisateur clique "Retour" dans le formulaire).
        / Clears the #response-cancel response zone (user clicks "Back" in the form).

        LOCALISATION : BaseBillet/views.py — MembershipMVT

        Le bouton "Annuler l'adhésion" reste toujours visible dans la barre d'actions.
        Retourner "" suffit à vider la zone via hx-swap="innerHTML".
        / The "Cancel membership" button stays visible in the toolbar at all times.
        Returning "" is enough to clear the zone via hx-swap="innerHTML".
        """
        return HttpResponse("")

    @action(detail=True, methods=['GET'])
    def ajouter_paiement_reset(self, request, pk=None):
        """
        Vide la zone de réponse #response-paiement (utilisateur clique "Annuler" dans le formulaire).
        / Clears the #response-paiement response zone (user clicks "Cancel" in the form).

        LOCALISATION : BaseBillet/views.py — MembershipMVT

        Le bouton "Enregistrer un paiement" reste toujours visible dans la barre d'actions.
        / The "Register payment" button stays visible in the toolbar at all times.
        """
        return HttpResponse("")

    @action(detail=True, methods=['GET'])
    def renouveller(self, request, pk=None):
        """
        Affiche une boîte de confirmation avant de naviguer vers le formulaire de renouvellement.
        / Shows a confirmation box before navigating to the renewal form.

        LOCALISATION : BaseBillet/views.py — MembershipMVT

        FLUX :
        GET : retourne le partial de confirmation avec l'URL pré-remplie en contexte.
        / GET: returns the confirmation partial with the pre-filled URL as context.
        Le bouton "Continuer" du partial est un lien direct (navigation normale).
        / The partial's "Continue" button is a direct link (normal navigation).

        DÉPENDANCES :
        - Template : admin/membership/partials/renouveller_confirm.html
        """
        from urllib.parse import urlencode as urllib_urlencode

        membership = get_object_or_404(
            Membership.objects.select_related('user', 'price', 'price__product'),
            pk=pk,
        )

        # Construction de l'URL du formulaire d'ajout avec les champs pré-remplis
        # / Build the add form URL with pre-filled fields
        url_formulaire_ajout = reverse('staff_admin:BaseBillet_membership_add')
        params_renouvellement = {}
        if getattr(membership, 'user', None) and getattr(membership.user, 'email', None):
            params_renouvellement['email'] = membership.user.email
        # Adhesion payee en points ou en temps a la caisse : le formulaire de
        # l'admin n'encaisse que de l'argent. On ne pre-remplit ni le tarif, ni le
        # montant (en points), ni le moyen : sinon le renouvellement enregistrerait
        # « 300 € » pour 300 points.
        # / Points membership: no pre-filled price, amount or method.
        adhesion_en_points = membership.payment_method == PaymentMethod.NON_MONETAIRE
        if membership.price_id and not adhesion_en_points:
            params_renouvellement['price'] = membership.price_id
        if membership.contribution_value is not None and not adhesion_en_points:
            params_renouvellement['contribution'] = str(membership.contribution_value)
        if membership.payment_method and not adhesion_en_points:
            params_renouvellement['payment_method'] = membership.payment_method
        if membership.first_name:
            params_renouvellement['first_name'] = membership.first_name
        if membership.last_name:
            params_renouvellement['last_name'] = membership.last_name
        url_renouvellement = f"{url_formulaire_ajout}?{urllib_urlencode(params_renouvellement, doseq=True)}"

        return render(request, "admin/membership/partials/renouveller_confirm.html", {
            "membership": membership,
            "renouveller_url": url_renouvellement,
        })

    @action(detail=True, methods=['GET'])
    def renouveller_reset(self, request, pk=None):
        """
        Vide la zone de réponse #response-renouveller (utilisateur clique "Annuler").
        / Clears the #response-renouveller response zone (user clicks "Cancel").

        LOCALISATION : BaseBillet/views.py — MembershipMVT
        """
        return HttpResponse("")

    def get_permissions(self):
        # Cette liste est le SEUL contrôle de droits des actions d'admin : les vues
        # ne revérifient rien. Toute nouvelle action d'admin doit y être ajoutée.
        # La règle est celle de l'admin Unfold : superuser, ou admin actif du lieu.
        # / This list is the ONLY rights check of the admin actions. Add every new one.
        if self.action in [
            'invoice_to_mail', 'admin_accept',
            'admin_edit_json_form', 'admin_cancel_edit', 'admin_change_json_form',
            'admin_add_custom_field_form', 'admin_add_custom_field',
            'send_invoice', 'cancel', 'ajouter_paiement',
            'cancel_reset', 'ajouter_paiement_reset',
            'renouveller', 'renouveller_reset',
        ]:
            permission_classes = [TenantAdminPermission, ]

        # Adhérer exige d'être connecté.
        # / Joining requires login.
        elif self.action == 'create':
            permission_classes = [permissions.IsAuthenticated]

        else:
            permission_classes = [permissions.AllowAny]
        return [permission() for permission in permission_classes]


# =============================================================================
# Classe `Tenant` (ViewSet) — SUPPRIMEE lors de la session 2026-05-16.
# / Class `Tenant` (ViewSet) — REMOVED during the 2026-05-16 session.
# =============================================================================
#
# Cette classe melangeait deux responsabilites disjointes :
#
# 1. Creation de tenant via le flow legacy `/tenant/new/`. Remplace par
#    l'app `onboard/` (wizard multi-step avec OTP, magic-link et SSO).
#    Methodes supprimees : `new`, `create_waiting_configuration`,
#    `emailconfirmation_tenant`, `onboard_stripe`, `onboard_stripe_return`.
#
# 2. Onboarding Stripe Connect d'un tenant EXISTANT (depuis l'admin
#    Unfold). Migre vers `PaiementStripe/views.py::StripeConnectOnboardingViewSet`.
#    Methodes deplacees : `onboard_stripe_from_config`,
#    `onboard_stripe_return_from_config`.
#
# / This class mixed two disjoint responsibilities: (1) legacy tenant
# creation flow, now in `onboard/`; (2) Stripe Connect onboarding for
# an existing tenant, moved to `PaiementStripe/views.py::StripeConnectOnboardingViewSet`.
#
# References :
#   - `TECH_DOC/SESSIONS/ONBOARD/03-session-recap.md`
#   - `TECH_DOC/SESSIONS/MOYENS_PAIEMENT/01-stripe-migration-spec.md`


# =============================================================================
# Helpers communs du choix de lieu (wizards admin + public).
# Le choix de lieu se fait en 2 pages, comme l'onboarding :
#   Page 1 (choix)  : adresse existante (liste filtrable) OU nom d'un nouveau lieu.
#   Page 2 (carte)  : carte pre-remplie avec le nom -> recherche auto + adresse.
# Les deux wizards partagent la logique ; seuls changent les URLs, le prefixe
# de session et les templates. On factorise ici au niveau module.
# / Shared place-selection helpers (admin + public wizards). Two pages like the
# onboarding flow: page 1 picks an existing address (filterable list) or a new
# place name; page 2 shows the map pre-filled with that name (auto-search). Both
# wizards share this logic; only URLs, session prefix and templates differ.
# =============================================================================

def _wizard_lieu_session_key(session_prefix, suffix):
    """Construit la cle de session prefixee pour le choix de lieu.
    / Build the prefixed session key for the place selection."""
    return f"{session_prefix}_{suffix}"


def _wizard_etape_choix_lieu(request, *, template, contexte_commun,
                             session_prefix, map_url_name, event_url_name):
    """
    Page 1 commune (admin + public) : choix du lieu.

    GET  : affiche le toggle (adresse existante filtrable / nouveau lieu).
    POST :
      - adresse existante -> on memorise le pk et on file a l'etape event.
      - nouveau lieu       -> on memorise le nom et on file a la page carte.

    / Shared step 1 (admin + public): place selection. GET shows the toggle;
    POST routes to the event step (existing) or to the map page (new).
    """
    addresses = PostalAddress.objects.all().order_by("name", "address_locality")
    config = Configuration.get_solo()

    contexte_page = dict(contexte_commun)
    contexte_page.update({
        "addresses": addresses,
        "default_address_pk": config.postal_address.pk if config.postal_address else None,
        # Email du proposeur : affiche seulement pour un visiteur anonyme.
        # / Proposer email: shown only for an anonymous visitor.
        "demander_email": not request.user.is_authenticated,
    })

    if request.method == "GET":
        context = get_context(request)
        context.update(contexte_page)
        context.update({"initial": {}, "errors": {}})
        return render(request, template, context=context)

    # POST
    serializer = WizardPlaceSelectSerializer(data=request.POST, context={"request": request})
    if not serializer.is_valid():
        context = get_context(request)
        context.update(contexte_page)
        context.update({"initial": request.POST.dict(), "errors": serializer.errors})
        return render(request, template, context=context, status=422)

    data = serializer.validated_data

    # Email du proposeur (anonyme) : on le garde en session pour la
    # finalisation (creation/recuperation du compte SANS validation immediate).
    # / Proposer email (anonymous): kept in session for finalization
    # (account get_or_create WITHOUT immediate email validation).
    email_proposeur = (data.get("email_proposeur") or "").strip()
    if email_proposeur:
        request.session[_wizard_lieu_session_key(session_prefix, "email_proposeur")] = email_proposeur

    # Ce formulaire (adresse existante OU nouveau lieu saisi à la main) ne vient
    # PAS d'une fiche Tiers-Lieux. On nettoie un éventuel pré-remplissage TL
    # resté en session — cas : l'utilisateur avait cliqué « Utiliser ce lieu »
    # puis est revenu en arrière pour saisir le lieu à la main. Sans ce nettoyage,
    # la page carte poserait le marqueur sur l'ancienne fiche (GPS résiduel) au
    # lieu de lancer la recherche Nominatim sur le nouveau nom.
    # / This form (existing address OR hand-typed new place) does NOT come from a
    # Tiers-Lieux record. Clear any leftover TL pre-fill in session (user clicked
    # "Use this place" then went back to type manually). Otherwise the map step
    # would place the marker on the stale record instead of running Nominatim.
    request.session.pop(_wizard_lieu_session_key(session_prefix, "tierslieux_adresse_recherche"), None)
    request.session.pop(_wizard_lieu_session_key(session_prefix, "tierslieux_prefill"), None)

    if data["_mode"] == "existing":
        # Adresse existante : on garde le pk et on nettoie un eventuel nom.
        # / Existing address: keep the pk, clear any pending new-place name.
        request.session[_wizard_lieu_session_key(session_prefix, "postal_address_pk")] = data["postal_address"]
        request.session.pop(_wizard_lieu_session_key(session_prefix, "new_address_name"), None)
        return redirect(event_url_name)

    # Nouveau lieu : on garde le nom et on va sur la page carte.
    # / New place: keep the name and go to the map page.
    request.session[_wizard_lieu_session_key(session_prefix, "new_address_name")] = data["new_address_name"]
    request.session.pop(_wizard_lieu_session_key(session_prefix, "postal_address_pk"), None)
    return redirect(map_url_name)


def _wizard_etape_carte_lieu(request, *, template, contexte_commun,
                             session_prefix, choix_url_name, event_url_name):
    """
    Page 2 commune (admin + public) : carte du nouveau lieu.

    Le nom du lieu a ete saisi en page 1 et vit en session ; on s'en sert pour
    pre-remplir la recherche de la carte (le widget lance la recherche tout
    seul). POST -> cree la PostalAddress et file a l'etape event.

    / Shared step 2 (admin + public): new-place map. The place name lives in
    session (entered on page 1) and pre-fills the map search (the widget
    auto-runs it). POST creates the PostalAddress and goes to the event step.
    """
    nom_nouveau_lieu = request.session.get(
        _wizard_lieu_session_key(session_prefix, "new_address_name")
    )
    if not nom_nouveau_lieu:
        # Pas de nom en session (acces direct) -> retour au choix du lieu.
        # / No name in session (direct access) -> back to place selection.
        return redirect(choix_url_name)

    contexte_page = dict(contexte_commun)
    contexte_page.update({"new_address_name": nom_nouveau_lieu})

    # Texte de recherche pré-rempli pour le widget carte : si on vient d'une
    # fiche Tiers-Lieux (CHANTIER-04), on passe l'adresse complète pour que le
    # géocodage trouve le bon point ; sinon le nom du lieu suffit.
    # / Pre-filled search text for the map widget: full address if coming from a
    # Tiers-Lieux record, otherwise the place name.
    adresse_recherche = request.session.get(
        _wizard_lieu_session_key(session_prefix, "tierslieux_adresse_recherche")
    )
    contexte_page.update({"adresse_recherche": adresse_recherche or nom_nouveau_lieu})

    # Pré-remplissage GPS + adresse structurée (si on vient d'une fiche
    # Tiers-Lieux avec coordonnées) : le widget carte pose le marqueur sur la
    # géoloc de l'API et remplit les champs DIRECTEMENT, sans géocodage.
    # On garantit TOUTES les clés (même vides) : dans un template Django,
    # `valeur|default:prefill.latitude` lève VariableDoesNotExist si la clé
    # `latitude` manque (la résolution d'un ARGUMENT de filtre ne tolère pas une
    # clé absente, contrairement à l'opérande principal). En saisie manuelle, le
    # prefill est absent -> dict de clés vides -> le widget bascule sur Nominatim.
    # / GPS + structured-address pre-fill (from a Tiers-Lieux record with coords):
    # the widget places the marker and fills fields directly. We ensure ALL keys
    # (even empty): a missing dict key in a filter argument (`default:prefill.x`)
    # raises VariableDoesNotExist. Manual entry -> empty keys -> widget uses Nominatim.
    prefill_session = request.session.get(
        _wizard_lieu_session_key(session_prefix, "tierslieux_prefill")
    ) or {}
    prefill = {
        "latitude": prefill_session.get("latitude", ""),
        "longitude": prefill_session.get("longitude", ""),
        "street_address": prefill_session.get("street_address", ""),
        "postal_code": prefill_session.get("postal_code", ""),
        "address_locality": prefill_session.get("address_locality", ""),
    }
    contexte_page.update({"prefill": prefill})

    if request.method == "GET":
        context = get_context(request)
        context.update(contexte_page)
        context.update({"initial": {}, "errors": {}})
        return render(request, template, context=context)

    # POST
    serializer = WizardPlaceMapSerializer(data=request.POST)
    if not serializer.is_valid():
        context = get_context(request)
        context.update(contexte_page)
        context.update({"initial": request.POST.dict(), "errors": serializer.errors})
        return render(request, template, context=context, status=422)

    data = serializer.validated_data
    # Creation de la PostalAddress via le serializer schema.org existant.
    # / Create the PostalAddress via the existing schema.org serializer.
    from api_v2.serializers import PostalAddressCreateSerializer
    payload = {
        "name": nom_nouveau_lieu,
        "streetAddress": data["street_address"],
        "addressLocality": data["address_locality"],
        "postalCode": data["postal_code"],
        "addressCountry": data.get("address_country") or "France",
    }
    pa_ser = PostalAddressCreateSerializer(data=payload, context={"request": request})
    pa_ser.is_valid(raise_exception=True)
    addr = pa_ser.save()
    # Ajout lat/lng (non gere par le serializer schema.org).
    # / Add lat/lng (not handled by the schema.org serializer).
    addr.latitude = data["place_latitude"]
    addr.longitude = data["place_longitude"]
    addr.save(update_fields=["latitude", "longitude"])

    request.session[_wizard_lieu_session_key(session_prefix, "postal_address_pk")] = str(addr.pk)
    request.session.pop(_wizard_lieu_session_key(session_prefix, "new_address_name"), None)
    request.session.pop(_wizard_lieu_session_key(session_prefix, "tierslieux_adresse_recherche"), None)
    request.session.pop(_wizard_lieu_session_key(session_prefix, "tierslieux_prefill"), None)
    return redirect(event_url_name)


# =============================================================================
# Helpers communs des brouillons d'evenements (etape "events" des 2 wizards).
# On peut ajouter PLUSIEURS evenements avant de finaliser (repris du formulaire
# multi-events de l'onboarding). Les brouillons vivent en session HTTP (liste
# de dicts) ; les images uploadees sont stockees en `default_storage` et seul
# leur chemin relatif est garde dans la session. La finalisation (propre a
# chaque wizard) cree N `Event` partageant le lieu choisi a l'etape 1.
# / Shared event-draft helpers (the "events" step of both wizards). The user
# can add SEVERAL events before finalizing (mirrors the onboarding multi-event
# form). Drafts live in the HTTP session (list of dicts); uploaded images go to
# default_storage and only their relative path is kept in the session. Finalize
# (per-wizard) creates N Events sharing the place chosen at step 1.
# =============================================================================

def _wizard_drafts_key(session_prefix):
    """Cle de session de la liste des brouillons d'events.
    / Session key of the event drafts list."""
    return f"{session_prefix}_event_drafts"


def _wizard_get_drafts(request, session_prefix):
    """Liste des brouillons (jamais None).
    / Drafts list (never None)."""
    return request.session.get(_wizard_drafts_key(session_prefix), [])


def _wizard_set_drafts(request, session_prefix, drafts):
    """Ecrit la liste des brouillons en session.
    / Persist the drafts list in session."""
    request.session[_wizard_drafts_key(session_prefix)] = drafts
    request.session.modified = True


def _wizard_store_draft_image(image_file, session_prefix):
    """
    Stocke une image de brouillon dans `default_storage` et renvoie son
    chemin relatif (gardable en session JSON, compatible S3). Meme approche
    que l'onboarding (cf. onboard/views.py events_add).
    / Store a draft image in default_storage and return its relative path
    (JSON-session friendly, S3-compatible). Same approach as onboarding.
    """
    import os
    import uuid as uuid_module

    from django.core.files.storage import default_storage

    _, extension = os.path.splitext(image_file.name or "")
    extension = (extension or ".bin").lower()
    chemin_cible = (
        f"event_wizard_drafts/{session_prefix}/"
        f"{uuid_module.uuid4().hex}{extension}"
    )
    return default_storage.save(chemin_cible, image_file)


def _wizard_render_events_inner(request, *, session_prefix, inner_context, status=200):
    """
    Rend le partial HTMX `_events_inner.html` (liste des brouillons + sous-form
    d'ajout). Cible des swaps add/remove. `inner_context` porte les variables
    propres au wizard (add_url, remove_url_name, show_admin_fields, all_tags).
    / Render the HTMX partial `_events_inner.html` (drafts list + add sub-form).
    Target of the add/remove swaps. `inner_context` carries wizard-specific
    variables (add_url, remove_url_name, show_admin_fields, all_tags).
    """
    contexte = dict(inner_context)
    contexte.setdefault("errors", {})
    contexte.setdefault("initial", {})
    contexte["events"] = _wizard_get_drafts(request, session_prefix)
    return render(
        request,
        "fonctionnel/event_wizard/_events_inner.html",
        context=contexte,
        status=status,
    )


def _wizard_events_add_generic(request, *, serializer_class, session_prefix,
                               build_draft, inner_context):
    """
    Ajoute un brouillon d'event (commun admin + public).
    Valide le sous-form, stocke l'image eventuelle, append le brouillon en
    session, puis re-rend le partial liste+form. En cas d'erreur : re-rend
    avec les erreurs et les valeurs saisies (status 422), liste inchangee.
    / Add an event draft (shared admin + public). Validate, store optional
    image, append to session, re-render the list+form partial. On error:
    re-render with errors + submitted values (422), list unchanged.
    """
    # Pour les ImageField : fusionner POST + FILES.
    # / For ImageField support: merge POST + FILES.
    data_combined = request.POST.copy()
    for f_key in request.FILES:
        data_combined[f_key] = request.FILES[f_key]

    serializer = serializer_class(data=data_combined)
    if not serializer.is_valid():
        # On renvoie 200 (et NON 422) volontairement : HTMX ne swappe pas les
        # reponses 4xx par defaut, et le skin reunion n'a pas de config
        # `htmx:beforeOnLoad` pour forcer le swap sur erreur. Renvoyer 200 avec
        # le partial re-rendu (erreurs + valeurs saisies) garantit l'affichage.
        # Meme choix que le multi-events de l'onboarding.
        # / Return 200 (NOT 422) on purpose: HTMX won't swap 4xx by default and
        # the reunion skin has no swap-on-error config. 200 + the re-rendered
        # partial (errors + submitted values) guarantees display. Same choice
        # as the onboarding multi-event form.
        return _wizard_render_events_inner(
            request,
            session_prefix=session_prefix,
            inner_context={
                **inner_context,
                "errors": serializer.errors,
                "initial": request.POST.dict(),
            },
        )

    validated = serializer.validated_data
    image_path = None
    if validated.get("image"):
        image_path = _wizard_store_draft_image(validated["image"], session_prefix)

    # Le wizard decide quels champs garder dans le brouillon (public vs admin).
    # / The wizard decides which fields to keep in the draft (public vs admin).
    draft = build_draft(validated, image_path)

    drafts = _wizard_get_drafts(request, session_prefix)
    drafts.append(draft)
    _wizard_set_drafts(request, session_prefix, drafts)

    return _wizard_render_events_inner(
        request, session_prefix=session_prefix, inner_context=inner_context,
    )


def _wizard_events_remove_generic(request, idx, *, session_prefix, inner_context):
    """
    Retire le brouillon a l'index `idx` (commun admin + public) et supprime
    son image temporaire eventuelle. Re-rend le partial liste+form.
    / Remove the draft at index `idx` (shared) and delete its temp image if
    any. Re-render the list+form partial.
    """
    drafts = _wizard_get_drafts(request, session_prefix)
    try:
        index = int(idx)
    except (TypeError, ValueError):
        index = -1

    if 0 <= index < len(drafts):
        brouillon_retire = drafts.pop(index)
        # Nettoyage de l'image temporaire (si presente).
        # / Clean up the temp image (if any).
        if brouillon_retire.get("image"):
            from django.core.files.storage import default_storage
            try:
                default_storage.delete(brouillon_retire["image"])
            except Exception as erreur_suppression:
                logger.warning(
                    "Suppression image brouillon échouée: %s", erreur_suppression
                )
        _wizard_set_drafts(request, session_prefix, drafts)

    return _wizard_render_events_inner(
        request, session_prefix=session_prefix, inner_context=inner_context,
    )


def _attacher_image_brouillon(event, draft):
    """
    Migre l'image temporaire du brouillon (event_wizard_drafts/...) vers le champ
    img de l'event (dossier images/).
    save=False : l'event sera sauve UNE seule fois par l'appelant, donc les signaux
    post_save ne se declenchent qu'une fois.
    ATTENTION : le fichier temporaire n'est PAS supprime ici. La creation des
    events est enveloppee dans transaction.atomic() (doublon possible) : un
    rollback DB n'annule pas une suppression de fichier, et les brouillons
    conserves en session referencent encore ce chemin. La suppression se fait
    par l'appelant APRES le commit (step2_event).
    / Migrate the draft temp image into event.img (images/).
    save=False: the caller saves the event once (signals fire once).
    WARNING: the temp file is NOT deleted here. Event creation runs inside
    transaction.atomic() (duplicates possible): a DB rollback does not undo a
    file deletion, and the session drafts still reference this path. The
    caller deletes temp files AFTER the commit (step2_event).

    LOCALISATION : BaseBillet/views.py
    """
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    chemin_temp = draft.get("image")
    if not chemin_temp or not default_storage.exists(chemin_temp):
        return
    with default_storage.open(chemin_temp, "rb") as fichier_temp:
        contenu = fichier_temp.read()
    extension = os.path.splitext(chemin_temp)[1] or ".jpg"
    # Recopie reelle dans images/ (variations StdImage generees a la sauvegarde).
    # / Real copy into images/ (StdImage variations generated on save).
    event.img.save(f"event_{uuid.uuid4().hex[:8]}{extension}", ContentFile(contenu), save=False)


def _creer_event_depuis_brouillon(draft, postal_address, user, est_staff):
    """
    Cree un Event depuis un brouillon du wizard UNIFIE (CHANTIER-03).
    - Staff -> event publie (published=True, is_proposal=False).
    - Public -> proposition (published=False, is_proposal=True) + tag automatique
      (FederationConfiguration.tag_auto_proposition) si configure.
    Tags du formulaire : staff = creation libre ; public = UNIQUEMENT les tags
    EXISTANTS (anti-spam, pas de creation par un visiteur).
    jauge_max + produit FREERES : pour tous (staff comme proposeurs).
    / Create an Event from a unified-wizard draft. Staff -> published; public ->
    proposal + auto tag; public form tags limited to existing tags (no creation).

    LOCALISATION : BaseBillet/views.py
    """
    from django.utils.dateparse import parse_datetime

    event = Event(
        name=(draft.get("name") or "").strip(),
        datetime=parse_datetime(draft["datetime"]),
        # Le textarea du wizard envoie du texte brut : converti en HTML
        # (sauts de ligne, liens), puis nettoyé et rangé comme dans l'admin.
        # / Wizard textarea sends plain text: converted, sanitized, tidied.
        long_description=normaliser_html_editeur(
            admin_clean_html(texte_brut_vers_html(draft.get("long_description") or ""))
        ),
        postal_address=postal_address,
        created_by=user if user.is_authenticated else None,
        published=est_staff,
        is_proposal=not est_staff,
    )
    _attacher_image_brouillon(event, draft)

    # Jauge + produit FREERES : pour tous (staff comme proposeurs).
    # / Gauge + FREERES product: for everyone (staff and proposers).
    jauge = draft.get("jauge_max")
    if jauge:
        event.jauge_max = jauge
        event.show_gauge = True
    event.save()

    # Reglages d'agenda participatif (deplaces sur FederationConfiguration).
    # / Participatory-agenda settings (moved to FederationConfiguration).
    federation_config = FederationConfiguration.get_solo()

    # Tags saisis dans le formulaire (sépares par virgule/point-virgule).
    # / Form tags (comma/semicolon separated).
    noms_tags = [t.strip() for t in re.split(r"[,;]", draft.get("tags") or "") if t.strip()]
    if est_staff:
        # Staff : creation libre des tags.
        # / Staff: free tag creation.
        for tname in noms_tags:
            tag_obj, _tag_created = Tag.objects.get_or_create(name=tname)
            event.tag.add(tag_obj)
    else:
        # Public : on ne garde que les tags EXISTANTS (pas de creation).
        # / Public: keep only EXISTING tags (no creation).
        for tag_obj in Tag.objects.filter(name__in=noms_tags):
            event.tag.add(tag_obj)
        # Tag automatique des propositions, si configure.
        # / Automatic proposal tag, if configured.
        if federation_config.tag_auto_proposition_id:
            event.tag.add(federation_config.tag_auto_proposition)

    if jauge:
        free_res = Product.objects.filter(
            categorie_article=Product.FREERES, publish=True, archive=False
        ).first()
        if free_res:
            event.products.add(free_res)

    # Comptes à mentionner saisis : l'évènement reçoit tout de suite sa préparation de
    # com' (onglet « Réseaux sociaux » de l'admin), textes tirés des modèles du lieu.
    # Sans mention, rien n'est créé : la fiche la créera à sa première ouverture.
    # / Typed mentions: the event gets its social networks preparation right away.
    mentions_instagram = draft.get("mentions_instagram") or ""
    mentions_mastodon = draft.get("mentions_mastodon") or ""
    if mentions_instagram or mentions_mastodon:
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        PreparationCommunication.objects.create(
            event=event,
            mentions_instagram=mentions_instagram,
            mentions_mastodon=mentions_mastodon,
            mode_image_post=configuration_reseaux.mode_des_images,
            mode_image_story=configuration_reseaux.mode_des_images,
            **textes_depuis_les_modeles(
                event,
                configuration_reseaux,
                mentions_instagram=mentions_instagram,
                mentions_mastodon=mentions_mastodon,
            ),
        )

    return event


class EventWizard(viewsets.ViewSet):
    """
    Wizard event UNIFIE (front, CHANTIER-03). Remplace EventWizardAdmin +
    EventWizardPublic. Un seul parcours, comportement selon le contexte :
    - Staff (droits de creation d'event) : champs jauge/tags, event PUBLIE.
    - Public (connecte ou anonyme autorise) : proposition moderee + tag auto.
    Acces public conditionne par module_agenda_participatif + proposition_anonyme_autorisee.
    / Unified front event wizard. Staff -> published; public -> moderated proposal.

    LOCALISATION : BaseBillet/views.py
    """
    authentication_classes = [SessionAuthentication]
    permission_classes = [permissions.AllowAny]

    SESSION_PREFIX = "event_wizard"

    def _session_key(self, suffix):
        return f"{self.SESSION_PREFIX}_{suffix}"

    def _est_staff(self, request):
        # Staff = a les droits de creation d'event (meme permission que l'ancien wizard admin).
        # / Staff = has event-creation rights (same permission as the old admin wizard).
        return bool(CanCreateEventPermission().has_permission(request, self))

    def _garde_acces(self, request):
        """
        Garde d'acces du wizard. Staff : toujours autorise. Public : seulement si
        l'agenda participatif est actif ; anonyme : seulement si autorise par la config.
        / Access guard. Staff always; public if participatory agenda on; anonymous
        only if allowed by config.
        Retourne un redirect/raise si refuse, None sinon.
        """
        if self._est_staff(request):
            return None
        federation_config = FederationConfiguration.get_solo()
        if not federation_config.module_agenda_participatif:
            raise Http404()
        if not request.user.is_authenticated and not federation_config.proposition_anonyme_autorisee:
            messages.add_message(request, messages.WARNING,
                                 _("Merci de vous connecter d'abord."))
            return redirect(f"{reverse('event-list')}?login=1")
        return None

    def _postal_address_ou_redirect(self, request):
        # Lieu imposé : toujours l'adresse du lieu, même si la session en garde une autre.
        # / Imposed place: always the venue's address, whatever the session holds.
        if self._le_lieu_est_impose():
            return Configuration.get_solo().postal_address, None
        pk = request.session.get(self._session_key("postal_address_pk"))
        if not pk:
            return None, redirect("event-wizard-place")
        try:
            return PostalAddress.objects.get(pk=pk), None
        except PostalAddress.DoesNotExist:
            request.session.pop(self._session_key("postal_address_pk"), None)
            return None, redirect("event-wizard-place")

    def _inner_context_events(self, request, postal_address):
        est_staff = self._est_staff(request)
        module_reseaux_sociaux_allume = Configuration.get_solo().module_reseaux_sociaux
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        return {
            "add_url": reverse("event-wizard-events-add"),
            "remove_url_name": "event-wizard-events-remove",
            "show_admin_fields": est_staff,
            # Tags existants : pour le staff (autocomplete libre) ET le public
            # (selection parmi l'existant, pas de creation).
            # / Existing tags: free for staff, selection-only for public.
            "all_tags": Tag.objects.all().order_by("name"),
            "postal_address": postal_address,
            # Un champ de mentions par réseau CONNECTÉ, module « Réseaux sociaux » allumé.
            # / One mentions field per CONNECTED network, social networks module on.
            "demander_la_mention_instagram": (
                module_reseaux_sociaux_allume and configuration_reseaux.instagram_est_connecte()
            ),
            "demander_la_mention_mastodon": (
                module_reseaux_sociaux_allume and configuration_reseaux.mastodon_est_connecte()
            ),
        }

    def _le_lieu_est_impose(self):
        """
        Vrai si les évènements prennent l'adresse du lieu, sans choix possible : le
        lieu a une adresse et FederationConfiguration.autoriser_un_autre_lieu est
        décoché. Même règle pour le staff et le public.
        / True if events get the venue's address with no choice: same for everyone.
        """
        lieu_avec_adresse = Configuration.get_solo().postal_address is not None
        autre_lieu_autorise = FederationConfiguration.get_solo().autoriser_un_autre_lieu
        return lieu_avec_adresse and not autre_lieu_autorise

    def _sauter_l_etape_lieu(self, request):
        """
        Vrai si l'étape « Lieu » passe directement à l'étape « Évènements », avec
        l'adresse du lieu (Configuration.postal_address).
        - Lieu sans adresse : jamais, il faut en choisir ou en créer une.
        - Lieu imposé : toujours, même pour un POST du formulaire de lieu.
        - Autre lieu autorisé : sauf si la personne vient du lien « Modifier »
          (?modifier=1) ou envoie le formulaire de lieu (POST).
        / True if the place step jumps to the events step with the venue's address.
        """
        if Configuration.get_solo().postal_address is None:
            return False
        if self._le_lieu_est_impose():
            return True
        if request.method == "POST":
            return False
        return request.GET.get("modifier") != "1"

    def _adresse_pour_modifier_le_lieu(self):
        """
        Le lien « Modifier » / « Précédent » vers le formulaire de lieu, ou None si le
        lieu est imposé.
        / The link to the place form, or None when the place is imposed.
        """
        if self._le_lieu_est_impose():
            return None
        if Configuration.get_solo().postal_address is None:
            return reverse("event-wizard-place")
        return f"{reverse('event-wizard-place')}?modifier=1"

    def _build_draft(self, validated, image_path):
        # tags + jauge_max stockes dans le brouillon ; le filtrage par role
        # se fait a la creation (_creer_event_depuis_brouillon).
        # / tags + jauge_max kept in the draft; role filtering happens at creation.
        draft = {
            "name": validated["name"].strip(),
            "datetime": validated["datetime"].isoformat(),
            "long_description": validated.get("long_description") or "",
            "tags": validated.get("tags", ""),
            "jauge_max": validated.get("jauge_max"),
            "mentions_instagram": (validated.get("mentions_instagram") or "").strip(),
            "mentions_mastodon": (validated.get("mentions_mastodon") or "").strip(),
        }
        if image_path:
            draft["image"] = image_path
        return draft

    @action(detail=False, methods=["GET", "POST"], url_path="place", url_name="place")
    def step1_place(self, request):
        garde = self._garde_acces(request)
        if garde:
            return garde

        # Lieu gardé : les évènements prennent l'adresse du lieu, et on passe
        # directement à l'étape « Évènements » (voir _sauter_l_etape_lieu).
        # / Place kept: events get the venue's address; go straight to the events step.
        if self._sauter_l_etape_lieu(request):
            adresse_du_lieu = Configuration.get_solo().postal_address
            request.session[self._session_key("postal_address_pk")] = adresse_du_lieu.pk
            return redirect("event-wizard-event")

        est_staff = self._est_staff(request)
        contexte_commun = {
            "wizard_title": _("Ajouter un évènement") if est_staff else _("Proposer un évènement"),
            "wizard_step_label": _("Lieu"),
            "form_action_url": reverse("event-wizard-place"),
            "next_step_label": _("Continuer"),
        }
        return _wizard_etape_choix_lieu(
            request,
            template="fonctionnel/event_wizard/public_step1_place.html",
            contexte_commun=contexte_commun,
            session_prefix=self.SESSION_PREFIX,
            map_url_name="event-wizard-map",
            event_url_name="event-wizard-event",
        )

    @action(detail=False, methods=["GET", "POST"], url_path="map", url_name="map")
    def step_map(self, request):
        garde = self._garde_acces(request)
        if garde:
            return garde
        # Lieu imposé : pas de création de lieu. L'étape « Lieu » pose l'adresse du lieu.
        # / Imposed place: no place creation; the place step sets the venue's address.
        if self._le_lieu_est_impose():
            return redirect("event-wizard-place")
        est_staff = self._est_staff(request)
        contexte_commun = {
            "wizard_title": _("Ajouter un évènement") if est_staff else _("Proposer un évènement"),
            "wizard_step_label": _("Localiser le nouveau lieu"),
            "form_action_url": reverse("event-wizard-map"),
            "next_step_label": _("Continuer"),
            # Retour par « ?modifier=1 », sinon l'étape « Lieu » renverrait aussitôt
            # à l'adresse du lieu.
            # / Back with "?modifier=1", otherwise the place step would skip.
            "wizard_back_url": (
                self._adresse_pour_modifier_le_lieu() or reverse("event-wizard-place")
            ),
        }
        return _wizard_etape_carte_lieu(
            request,
            template="fonctionnel/event_wizard/public_step_map.html",
            contexte_commun=contexte_commun,
            session_prefix=self.SESSION_PREFIX,
            choix_url_name="event-wizard-place",
            event_url_name="event-wizard-event",
        )

    @action(detail=False, methods=["GET", "POST"], url_path="event", url_name="event")
    def step2_event(self, request):
        garde = self._garde_acces(request)
        if garde:
            return garde
        postal_address, redirection = self._postal_address_ou_redirect(request)
        if redirection:
            return redirection
        est_staff = self._est_staff(request)

        if request.method == "GET":
            context = get_context(request)
            context.update({
                "wizard_title": _("Ajouter des évènements") if est_staff else _("Proposer des évènements"),
                "wizard_step_label": _("Évènements"),
                "finalize_url": reverse("event-wizard-event"),
                "finalize_label": _("Créer les évènements") if est_staff else _("Envoyer ma proposition"),
                # Lien « Modifier » / « Précédent » vers le formulaire de lieu, ou None.
                # / Link to the place form, or None.
                "back_url": self._adresse_pour_modifier_le_lieu(),
                # E-mail d'une personne non connectée : demandé ici s'il ne l'a pas été
                # à l'étape « Lieu » (étape sautée).
                # / Anonymous proposer's email: asked here when the place step was skipped.
                "demander_email": (
                    not request.user.is_authenticated
                    and not request.session.get(self._session_key("email_proposeur"))
                ),
                "est_staff": est_staff,
                "events": _wizard_get_drafts(request, self.SESSION_PREFIX),
                "errors": {}, "initial": {},
            })
            context.update(self._inner_context_events(request, postal_address))
            return render(request, "fonctionnel/event_wizard/step2_event.html",
                          context=context)

        # POST = finalisation.
        # / POST = finalize.
        drafts = _wizard_get_drafts(request, self.SESSION_PREFIX)
        if not drafts:
            messages.add_message(request, messages.WARNING,
                _("Ajoutez au moins un évènement avant de continuer."))
            return redirect("event-wizard-event")

        # Qui sera l'auteur (created_by) des evenements ?
        # - staff / connecte : l'utilisateur de la requete.
        # - anonyme : on cree (ou recupere) un compte depuis l'email saisi a
        #   l'etape 1, SANS envoyer le mail de validation (send_mail=False).
        #   La personne validera son email elle-meme plus tard. L'evenement
        #   reste une proposition moderee (est_staff=False).
        # / Event author (created_by): request user for staff/logged-in. For an
        # anonymous visitor we get_or_create a user from the step-1 email
        # WITHOUT sending the validation mail; the event stays a moderated
        # proposal.
        user_pour_creation = request.user
        if not est_staff and not request.user.is_authenticated:
            email_proposeur = request.session.get(self._session_key("email_proposeur"))

            # Étape « Lieu » sautée : l'e-mail arrive avec le formulaire d'envoi.
            # / Place step skipped: the email comes with the finalize form.
            if not email_proposeur:
                email_saisi = (request.POST.get("email_proposeur") or "").strip()
                try:
                    validate_email(email_saisi)
                    email_proposeur = email_saisi
                except DjangoValidationError:
                    email_proposeur = None

            if not email_proposeur:
                # Email perdu (session expiree, acces direct) : retour etape 1.
                # / Email lost (expired session, direct access): back to step 1.
                messages.add_message(request, messages.WARNING,
                    _("Merci d'indiquer votre adresse e-mail pour proposer un évènement."))
                return redirect("event-wizard-place")
            user_pour_creation = get_or_create_user(email_proposeur, send_mail=False)
            if user_pour_creation is None:
                # get_or_create_user renvoie None si l'email est marque en erreur.
                # / get_or_create_user returns None if the email is flagged in error.
                messages.add_message(request, messages.ERROR,
                    _("Cette adresse e-mail pose un problème. Merci de nous contacter."))
                return redirect("event-wizard-place")

        # Creation en bloc : tout ou rien. Un doublon (name + datetime,
        # unique_together sur Event) levait un 500 brut ; on le transforme en
        # message de formulaire et on garde les brouillons en session pour
        # que la personne corrige.
        # / All-or-nothing creation. A duplicate (name + datetime,
        # unique_together on Event) used to raise a bare 500; turn it into a
        # form message and keep the drafts in session so the user can fix.
        evenements_crees = []
        try:
            with db_transaction.atomic():
                for draft in drafts:
                    evenements_crees.append(
                        _creer_event_depuis_brouillon(draft, postal_address, user_pour_creation, est_staff)
                    )
        except IntegrityError as erreur_integrite:
            # Trace pour le diagnostic en prod : le message utilisateur suppose
            # un doublon name+datetime, mais toute violation d'integrite passe ici.
            # / Prod diagnostics trace: the user message assumes a name+datetime
            # duplicate, but any integrity violation lands here.
            logger.warning(f"EventWizard finalize IntegrityError : {erreur_integrite}")
            messages.add_message(request, messages.WARNING,
                _("Un évènement avec le même nom existe déjà à cette date. "
                  "Modifiez le nom ou la date avant de valider."))
            return redirect("event-wizard-event")

        # COMMIT reussi : on peut maintenant supprimer les images temporaires
        # des brouillons. Pas avant — un rollback DB n'annule pas une
        # suppression de fichier, et les brouillons conserves en session en
        # auraient encore besoin pour un nouvel essai (cf. _attacher_image_brouillon).
        # / COMMIT succeeded: temp draft images can now be deleted. Not before —
        # a DB rollback does not undo a file deletion, and the session drafts
        # would still need them for a retry.
        from django.core.files.storage import default_storage
        for draft in drafts:
            chemin_temp = draft.get("image")
            if chemin_temp and default_storage.exists(chemin_temp):
                default_storage.delete(chemin_temp)

        request.session.pop(_wizard_drafts_key(self.SESSION_PREFIX), None)
        request.session.pop(self._session_key("postal_address_pk"), None)
        request.session.pop(self._session_key("email_proposeur"), None)
        request.session.modified = True

        nombre = len(evenements_crees)
        if est_staff:
            messages.add_message(request, messages.SUCCESS,
                _("%(n)s évènement(s) créé(s).") % {"n": nombre})
            if nombre == 1:
                ev = evenements_crees[0]
                return redirect(reverse("event-detail", kwargs={"pk": ev.slug or ev.uuid}))
            return redirect("event-list")
        # Public : page de remerciement.
        # / Public: thank-you page.
        return redirect("event-wizard-done")

    @action(detail=False, methods=["POST"], url_path="events/add", url_name="events-add")
    def events_add(self, request):
        garde = self._garde_acces(request)
        if garde:
            return garde
        postal_address, redirection = self._postal_address_ou_redirect(request)
        if redirection:
            return redirection
        return _wizard_events_add_generic(
            request,
            serializer_class=WizardEventSerializer,
            session_prefix=self.SESSION_PREFIX,
            build_draft=self._build_draft,
            inner_context=self._inner_context_events(request, postal_address),
        )

    @action(detail=False, methods=["POST"],
            url_path=r"events/remove/(?P<idx>[0-9]+)", url_name="events-remove")
    def events_remove(self, request, idx=None):
        garde = self._garde_acces(request)
        if garde:
            return garde
        postal_address, redirection = self._postal_address_ou_redirect(request)
        if redirection:
            return redirection
        return _wizard_events_remove_generic(
            request, idx,
            session_prefix=self.SESSION_PREFIX,
            inner_context=self._inner_context_events(request, postal_address),
        )

    # -------------------------------------------------------------------------
    # Intégration recensement Tiers-Lieux (CHANTIER-04). Trois aides HTMX à
    # l'étape 1 : détecter l'instance du proposeur, chercher son lieu dans le
    # recensement national, et l'utiliser pour pré-remplir le nouveau lieu.
    # / Tiers-Lieux directory integration (CHANTIER-04). Three HTMX helpers on
    # step 1: detect the proposer's instance, search the national directory,
    # and use a record to pre-fill the new place.
    # -------------------------------------------------------------------------

    @action(detail=False, methods=["POST"], url_path="check-instance", url_name="check-instance")
    def check_instance(self, request):
        """
        Détecte si l'email saisi correspond à un compte qui administre déjà une
        ou plusieurs instances TiBillet. Renvoie un encart d'invitation
        (non-bloquant) ou une réponse vide. Déclenché en HTMX au blur de l'email.
        / Detect whether the typed email belongs to an account that already
        manages TiBillet instance(s). Returns an invitation partial or empty.

        POST et non GET : l'email ne doit jamais passer dans une URL (journaux
        d'accès du serveur et du proxy).
        / POST, not GET: the email must never be in a URL (access logs).

        LOCALISATION : BaseBillet/views.py
        """
        email = (request.POST.get("email_proposeur") or "").strip()
        if not email:
            return HttpResponse("")

        # Rate-limit léger par IP : limite l'énumération email -> instance.
        # Au-delà de 20 requêtes/min/IP, on répond vide (silencieux : aucun
        # indice qu'une limite existe). Clé scopée au tenant courant.
        # / Light per-IP rate-limit to curb email -> instance enumeration:
        # beyond 20 req/min/IP, return empty silently. Tenant-scoped cache key.
        ip = request.META.get("REMOTE_ADDR", "")
        cle_rate = f"check_instance_rate:{connection.tenant.uuid}:{ip}"
        nb_appels = cache.get(cle_rate, 0)
        if nb_appels >= 20:
            return HttpResponse("")
        cache.set(cle_rate, nb_appels + 1, 60)

        # Le modèle User est SHARED : on peut chercher dans le schéma courant.
        # / The User model is SHARED: we can search from the current schema.
        user = TibilletUser.objects.filter(email__iexact=email).first()
        if not user:
            return HttpResponse("")

        # Instances administrées par ce compte (M2M client_admin). On construit
        # pour chacune le lien vers son propre wizard de proposition.
        # / Instances managed by this account; build the link to each wizard.
        instances = []
        for tenant in user.client_admin.all():
            domaine = tenant.get_primary_domain()
            if not domaine:
                continue
            instances.append({
                "name": tenant.name,
                "wizard_url": f"https://{domaine.domain}/event/wizard/place/",
            })

        if not instances:
            return HttpResponse("")

        # Tags que CE tenant fédère automatiquement : à suggérer au proposeur
        # pour que son évènement remonte ici (cf. CHANTIER FEDERATION).
        # / Tags this tenant auto-federates: suggested so the event shows here.
        federation_config = FederationConfiguration.get_solo()
        tags_a_suggerer = [tag.name for tag in federation_config.tags_federation.all()]

        return render(request, "fonctionnel/event_wizard/_instance_trouvee.html", {
            "instances": instances,
            "tags_a_suggerer": tags_a_suggerer,
        })

    @action(detail=False, methods=["GET"], url_path="search-tierslieux", url_name="search-tierslieux")
    def search_tierslieux(self, request):
        """
        Cherche le lieu du proposeur dans le recensement national Tiers-Lieux.
        Déclenché en HTMX (débounce) quand aucune adresse locale ne correspond.
        / Search the proposer's place in the national Tiers-Lieux directory.

        LOCALISATION : BaseBillet/views.py
        """
        from BaseBillet.services.tiers_lieux import rechercher_tiers_lieux

        terme = (request.GET.get("q") or "").strip()
        # On évite les recherches trop courtes (bruit + charge API externe).
        # / Avoid too-short searches (noise + external API load).
        if len(terme) < 3:
            return HttpResponse("")

        fiches = rechercher_tiers_lieux(terme)
        # Le client indique si la liste locale est vide : on n'affiche le message
        # "aucun lieu trouvé" + création de lieu que dans ce cas (sinon réponse
        # vide, car l'utilisateur a déjà des adresses locales).
        # / The client tells whether the local list is empty: we only show the
        # "nothing found" + create CTA then (otherwise empty response).
        local_vide = request.GET.get("local_vide") == "1"
        return render(request, "fonctionnel/event_wizard/_tierslieux_resultats.html", {
            "fiches": fiches,
            "terme": terme,
            "local_vide": local_vide,
        })

    @action(detail=False, methods=["POST"], url_path="use-tierslieux", url_name="use-tierslieux")
    def use_tierslieux(self, request):
        """
        Mémorise la fiche Tiers-Lieux choisie et redirige vers l'étape carte
        pré-remplie. Le proposeur valide ensuite comme une création de lieu
        normale (la carte géocode l'adresse complète et remplit les champs).
        / Store the chosen Tiers-Lieux record and redirect to the pre-filled map
        step. The proposer then validates like a normal place creation.

        LOCALISATION : BaseBillet/views.py
        """
        garde = self._garde_acces(request)
        if garde:
            return garde
        # Lieu imposé : pas de création de lieu. / Imposed place: no place creation.
        if self._le_lieu_est_impose():
            return redirect("event-wizard-place")

        # Email du proposeur (visiteur anonyme) : le bouton « Utiliser ce lieu »
        # est un formulaire DISTINCT du form principal de l'etape 1, donc l'email
        # saisi plus haut n'y est pas poste nativement (le JS l'y injecte). On le
        # memorise en session ICI, exactement comme le fait _wizard_etape_choix_lieu
        # pour le chemin classique. Sans ca, la finalisation ne retrouve pas
        # l'email et renvoie l'utilisateur au debut. Obligatoire pour un anonyme.
        # / Proposer email (anonymous visitor): the "Use this place" button is a
        # SEPARATE form from step 1's main form, so the email above is not POSTed
        # natively (the JS injects it). Store it in session HERE, just like
        # _wizard_etape_choix_lieu does for the classic path. Required for anonymous.
        if not request.user.is_authenticated:
            email_proposeur = (request.POST.get("email_proposeur") or "").strip()
            if not email_proposeur:
                messages.add_message(request, messages.WARNING,
                    _("Merci d'indiquer votre adresse e-mail pour proposer un évènement."))
                return redirect("event-wizard-place")
            request.session[self._session_key("email_proposeur")] = email_proposeur

        from BaseBillet.services.tiers_lieux import valider_coordonnees

        # Champs reçus du POST (fiche choisie OU POST forgé) : on les borne avant
        # de les mettre en session. Le nom alimentera `PostalAddress.name`
        # (max 400) à l'étape carte ; on tronque ici pour ne pas polluer la
        # session avec un input démesuré. / Fields from POST (chosen record OR a
        # forged POST): bound before storing in session. The name feeds
        # `PostalAddress.name` (max 400) at the map step; truncate here.
        nom = (request.POST.get("name") or "").strip()[:200]
        if not nom:
            return redirect("event-wizard-place")
        rue = (request.POST.get("street_address") or "").strip()[:250]
        code_postal = (request.POST.get("postal_code") or "").strip()[:20]
        ville = (request.POST.get("locality") or "").strip()[:120]

        # Adresse complète envoyée au widget carte comme texte de recherche :
        # le widget géocode (Nominatim) et remplit les champs adresse.
        # / Full address fed to the map widget as search text: it geocodes and
        # fills the address fields.
        morceaux = [nom, rue, code_postal, ville]
        adresse_recherche = " ".join(morceau for morceau in morceaux if morceau)

        # L'étape carte exige un nom de lieu en session ; on garde aussi
        # l'adresse de recherche pour pré-remplir le widget.
        # / The map step requires a place name in session; we also keep the
        # search address to pre-fill the widget.
        request.session[self._session_key("new_address_name")] = nom
        request.session[self._session_key("tierslieux_adresse_recherche")] = adresse_recherche

        # GPS + adresse structurée de la fiche (si dispo) : on les garde pour
        # poser le marqueur et remplir les champs DIRECTEMENT à l'étape carte,
        # sans géocodage Nominatim (qui échoue sur les libellés complexes type
        # « MIETE (Maison...) 150 Rue... »). `adresse_recherche` reste le repli
        # (recherche Nominatim) quand la fiche n'a pas de GPS. On valide les
        # coordonnées (un POST forgé pourrait envoyer du texte). Sinon on nettoie.
        # / GPS + structured address from the record (if any): kept to place the
        # marker and fill the fields directly on the map step, no Nominatim
        # geocode. We validate the coords (a forged POST could send text).
        latitude, longitude = valider_coordonnees(
            request.POST.get("latitude"), request.POST.get("longitude"))
        if latitude is not None and longitude is not None:
            request.session[self._session_key("tierslieux_prefill")] = {
                "latitude": latitude,
                "longitude": longitude,
                "street_address": rue,
                "postal_code": code_postal,
                "address_locality": ville,
            }
        else:
            request.session.pop(self._session_key("tierslieux_prefill"), None)

        request.session.pop(self._session_key("postal_address_pk"), None)
        request.session.modified = True
        return redirect("event-wizard-map")

    @action(detail=False, methods=["GET"], url_path="done", url_name="done")
    def done(self, request):
        context = get_context(request)
        context.update({
            "wizard_title": _("Merci !"),
            "wizard_step_label": "",
        })
        return render(request, "fonctionnel/event_wizard/public_done.html",
                      context=context)


def quantite_de_billets_demandee(valeur_saisie):
    """
    Lit la quantité saisie pour un tarif dans le formulaire de réservation.
    / Reads the quantity typed for a price in the booking form.

    LOCALISATION : BaseBillet/views.py

    Une quantité non numérique, infinie ou démesurée, positive ou négative
    (formulaire trafiqué) est ignorée. Le maximum est contrôlé AVANT int() :
    convertir « 1e999999999 » ou « -1e999999999 » bloquerait le serveur.
    `Decimal("abc")` lève InvalidOperation, qui n'hérite pas de ValueError.
    / A non-numeric, infinite or huge quantity is ignored, checked before int().

    :param valeur_saisie: la valeur postée (str ou None)
    :return: la quantité (int > 0), ou None si rien d'utilisable n'a été saisi
    """
    from decimal import Decimal, InvalidOperation

    from BaseBillet.validators import QUANTITE_MAXIMUM_PAR_TARIF

    if not valeur_saisie:
        return None
    try:
        quantite_decimale = Decimal(str(valeur_saisie).replace(',', '.'))
        if (not quantite_decimale.is_finite()
                or quantite_decimale > QUANTITE_MAXIMUM_PAR_TARIF
                or quantite_decimale < -QUANTITE_MAXIMUM_PAR_TARIF):
            return None
        quantite = int(quantite_decimale)
    except (TypeError, ValueError, InvalidOperation):
        return None
    if quantite <= 0:
        return None
    return quantite


def reponses_du_formulaire_personnalise_pour_le_panier(request, produits):
    """
    Lit et valide les réponses au formulaire personnalisé, pour un ajout au panier.
    / Reads and validates the custom form answers, for an add-to-cart.

    LOCALISATION : BaseBillet/views.py

    Même fonction que le parcours sans panier (réservation et adhésion directes) :
    build_custom_form_from_request (BaseBillet/validators.py). Les réponses sont donc
    rangées de la même façon partout :
    - sous le LIBELLÉ de la question (pas sous sa clé technique) ;
    - case à cocher en oui/non, choix multiple en liste ;
    - question obligatoire vérifiée, choix hors liste refusé.
    Avant, le panier recopiait le formulaire tel quel (clé technique, texte brut,
    dernière valeur seulement pour un choix multiple).
    / Same builder as the direct flow, so answers are stored the same way everywhere.

    :param request: la requête (request.POST contient les champs « form__<clé> »)
    :param produits: les produits dont on lit les questions
    :return: (réponses, message d'erreur). Le message vaut None si tout est valide.
    """
    from rest_framework.exceptions import ValidationError as ErreurDeValidation

    from BaseBillet.models import ProductFormField
    from BaseBillet.validators import build_custom_form_from_request

    try:
        reponses = build_custom_form_from_request(request.POST, produits, prefix='form__')
        return reponses, None
    except ErreurDeValidation as erreur:
        # L'erreur est rangée sous la clé du champ (« form__<clé> »). On affiche le
        # libellé de la question, que la personne a sous les yeux.
        # / The error is keyed by the field key: show the question label instead.
        details = erreur.detail if isinstance(erreur.detail, dict) else {}
        for cle_du_champ, messages_d_erreur in details.items():
            nom_du_champ = str(cle_du_champ).replace('form__', '', 1)
            question = ProductFormField.objects.filter(
                product__in=list(produits), name=nom_du_champ,
            ).first()
            libelle = question.label if question else nom_du_champ
            premier_message = messages_d_erreur[0] if messages_d_erreur else ''
            return {}, f"{libelle} : {premier_message}"
        return {}, str(erreur)


class PanierMVT(viewsets.ViewSet):
    """
    ViewSet du panier d'achat. Toutes les actions manipulent PanierSession
    ou delegue a CommandeService pour le checkout. Toute validation metier
    est dans les services — cette vue est un thin wrapper.

    / Cart ViewSet. All actions manipulate PanierSession or delegate to
    CommandeService for checkout. All business validation is in the services
    — this view is a thin wrapper.
    """
    authentication_classes = [SessionAuthentication, ]

    def get_permissions(self):
        # Lectures du panier (list + badge) : AllowAny — session-scoped, aucun data leak.
        # Le template panier gère l'état auth (anonyme → message "log in to checkout").
        # Écritures (add, remove, checkout, promo, clear) : IsAuthenticated — force le login.
        # / Reads: AllowAny (session-scoped, no data leak). Template handles auth state.
        # Writes: IsAuthenticated (force login via HTMX 403 catch + offcanvas).
        if self.action in ['list', 'badge']:
            return [permissions.AllowAny()]
        return [permissions.IsAuthenticated()]

    # --- Helpers internes ---
    # --- Internal helpers ---

    def _render_badge_and_toast(self, request, message=None, level='success', swap_cart_content=False):
        """
        Rend les partials HTMX pour refresh du badge + envoie un toast via HX-Trigger.
        / Render HTMX partials for badge refresh + send a toast via HX-Trigger.

        LOCALISATION : BaseBillet/views.py (dans PanierMVT).

        FLUX :
        1. Le badge panier est rendu comme reponse HTMX (hx-swap-oob dans partial).
        2. Le toast est signale au client via le header HX-Trigger avec un event
           "panierToast". Un listener global dans base.html (reunion et
           faire_festival) capte l'event et affiche un toast SweetAlert2.
        3. Si swap_cart_content=True, le body de la reponse contient le partial
           panier_content.html (le contenu de la page panier). Le bouton/form
           doit cibler #panier-content via hx-target/hx-swap="outerHTML".
           Sinon, le body est juste le partial badge (rien a swapper).

        / FLOW:
        1. Cart badge rendered as HTMX response (hx-swap-oob in partial).
        2. Toast signaled via HX-Trigger header with event "panierToast".
        3. If swap_cart_content=True, body contains the cart content partial.

        :param request: Objet Request DRF.
        :param message: Texte du toast (traduit cote serveur). Si None, pas de toast.
        :param level: 'success' | 'error' | 'warning' | 'info'. Mappe sur icon Swal.
        :param swap_cart_content: Si True, rend panier_content.html comme
            corps de reponse (pour un swap HTMX direct du contenu panier).
        :return: HttpResponse avec le partial + headers HX-Trigger.
        """
        if swap_cart_content:
            # Rend 2 partials concatenes : le contenu panier (swap sur
            # #panier-content via hx-swap="outerHTML") + le badge navbar
            # (OOB swap sur #panier-badge-nav). Ils sont separes pour
            # eviter la duplication d'id #panier-badge-nav dans le DOM
            # initial (navbar rend deja un span avec ce id).
            # / Render 2 concatenated partials: cart content (swap into
            # #panier-content) + navbar badge (OOB). Separate to avoid
            # duplicate #panier-badge-nav id in initial DOM.
            from django.template.loader import render_to_string
            from django.http import HttpResponse
            template_context = get_context(request)
            content_html = render_to_string(
                'htmx/components/panier_content.html',
                context=template_context, request=request,
            )
            badge_html = render_to_string(
                'htmx/components/panier_badge.html',
                context=template_context, request=request,
            )
            response = HttpResponse(content_html + badge_html)
        else:
            response = render(request, 'htmx/components/panier_toast.html')

        if message:
            # str() force l'evaluation d'un lazy _() en texte final,
            # sinon json.dumps leve un TypeError.
            # / str() forces evaluation of a lazy _() to final text.
            response['HX-Trigger'] = json.dumps({
                'panierToast': {
                    'level': level,
                    'text': str(message),
                }
            })
        return response

    def _refus_dans_le_formulaire(self, request, message):
        """
        Refus d'un ajout au panier, affiché DANS le formulaire d'origine.
        / Cart add refusal, shown INSIDE the originating form.

        LOCALISATION : BaseBillet/views.py (dans PanierMVT).

        Les boutons « Ajouter au panier » des formulaires visent la zone d'erreurs de
        leur formulaire (hx-target) :
        - commun/formulaires/reservation.html -> #reservation-erreurs ;
        - commun/adhesion/form.html -> #adhesion-erreurs ;
        - booking/partials/book_form.html -> #ressource-erreurs.
        Le message s'y affiche comme ceux de « Payer maintenant » (même partiel).
        Pas de toast : panier_scripts.html ne ferme alors pas le panneau.
        / Cart buttons target their form's error zone; same partial as direct payment.
        No toast, so panier_scripts.html keeps the panel open.

        La réponse porte aussi le badge du panier (hx-swap-oob) : « Ajouter au panier et
        payer » ajoute l'article AVANT de payer. Si le paiement est refusé, l'article
        reste au panier, et le badge doit le montrer. htmx retire le badge de la réponse,
        la zone d'erreurs ne reçoit que le message.
        / The response also carries the OOB cart badge: on a refused "add and pay", the
        item stays in the cart and the badge must show it.

        Un ajout réussi répond avec _render_badge_and_toast : son corps ne contient
        que le badge (hx-swap-oob), la zone d'erreurs est donc vidée.
        / A successful add returns only the OOB badge: the error zone is emptied.
        """
        from django.template.loader import render_to_string
        from django.http import HttpResponse

        message_html = render_to_string(
            "commun/formulaires/reservation_erreurs.html",
            context={"messages_d_erreur": [str(message)]},
            request=request,
        )
        badge_html = render_to_string(
            "htmx/components/panier_badge.html",
            context=get_context(request),
            request=request,
        )
        return HttpResponse(message_html + badge_html)

    # --- GET /panier/ ---
    def list(self, request):
        """Page panier : récap complet, modif, total, bouton checkout."""
        template_context = get_context(request)
        return render(request, 'htmx/views/panier.html', context=template_context)

    # --- POST /panier/add/membership/ ---
    @action(detail=False, methods=['POST'], url_path='add/membership')
    def add_membership(self, request):
        """
        Ajoute une adhesion au panier.

        Le formulaire d'adhesion (`membership/form.html`) poste :
        - `price` (nom du radio/hidden) avec l'uuid du tarif choisi
        - `custom_amount_{uuid}` pour les prix libres (un champ par prix)
        - `options` (multi-valeur)
        - `form__*` pour les champs custom

        On accepte aussi `price_uuid` et `custom_amount` pour un appel direct
        (tests, API). On recupere automatiquement le bon custom_amount en
        cherchant la cle `custom_amount_{price_uuid}`.

        / Adds a membership to the cart.
        Accepts the membership form fields (`price`, `custom_amount_{uuid}`)
        and also direct `price_uuid`/`custom_amount` (for tests/API).
        """
        from BaseBillet.services_panier import PanierSession, InvalidItemError

        # Support des deux conventions de nommage (form HTML + appel direct).
        # / Support both naming conventions (HTML form + direct call).
        price_uuid = request.POST.get('price_uuid') or request.POST.get('price')

        # Cherche d'abord custom_amount direct, puis custom_amount_{uuid}.
        # / Look for direct custom_amount first, then custom_amount_{uuid}.
        custom_amount = request.POST.get('custom_amount')
        if not custom_amount and price_uuid:
            custom_amount = request.POST.get(f'custom_amount_{price_uuid}')
        custom_amount = custom_amount or None

        options = request.POST.getlist('options') if hasattr(request.POST, 'getlist') else []

        # Le formulaire d'adhesion collecte les noms (cf. membership/form.html).
        # On les passe a PanierSession pour qu'ils soient stockes sur l'item et
        # prioritaires sur user.first_name/last_name a la materialisation.
        # / The membership form collects names. We pass them to PanierSession
        # so they're stored on the item and prioritized at materialization.
        firstname = request.POST.get('firstname') or None
        lastname = request.POST.get('lastname') or None

        # Case newsletter du formulaire : cochée = "on". Absente = non cochée.
        # / Newsletter box: ticked = "on". Absent = not ticked.
        newsletter_cochee = request.POST.get('newsletter') in ['on', 'true', 'True', '1']

        # Code promo : lie a un Product specifique (FK). On ne passe que si
        # ce code existe pour le product de l'adhesion cible — sinon None.
        # Validation complete (actif, is_usable, match) dans add_membership.
        # / Promo code linked to a specific Product (FK). Passed only if it
        # matches target product; else None. Full validation in add_membership.
        promotional_code_name = (request.POST.get('promotional_code') or '').strip() or None
        item_promo = None
        if promotional_code_name and price_uuid:
            from BaseBillet.models import PromotionalCode, Price as PriceModel
            try:
                _target_price = PriceModel.objects.get(uuid=price_uuid)
                if PromotionalCode.objects.filter(
                        name=promotional_code_name,
                        product=_target_price.product,
                ).exists():
                    item_promo = promotional_code_name
            except PriceModel.DoesNotExist:
                pass  # add_membership levera l'erreur Price not found

        # Réponses au formulaire personnalisé du produit d'adhésion, validées et rangées
        # comme dans le parcours sans panier. Tarif introuvable : pas de réponse à lire,
        # add_membership refusera le tarif juste après.
        # / Custom form answers, validated like the direct flow.
        from BaseBillet.models import Price as TarifDuPanier
        from django.core.exceptions import ValidationError as DjangoValidationError
        tarif_choisi = None
        if price_uuid:
            try:
                tarif_choisi = TarifDuPanier.objects.select_related('product').get(uuid=price_uuid)
            except (TarifDuPanier.DoesNotExist, ValueError, DjangoValidationError):
                tarif_choisi = None
        custom_form = {}
        if tarif_choisi is not None:
            custom_form, erreur_du_formulaire = reponses_du_formulaire_personnalise_pour_le_panier(
                request, [tarif_choisi.product],
            )
            if erreur_du_formulaire:
                return self._refus_dans_le_formulaire(request, erreur_du_formulaire)

        panier = PanierSession(request)
        try:
            panier.add_membership(
                price_uuid=price_uuid,
                custom_amount=custom_amount,
                options=options,
                custom_form=custom_form,
                firstname=firstname,
                lastname=lastname,
                promotional_code_name=item_promo,
                newsletter=newsletter_cochee,
            )
        except InvalidItemError as exc:
            return self._refus_dans_le_formulaire(request, exc)
        except Exception as exc:
            logger.error(f"add_membership unexpected error: {exc}")
            return self._refus_dans_le_formulaire(request, _("Unable to add membership."))
        # Si le bouton "Ajouter au panier et payer" a envoye `then=checkout`,
        # on enchaine directement sur le checkout (redirect Stripe ou gratuit).
        # / If the "Add to cart and pay" button sent `then=checkout`, chain
        # directly to checkout (Stripe redirect or free order).
        if request.POST.get('then') == 'checkout':
            return self.checkout(request, refus_dans_le_formulaire=True)
        return self._render_badge_and_toast(request, message=_("Membership added to cart."))

    # --- POST /panier/remove/<int:pk>/ ---
    @action(detail=True, methods=['POST'], url_path='remove')
    def remove(self, request, pk=None):
        """Retire un item a l'index donne (pk = index en string)."""
        from BaseBillet.services_panier import PanierSession

        try:
            index = int(pk)
        except (TypeError, ValueError):
            return self._render_badge_and_toast(
                request, message=_("Invalid index."), level='error'
            )
        panier = PanierSession(request)
        panier.remove_item(index)
        return self._render_badge_and_toast(
            request, message=_("Item removed."), swap_cart_content=True,
        )

    # Note : l'endpoint update_quantity a ete supprime volontairement (refactor
    # 2026-04). Pour changer la quantite, l'user retire l'item et le re-ajoute
    # via booking_form, garantissant que toutes les validations sont appliquees.
    # / update_quantity endpoint removed: user must remove + re-add to change qty.

    # --- POST /panier/promo_code/ ---
    @action(detail=False, methods=['POST'], url_path='promo_code')
    def set_promo_code(self, request):
        """Applique un code promo au panier."""
        from BaseBillet.services_panier import PanierSession, InvalidItemError

        code_name = request.POST.get('code_name', '').strip()
        if not code_name:
            return self._render_badge_and_toast(
                request, message=_("Missing code."), level='error'
            )
        panier = PanierSession(request)
        try:
            panier.set_promo_code(code_name)
        except InvalidItemError as exc:
            return self._render_badge_and_toast(
                request, message=str(exc), level='error', swap_cart_content=True,
            )
        return self._render_badge_and_toast(
            request, message=_("Promo code applied."), swap_cart_content=True,
        )

    # --- POST /panier/promo_code/clear/ ---
    @action(detail=False, methods=['POST'], url_path='promo_code/clear')
    def clear_promo_code(self, request):
        """Retire le code promo du panier."""
        from BaseBillet.services_panier import PanierSession
        panier = PanierSession(request)
        panier.clear_promo_code()
        return self._render_badge_and_toast(
            request, message=_("Promo code removed."), swap_cart_content=True,
        )

    # --- POST /panier/clear/ ---
    @action(detail=False, methods=['POST'], url_path='clear')
    def clear(self, request):
        """Vide completement le panier."""
        from BaseBillet.services_panier import PanierSession
        panier = PanierSession(request)
        panier.clear()
        return self._render_badge_and_toast(
            request, message=_("Cart cleared."), swap_cart_content=True,
        )

    # --- POST /panier/checkout/ ---
    @action(detail=False, methods=['POST'], url_path='checkout')
    def checkout(self, request, refus_dans_le_formulaire=False):
        """
        Matérialise le panier en Commande → redirect Stripe (payant) ou
        my_account (gratuit). Utilise request.user comme buyer (auth required).
        / Materialize cart → Stripe redirect (paid) or my_account (free).
        Uses request.user as buyer (auth required).

        `refus_dans_le_formulaire` : True quand un bouton « Ajouter au panier et
        payer » d'un formulaire enchaîne sur le paiement (add_*). Un refus s'affiche
        alors dans le formulaire. Depuis la page panier, il reste un toast.
        / True when chained from a form's "Add to cart and pay": refusals go in the form.

        Exception : si un AUTRE article du panier n'est plus valide au moment de payer
        (materialiser renvoie success=False), on renvoie toujours vers la page panier,
        avec les messages. Le problème concerne le panier, pas le formulaire en cours.
        / Exception: an invalid OTHER cart item always redirects to the cart page.
        """
        from BaseBillet.services_commande import CommandeService, CommandeServiceError
        from BaseBillet.services_panier import PanierSession, InvalidItemError

        user = request.user
        # Les prenom/nom de l'acheteur sont collectes :
        # - soit via les formulaires adhesion/reservation (custom_form data)
        # - soit par Stripe Checkout (billing_address_collection)
        # On passe user.first_name / user.last_name s'ils existent (fallback),
        # sinon une chaine vide — Stripe completera.
        # / Buyer first/last name collected via booking/membership forms or Stripe.
        # We pass user.first_name/last_name as fallback, or empty string — Stripe fills in.
        panier = PanierSession(request)
        # InvalidItemError est leve par revalidate_all() en Phase 0 de
        # materialiser() — ex : user a retire une adhesion obligatoire du
        # panier entre temps. On remonte le message precis a l'utilisateur
        # ("This rate requires a membership: X") plutot qu'un generique
        # "Checkout failed" via le fallback Exception.
        # / InvalidItemError raised by revalidate_all() in Phase 0 — e.g.
        # user removed a required membership from cart. Surface the precise
        # message instead of the generic "Checkout failed".



        if not user.first_name or not user.last_name:
            backup_first_name = ""
            backup_last_name = ""

            # Get the user first name and last name from a membership
            membership_temp = None
            if len(panier.memberships()) > 0:
                membership_temp = panier.memberships()[0]
            elif len(panier.resources()) > 0:
                membership_temp = panier.resources()[0]

            if membership_temp:
                backup_first_name = membership_temp.get("firstname")
                backup_last_name = membership_temp.get("lastname")

        message_du_refus = None
        try:
            commande, success = CommandeService.materialiser(
                panier, user,
                first_name=user.first_name or backup_first_name,
                last_name=user.last_name or backup_last_name,
                email=user.email,
            )
        except (InvalidItemError, CommandeServiceError) as exc:
            message_du_refus = str(exc)
        except Exception as exc:
            logger.error(f"CommandeService.materialiser failed: {exc}")
            message_du_refus = _("Checkout failed. Please try again.")

        if message_du_refus is not None:
            if refus_dans_le_formulaire:
                return self._refus_dans_le_formulaire(request, message_du_refus)
            return self._render_badge_and_toast(request, message=message_du_refus, level='error')

        # Check si l'état du flag success, puis affiche les erreurs retournées par "materialiser"
        if not success:
            messages.error(request,_("Checkout failed. Please try again. See errors below."))

            for error in commande:
                messages.error(request, error)

            return HttpResponseClientRedirect(reverse("panier-list"))


        # Le panier est vide apres materialisation reussie.
        # / Cart is empty after successful materialization.
        panier.clear()

        # Redirection selon le cas (payant/gratuit).
        # / Redirect based on case (paid/free).
        if commande.paiement_stripe and commande.paiement_stripe.checkout_session_url:
            # C3 : URL persistee en DB — plus besoin d'appeler Stripe.
            # / C3: URL persisted in DB — no Stripe API call needed.
            return HttpResponseClientRedirect(commande.paiement_stripe.checkout_session_url)
        elif commande.paiement_stripe:
            logger.error(
                f"Commande {commande.uuid_8()} has Paiement_stripe but no checkout_session_url"
            )
            messages.error(
                request,
                _("Payment link unavailable. Please contact support."),
            )
            return HttpResponseClientRedirect('/my_account/my_reservations/')
        else:
            # Commande gratuite : messages success + redirect vers my_account
            # / Free order: success message + redirect to my_account
            messages.success(
                request,
                _("Order confirmed. You will receive an email shortly."),
            )
            return HttpResponseClientRedirect('/my_account/my_reservations/')

    # --- GET /panier/badge/ ---
    @action(detail=False, methods=['GET'], url_path='badge')
    def badge(self, request):
        """Partial HTMX : le badge compteur seul."""
        return render(request, 'htmx/components/panier_badge.html')

    # --- POST /panier/add/tickets_batch/ ---
    @action(detail=False, methods=['POST'], url_path='add/tickets_batch')
    def add_tickets_batch(self, request):
        """
        Ajoute plusieurs billets au panier à partir du formulaire page event
        (format legacy : price_uuid=qty + options + custom_amount_<uuid> + form__<field>).
        Rollback si erreur (on retire tous les items ajoutés dans cette requête).

        / Add multiple tickets to the cart from the event page form (legacy
        format: price_uuid=qty + options + custom_amount_<uuid> + form__<field>).
        Rollback on error (remove all items added in this request).
        """
        from BaseBillet.models import Event
        from BaseBillet.services_panier import PanierSession, InvalidItemError

        # Accepter soit `slug` (legacy htmx/views/event.html), soit `event` (uuid, booking_form.html prod).
        # / Accept either `slug` (legacy template) or `event` (uuid, prod booking_form.html).
        slug = request.POST.get('slug')
        event_uuid_param = request.POST.get('event')
        event = None
        if event_uuid_param:
            try:
                event = Event.objects.get(uuid=event_uuid_param)
            except (Event.DoesNotExist, ValueError):
                event = None
        if event is None and slug:
            try:
                event = Event.objects.get(slug=slug)
            except Event.DoesNotExist:
                event = None
        if event is None:
            return self._refus_dans_le_formulaire(request, _("Event not found."))

        panier = PanierSession(request)
        added_count_before = len(panier.items())
        # Copie du panier avant la demande : les limites y lisent « déjà au panier »,
        # sans compter les tarifs ajoutés plus tôt dans cette même demande.
        # / Cart copy before the request: limits read "already in cart" from it.
        items_du_panier_avant_la_demande = panier.items()

        # Extraire options de l'event / Extract event options
        options_ids = request.POST.getlist('options') if hasattr(request.POST, 'getlist') else []
        # On relève ce que demande le formulaire, avant tout ajout :
        # - quantites_de_la_demande : chaque tarif demandé et sa quantité. Les limites
        #   par personne sont vérifiées sur la demande entière, comme en réservation
        #   directe (services_panier.validate_ticket_cart_limits) ;
        # - produits_demandes : les produits dont au moins un billet est demandé. On ne
        #   lit que leurs questions (comme ReservationValidator) : une question
        #   obligatoire d'un produit non choisi ne doit pas bloquer l'ajout.
        # / What the form asks for, before any add:
        # - quantites_de_la_demande: each requested price and its quantity (limits);
        # - produits_demandes: products with a requested ticket (their questions only).
        quantites_de_la_demande = {}
        produits_demandes = []
        for produit_de_l_evenement in event.products.all():
            for tarif_du_produit in produit_de_l_evenement.prices.filter(archived=False):
                quantite = quantite_de_billets_demandee(request.POST.get(str(tarif_du_produit.uuid)))
                if quantite is None:
                    continue
                quantites_de_la_demande[tarif_du_produit] = quantite
                if produit_de_l_evenement not in produits_demandes:
                    produits_demandes.append(produit_de_l_evenement)
        custom_form, erreur_du_formulaire = reponses_du_formulaire_personnalise_pour_le_panier(
            request, produits_demandes,
        )
        if erreur_du_formulaire:
            return self._refus_dans_le_formulaire(request, erreur_du_formulaire)

        # Code promo saisi dans booking_form (champ `promotional_code`).
        # Valide cote serveur dans PanierSession.add_ticket (existence, actif,
        # is_usable, lie au produit). Le front n'envoie que le nom.
        # / Promo code from booking_form. Server-validated in add_ticket.
        promotional_code_name = (request.POST.get('promotional_code') or '').strip() or None

        # Un code saisi qui n'existe pas (ou plus) est refusé avec un message. Sans ce
        # contrôle, le code serait ignoré en silence et le billet ajouté au plein tarif.
        # / An unknown or inactive code is refused with a message (never silently ignored).
        if promotional_code_name:
            from BaseBillet.models import PromotionalCode
            code_saisi_existe = PromotionalCode.objects.filter(
                name=promotional_code_name,
                is_active=True,
            ).exists()
            if not code_saisi_existe:
                return self._refus_dans_le_formulaire(request, _("Invalid or inactive promotional code."))

        items_added = 0
        code_promo_applique_a_un_billet = False
        try:
            for product in event.products.all():
                # Un tarif archivé (« supprimé ») ne peut plus être mis au panier.
                # / An archived ("deleted") price can no longer be added to the cart.
                for price in product.prices.filter(archived=False):
                    # Quantité illisible, nulle ou démesurée : tarif ignoré.
                    # / Unreadable, zero or huge quantity: price skipped.
                    qty = quantite_de_billets_demandee(request.POST.get(str(price.uuid)))
                    if qty is None:
                        continue

                    # Custom amount si free_price / Custom amount if free_price
                    custom_amount = None
                    if price.free_price:
                        custom_amount_raw = request.POST.get(f"custom_amount_{price.uuid}")
                        if custom_amount_raw not in [None, '', 'null']:
                            custom_amount = custom_amount_raw

                    # Le code promo est lie a UN product specifique (FK). Le
                    # booking_form a un champ global `promotional_code` pour
                    # tout l'event, mais l'event peut avoir plusieurs products.
                    # On ne passe le code que pour les prices dont le product
                    # correspond ; les autres billets sont au plein tarif. Si le
                    # code ne correspond a aucun billet choisi, la demande est
                    # refusee apres la boucle. Validation complete (actif,
                    # is_usable, product match) faite dans add_ticket.
                    # / Promo code is linked to ONE product (FK). We pass the code
                    # only for matching-product prices. A code matching no chosen
                    # ticket is refused after the loop.
                    item_promo = None
                    if promotional_code_name:
                        from BaseBillet.models import PromotionalCode
                        if PromotionalCode.objects.filter(
                                name=promotional_code_name,
                                product=price.product,
                        ).exists():
                            item_promo = promotional_code_name
                            code_promo_applique_a_un_billet = True
                    panier.add_ticket(
                        event_uuid=event.uuid,
                        price_uuid=price.uuid,
                        qty=qty,
                        custom_amount=custom_amount,
                        options=options_ids,
                        custom_form=custom_form,
                        promotional_code_name=item_promo,
                        items_du_panier_avant_la_demande=items_du_panier_avant_la_demande,
                        quantites_de_la_demande=quantites_de_la_demande,
                    )
                    items_added += 1

            # Un code saisi qui ne vaut pour aucun des billets choisis est refusé, comme
            # dans le parcours direct : sinon l'acheteur paierait le plein tarif sans le savoir.
            # / A code valid for none of the chosen tickets is refused, as in the direct flow.
            if promotional_code_name and items_added > 0 and not code_promo_applique_a_un_billet:
                raise InvalidItemError(
                    _('The promotional code is not valid for the selected products.')
                )
        except InvalidItemError as exc:
            # Rollback : retirer les items ajoutés pendant cette requête
            # / Rollback: remove items added during this request
            added_after = len(panier.items())
            for _idx in range(added_after - added_count_before):
                panier.remove_item(added_count_before)
            return self._refus_dans_le_formulaire(request, exc)

        if items_added == 0:
            return self._refus_dans_le_formulaire(request, _("No tickets selected."))

        message = ngettext(
            "%(count)d ticket added to cart.",
            "%(count)d tickets added to cart.",
            items_added,
        ) % {'count': items_added}
        # Si le bouton "Ajouter au panier et payer" a envoye `then=checkout`,
        # on enchaine directement sur le checkout.
        # / If "Add to cart and pay" button sent `then=checkout`, chain to checkout.
        if request.POST.get('then') == 'checkout':
            return self.checkout(request, refus_dans_le_formulaire=True)
        return self._render_badge_and_toast(request, message=message)

    @action(detail=False, methods=["POST"], url_path="add/resource")
    def add_resource(self, request):
        """
        Ajoute un créneau de ressource au panier, depuis le formulaire de réservation.
        / Adds a resource slot to the cart, from the booking form.

        LOCALISATION : BaseBillet/views.py

        Le formulaire (`booking/partials/book_form.html`) envoie la ressource, le tarif, le
        début et la fin du créneau. La validation des créneaux est partagée avec la
        réservation directe (`booking_engine.validate_resource_booking_form`), puis
        `PanierSession.add_resource` valide le tarif, l'adhésion obligatoire et le montant.
        / The form posts resource, price, start and end. Slot validation is shared with the
        direct booking flow; the cart then validates price, membership and amount.
        """

        from booking.models import Resource
        from booking.booking_engine import validate_resource_booking_form
        from BaseBillet.services_panier import PanierSession, InvalidItemError

        resource_uuid_param = request.POST.get('resource')
        price_uuid = request.POST.get('price_uuid') or request.POST.get('price')

        # Get first and lastname
        firstname = request.POST.get('firstname') or None
        lastname = request.POST.get('lastname') or None

        # Get the resource_uuid and check if it exists
        resource = None
        if resource_uuid_param:
            try:
                resource = get_object_or_404(
                    Resource.objects.select_related('calendar', 'weekly_opening'),
                    pk=resource_uuid_param,
                )
            except (Resource.DoesNotExist, ValueError):
                resource = None

        # If it doesn't exist, return an error
        if resource is None:
            return self._refus_dans_le_formulaire(request, _("Resource not found."))

        # Validation centralisée du formulaire ressource.
        # / Centralized resource form validation.
        error_message, validation_result = validate_resource_booking_form(
            resource=resource,
            post_data=request.POST,
            price=None,
        )

        if error_message:
            return self._refus_dans_le_formulaire(request, error_message)

        start_datetime = validation_result['start_datetime']
        slot_duration_minutes = validation_result['slot_duration_minutes']
        slot_count = validation_result['slot_count']

        # Cherche d'abord custom_amount direct, puis custom_amount_{uuid}.
        # / Look for direct custom_amount first, then custom_amount_{uuid}.
        custom_amount = request.POST.get('custom_amount')
        if not custom_amount and price_uuid:
            custom_amount = request.POST.get(f'custom_amount_{price_uuid}')
        custom_amount = custom_amount or None

        # Le formulaire de réservation envoie le montant d'un prix libre PAR CRÉNEAU :
        # on le ramène à l'heure, comme le reste du calcul (booking/montants.py).
        # / The booking form sends an open price's amount PER SLOT: convert it to hourly.
        from booking.montants import prix_horaire_d_un_montant_par_creneau

        custom_amount = prix_horaire_d_un_montant_par_creneau(
            custom_amount, slot_duration_minutes
        )

        # Code promo : lie a un Product specifique (FK). On ne passe que si
        # ce code existe pour le product de l'adhesion cible — sinon None.
        # Validation complete (actif, is_usable, match) dans add_membership.
        # / Promo code linked to a specific Product (FK). Passed only if it
        # matches target product; else None. Full validation in add_membership.
        promotional_code_name = (request.POST.get('promotional_code') or '').strip() or None
        item_promo = None
        if promotional_code_name and price_uuid:
            from BaseBillet.models import PromotionalCode, Price as PriceModel
            try:
                _target_price = PriceModel.objects.get(uuid=price_uuid)
                if PromotionalCode.objects.filter(
                        name=promotional_code_name,
                        product=_target_price.product,
                ).exists():
                    item_promo = promotional_code_name
            except PriceModel.DoesNotExist:
                pass  # add_membership levera l'erreur Price not found

        # Réponses au formulaire dynamique du produit de la ressource, validées comme
        # dans la réservation directe (booking/views.py _book_post). Une question
        # obligatoire sans réponse bloque l'ajout au panier.
        # / Dynamic form answers, validated like the direct flow.
        produits_avec_questions = []
        if resource.product is not None:
            produits_avec_questions = [resource.product]
        custom_form, erreur_du_formulaire = reponses_du_formulaire_personnalise_pour_le_panier(
            request, produits_avec_questions,
        )
        if erreur_du_formulaire:
            return self._refus_dans_le_formulaire(request, erreur_du_formulaire)

        panier = PanierSession(request)
        try:
            panier.add_resource(
                resource_uuid=resource.pk,

                start_datetime=start_datetime,
                slot_duration_minutes=slot_duration_minutes,
                slot_count=slot_count,

                price_uuid=price_uuid,
                custom_amount=custom_amount,
                options=[],
                custom_form=custom_form,
                firstname=firstname,
                lastname=lastname,
                promotional_code_name=item_promo,
            )
        except InvalidItemError as exc:
            return self._refus_dans_le_formulaire(request, exc)
        except Exception as exc:
            logger.error(f"add_resource unexpected error: {exc}")
            return self._refus_dans_le_formulaire(request, _("Unable to add resource."))
        # Si le bouton "Ajouter au panier et payer" a envoye `then=checkout`,
        # on enchaine directement sur le checkout (redirect Stripe ou gratuit).
        # / If the "Add to cart and pay" button sent `then=checkout`, chain
        # directly to checkout (Stripe redirect or free order).
        if request.POST.get('then') == 'checkout':
            return self.checkout(request, refus_dans_le_formulaire=True)
        return self._render_badge_and_toast(request, message=_("Resource added to cart."))
