# import os
import calendar
import json
import logging
import uuid
from datetime import timedelta, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

import zoneinfo
import pytz

import requests
import stripe
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from dateutil.relativedelta import relativedelta
from django.core.cache import cache
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db import connection
from django.db import models
from django.db.models import JSONField, SET_NULL
# Create your models here.
from django.db.models import F, Q
from django.db.models.query import QuerySet
from django.db.models.deletion import ProtectedError
from django.db.models.signals import m2m_changed, post_save, pre_delete
from django.db.transaction import atomic
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _, activate
from django_tenants.postgresql_backend.base import FakeTenant
from django_tenants.utils import tenant_context
from rest_framework_api_key.models import APIKey, AbstractAPIKey
from solo.models import SingletonModel
from stdimage import StdImageField
from stdimage.validators import MinSizeValidator
from stripe import InvalidRequestError

import AuthBillet.models
from AuthBillet.models import HumanUser, RsaKey
from Customers.models import Client
from PaiementStripe.utils import partial_refund_payment
from QrcodeCashless.models import CarteCashless
from TiBillet import settings
from fedow_connect.utils import dround, sign_message, verify_signature, data_to_b64
from root_billet.models import RootConfiguration
from root_billet.utils import fernet_decrypt, fernet_encrypt

logger = logging.getLogger(__name__)

# Durée pendant laquelle un achat en cours retient ses places : billets (jauge et stock du
# tarif), adhésions (stock du tarif), créneaux de ressource, réservation gratuite en attente
# de confirmation de l'email. C'est aussi la durée de vie d'une session de paiement Stripe
# (PaiementStripe/views.py) : passé ce délai, la session expire et la place est libérée.
# / How long a purchase in progress holds its seats; also the Stripe session lifetime.
DUREE_D_UN_PAIEMENT_EN_COURS = timedelta(minutes=30)


# TODO, plus utile, a retirer et utiler un choice
class Weekday(models.Model):
    WEEK = [
        (0, _('Monday')),
        (1, _('Tuesday')),
        (2, _('Wednesday')),
        (3, _('Thursday')),
        (4, _('Friday')),
        (5, _('Saturday')),
        (6, _('Sunday')),
    ]
    day = models.IntegerField(choices=WEEK, unique=True)

    def __str__(self):
        return self.get_day_display()


class SaleOrigin(models.TextChoices):
    LESPASS = "LP", _("Online platform")
    LABOUTIK = "LB", _("Cash register")
    ADMIN = "AD", _("Administration")
    EXTERNAL = "EX", _("External")
    QRCODE_MA = "QR", _("QrCode online")
    NFC_MA = "NF", _("NFC online")
    API = "AP", _("API")
    WEBHOOK = "WK", _("Webhook Stripe")
    TIREUSE = "TI", _("Connected tap")


class PaymentMethod(models.TextChoices):
    UNKNOWN = "UK", _("Unknown")
    FREE = "NA", _("Offered")
    CC = "CC", _("Credit card: POS terminal")
    CASH = "CA", _("Cash")
    CHEQUE = "CH", _("Check")
    QRCODE_MA = "QR", _("QrCode or NFC")
    TRANSFER = "TR", _("Bank transfer")
    STRIPE_FED = "SF", _("Online: federated Stripe")
    STRIPE_NOFED = "SN", _("Online: Stripe CC")
    STRIPE_SEPA_NOFED = "SP", _("Online: Stripe SEPA")
    STRIPE_RECURENT = "SR", _("Recurring: Stripe")
    LOCAL_EURO = 'LE', _("Asset local fiat")
    LOCAL_GIFT = 'LG', _("Asset local gift")
    # Points de fidelite (FID) ou heures (TIM) : ce n'est pas de l'argent.
    # La ligne garde le prix en unites de la monnaie, avec une TVA a 0.
    # / Loyalty points or time: not money. The line keeps the price in units.
    NON_MONETAIRE = "NM", _("Points ou temps (non monétaire)")
    # Reprise du solde d'une ancienne carte (autre système cashless) : le lieu a déjà
    # encaissé cet argent autrefois. Ce n'est PAS un encaissement : hors argent dans
    # le rapport, contrepartie 471000 par défaut (laboutik/plan_comptable_par_defaut.py).
    # Voir laboutik/reprise_de_solde.py et TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md.
    # / Takeover of an old card's balance: already collected, NOT a cash-in.
    REPRISE_SOLDE = "RS", _("Reprise de solde")


    @classmethod
    def online(cls):
        """Renvoie uniquement les choix de type 'en ligne'"""
        return [
            (choice, label) for choice, label in cls.choices if
            choice in [cls.STRIPE_FED, cls.STRIPE_NOFED, cls.STRIPE_RECURENT]
        ]

    @classmethod
    def not_online(cls):
        """Renvoie uniquement les choix de type 'en ligne'"""
        return [
            (choice, label) for choice, label in cls.choices if
            choice not in [cls.STRIPE_FED, cls.STRIPE_NOFED, cls.STRIPE_RECURENT]
        ]

    @classmethod
    def classic(cls):
        """Renvoie uniquement les choix pour un paiement comptoir"""
        return [
            (choice, label) for choice, label in cls.choices if
            choice in [cls.FREE, cls.CC, cls.CASH, cls.CHEQUE, cls.TRANSFER]
        ]


class Tag(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid4)
    name = models.CharField(max_length=50, verbose_name=_("Tag name"))
    slug = models.CharField(max_length=50, verbose_name=_("Tag slug"), db_index=True)
    color = models.CharField(max_length=7, verbose_name=_("Tag color"), default="#0dcaf0")

    @staticmethod
    def _clean_hex(value: str, default: str) -> str:
        try:
            v = (value or "").strip()
            if not v:
                return default
            if not v.startswith('#'):
                v = f"#{v}"
            if len(v) == 4:  # #abc -> #aabbcc
                v = f"#{v[1] * 2}{v[2] * 2}{v[3] * 2}"
            if len(v) != 7:
                return default
            int(v[1:], 16)  # validate
            return v.lower()
        except Exception:
            return default

    @property
    def color_bg(self):
        return self.color

    @staticmethod
    def _luminance_relative(couleur_hexadecimale: str) -> float:
        """
        Luminance relative WCAG 2.1 d'une couleur hexadecimale.
        / WCAG 2.1 relative luminance of a hex colour.

        LOCALISATION : BaseBillet/models.py

        C'est la grandeur normalisee par WCAG pour calculer un contraste. Elle
        n'est PAS la luminosite percue : chaque composante est d'abord linearisee
        (correction gamma), puis ponderee.
        / The quantity WCAG standardises to compute contrast. It is NOT perceived
        brightness: each channel is linearised (gamma) first, then weighted.
        """
        composantes_lineaires = []
        for decalage in (1, 3, 5):
            composante = int(couleur_hexadecimale[decalage:decalage + 2], 16) / 255
            if composante <= 0.03928:
                composantes_lineaires.append(composante / 12.92)
            else:
                composantes_lineaires.append(((composante + 0.055) / 1.055) ** 2.4)

        rouge, vert, bleu = composantes_lineaires
        return 0.2126 * rouge + 0.7152 * vert + 0.0722 * bleu

    @property
    def contrast_fg(self) -> str:
        """
        Encre a poser sur color_bg : le noir ou le blanc, celui qui contraste LE PLUS.
        / Ink to put on color_bg: black or white, whichever contrasts MOST.

        LOCALISATION : BaseBillet/models.py

        Le calcul suit WCAG 2.1, et PAS la formule YIQ (r*299 + g*587 + b*114).
        YIQ mesure la luminosite percue, pas le contraste : elle choisit du blanc
        sur des teintes moyennes ou seul le noir passe. Sur douze couleurs
        courantes, elle produit quatre badges illisibles — rouge 3.82:1, vert
        2.87:1, bleu 4.30:1, rose 4.10:1 — alors que la couleur du tag est saisie
        par le gestionnaire dans l'admin, sans qu'aucun avertissement ne l'informe.
        / The computation follows WCAG 2.1, NOT the YIQ formula. YIQ measures
        perceived brightness, not contrast: it picks white on mid-tone hues where
        only black passes, producing unreadable badges on four of twelve common
        colours — with no warning to the manager who picked the colour.

        Cette methode ne peut pas echouer, et c'est demontrable : le contraste du
        noir vaut (L+0.05)/0.05 et celui du blanc 1.05/(L+0.05). Le pire cas est
        leur croisement, a L ~ 0.179, ou les deux valent 4.58:1. Le meilleur des
        deux est donc TOUJOURS >= 4.58:1, quelle que soit la couleur choisie.
        / This method cannot fail, provably: black gives (L+0.05)/0.05 and white
        1.05/(L+0.05); the worst case is where they cross (L ~ 0.179), both at
        4.58:1. The better of the two is ALWAYS >= 4.58:1, whatever the colour.
        """
        couleur_de_fond = self._clean_hex(self.color, "#0dcaf0")
        luminance_du_fond = self._luminance_relative(couleur_de_fond)

        # Contraste WCAG = (Lclair + 0.05) / (Lsombre + 0.05).
        # Le noir a une luminance de 0, le blanc de 1.
        # / WCAG contrast = (Llight + 0.05) / (Ldark + 0.05). Black is 0, white is 1.
        contraste_du_noir = (luminance_du_fond + 0.05) / 0.05
        contraste_du_blanc = 1.05 / (luminance_du_fond + 0.05)

        return "#000000" if contraste_du_noir >= contraste_du_blanc else "#ffffff"

    @property
    def style_attr(self) -> str:
        """Inline style pour un badge coloré accessible."""
        bg = self._clean_hex(self.color_bg, "#0dcaf0")
        fg = self.contrast_fg
        return f"background-color:{bg};color:{fg};border:1px solid rgba(0,0,0,.1)"

    @property
    def border_style_attr(self) -> str:
        """Inline style pour un badge coloré accessible."""
        bg = self._clean_hex(self.color_bg, "#0dcaf0")
        return f"border:1px solid {bg}"


    def save(self, *args, **kwargs):
        self.slug = slugify(self.name)
        self.color = self._clean_hex(self.color, "#0dcaf0")
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = _("Tag")
        verbose_name_plural = _("Tags")


class OptionGenerale(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False, unique=True, db_index=True)
    name = models.CharField(max_length=30, unique=True)
    description = models.CharField(max_length=250, blank=True, null=True)
    poids = models.PositiveIntegerField(default=0, verbose_name=_("Weight"), db_index=True)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ('poids',)
        verbose_name = _('Option')
        verbose_name_plural = _('Options')


class PostalAddress(models.Model):
    """
    Modèle Django conforme à Schema.org pour une adresse postale avec coordonnées GPS.
    """
    name = models.CharField(max_length=400,
                            blank=True, null=True,
                            verbose_name=_("Address name"),
                            help_text=_("It will help with finding it quickly later.")
                            )

    img = StdImageField(upload_to='images/',
                        blank=True, null=True,
                        variations={
                            'fhd': (1920, 1920),
                            'hdr': (1280, 1280),
                            'med': (480, 480),
                            'thumbnail': (150, 90),
                            'crop_hdr': (960, 540, True),
                            'crop': (480, 270, True),
                            'social_card': (1200, 630, True),
                        },
                        delete_orphans=True, verbose_name=_("Main image"),
                        help_text=_(
                            "The main image of the adress, displayed in the head of the event page if no image on event.")
                        )

    sticker_img = StdImageField(upload_to='images/',
                                blank=True, null=True,
                                variations={
                                    'fhd': (1920, 1920),
                                    'hdr': (1280, 1280),
                                    'med': (480, 480),
                                    'thumbnail': (150, 90),
                                    'crop_hdr': (960, 540, True),
                                    'crop': (480, 270, True),
                                },
                                delete_orphans=True, verbose_name=_("Sticker image"),
                                help_text=_(
                                    "The small image displayed in the events list if not img on event. If None, Main img will be displayed. 4x3 ratio.")
                                )

    street_address = models.TextField(
        verbose_name=_("Street address"),
        help_text=_("Street number, name, etc.")
    )
    address_locality = models.CharField(
        max_length=255,
        verbose_name=_("Locality"),
        help_text=_("Town or city name.")
    )
    address_region = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name=_("Region"),
        help_text=_("State, province or region.")
    )
    postal_code = models.CharField(
        max_length=20,
        verbose_name=_("Zip code"),
        help_text=_("Postcode or zip code.")
    )
    address_country = models.CharField(
        max_length=255,
        verbose_name=_("Country"),
        help_text=_("Full name or ISO code.")
    )

    # max_digits=9, decimal_places=6 = precision ~11cm, range +/-999.999999
    # / max_digits=9, decimal_places=6 = ~11cm precision, +/-999.999999 range
    # Aligne sur MetaBillet.WaitingConfiguration.latitude/longitude.
    # Anciennement 18/16 (bug : 2 chiffres avant la virgule -> overflow pour
    # toute longitude hors [-99, +99], i.e. Asie/Pacifique/Ameriques).
    # / Was previously 18/16 (only 2 digits before decimal -> overflow for any
    # longitude outside [-99, +99], i.e. most of Asia/Pacific/Americas).
    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        blank=True,
        null=True,
        verbose_name=_("Latitude"),
        help_text=_("GPS coordinate: latitude.")
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        blank=True,
        null=True,
        verbose_name=_("Longitude"),
        help_text=_("GPS coordinate: longitude.")
    )

    comment = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("Comment"),
        help_text=_("Comment about the address.")
    )
    is_main = models.BooleanField(
        default=False,
        verbose_name=_("Main address"),
    )

    def __str__(self):
        return f"{self.name}, {self.street_address}, {self.address_locality}"

    class Meta:
        verbose_name = _("Postal address")
        verbose_name_plural = _("Postal addresses")


# class ExternalLink(models.Model):
#     uuid = models.UUIDField(primary_key=True, default=uuid.uuid4)
#     name = models.CharField(max_length=50, verbose_name=_("Nom du lien"))
#     url = models.URLField(verbose_name=_("URL"))


@receiver(post_save, sender=OptionGenerale)
def poids_option_generale(sender, instance: OptionGenerale, created, **kwargs):
    if created:
        # poids d'apparition
        if instance.poids == 0:
            instance.poids = OptionGenerale.objects.all().count() + 1

        instance.save()


class Carrousel(models.Model):
    # Le nom sert de texte alternatif (alt) de l'image dans les carrousels.
    # / The name is used as the image alt text in carousels.
    name = models.CharField(max_length=50, blank=True, default="", verbose_name=_("Slide name"),
                            help_text=_("Texte alternatif de l'image, lu par les lecteurs d'écran. Facultatif."))
    # Pas de taille minimale : la galerie V2 affiche une petite image à sa taille
    # naturelle, sur un fond flouté (pages/V2/partials/evenement_galerie.html).
    # / No minimum size: the V2 gallery shows a small image at natural size on a blurred background.
    #
    # Les variations thumbnail, crop_hdr, crop et social_card sont INDISPENSABLES :
    # un événement sans image principale prend la première image de sa galerie
    # (Event.image_de_l_evenement_ou_de_sa_galerie). Cette image remplace alors
    # Event.img partout : carte de partage (social_card), newsletter (crop_hdr),
    # carte du réseau (crop), balise <picture> (thumbnail).
    # Une image ajoutée avant ces variations n'a pas leurs fichiers : on les crée avec
    # « manage.py all_tenants_command --no-public rendervariations BaseBillet.Carrousel.img -i ».
    # / thumbnail, crop_hdr, crop and social_card are REQUIRED: the first gallery
    # image stands in for Event.img everywhere when the event has no main image.
    img = StdImageField(upload_to='images/',
                        variations={
                            'fhd': (1920, 1920),
                            'hdr': (720, 720),
                            'med': (480, 480),
                            'thumbnail': (150, 90),
                            'crop_hdr': (960, 540, True),
                            'crop': (480, 270, True),
                            'social_card': (1200, 630, True),
                        },
                        delete_orphans=True,
                        verbose_name=_('Image file'),
                        )

    # publish = models.BooleanField(default=True, verbose_name=_("Publier"))
    on_event_list_page = models.BooleanField(default=False, verbose_name=_("Add to event list carousel"))
    link = models.URLField(blank=True, null=True, verbose_name=_("Link URL"))
    order = models.PositiveSmallIntegerField(verbose_name=_("Weight"), default=1000, )

    def __str__(self):
        # Sans nom, on affiche le nom du fichier image (le champ img est obligatoire).
        # / Without a name, show the image file name (img is required).
        if self.name:
            return self.name
        return self.img.name.split("/")[-1]


# Domaines du projet TiBillet lui-meme. Ce n'est jamais le site web d'un lieu :
# un lieu sans site a souvent saisi tibillet.org dans le formulaire Stripe, et la
# creation du lieu recopiait cette adresse (BaseBillet/validators.py).
# / TiBillet's own domains: never a venue's website.
DOMAINES_DU_PROJET_TIBILLET = ("tibillet.org", "tibillet.coop", "tibillet.re")


def est_un_site_du_projet_tibillet(adresse):
    """
    Vrai si l'adresse pointe vers le site du projet TiBillet (tibillet.org, .coop,
    .re, avec ou sans www). Les sous-domaines des lieux (x.tibillet.coop) ne
    comptent pas.
    / True if the address is TiBillet's own site; venue subdomains do not count.

    LOCALISATION : BaseBillet/models.py

    Accepte une adresse sans protocole : Stripe ne l'impose pas.
    / Accepts an address without scheme.
    """
    if not adresse:
        return False
    adresse_sans_protocole = adresse.strip().lower().split("://")[-1]
    hote = adresse_sans_protocole.split("/")[0].split(":")[0]
    if hote.startswith("www."):
        hote = hote[len("www."):]
    return hote in DOMAINES_DU_PROJET_TIBILLET


class Configuration(SingletonModel):
    def uuid(self):
        return connection.tenant.pk

    organisation = models.CharField(db_index=True, max_length=50, verbose_name=_("Collective name"))

    slug = models.SlugField(max_length=50, default="")

    short_description = models.CharField(max_length=250, verbose_name=_("Short description"), blank=True, null=True)
    long_description = models.TextField(blank=True, null=True, verbose_name=_("Long description"))

    postal_address = models.ForeignKey(PostalAddress, on_delete=SET_NULL, blank=True, null=True, verbose_name=_("Adresse postale"))

    adress = models.CharField(max_length=250, blank=True, null=True, verbose_name=_("Address"))
    postal_code = models.IntegerField(blank=True, null=True, verbose_name=_("Zip code"))
    city = models.CharField(max_length=250, blank=True, null=True, verbose_name=_("City"))
    tva_number = models.CharField(max_length=20, blank=True, null=True, verbose_name=_("VAT number"))
    siren = models.CharField(max_length=20, blank=True, null=True, verbose_name=_("SIREN number"))

    phone = models.CharField(max_length=20, verbose_name=_("Phone number"), blank=True, null=True)
    email = models.EmailField(verbose_name=_("Adresse e-mail"))

    site_web = models.URLField(blank=True, null=True, verbose_name=_("Site web"))
    legal_documents = models.URLField(blank=True, null=True, verbose_name=_('Terms and conditions document'))

    twitter = models.URLField(blank=True, null=True)
    facebook = models.URLField(blank=True, null=True)
    instagram = models.URLField(blank=True, null=True)

    map_img = StdImageField(upload_to='images/',
                            null=True, blank=True,
                            variations={
                                'fhd': (1920, 1920),
                                'hdr': (720, 720),
                                'med': (480, 480),
                                'thumbnail': (150, 90),
                            },
                            delete_orphans=True,
                            verbose_name=_('Geographical map image')
                            )

    carte_restaurant = StdImageField(upload_to='images/',
                                     null=True, blank=True,
                                     variations={
                                         'fhd': (1920, 1920),
                                         'hdr': (720, 720),
                                         'med': (480, 480),
                                         'thumbnail': (150, 90),
                                     },
                                     delete_orphans=True,
                                     verbose_name=_('Restaurant menu image')
                                     )

    img = StdImageField(upload_to='images/',
                        validators=[MinSizeValidator(720, 135)],
                        blank=True, null=True,
                        variations={
                            'fhd': (1920, 1920),
                            'hdr': (720, 720),
                            'med': (480, 480),
                            'thumbnail': (150, 90),
                            'crop_hdr': (960, 540, True),
                            'crop': (480, 270, True),
                            'social_card': (1200, 630, True),
                        },
                        delete_orphans=True,
                        verbose_name=_('Background image'),
                        )

    @property
    def site_web_du_lieu(self):
        """
        Le site web a afficher en public : None si c'est le site du projet TiBillet.
        / The website to show publicly: None if it is TiBillet's own site.
        """
        if est_un_site_du_projet_tibillet(self.site_web):
            return None
        return self.site_web

    @property
    def get_med_img(self):
        # Cache key based on instance ID and method name
        cache_key = f'config_get_med_{self.pk}'
        cached_result = cache.get(cache_key)
        if cached_result is not None:
            return cached_result

        result = None
        if self.img:
            result = self.img.med.url
            # Cache the result for 1 hour (3600 seconds)
            cache.set(cache_key, result, 3600)

        return result

    @property
    def get_hdr_img(self):
        # Cache key based on instance ID and method name
        cache_key = f'config_get_hdr_{self.pk}'
        cached_result = cache.get(cache_key)
        if cached_result is not None:
            return cached_result

        result = None
        if self.img:
            result = self.img.hdr.url
            # Cache the result for 1 hour (3600 seconds)
            cache.set(cache_key, result, 3600)

        return result

    @property
    def get_social_card(self):
        # Cache key based on instance ID and method name
        cache_key = f'config_get_social_card_{self.pk}'
        cached_result = cache.get(cache_key)
        if cached_result is not None:
            return cached_result

        result = None
        if self.img:
            result = self.img.social_card.url
            # Cache the result for 1 hour (3600 seconds)
            cache.set(cache_key, result, 3600)

        return result

    # TZ_REUNION, TZ_PARIS = "Indian/Reunion", "Europe/Paris"
    # TZ_CHOICES = [
    #     (TZ_REUNION, _('Indian/Reunion')),
    #     (TZ_PARIS, _('Europe/Paris')),
    # ]
    # PAS de `choices=` ici. La liste des fuseaux depend des fichiers installes
    # sur la machine (paquets `tzdata`). Django recopie les `choices` dans la
    # migration : sur une machine dont la liste differe, `migrate` signale un
    # changement de modele. Le menu deroulant et la validation sont faits par
    # ConfigurationAdmin.formfield_for_dbfield (Administration/admin_tenant.py).
    # / NO choices here: the timezone list depends on the machine and would be
    # copied into migrations. The admin form builds and validates the list.
    fuseau_horaire = models.CharField(default="Europe/Paris",
                                      max_length=50,
                                      verbose_name=_("Timezone"),
                                      )

    def get_tzinfo(self):
        """Fuseau du lieu, en zoneinfo (stdlib).
        / Venue timezone, using zoneinfo (stdlib).

        Ne JAMAIS revenir a pytz ici : un objet pytz passe a `replace(tzinfo=)`
        ou additionne a un timedelta fige un offset historique (LMT, +00:09
        pour Paris) au lieu de l'offset reel de la date. zoneinfo recalcule
        l'offset apres coup, ce qui est le comportement attendu partout.
        / NEVER go back to pytz here: a pytz object passed to `replace(tzinfo=)`
        or added to a timedelta freezes a historical offset (LMT, +00:09 for
        Paris) instead of the date's real offset.
        """
        return zoneinfo.ZoneInfo(self.fuseau_horaire)

    # L'heure de fermeture du lieu, en heure locale. La clôture journalière
    # automatique (le Z) passe 2 h après, si personne ne l'a faite en fin de service
    # (`comptabilite/tasks.py`, `generer_les_clotures_automatiques_du_lieu`).
    # / The venue's closing time, local. The automatic daily closure runs 2 h later.
    heure_de_fermeture = models.TimeField(
        default=time(2, 0),
        verbose_name=_("Heure de fermeture"),
        help_text=_(
            "Heure locale de fermeture du lieu. Si personne n'a fait la clôture "
            "de la journée, elle est faite automatiquement deux heures après."
        ),
    )

    FRENCH, ENGLISH = 'fr', 'en'
    LANGUAGE_CHOICES = [
        (FRENCH, _('French')),
        (ENGLISH, _('English')),
    ]
    language = models.CharField(max_length=2, choices=LANGUAGE_CHOICES, default=FRENCH, verbose_name=_("Langue"))

    # noinspection PyUnresolvedReferences
    def img_variations(self):
        if self.img:
            return {
                'fhd': self.img.fhd.url,
                'hdr': self.img.hdr.url,
                'med': self.img.med.url,
                'thumbnail': self.img.thumbnail.url,
                'crop_hdr': self.img.crop_hdr.url,
                'crop': self.img.crop.url,
                'social_card': self.img.social_card.url,
            }
        else:
            return {}

    logo = StdImageField(upload_to='images/',
                         blank=True, null=True,
                         variations={
                             'fhd': (1920, 1920),
                             'hdr': (720, 720),
                             'med': (480, 480),
                             'thumbnail': (300, 120),
                         },
                         delete_orphans=True,
                         verbose_name='Logo'
                         )

    # noinspection PyUnresolvedReferences
    def logo_variations(self):
        if self.logo:
            return {
                'fhd': self.logo.fhd.url,
                'hdr': self.logo.hdr.url,
                'med': self.logo.med.url,
                'thumbnail': self.logo.thumbnail.url,
            }
        else:
            return []

    def full_url(self):
        return f"https://{connection.tenant.get_primary_domain().domain}/"

    """
    ######### OPTION GENERALES #########
    """

    jauge_max = models.PositiveSmallIntegerField(default=50, verbose_name=_("Default maximum capacity"))

    option_generale_radio = models.ManyToManyField(OptionGenerale,
                                                   blank=True,
                                                   related_name="radiobutton")

    option_generale_checkbox = models.ManyToManyField(OptionGenerale,
                                                      blank=True,
                                                      related_name="checkbox")

    need_name = models.BooleanField(default=True,
                                    verbose_name=_("Users have to give a first and last name at registration."))
    allow_concurrent_bookings = models.BooleanField(default=True, verbose_name=_("Allow concurrent bookings"),
                                                    help_text=_("Events need start and end dates to be comparable."))
    """
    ######### MODULES GROUPWARE #########
    """

    module_billetterie = models.BooleanField(
        default=True,
        verbose_name=_("Event ticketing module"),
    )
    module_adhesion = models.BooleanField(
        default=True,
        verbose_name=_("Membership module"),
    )
    # Eteint par defaut : un nouveau lieu l'allume depuis le tableau de bord admin.
    # / Off by default: a new venue turns it on from the admin dashboard.
    module_crowdfunding = models.BooleanField(
        default=False,
        verbose_name=_("Crowdfunding module"),
    )

    module_federation = models.BooleanField(
        default=True,
        verbose_name=_("Federation module"),
    )

    # Module pages : constructeur de pages / landing pages (app pages).
    # / Pages module: page / landing page builder (pages app).
    module_pages = models.BooleanField(
        default=True,
        verbose_name=_("Module pages / site web"),
    )

    # Newsletter : pilote une instance Ghost auto-hebergee depuis TiBillet.
    #
    # DESACTIVE PAR DEFAUT, et ACTIVABLE PAR UN SUPERADMIN SEULEMENT : une instance Ghost
    # doit d'abord etre installee et dimensionnee (la charge serveur depend du volume de
    # mails). Un gestionnaire qui tente de l'activer voit une invitation a contacter
    # l'equipe TiBillet, pas un simple refus.
    # / Newsletter: drives a self-hosted Ghost instance from TiBillet.
    # OFF by default, SUPERADMIN-ONLY: a Ghost instance must be installed and sized first
    # (server load depends on the mail volume).
    module_newsletter = models.BooleanField(
        default=False,
        verbose_name=_("Newsletter module"),
    )

    # Réseaux sociaux : annonce les événements sur Instagram et Mastodon.
    # Éteint par défaut, activable depuis le tableau de bord des modules.
    # / Social networks: announces events on Instagram and Mastodon. Off by default.
    module_reseaux_sociaux = models.BooleanField(
        default=False,
        verbose_name=_("Module réseaux sociaux"),
    )

    # NOTE : tout l'agenda participatif (activation + propositions anonymes +
    # tag automatique) vit desormais sur FederationConfiguration. Il s'active
    # dans l'admin "Options de federation", plus dans le dashboard des modules.
    # / NOTE: the whole participatory agenda (activation + anonymous proposals +
    # auto tag) now lives on FederationConfiguration. Enabled in the "Federation
    # options" admin, no longer in the modules dashboard.

    ######### COMPTABILITE — RÉCAP DU MATIN #########
    # / Morning recap — accounting app
    # Les réglages des envois (récap du matin, rapports H/M/A, destinataires) sont
    # dans comptabilite.models.ConfigurationDesRapports.
    # / The mail settings live in comptabilite.models.ConfigurationDesRapports.

    # Le dernier jour (en heure locale du lieu) dont le récap du matin a été traité.
    # / Last local day whose morning recap was processed.
    recap_quotidien_traite_le = models.DateField(
        null=True,
        blank=True,
        editable=False,
        verbose_name=_("Récap du matin traité le"),
    )

    # FROM V2 : UNUSED
    module_monnaie_locale = models.BooleanField(
        default=False,
        verbose_name=_("Local currency & cashless module"),
    )
    module_caisse = models.BooleanField(
        default=False,
        verbose_name=_("POS & restaurant module"),
    )
    module_inventaire = models.BooleanField(
        default=False,
        verbose_name=_("Inventory module"),
        help_text=_("Enable stock management for POS products."),
    )
    # Module tireuse connectee (controlvanne) — gestion de tireuses a biere avec paiement NFC
    # / Connected tap module (controlvanne) — beer tap management with NFC payment
    module_tireuse = models.BooleanField(
        default=False,
        verbose_name=_("Connected tap module"),
        help_text=_("Enable connected beer tap management (controlvanne)."),
    )
    module_booking = models.BooleanField(
        default=False,
        verbose_name=_("Booking module"),
        help_text=_("Enable resource booking (rooms, equipment, coworking desks)."),
    )
    # Module bénévolat : plannings de besoins en bénévoles (app booking, spec BENEVOLAT).
    # Il ne règle que les menus (admin, « Mon compte ») : comme /booking/, les pages
    # publiques ne vérifient pas le module.
    # / Volunteering module: volunteer needs plannings. Menus only, like /booking/.
    module_benevolat = models.BooleanField(
        default=False,
        verbose_name=_("Module bénévolat"),
        help_text=_("Active les plannings de bénévoles : besoins, inscriptions, rappels."),
    )
    # Module « Groupes et reconnaissance » (app openbadge : un Badge s'appelle « groupe » à
    # l'écran) : les groupes du lieu, rejoints à la main, après une action ou sur demande de
    # reconnaissance. Éteint par défaut.
    # / "Groups and recognition" module (openbadge app). Off by default.
    module_openbadge = models.BooleanField(
        default=False,
        verbose_name=_("Module groupes et reconnaissance"),
        help_text=_("Active les groupes : création, ajout des personnes, demandes de reconnaissance, listes Brevo et étiquettes Ghost."),
    )
    # Module kiosk / borne libre-service — bornes de paiement en autonomie (Stripe Terminal)
    # / Kiosk / self-service module — unattended payment terminals (Stripe Terminal)
    module_kiosk = models.BooleanField(
        default=False,
        verbose_name=_("Module kiosk / borne libre-service"),
        help_text=_("Active les bornes de paiement en libre-service (Stripe Terminal)."),
    )
    # NEW V2 END
    currency_code = models.CharField(max_length=3, default="EUR", verbose_name=_("Code devise"))

    # Jeton secret placé dans l'adresse du webhook OFN (CoopCircuit) :
    # api/webhooks/ofn/<jeton>/. OFN ne signe pas ses webhooks, c'est donc ce jeton
    # qui prouve que l'appel vient bien du compte OFN du lieu.
    # Vide = le webhook est désactivé pour ce lieu.
    # / Secret token in the OFN webhook address. OFN does not sign its webhooks,
    # so this token proves the call comes from the venue's OFN account.
    # Empty = the webhook is off for this venue.
    jeton_webhook_ofn = models.UUIDField(
        null=True,
        blank=True,
        verbose_name=_("Jeton du webhook OFN"),
        help_text=_("Vide = webhook OFN désactivé pour ce lieu."),
    )

    # Texte par défaut du mail d'adhésion, pour tout le lieu.
    # Un produit d'adhésion peut avoir son propre texte (Product, même nom de champ).
    # Dans ce cas, c'est le texte du produit qui part, et celui-ci n'est pas envoyé.
    # Voir BaseBillet/tasks.py, context_for_membership_email().
    # / Default membership mail text for the venue. A product's own text replaces it.
    additional_text_in_membership_mail = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("Additional text in membership mail"),
        help_text=_(
            "Texte ajouté au mail envoyé après une adhésion. "
            "Si un produit d'adhésion a son propre texte, c'est celui du produit qui part : "
            "ce texte-ci n'apparaît pas dans son mail."
        )
    )

    """
    PERSONALISATION
    """

    # Le choix du thème graphique (skin) a été déplacé vers
    # pages.models.ConfigurationSite (app pages).
    # / The graphic theme (skin) choice was moved to
    # pages.models.ConfigurationSite (pages app).

    membership_menu_name = models.CharField(max_length=200,
                                            blank=True, null=True,
                                            verbose_name=_("Subscription page name"),
                                            help_text=_("'Subscriptions' If empty."))

    event_menu_name = models.CharField(max_length=200,
                                       blank=True, null=True,
                                       verbose_name=_("Calendar page name"),
                                       help_text=_("'Calendar' If empty."))

    first_input_label_membership = models.CharField(max_length=200, blank=True, null=True,
                                                    verbose_name=_("Title of the first input on the membership form"),
                                                    help_text=_("'First name' If empty."))

    second_input_label_membership = models.CharField(max_length=200, blank=True, null=True,
                                                     verbose_name=_("Title of the second input on the membership form"),
                                                     help_text=_("'Last name or organization' If empty."))

    description_membership_page = models.TextField(blank=True, verbose_name=_("Description on the membership page"),
                                                   help_text=_("Displayed above membership products."))

    description_event_page = models.TextField(blank=True, verbose_name=_("Description on the event page"),
                                              help_text=_("Displayed above the search field."))

    # Nom dans le menu et texte d'introduction des pages Ressources, Bénévolat et Réseau.
    # Vide : le libellé par défaut s'affiche (BaseBillet/views.py, get_context).
    # / Menu name and intro text of the Resources, Volunteering and Network pages.
    booking_menu_name = models.CharField(max_length=200,
                                         blank=True, null=True,
                                         verbose_name=_("Nom de la page Ressources"),
                                         help_text=_("« Ressources » si vide."))

    benevolat_menu_name = models.CharField(max_length=200,
                                           blank=True, null=True,
                                           verbose_name=_("Nom de la page Bénévolat"),
                                           help_text=_("« Bénévolat » si vide."))

    federation_menu_name = models.CharField(max_length=200,
                                            blank=True, null=True,
                                            verbose_name=_("Nom de la page Réseau"),
                                            help_text=_(
                                                "« Autour de nous » si vide. Le texte d'introduction de cette "
                                                "page se règle dans Fédération › Options, section « Présentation »."))

    description_booking_page = models.TextField(blank=True, verbose_name=_("Description de la page Ressources"),
                                                help_text=_("Affichée au-dessus des ressources."))

    description_benevolat_page = models.TextField(blank=True, verbose_name=_("Description de la page Bénévolat"),
                                                  help_text=_("Affichée au-dessus des plannings."))

    """
    ######### CASHLESS #########
    """

    server_cashless = models.URLField(
        max_length=300,
        blank=True,
        null=True,
        verbose_name=_("Cashless server URL")
    )

    key_cashless = models.CharField(
        max_length=41,
        blank=True,
        null=True,
        verbose_name=_("Cashless server API key")
    )

    laboutik_public_pem = models.CharField(max_length=512, editable=False, null=True, blank=True)

    def check_serveur_cashless(self):
        logger.info(f"Checking cashless server... URL: {self.server_cashless}")
        if self.server_cashless and self.key_cashless:
            try:
                r = requests.get(
                    f'{self.server_cashless}/api/check_apikey',
                    headers={
                        'Authorization': f'Api-Key {self.key_cashless}',
                        'Origin': self.domain(),
                    },
                    timeout=10,
                    verify=bool(not settings.DEBUG),
                )
                logger.info(f"    check_serveur_cashless : {r.status_code} {r.text}")
                if r.status_code == 200:
                    # TODO: Check cashless signature avec laboutik_public_pem
                    return True
                else:
                    logger.error(f"{r.status_code} {r.content}")
                    return False
            except Exception as e:
                logger.error(f"    ERROR check_serveur_cashless : {e}")
                raise e
        return False

    """
    ######### FEDOW #########
    """

    federated_cashless = models.BooleanField(default=False)

    server_fedow = models.URLField(
        max_length=300,
        blank=True,
        null=True,
        verbose_name=_("Fedow server URL")
    )

    key_fedow = models.CharField(
        max_length=41,
        blank=True,
        null=True,
        verbose_name=_("Fedow server API")
    )

    """
    ######### STRIPE #########
    """

    stripe_invoice = models.BooleanField(default=False, verbose_name=_("send a stripe invoice"),
                                         help_text=_("Send a stripe invoice to the customer"))

    stripe_mode_test = models.BooleanField(default=False)

    stripe_connect_account = models.CharField(max_length=21, blank=True, null=True)
    stripe_connect_account_test = models.CharField(max_length=21, blank=True, null=True)
    stripe_payouts_enabled = models.BooleanField(default=False)

    # A degager, on utilise uniquement le stripe account connect
    stripe_api_key = models.CharField(max_length=110, blank=True, null=True)
    stripe_test_api_key = models.CharField(max_length=110, blank=True, null=True)

    stripe_accept_sepa = models.BooleanField(default=False,
                                             verbose_name=_("Accept SEPA payments"),
                                             help_text=_(
                                                 "SEPA Direct Debit is a deferred payment method. Please check the current rates on the Stripe website and activate it at https://dashboard.stripe.com/settings/payment_methods. Payment validation may take between 3 and 4 business days. Currently available only for subscriptions and memberships. Contact the team if you wish to extend this option.")
                                             )

    def get_stripe_api(self):
        # Test ou pas test ?
        # return self.stripe_test_api_key if self.stripe_mode_test else self.stripe_api_key
        return RootConfiguration.get_solo().get_stripe_api()

    def get_stripe_connect_account(self):
        # Si la procédure a déja été démmaré, le numero stripe connect a déja été créé.
        # Sinon, on en cherche un nouveau
        id_acc_connect = self.stripe_connect_account_test if self.stripe_mode_test else self.stripe_connect_account
        if not id_acc_connect:
            logger.info('création du id_acc_connect')
            stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
            acc_connect = stripe.Account.create(
                type="standard",
                country="FR",
            )
            id_acc_connect = acc_connect.get('id')
            if self.stripe_mode_test:
                self.stripe_connect_account_test = id_acc_connect
            else:
                self.stripe_connect_account = id_acc_connect
            self.save()
        return id_acc_connect

    def onboard_stripe(self):
        try:
            # on vérifie que le compte soit toujours lié et qu'il peut recevoir des paiements :
            if not self.stripe_payouts_enabled:
                tenant = connection.tenant
                tenant_url = tenant.get_primary_domain().domain
                msg = _('Link your stripe account to accept payment')
                return format_html(f"<a href='https://{tenant_url}/stripe/onboard/from_config/' class='font-medium inline-flex group items-center gap-1 relative rounded-default justify-center whitespace-nowrap cursor-pointer px-3 py-2 border border-base-200 bg-primary-600 border-transparent text-white hover:bg-primary-600/80 w-full lg:w-auto'>"
                                   f"{msg}<span class='material-symbols-outlined text-icon text-sm align-center text-white'>link</span>"
                                   f"</a>")
            return _("Stripe connected")
        except Exception as e:
            logger.error(_("Stripe error, check admin"))
            return format_html("<p>" + _("Stripe error, check admin") + "</p>")

    # Libellé affiché par l'admin, qui montre cette méthode en champ en lecture seule.
    # / Label shown by the admin, which displays this method as a read-only field.
    onboard_stripe.short_description = _("Compte Stripe")

    def clean_product_stripe_id(self):
        ProductSold.objects.all().update(id_product_stripe=None)
        PriceSold.objects.all().update(id_price_stripe=None)
        return True


    hide_refill_button = models.BooleanField(default=False, verbose_name=_("Hide refill button"))
    force_show_refill_button = models.BooleanField(default=False, verbose_name=_("Force show refill button"))

    def show_refill_button(self):
        if self.hide_refill_button:
            return False
        if self.force_show_refill_button:
            return True
        elif not self.stripe_payouts_enabled:
            return False
        return True

    """
    ### FEDERATION
    """

    # TODO: A virer, géré par une autre table
    federated_with = models.ManyToManyField(Client,
                                            blank=True,
                                            verbose_name=_("Federated with"),
                                            related_name="federated_with",
                                            help_text=_(
                                                "Displays events and subscription of the federated collectives."))

    """
    ### TVA ###
    """

    vat_taxe = models.DecimalField(max_digits=4, decimal_places=2, default=0, help_text=_("Default VAT"))

    ######### GHOST #########
    # ghost_url = models.URLField(blank=True, null=True)
    # ghost_key = models.CharField(max_length=200, blank=True, null=True)
    # ghost_last_log = models.TextField(blank=True, null=True)

    """
    ### Tenant fields ###
    """

    def domain(self):
        return connection.tenant.get_primary_domain().domain

    def categorie(self):
        return connection.tenant.categorie

    def check_stripe_sepa_capability(self):
        """
        Verifie que le prelevement SEPA est bien active sur le compte Stripe Connect.
        Check that SEPA Direct Debit is enabled on the Stripe Connect account.
        Retourne True si SEPA est actif, False sinon.
        """
        try:
            stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
            connect_account_id = self.stripe_connect_account_test if self.stripe_mode_test else self.stripe_connect_account
            if not connect_account_id:
                return False
            account = stripe.Account.retrieve(connect_account_id)
            capabilities = account.get('capabilities', {})
            sepa_capability = capabilities.get('sepa_debit_payments', 'inactive')
            return sepa_capability == 'active'
        except Exception as e:
            logger.warning(f"check_stripe_sepa_capability error: {e}")
            return False

    def save(self, *args, **kwargs):
        '''
        Transforme le nom en slug si vide, pour en faire une url lisible
        '''
        if not self.slug:
            self.slug = slugify(f"{self.organisation}")

        # Si l'admin active SEPA, on verifie que c'est bien actif dans Stripe
        # If admin enables SEPA, check that it's actually active in Stripe
        if self.stripe_accept_sepa:
            sepa_is_active_in_stripe = self.check_stripe_sepa_capability()
            if not sepa_is_active_in_stripe:
                logger.warning(
                    f"SEPA debit not active on Stripe for {self.organisation}, disabling stripe_accept_sepa"
                )
                self.stripe_accept_sepa = False

                # Sauvegarde avant le raise, sinon toute les modifications sont perdues.
                # Comme le flag "stripe_accept_sepa" est remis à faux juste avant, pas d'erreur possible sur le SEPA
                super().save(*args, **kwargs)
                raise ValidationError(
                    _("SEPA Direct Debit n'est pas activé sur votre compte Stripe. Veuillez "
                      "l'activer sur https://dashboard.stripe.com/settings/payment_methods puis "
                      "réessayer. Les autres changements ont bien été sauvegardés.")
                )
                #SEPA Direct Debit is not activated on your Stripe account. Please enable it at https://dashboard.stripe.com/settings/payment_methods then try again.

        super().save(*args, **kwargs)

    class Meta:
        verbose_name = _('Settings')
        verbose_name_plural = _('Settings')

    def __str__(self):
        """
        Libelle du lieu, tel qu'il apparait dans l'admin.
        / The venue's label, as shown in the admin.

        POURQUOI LES str() EXPLICITES : gettext_lazy ne renvoie pas une
        chaine mais un objet paresseux (__proxy__). Or Django appelle
        str(objet) pour fabriquer le sous-titre de la page de modification
        (django/contrib/admin/options.py), et Python exige alors une VRAIE
        chaine : sans str(), on obtient
        « TypeError: __str__ returned non-string (type __proxy__) »
        et la page /admin/BaseBillet/configuration/ renvoie une 500.

        Le bug ne se voyait que sur les lieux dont le nom est vide, puisque
        la concatenation de la premiere branche resolvait deja le proxy.
        / gettext_lazy returns a proxy, not a str, and Django calls str(obj)
          for the page subtitle. Without str(), the settings page 500s. Only
          visible when `organisation` is empty: the other branch's string
          concatenation already resolved the proxy.

        :return: le libelle du lieu (str)
        """
        if self.organisation:
            return str(_("Settings for ")) + self.organisation
        return str(_("Settings"))

class Tva(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False, unique=True, db_index=True)
    tva_rate = models.DecimalField(max_digits=4, decimal_places=2, verbose_name=_("TVA rate"), unique=True)

    def __str__(self):
        return f"{self.tva_rate}%"

    def ht_from_ttc(self, prix):
        return dround(prix / (1 + (self.tva_rate / 100)))

    def tva_from_ttc(self, prix):
        return dround(prix - self.ht_from_ttc(prix))

    class Meta:
        ordering = ['tva_rate']
        verbose_name = _("TVA rate")
        verbose_name_plural = _("TVA rate")

class CategorieProduct(models.Model):
    """
    Categorie de produit pour le point de vente (POS) et au-dela.
    Regroupe les produits par famille (boissons, nourriture, etc.).
    Reutilisable hors POS (vente en ligne, etc.).
    / Product category for POS and beyond. Groups products by family.

    LOCALISATION : BaseBillet/models.py
    """

    uuid = models.UUIDField(
        primary_key=True,
        default=uuid4,
        editable=False,
        unique=True,
        db_index=True,
    )
    name = models.CharField(
        max_length=200,
        verbose_name=_("Name"),
        help_text=_("Category name displayed on the POS interface."),
    )
    icon = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name=_("Icon"),
        help_text=_("Icon name (e.g. Bootstrap Icons class)."),
    )
    couleur_texte = models.CharField(
        max_length=7,
        blank=True,
        null=True,
        verbose_name=_("Text color"),
        help_text=_("Hexadecimal color code for text (e.g. #FFFFFF)."),
    )
    couleur_fond = models.CharField(
        max_length=7,
        blank=True,
        null=True,
        verbose_name=_("Background color"),
        help_text=_("Hexadecimal color code for background (e.g. #000000)."),
    )
    poid_liste = models.SmallIntegerField(
        default=0,
        verbose_name=_("Display order"),
        help_text=_("Lower values are displayed first."),
    )
    # TVA par defaut pour les produits de cette categorie
    # / Default VAT rate for products in this category
    tva = models.ForeignKey(
        Tva,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        verbose_name=_("Default VAT rate"),
        help_text=_("Default VAT rate applied to products in this category."),
    )
    # Indique si la categorie concerne des articles cashless (tokens)
    # / Whether this category is for cashless (token) items
    cashless = models.BooleanField(
        default=False,
        verbose_name=_("Cashless"),
        help_text=_("Check if this category is for cashless token items."),
    )

    # L'imprimante de preparation (mode restaurant) n'est pas ici : elle depend aussi du
    # point de vente. Voir laboutik.ImprimanteDeCategorie
    # (related_name `imprimantes_par_point_de_vente`).
    # / The preparation printer depends on the point of sale too: see laboutik.ImprimanteDeCategorie.

    # Compte comptable de vente associe a cette categorie (classe 7 du PCG).
    # Utilise pour l'export FEC et CSV comptable.
    # / Sales accounting code for this category (PCG class 7).
    # Used for FEC and CSV accounting export.
    compte_comptable = models.ForeignKey(
        "laboutik.CompteComptable",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="categories_produit",
        verbose_name=_("Accounting code"),
        help_text=_(
            "Compte comptable de vente associe a cette categorie. "
            "Utilise pour l'export FEC et CSV comptable. "
            "/ Sales accounting code for this category. "
            "Used for FEC and CSV accounting export."
        ),
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ("poid_liste", "name")
        verbose_name = _("Product category")
        verbose_name_plural = _("Product categories")



class Product(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False, unique=True, db_index=True)

    name = models.CharField(max_length=500, verbose_name=_("Name"))
    tva = models.ForeignKey(
        Tva,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        verbose_name=_("TVA rate"),
        help_text=_("Leave if zero VAT")
    )

    short_description = models.CharField(
        max_length=250,
        blank=True,
        null=True,
        verbose_name=_("Short description"),
        help_text=_("Displayed only for membership/subscription products.")
    )

    long_description = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("Long description"),
        help_text=_("Displayed only for membership/subscription products.")
    )

    # Texte du mail d'adhésion propre à ce produit. Sert seulement aux adhésions.
    # S'il est rempli, il REMPLACE le texte de la configuration du lieu
    # (Configuration.additional_text_in_membership_mail) : les deux ne s'ajoutent pas.
    # Voir BaseBillet/tasks.py, context_for_membership_email().
    # Le texte d'aide contient un lien HTML : l'admin Unfold l'affiche tel quel
    # (help_text|safe). Le lien ouvre les Paramètres dans un nouvel onglet du navigateur,
    # pour ne pas perdre la saisie de la fiche produit. Il n'y a pas d'ancre vers l'onglet
    # « Personnalisation » : Unfold n'ouvre pas les onglets de fieldsets par l'URL. Le texte
    # nomme donc l'onglet.
    # Le soulignement est en style en ligne : le CSS d'Unfold ne distingue pas les liens
    # dans les textes d'aide.
    # / Membership mail text for this product only. When set, it REPLACES the venue text.
    # / The help text holds an HTML link (rendered as is by Unfold).
    additional_text_in_membership_mail = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("Texte du mail d'adhésion"),
        help_text=_(
            "Envoyé dans le mail de confirmation, à la personne qui prend cette adhésion. "
            "Il remplace le texte personnalisé du mail, défini dans la "
            '<a href="/admin/BaseBillet/configuration/" target="_blank" '
            'rel="noopener" style="text-decoration: underline;">configuration générale</a> (onglet « Personnalisation ») : '
            "ce texte-là n'est pas envoyé pour ce produit. "
            "Laisser vide pour garder le texte de la configuration générale."
        ),
    )

    publish = models.BooleanField(default=True, verbose_name=_("Publish"))


    tag = models.ManyToManyField(Tag, blank=True, related_name="produit_tags")

    # Badges donnés à l'acheteur d'un billet ou à la personne qui adhère (app openbadge).
    # / Badges given to the ticket buyer or the new member (openbadge app).
    badges_a_donner = models.ManyToManyField(
        "openbadge.Badge",
        blank=True,
        related_name="produits",
        verbose_name=_("Groupes à rejoindre"),
        help_text=_("La personne entre dans ces groupes quand elle achète ce billet ou prend cette adhésion."),
    )

    option_generale_radio = models.ManyToManyField(
        OptionGenerale,
        blank=True,
        related_name="produits_radio",
        verbose_name=_("Single choice options"),
        help_text=_("Only one choice can be selected at order time.")
    )

    option_generale_checkbox = models.ManyToManyField(
        OptionGenerale,
        blank=True,
        related_name="produits_checkbox",
        verbose_name=_("Multiple choice options"),
        help_text=_("Any number of choices can be selected at order time.")
    )

    # TODO: doublon ?
    terms_and_conditions_document = models.URLField(blank=True, null=True)
    legal_link = models.URLField(blank=True, null=True, verbose_name=_("Terms and conditions link"),
                                 help_text=_(
                                     "Not required. If completed, displays a checkbox to validate the membership product."))


    img = StdImageField(
        upload_to='images/',
        null=True,
        blank=True,
        variations={
            'fhd': (1920, 1920),
            'hdr': (720, 720),
            'med': (480, 480),
            'thumbnail': (150, 90),
            'crop_hdr': (960, 540, True),
            'crop': (480, 270, True),
            'social_card': (1200, 630, True),
        },
        delete_orphans=True,
        verbose_name=_('Product image'),
    )

    # USED CHAR :   A B C D E F G | | | | | M N | P Q R S T U V | | | |
    # UNUSED CHAR : | | | | | | | H I J K L | | O | | | | | | | W X Y Z
    NONE, BILLET, PACK, RECHARGE_CASHLESS = 'N', 'B', 'P', 'R'
    RECHARGE_FEDERATED, VETEMENT, MERCH, ADHESION, BADGE = 'S', 'T', 'M', 'A', 'G'
    DON, FREERES, NEED_VALIDATION = 'D', 'F', 'V' # DON / Reservation gratuite / Besoin de validation
    QRCODE_MA = 'Q'
    RESOURCE = 'C'

    # FROM V2 : TODO
    # Recharge cashless FED : produit système créé par bootstrap_fed_asset.
    # Un seul Product avec cette catégorie existe, lié à l'asset FED unique.
    # / Cashless FED refill: system product created by bootstrap_fed_asset.
    # Only one Product with this category exists, linked to the unique FED asset.
    RECHARGE_CASHLESS_FED = "E"
    # Fut de boisson pour tireuse connectee (controlvanne)
    # / Beverage keg for connected tap (controlvanne)
    FUT = "U"

    CATEGORIE_ARTICLE_CHOICES = [
        (NONE, _('Select a category')),
        (BILLET, _('Ticket booking')),
        (FREERES, _('Free booking')),
        # (PACK, _("Pack d'objets")),
        # (RECHARGE_CASHLESS, _('Recharge cashless')),
        # (RECHARGE_FEDERATED, _('Recharge suspendue')),
        # (VETEMENT, _('Vetement')),
        # (MERCH, _('Merchandasing')),
        (ADHESION, _('Subscription or membership')),
        (BADGE, _('Punchclock')),
        (QRCODE_MA, _('QrCode paiement on my account')),
        (RESOURCE, _('Ressource')),
        (FUT, _("Keg (connected tap)")),
        # (DON, _('Don')),
        # (NEED_VALIDATION, _('Nécessite une validation manuelle'))
    ]

    categorie_article = models.CharField(
        max_length=3,
        choices=CATEGORIE_ARTICLE_CHOICES,
        default=NONE,
        verbose_name=_("Product type")
    )

    nominative = models.BooleanField(
        default=False,
        verbose_name=_("Named booking"),
        help_text=_("Intended recipient's first and last names required for each ticket."),
    )

    archive = models.BooleanField(default=False, verbose_name=_("Archive"))

    poids = models.PositiveSmallIntegerField(
        default=0,
        verbose_name=_("Display order"),
        help_text=_("Smallest appears first.")
    )

    max_per_user = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
        verbose_name=_("Maximum per user"),
        help_text=_("Limit the quantity per user. Leave this field blank if the number is unlimited.")
    )

    # Les événements du pass et leur prix sont dans EvenementDuPass.
    # Un pass n'a qu'un tarif, dont le prix est la somme de ces prix.
    # / Pass events and prices live in EvenementDuPass; its single price is their sum.
    est_un_pass = models.BooleanField(
        default=False,
        verbose_name=_("Ceci est un pass"),
        help_text=_(
            "Un pass couvre plusieurs événements. "
            "L'acheteur reçoit un billet pour chaque événement du pass."
        ),
    )

    def est_vendu_en_ligne(self):
        """
        Vrai si ce produit se vend aussi sur le site, donc payé par Stripe :
        billet, réservation gratuite, adhésion, ressource.
        / True if this product is also sold on the website (paid through Stripe).

        LOCALISATION : BaseBillet/models.py

        Sert à la règle « pas de tarif entre 0 et 1 € » de l'admin : c'est
        Stripe qui impose ce minimum. Un article de caisse (vente, fût,
        consigne...) n'est vendu qu'en caisse : il peut valoir 0,50 €.
        / Used by the admin's "no price between 0 and 1 €" rule (a Stripe minimum).
        """
        categories_vendues_en_ligne = [
            Product.BILLET,
            Product.FREERES,
            Product.ADHESION,
            Product.RESOURCE,
        ]
        return self.categorie_article in categories_vendues_en_ligne

    def tarifs_non_archives(self):
        """
        Les tarifs du produit qui ne sont pas archivés (« supprimés »).
        Pratique dans un template : {% for price in product.tarifs_non_archives %}
        / The product prices that are not archived ("deleted").

        LOCALISATION : BaseBillet/models.py
        """
        return self.prices.filter(archived=False)

    def lignes_du_pass(self):
        """
        Les événements du pass et leur prix, du premier au dernier.
        / The pass events and their price, first event first.

        LOCALISATION : BaseBillet/models.py
        """
        return self.evenements_du_pass.select_related("evenement").order_by("evenement__datetime")

    def prix_total_du_pass(self):
        """
        Le prix du pass : la somme des prix de chaque événement du pass.
        / The pass price: the sum of each event's price in the pass.

        LOCALISATION : BaseBillet/models.py
        """
        prix_total = Decimal("0.00")
        for ligne_du_pass in self.lignes_du_pass():
            prix_total += ligne_du_pass.prix
        return prix_total

    def pass_est_vendable(self, quantite_demandee=1, vente_au_comptoir=False):
        """
        Vrai si on peut encore vendre `quantite_demandee` passes : au moins un événement,
        aucun archivé ni complet, et
        - en ligne : le premier événement n'a pas commencé ;
        - au comptoir (`vente_au_comptoir=True`) : aucun événement n'est terminé.
        Le stock de passes est vérifié à part, par Price.out_of_stock().
        / True if passes can still be sold (online: before the first event; register: until one ends).

        LOCALISATION : BaseBillet/models.py
        """
        lignes_du_pass = list(self.lignes_du_pass())
        if not lignes_du_pass:
            return False

        if vente_au_comptoir:
            for ligne_du_pass in lignes_du_pass:
                if ligne_du_pass.evenement.est_termine():
                    return False
        else:
            # Les lignes sont triées par date. / Lines are sorted by date.
            premier_evenement_du_pass = lignes_du_pass[0].evenement
            if premier_evenement_du_pass.datetime <= timezone.now():
                return False

        for ligne_du_pass in lignes_du_pass:
            evenement = ligne_du_pass.evenement
            if evenement.archived:
                return False
            if evenement.places_restantes() < quantite_demandee:
                return False

        return True

    def max_per_user_reached(self, user, event=None, adhesions_deja_au_panier=0) -> bool:
        if not self.max_per_user:
            return False  # Aucune limite

        if self.categorie_article == self.ADHESION:
            # Adhésion : comptent les adhésions encore valides pour CE produit ET
            # celles déjà engagées mais pas encore payées, qui n'ont pas de deadline
            # (cf. Membership.STATUTS_EN_COURS). Les annulées ne comptent jamais.
            # `adhesions_deja_au_panier` : adhésions à ce produit déjà dans le panier de la
            # personne, pas encore en base (PanierSession.add_membership).
            # / Counts still-valid memberships for THIS product AND committed but
            #   unpaid ones, which have no deadline yet. Canceled never count.
            #   `adhesions_deja_au_panier`: same-product memberships already in the cart.
            return (
                    user.memberships.filter(price__product__pk=self.pk)
                    .filter(
                        Q(deadline__gte=timezone.now())
                        | Q(status__in=Membership.STATUTS_EN_COURS)
                    )
                    .exclude(status__in=[Membership.CANCELED, Membership.ADMIN_CANCELED])
                    .count()
                    + adhesions_deja_au_panier
                    >= self.max_per_user
            )

        # Billetterie / réservations gratuites: on compte tous les tickets de l'utilisateur (logique existante)
        elif self.categorie_article in [self.BILLET, self.FREERES] and event:
            # Compte direct des tickets liés aux réservations de l'utilisateur
            count = Ticket.objects.filter(
                reservation__user_commande=user,
                reservation__event=event,
                pricesold__price__product__pk=self.pk,
                status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED]
            ).count()
            return count >= self.max_per_user

        return False

    validate_button_text = models.CharField(
        blank=True,
        null=True,
        max_length=30,
        verbose_name=_("Validate button text for membership"),
        help_text=_("'Subscribe' If empty. Only useful for membership or subscription products.")
    )


    VENTE = "VT"
    RECHARGE_EUROS = "RE"
    RECHARGE_CADEAU = "RC"
    RECHARGE_TEMPS = "TM"
    ADHESION_POS = "AD"
    RETOUR_CONSIGNE = "CR"
    VIDER_CARTE = "VC"
    FRACTIONNE_POS = "FR"
    BILLET_POS = "BI"
    FIDELITE = "FD"
    VIREMENT_RECU = "VR"

    METHODE_CAISSE_CHOICES = [
        (VENTE, _("Sale")),
        (RECHARGE_EUROS, _("Euro top-up")),
        (RECHARGE_CADEAU, _("Gift top-up")),
        (RECHARGE_TEMPS, _("Time top-up")),
        (ADHESION_POS, _("Membership")),
        (RETOUR_CONSIGNE, _("Deposit return")),
        (VIDER_CARTE, _("Empty card")),
        (FRACTIONNE_POS, _("Split payment")),
        (BILLET_POS, _("Ticket")),
        (FIDELITE, _("Loyalty")),
        (VIREMENT_RECU, _("Bank transfer received")),
    ]

    methode_caisse = models.CharField(
        max_length=2,
        choices=METHODE_CAISSE_CHOICES,
        blank=True,
        null=True,
        verbose_name=_("POS method"),
        help_text=_(
            "Payment/action method at the cash register. Leave empty if this product is not sold at the POS."
        ),
    )
    categorie_pos = models.ForeignKey(
        CategorieProduct,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="products_pos",
        verbose_name=_("Product category"),
        help_text=_("Display category on the POS interface."),
    )
    couleur_texte_pos = models.CharField(
        max_length=7,
        blank=True,
        null=True,
        verbose_name=_("POS text color"),
        help_text=_("Hexadecimal color for the product button text (e.g. #FFFFFF)."),
    )
    couleur_fond_pos = models.CharField(
        max_length=7,
        blank=True,
        null=True,
        verbose_name=_("POS background color"),
        help_text=_(
            "Hexadecimal color for the product button background (e.g. #3B82F6)."
        ),
    )
    # Paiement fractionne autorise pour cet article
    # / Whether split payment is allowed for this product
    fractionne = models.BooleanField(
        default=False,
        verbose_name=_("Split payment allowed"),
        help_text=_("Allow partial/split payment for this product at the POS."),
    )
    # Necessite un scan de carte NFC avant ajout au panier
    # / Requires NFC card scan before adding to cart
    besoin_tag_id = models.BooleanField(
        default=False,
        verbose_name=_("Requires NFC tag"),
        help_text=_(
            "An NFC card must be scanned before this product can be added to the cart."
        ),
    )
    icon_pos = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name=_("POS icon"),
        help_text=_("Icon name for the POS button (e.g. Bootstrap Icons class)."),
    )

    # Prix d'achat unitaire en centimes (uniquement pour les articles POS).
    # Utilise pour le calcul du benefice estime dans les rapports de cloture.
    # / Unit purchase price in cents (POS articles only).
    # Used for estimated profit calculation in closure reports.
    prix_achat = models.IntegerField(
        default=0,
        verbose_name=_("Purchase price (cents)"),
        help_text=_(
            "Prix d'achat en centimes, par unité de vente (kg, litre, pièce) ; "
            "0 = inconnu."
        ),
    )

    # Asset fedow_core lie a ce produit de recharge.
    # Rempli automatiquement par le signal post_save de fedow_core.Asset.
    # Null pour les produits non-cashless (VT, AD, BI, etc.).
    # / fedow_core Asset linked to this top-up product.
    asset = models.ForeignKey(
        "fedow_core.Asset",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="products",
        verbose_name=_("Asset"),
        help_text=_(
            "Asset fedow lie a ce produit de recharge. "
            "/ Fedow asset linked to this top-up product."
        ),
    )

    # Le produit consigne (le gobelet vendu) que ce « Retour de consigne » rembourse.
    # Rempli seulement sur un produit de méthode de caisse « Retour de consigne » (CR).
    # À la caisse, le retour prend le PRIX et le TAUX DE TVA de ce produit, jamais les
    # siens : il annule exactement la vente du gobelet (D11).
    # Un retour sans consigne reliée est refusé à la vente (laboutik/views.py,
    # `_prix_de_la_consigne_remboursee_en_centimes`). SET_NULL : supprimer le gobelet ne
    # bloque rien, le retour est alors refusé avec un message clair.
    # / The deposit product (the sold cup) this "deposit return" refunds. At the register
    # the return takes the cup's price and VAT rate; without a link, the sale is refused.
    consigne_remboursee = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="retours_de_consigne",
        verbose_name=_("Rembourse la consigne"),
        help_text=_(
            "Le produit consigne (par exemple le gobelet) que ce retour rembourse. "
            "La caisse rend son prix, avec son taux de TVA."
        ),
    )

    def fedow_category(self):
        self_category_map = {
            self.ADHESION: 'SUB',
            self.RECHARGE_CASHLESS: 'FED',
            self.BADGE: 'BDG',
        }
        return self_category_map.get(self.categorie_article, None)

    def origin(self):
        return connection.tenant

    def __str__(self):
        return f"{self.name}"

    class Meta:
        ordering = ('poids',)
        verbose_name = _('Product')
        verbose_name_plural = _('Products')
        # Deux produits NON archivés ne peuvent pas avoir le même nom dans la même catégorie.
        # Un produit archivé ne bloque pas le nom : on peut créer un nouveau produit du même nom.
        # Plusieurs produits archivés peuvent porter le même nom.
        # / Two NON-archived products cannot share a name within a category.
        #   An archived product does not reserve its name.
        constraints = [
            models.UniqueConstraint(
                fields=['categorie_article', 'name'],
                condition=Q(archive=False),
                name='unique_product_non_archive_par_categorie_et_nom',
                violation_error_message=_(
                    "Un produit avec ce nom existe déjà. Choisissez un autre nom, ou archivez le produit existant."
                )
            ),
        ]


class TicketProductManager(models.Manager):
    """
    Manager for TicketProduct.
    With it, when using 'TicketProduct.objects.all()' only product with categorie_article__in=[Product.BILLET, Product.FREERES] will be returned
    Les passes en sont exclus : ils ont leur propre proxy, PassProduct.
    / Passes are excluded: they have their own proxy, PassProduct.
    """
    def get_queryset(self):
        return super().get_queryset().filter(
            categorie_article__in=[Product.BILLET, Product.FREERES],
            est_un_pass=False,
        )


class TicketProduct(Product):
    """Proxy pour afficher uniquement les produits billetterie dans l'admin.
    Proxy to display only ticket products in admin.
    Meme table, zero migration."""

    objects = TicketProductManager()

    class Meta:
        proxy = True
        verbose_name = _("Ticket product")
        verbose_name_plural = _("Ticket products")


class PassProductManager(models.Manager):
    """
    Les produits billet qui sont des passes (est_un_pass=True), payants ou gratuits.
    / Ticket products that are passes, paid or free.
    """
    def get_queryset(self):
        return super().get_queryset().filter(
            categorie_article__in=[Product.BILLET, Product.FREERES],
            est_un_pass=True,
        )


class PassProduct(Product):
    """
    Proxy pour la page admin « Pass ». Un pass reste un produit BILLET ou FREERES :
    seul `est_un_pass` le distingue, et tout le code de vente lit ce champ.
    / Proxy for the "Pass" admin page; a pass stays a BILLET or FREERES product.

    LOCALISATION : BaseBillet/models.py
    """

    objects = PassProductManager()

    class Meta:
        proxy = True
        verbose_name = _("Pass")
        verbose_name_plural = _("Pass")


class MembershipProductManager(models.Manager):
    """
    Manager for MembershipProduct.
    With it, when using 'MembershipProduct.objects.all()' only product with categorie_article=Product.ADHESION will be returned
    """
    def get_queryset(self):
        return super().get_queryset().filter(categorie_article=Product.ADHESION)


class MembershipProduct(Product):
    """Proxy pour afficher uniquement les produits adhesion dans l'admin.
    Proxy to display only membership products in admin.
    Meme table, zero migration."""

    objects = MembershipProductManager()

    class Meta:
        proxy = True
        verbose_name = _("Membership product")
        verbose_name_plural = _("Membership products")


class ResourceProductManager(models.Manager):
    """
    Manager for ResourceProduct.
    With it, when using 'ResourceProduct.objects.all()' only product with categorie_article=Product.RESOURCE will be returned
    """
    def get_queryset(self):
        return super().get_queryset().filter(categorie_article=Product.RESOURCE)


class ResourceProduct(Product):
    """Proxy pour afficher uniquement les produits ressources (réservation de salle/machine) dans l'admin.
    Proxy to display only resource products in admin.
    Meme table, zero migration."""

    objects = ResourceProductManager()

    class Meta:
        proxy = True
        verbose_name = _("Resource product")
        verbose_name_plural = _("Resources products")


class POSProductManager(models.Manager):
    """
    Manager for POSProduct.
    With it, when using 'POSProduct.objects.all()' only product with methode_caisse__isnull=False will be returned
    """
    def get_queryset(self):
        return super().get_queryset().filter(methode_caisse__isnull=False)


class POSProduct(Product):
    """Proxy pour afficher uniquement les produits de caisse dans l'admin.
    Filtre : methode_caisse IS NOT NULL (= disponible au point de vente).
    Proxy to display only POS products in admin.
    Filter: methode_caisse IS NOT NULL (= available at point of sale).
    Meme table, zero migration."""

    objects = POSProductManager()

    class Meta:
        proxy = True
        verbose_name = _("POS product")
        verbose_name_plural = _("POS products")


class FutProductManager(models.Manager):
    """
    Manager for FutProduct.
    With it, when using 'FutProduct.objects.all()' only product with categorie_article=Product.FUT will be returned
    """
    def get_queryset(self):
        return super().get_queryset().filter(categorie_article=Product.FUT)


class FutProduct(Product):
    """Proxy pour afficher uniquement les produits fut (tireuses) dans l'admin.
    Proxy to display only keg products in admin.
    La brasserie va dans short_description. Le type, le degre, etc. sont des
    CaracteristiqueDuFut (controlvanne/models.py), affichees sur l'ecran de la tireuse.
    Brewery goes in short_description. Type, ABV, etc. are CaracteristiqueDuFut rows.
    Meme table, zero migration."""

    objects = FutProductManager()

    class Meta:
        proxy = True
        verbose_name = _("Keg product")
        verbose_name_plural = _("Keg products")


class PromotionalCode(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False, unique=True, db_index=True)

    name = models.CharField(max_length=200, verbose_name=_("Coupon name"),
                            help_text=_("Descriptive name for the discount coupon."), unique=True)

    discount_rate = models.DecimalField(max_digits=5, decimal_places=2,
                                        verbose_name=_("Discount rate (%)"),
                                        help_text=_("Discount percentage to apply (0-100)."))

    product = models.ForeignKey(Product, on_delete=models.CASCADE,
                                related_name="promotional_codes",
                                verbose_name=_("Product"),
                                help_text=_("Product to which this discount coupon applies."))

    is_active = models.BooleanField(default=True, verbose_name=_("Active"))

    usage_limit = models.PositiveIntegerField(
        blank=True,
        null=True,
        verbose_name=_("Usage limit"),
        help_text=_("Maximum number of times this code can be used. Leave empty for unlimited usage.")
    )

    date_created = models.DateTimeField(auto_now_add=True, verbose_name=_("Creation date"))

    def nombre_d_utilisations(self):
        """
        Compte les billets vendus avec ce code promo, remboursements déduits.
        / Counts the tickets sold with this promo code, refunds deducted.

        LOCALISATION : BaseBillet/models.py

        Le compte vient des lignes de vente (`LigneArticle.promotional_code`).
        Il n'y a pas de compteur stocké : le compte ne peut pas dériver, et il
        inclut toutes les ventes passées.

        On additionne la quantité (`qty`), pas le nombre de lignes :
        une ligne peut porter plusieurs billets.

        Lignes comptées :
        - les lignes payées (`PAID`) ou confirmées (`VALID`) qui portent le code.
          Un billet rendu gratuit par le code finit aussi en `PAID` ou `VALID` ;
        - les lignes d'avoir (`REFUNDED`, `CREDIT_NOTE`) d'une ligne qui porte le code.
          Leur quantité est négative : elles retirent les billets remboursés.
          Une ligne d'avoir ne recopie pas le code promo : on le lit sur la ligne
          d'origine (`credit_note_for`).

        Lignes ignorées : panier non payé (`CREATED`, `UNPAID`), échec, annulation.

        Appelé par : is_usable(), remaining_uses(), l'admin des codes promo
        (Administration/admin/prices.py).
        """
        lignes_payees_avec_ce_code = Q(
            promotional_code=self,
            status__in=[LigneArticle.PAID, LigneArticle.VALID],
        )
        lignes_d_avoir_de_ce_code = Q(
            credit_note_for__promotional_code=self,
            status__in=[LigneArticle.REFUNDED, LigneArticle.CREDIT_NOTE],
        )
        lignes_a_compter = LigneArticle.objects.filter(
            lignes_payees_avec_ce_code | lignes_d_avoir_de_ce_code
        )

        somme_des_quantites = lignes_a_compter.aggregate(
            total=models.Sum("qty")
        )["total"]

        # Aucune ligne : la somme vaut None.
        # / No line: the sum is None.
        if somme_des_quantites is None:
            return 0
        return int(somme_des_quantites)

    def is_usable(self):
        """
        Dit si le code promo peut encore servir : actif, et limite pas atteinte.
        / Tells if the promo code can still be used: active, limit not reached.
        """
        if not self.is_active:
            return False
        if self.usage_limit is None:
            return True
        return self.nombre_d_utilisations() < self.usage_limit

    def remaining_uses(self):
        """
        Nombre d'utilisations restantes, ou None si le code n'a pas de limite.
        / Remaining uses, or None if the code has no limit.
        """
        if self.usage_limit is None:
            return None
        return max(0, self.usage_limit - self.nombre_d_utilisations())

    def __str__(self):
        return f"{self.name} - {self.discount_rate}% ({self.product.name})"

    class Meta:
        verbose_name = _('Promotional code')
        verbose_name_plural = _('Promotional codes')
        ordering = ('-date_created',)

class Commande(models.Model):
    """
    Commande unifiée : regroupe plusieurs reservations et adhésions dans un achat
    unique (panier multi-events). Sert de pivot sémantique, découplé du moyen de
    paiement (Stripe aujourd'hui, autres moyens plus tard).

    / Unified order: groups several reservations and memberships into a single
    purchase (multi-event cart). Semantic pivot, decoupled from the payment mean
    (Stripe today, other means later).

    Liens (FK inverses) :
      - commande.reservations           → Reservation.commande (FK nullable)
      - commande.memberships_commande   → Membership.commande (FK nullable)
      - commande.bookings   → Booking.commande (FK nullable)
      - commande.paiement_stripe        → Paiement_stripe (OneToOne nullable, reverse=commande_obj)
    """

    uuid = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        unique=True,
        db_index=True,
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="commandes",
        verbose_name=_("Buyer"),
        help_text=_(
            "Utilisateur acheteur (résolu par email au checkout). "
            "/ Buyer user (resolved by email at checkout)."
        ),
    )

    # Informations acheteur, capturées au moment du checkout
    # / Buyer information, captured at checkout time
    email_acheteur = models.EmailField(
        verbose_name=_("Buyer email"),
    )
    first_name = models.CharField(
        max_length=200,
        verbose_name=_("First name"),
    )
    last_name = models.CharField(
        max_length=200,
        verbose_name=_("Last name"),
    )

    # Statuts du cycle de vie d'une commande
    # / Order lifecycle statuses
    DRAFT = "DRAFT"
    PENDING = "PENDING"
    PAID = "PAID"
    CANCELED = "CANCELED"
    EXPIRED = "EXPIRED"
    STATUS_CHOICES = [
        (DRAFT, _("Draft")),
        (PENDING, _("Pending payment")),
        (PAID, _("Paid")),
        (CANCELED, _("Canceled")),
        (EXPIRED, _("Expired")),
    ]
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=DRAFT,
        verbose_name=_("Order status"),
    )

    # Lien optionnel vers le paiement Stripe.
    # Nullable car :
    #   - une commande gratuite (total 0€) n'a pas de paiement
    #   - une commande DRAFT pré-checkout n'a pas encore de paiement
    # / Optional link to the Stripe payment. Nullable because:
    #   - a free order (total 0€) has no payment
    #   - a DRAFT pre-checkout order has no payment yet
    paiement_stripe = models.OneToOneField(
        "Paiement_stripe",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="commande_obj",
        verbose_name=_("Stripe payment"),
    )

    # La vente de la commande (BaseBillet/models_vente.py) : ouverte avec la commande,
    # EN_ATTENTE, par CommandeService.materialiser ; encaissée quand le paiement est
    # confirmé. Ses articles sont toutes les lignes de la commande (un paiement = une
    # vente).
    # / The order's sale: opened PENDING with the order, settled when the payment is
    # confirmed. Its items are all the order's lines.
    vente = models.ForeignKey(
        "BaseBillet.Vente",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="commandes",
        verbose_name=_("Vente"),
    )

    # Code promo appliqué au panier (au plus un par commande en v1).
    # / Promotional code applied to the cart (at most one per order in v1).
    promo_code = models.ForeignKey(
        PromotionalCode,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="commandes",
        verbose_name=_("Promotional code"),
    )

    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Created at"))
    paid_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Paid at"),
    )

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("Order")
        verbose_name_plural = _("Orders")

    def __str__(self):
        return f"Commande {str(self.uuid)[:8]} ({self.status})"

    def uuid_8(self):
        """Raccourci d'affichage. / Display shortcut."""
        return f"{self.uuid}".partition("-")[0]


@receiver(post_save, sender=Product)
def post_save_Product(sender, instance: Product, created, **kwargs):
    if created:
        # poids d'apparition
        if instance.poids == 0:
            instance.poids = len(Product.objects.all()) + 1
        instance.save()

    if instance.categorie_article == Product.FREERES:
        # On est sur un produit a réservation gratuite, on fabrique le price s'il n'existe pas ou s'il n'a pas été archivé
        if not instance.prices.filter(prix=0, archived=False).exists():
            config = Configuration.get_solo()
            activate(config.language)
            Price.objects.create(product=instance, name=_("Free rate"), prix=0, publish=True)


# Les signaux Django sont emis avec la classe EXACTE utilisee au save() :
# un Product sauve via un proxy admin (TicketProduct, MembershipProduct...)
# n'emet PAS le signal connecte a sender=Product. Sans les connexions
# ci-dessous, le tarif gratuit FREERES n'est pas auto-cree via le proxy
# billetterie, et les receivers de signals.py restent muets aussi.
# Garde-fou : tests/pytest/test_signaux_proxys_product.py echoue si un
# nouveau proxy de Product est cree sans etre ajoute a PROXYS_PRODUCT.
# / Django signals are sent with the EXACT class used at save(): a Product
# saved through an admin proxy does NOT emit the signal connected to
# sender=Product. Without the connections below, the FREERES free price is
# not auto-created through the ticket proxy, and the signals.py receivers
# stay silent too.
# Guard: tests/pytest/test_signaux_proxys_product.py fails if a new Product
# proxy is created without being added to PROXYS_PRODUCT.
PROXYS_PRODUCT = (TicketProduct, PassProduct, MembershipProduct, ResourceProduct, POSProduct, FutProduct)
for _proxy_product in PROXYS_PRODUCT:
    post_save.connect(post_save_Product, sender=_proxy_product)


"""
Un autre post save existe dans .signals.py : send_membership_product_to_fedow
Dans fichier signals pour éviter les doubles imports
Il vérifie l'existence du produit Adhésion dans Fedow et le crée si besoin (lieux avec LaBoutik V1 seulement)
Les proxys de Product y sont connectes aussi (voir PROXYS_PRODUCT ci-dessus).
"""


class Price(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True, db_index=True)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="prices", verbose_name=_("Product"))

    short_description = models.CharField(max_length=250, blank=True, null=True)
    long_description = models.TextField(blank=True, null=True)

    name = models.CharField(max_length=50, verbose_name=_("Rate name"))
    prix = models.DecimalField(max_digits=6, decimal_places=2, verbose_name=_("Price"),
                               help_text=_("If the free price is activated, the amount is the minimum accepted rate."))
    order = models.SmallIntegerField(default=100, verbose_name=_("Display order"))

    free_price = models.BooleanField(default=False, verbose_name=_("Open price"),
                                     help_text=_("The amount will be asked on the Stripe checkout page."))

    publish = models.BooleanField(default=True, verbose_name=_("Publish"))

    # Un tarif archivé est un tarif « supprimé » : il reste en base pour l'historique
    # des ventes, mais il n'est plus jamais affiché ni vendu. Voir Price.delete().
    # / An archived price is a "deleted" price: kept for sales history, never shown again.
    archived = models.BooleanField(default=False, verbose_name=_("Archived"))

    TNA, DIX, VINGT, HUITCINQ, DEUXDEUX = 'NA', 'DX', 'VG', 'HC', 'DD'
    TVA_CHOICES = [
        (TNA, _('Non applicable')),
        (DIX, _("10 %")),
        (VINGT, _('20 %')),
        (HUITCINQ, _('8.5 %')),
        (DEUXDEUX, _('2.2 %')),
    ]

    vat = models.CharField(max_length=2,
                           choices=TVA_CHOICES,
                           default=TNA,
                           verbose_name=_("VAT rate"),
                           )

    stock = models.SmallIntegerField(blank=True, null=True,
                                     verbose_name=_("Maximum capacity"),
                                     help_text=_(
                                         "Number of valid memberships possible simultaneously or maximum capacity for this price per event. Leave this field blank if the quantity is unlimited."),
                                     )

    poids_mesure = models.BooleanField(
        default=False,
        verbose_name=_("Sale by weight/volume"),
        help_text=_(
            "If checked, the cashier enters the weight or volume at each sale. "
            "The price is per kg (grams) or per liter (centiliters). "
            "Stock is decremented by the exact quantity entered."
        ),
    )
    contenance = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Contenance"),
        help_text=_(
            "Stock quantity consumed per unit sold (in stock unit). "
            "Use this when selling by unit but decrementing stock by weight/volume. "
            "E.g.: pint=50 (cl), half=25 (cl), portion=150 (g). "
            "Empty = 1 unit. Incompatible with 'Sale by weight/volume' "
            "(where the cashier enters the exact quantity)."
        ),
    )
    # Prix multi-asset : null = EUR, set = unites de l'asset (tokens). FK tenant -> shared.
    # / Multi-asset pricing: null = EUR, set = asset units. Same cross-schema pattern as fedow_reward_asset.
    asset = models.ForeignKey(
        "fedow_core.Asset",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="prices",
        verbose_name=_("Asset"),
        help_text=_(
            "If set, the price is in asset units (tokens). If empty, the price is in euros."
        ),
    )
    # Tarif en monnaie non-fiduciaire (temps, fidélité, crypto, etc.)
    # Si True, le champ `asset` ci-dessus DOIT être renseigné
    # et doit pointer vers un asset non-fiduciaire (TIM, FID).
    # Si False (défaut), le prix est en euros et `asset` est ignoré.
    # / Non-fiduciary price (time, loyalty, crypto, etc.)
    # If True, the `asset` field above MUST be set
    # and must point to a non-fiduciary asset (TIM, FID).
    # If False (default), price is in euros and `asset` is ignored.
    non_fiduciaire = models.BooleanField(
        default=False,
        verbose_name=_("Non-fiduciary price"),
        help_text=_(
            "If checked, the price is in tokens (time, loyalty, etc.) "
            "instead of euros. You must select the asset below."
        ),
    )

    # Un tarif « accompagné » (exemple : moins de 12 ans) s'achète seulement avec au moins
    # un billet d'un tarif non coché, pour le même événement, dans le même achat. Contrôlé
    # au panier et en réservation directe (services_panier.tarif_vendu_seul_dans_l_achat).
    # / An "accompanied" price needs at least one non-accompanied ticket for the same event.
    vendu_seulement_accompagne = models.BooleanField(
        default=False,
        verbose_name=_("Ne peut pas être vendu seul"),
        help_text=_(
            "Ce tarif s'achète seulement avec au moins un billet d'un autre tarif, pour le "
            "même événement, dans le même achat. Exemple : un tarif enfant."
        ),
    )

    # Lu par l'API de l'application Scan (BaseBillet/views_scan.py), qui l'affiche en
    # orange quand le billet est accepté. Lu en direct : un texte modifié après la vente
    # s'affiche aussi pour les billets déjà vendus.
    # / Read live by the Scan app API, shown in orange when the ticket is accepted.
    instruction_au_scan = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name=_("Instruction au scan"),
        help_text=_("Consigne affichée en orange au scan de ce billet. Ex. : « Billet -12 ans »."),
    )

    def out_of_stock(self, event=None, quantite_demandee=1):
        """
        Vrai si le stock du tarif ne peut pas accueillir `quantite_demandee` de plus. Avec la
        valeur par défaut (1), répond à « le tarif est-il épuisé ? » (affichage).
        / True when the price stock cannot take `quantite_demandee` more.

        LOCALISATION : BaseBillet/models.py
        """
        quantite_encore_libre = self.stock_restant(event=event)
        if quantite_encore_libre is None:
            return False
        return quantite_demandee > quantite_encore_libre

    def stock_restant(self, event=None):
        """
        Le nombre de places encore libres dans le stock du tarif (jamais négatif), ou None si
        le stock est illimité. Occupent le stock : ce qui est vendu, et ce qui est en train
        d'être payé depuis moins de DUREE_D_UN_PAIEMENT_EN_COURS.
        - Billet : stock par événement (billets actifs ou scannés + billets en cours de paiement).
        - Pass : stock commun à ses événements, compté en passes.
        - Adhésion : adhésions en cours de validité, engagées mais pas encore payées
          (Membership.STATUTS_EN_COURS : validation manuelle en attente, prélèvement SEPA en
          cours) et en attente de paiement depuis moins de DUREE_D_UN_PAIEMENT_EN_COURS.
        / Free places left in the price stock (never negative), None when unlimited.

        LOCALISATION : BaseBillet/models.py
        """
        if self.stock is None or self.stock < 1:
            return None

        debut_des_paiements_en_cours = timezone.localtime() - DUREE_D_UN_PAIEMENT_EN_COURS

        if self.product.categorie_article == Product.ADHESION:
            adhesions_qui_occupent_le_stock = self.membership.filter(
                Q(deadline__gt=timezone.localtime())
                | Q(status__in=Membership.STATUTS_EN_COURS)
                | Q(status=Membership.WAITING_PAYMENT, date_added__gt=debut_des_paiements_en_cours)
            ).exclude(
                status__in=[Membership.CANCELED, Membership.ADMIN_CANCELED]
            ).distinct().count()
            return max(0, self.stock - adhesions_qui_occupent_le_stock)

        # Pass : un pass vendu fait un billet par événement. On compte donc les
        # identifiants `pass_vendu` différents. `event` ne sert pas.
        # / Pass: count distinct `pass_vendu` ids, not tickets.
        if self.product.est_un_pass:
            passes_vendus = Ticket.objects.filter(
                pricesold__price__pk=self.pk,
                pass_vendu__isnull=False,
                status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
            ).values("pass_vendu").distinct().count()
            passes_en_cours_de_paiement = Ticket.objects.filter(
                pricesold__price__pk=self.pk,
                pass_vendu__isnull=False,
                status__in=[Ticket.CREATED, Ticket.NOT_ACTIV],
                reservation__datetime__gt=debut_des_paiements_en_cours,
            ).values("pass_vendu").distinct().count()
            return max(0, self.stock - passes_vendus - passes_en_cours_de_paiement)

        if self.product.categorie_article in [Product.FREERES, Product.BILLET]:
            billets_vendus = Ticket.objects.filter(
                reservation__event__pk=event.pk,
                pricesold__price__pk=self.pk,
                status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED]
            ).count()
            billets_en_cours_de_paiement = Ticket.objects.filter(
                reservation__event__pk=event.pk,
                pricesold__price__pk=self.pk,
                status__in=[Ticket.CREATED, Ticket.NOT_ACTIV],
                reservation__datetime__gt=debut_des_paiements_en_cours,
            ).count()
            return max(0, self.stock - billets_vendus - billets_en_cours_de_paiement)

        return None

    max_per_user = models.PositiveSmallIntegerField(
        blank=True, null=True,
        verbose_name=_("Maximum per user"),
        help_text=_("Limit the quantity per user. Leave this field blank if the number is unlimited.")
    )

    def max_per_user_reached(self, user, event=None) -> bool:
        # import ipdb; ipdb.set_trace()
        if not self.max_per_user:
            return False  # Aucune limite

        if self.product.categorie_article == self.product.ADHESION:
            # Adhésion : comptent les adhésions encore valides pour CE tarif ET celles
            # déjà engagées mais pas encore payées, qui n'ont pas de deadline
            # (cf. Membership.STATUTS_EN_COURS). Les annulées ne comptent jamais.
            # / Counts still-valid memberships for THIS price AND committed but
            #   unpaid ones, which have no deadline yet. Canceled never count.
            return user.memberships.filter(
                price__pk=self.pk,
            ).filter(
                Q(deadline__gte=timezone.now())
                | Q(status__in=Membership.STATUTS_EN_COURS)
            ).exclude(
                status__in=[Membership.CANCELED, Membership.ADMIN_CANCELED]
            ).count() >= self.max_per_user

        # Billetterie / réservations gratuites: on compte tous les tickets de l'utilisateur (logique existante)
        elif self.product.categorie_article in [self.product.BILLET, self.product.FREERES] and event:
            # Compte direct des tickets liés aux réservations de l'utilisateur
            return Ticket.objects.filter(
                reservation__user_commande__pk=user.pk,
                reservation__event__pk=event.pk,
                pricesold__price__pk=self.pk,
                status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED]
            ).count() >= self.max_per_user

        return False
        pass

    # gauge_max = models.PositiveSmallIntegerField(blank=True, null=True,
    #                                                 verbose_name=_("Maximum all user"),
    #                                                 help_text=_("Limit the maximum number of memberships for all users. Leave blank for unlimited."))

    # Reste vers Product, pas vers le proxy MembershipProduct : pour un M2M, le proxy
    # renommerait la colonne product_id de la table de liaison dans chaque tenant.
    # limit_choices_to fait le filtre (formulaires, autocomplete admin, full_clean).
    # / Stays on Product: a proxy target would rename the M2M column in every tenant.
    # limit_choices_to does the filtering (forms, admin autocomplete, full_clean).
    adhesions_obligatoires = models.ManyToManyField(
        Product,
        limit_choices_to={"categorie_article": Product.ADHESION},
        related_name="adhesions_obligatoires",
        verbose_name=_("Subscriptions required"),
        help_text=_(
            "Tarif réservé aux adhérent·e·s : avoir une seule des adhésions choisies suffit. "
            "Ne marche que pour les produits de type réservation. "
            "Le tarif reste affiché pour tout le monde. Il ne peut être choisi que par une personne connectée "
            "qui a l'une de ces adhésions, ou qui l'a mise dans son panier."
        ),
        blank=True,
    )

    NA, YEAR, MONTH = 'N', 'Y', 'M'
    CAL_MONTH, DAY, HOUR = 'O', 'D', 'H'
    WEEK, CIVIL, SCHOLAR = 'W', 'C', 'S'
    LIFE = 'L'
    SUB_CHOICES = [
        (NA, _('Non applicable')),
        (HOUR, _('1 hour')),
        (DAY, _('1 day')),
        (WEEK, _('1 week')),
        (MONTH, _('1 Month')),
        (CAL_MONTH, _('1st of the month')),
        (YEAR, _("365 days")),
        (CIVIL, _('Calendar year : 1st of January')),
        (SCHOLAR, _('School year: 1st of September')),
        (LIFE, _('valid for life')),
    ]

    subscription_type = models.CharField(max_length=1,
                                         choices=SUB_CHOICES,
                                         default=NA,
                                         verbose_name=_("Subscription duration"),
                                         help_text=_("Valid membership period for each payment")
                                         )

    recurring_payment = models.BooleanField(default=False,
                                            verbose_name=_("Recurring payment"),
                                            help_text=_(
                                                "Monthly payment through Stripe, limited to one product at checkout."),
                                            )
    iteration = models.PositiveSmallIntegerField(blank=True, null=True,
                                                 verbose_name=_("Max number of recurrences"),
                                                 help_text=_(
                                                     "A rate with a monthly period and iterations=2 will last two months with two payments: one on day D and another the following month."))
    commitment = models.BooleanField(default=False,
                                     verbose_name=_("Commitment to the duration of the iteration."),
                                     help_text=_(
                                         "If checked, the user will not be able to cancel the automatic debit from their account. You will always be able to interrupt the automatic debit on the Stripe interface.")
                                     )

    manual_validation = models.BooleanField(default=False,
                                            verbose_name=_("Need manual validation"),
                                            help_text=_(
                                                "If selected, an administrator will have to manually approve the membership before sending the payment link by email. An email will be sent to the administration address."))

    # Fedow reward after successful payment (membership products first)
    fedow_reward_enabled = models.BooleanField(
        default=False,
        verbose_name=_("Top-up user wallet on payment (Fedow)"),
        help_text=_("If enabled, after a successful payment, the user wallet will receive tokens."),
    )

    reward_on_ticket_scanned = models.BooleanField(
        default=False,
        verbose_name=_("Reward user wallet on ticket scanning"),
        help_text=_("If enabled, after scanning a ticket, the user wallet will receive tokens."),
    )

    fedow_reward_asset = models.ForeignKey("fedow_public.AssetFedowPublic", on_delete=models.SET_NULL,
                                           blank=True,
                                           null=True,
                                           verbose_name=_("Fedow Asset"),
                                           help_text=_("Asset to send from the place to the user wallet."),
                                           )

    fedow_reward_amount = models.DecimalField(max_digits=10, decimal_places=2,
                                              blank=True,
                                              null=True,
                                              verbose_name=_("Token amount to send"),
                                              help_text=_("Raw token amount."),
                                              )

    # def range_max(self):
    #     return range(self.max_per_user + 1)

    def __str__(self):
        return f"{self.product.name} {self.name}"

    # def has_stock(self):
    #     if self.stock > 0 :
    #         ticket_count = Ticket.objects.filter(pricesold__price=self).count()
    #     return True

    class Meta:
        # unique_together = ('name', 'product')
        ordering = ('order',)
        verbose_name = _('Rate')
        verbose_name_plural = _('Rates')

    def save(self, *args, **kwargs):
        if self.recurring_payment:
            self.max_per_user = 1

        # Un tarif archivé n'est plus jamais en vente.
        # On le dépublie donc toujours. Même règle que pour un produit archivé.
        # / An archived price is never for sale: always unpublish it.
        if self.archived:
            self.publish = False

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """
        « Supprime » un tarif : en réalité, on l'archive.
        / "Deletes" a price: it is actually archived.

        LOCALISATION : BaseBillet/models.py

        Un tarif déjà vendu ne peut pas être effacé de la base.
        Les ventes passées (PriceSold), les adhésions (Membership) et les commandes
        de caisse sauvegardées pointent vers lui, en PROTECT.
        Si on l'efface, on perd le nom et les réglages du tarif dans l'historique.

        Donc on garde la ligne en base, et on la cache :
        - archived = True : le tarif n'est plus affiché ni proposé nulle part.
        - publish = False : le tarif n'est plus en vente.

        ATTENTION : Price.objects.filter(...).delete() ne passe PAS par cette méthode.
        Django efface alors vraiment les lignes (ou lève ProtectedError si le tarif a été vendu).
        Pour effacer vraiment un seul tarif (tests, nettoyage), utiliser hard_delete().
        / WARNING: queryset.delete() bypasses this method and really deletes rows.

        :return: même forme que Model.delete() : (0, {}) car rien n'est effacé.
        """
        self.archived = True
        self.publish = False
        self.save(update_fields=["archived", "publish"])
        return 0, {}

    def hard_delete(self, *args, **kwargs):
        """
        Efface vraiment le tarif de la base. Réservé aux tests et aux nettoyages.
        Lève ProtectedError si le tarif a déjà été vendu.
        / Really deletes the price. For tests and cleanups only.

        LOCALISATION : BaseBillet/models.py
        """
        return super().delete(*args, **kwargs)


class Event(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True, db_index=True)

    name = models.CharField(max_length=200, verbose_name=_("Event name"))
    slug = models.SlugField(unique=True, db_index=True, blank=True, null=True, max_length=250)

    datetime = models.DateTimeField(verbose_name=_("Event start"))
    end_datetime = models.DateTimeField(blank=True, null=True, verbose_name=_("Event end"),
                                        help_text=_("Second date / time optional"))

    created = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True, verbose_name=_("Créé le"))
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   verbose_name=_("Created by"))

    # Plus grande jauge que la base de donnees peut stocker.
    # jauge_max est un PositiveSmallIntegerField : en PostgreSQL c'est un « smallint »,
    # qui va de 0 a 32767. Au-dela, PostgreSQL refuse l'enregistrement et le
    # visiteur voit une erreur 500. Chaque serializer qui recoit une jauge doit
    # donc refuser une valeur plus grande AVANT d'enregistrer.
    # / Largest gauge the DB can store (PostgreSQL smallint: 0..32767). Every
    # serializer receiving a gauge must reject a bigger value before saving.
    JAUGE_MAXIMALE_POSSIBLE = 32767

    jauge_max = models.PositiveSmallIntegerField(default=50, verbose_name=_("Maximum capacity"))
    show_gauge = models.BooleanField(default=False, verbose_name=_("Show gauge"))

    max_per_user = models.PositiveSmallIntegerField(verbose_name=_(
                                                        "Maximum bookings per user"),
                                                    help_text=_("The same email can be used for multiple tickets."),
                                                    null=True, blank=True)

    postal_address = models.ForeignKey(PostalAddress, on_delete=SET_NULL, blank=True, null=True, verbose_name=_("Adresse postale"))

    short_description = models.CharField(max_length=250, blank=True, null=True, verbose_name=_("Short description"))
    long_description = models.TextField(blank=True, null=True, verbose_name=_("Long description"))
    is_external = models.BooleanField(default=False, verbose_name=_("External event"), help_text=_(
        "The event is handled outside of this platform (ex: Facebook event)."))
    full_url = models.URLField(max_length=500, blank=True, null=True)

    published = models.BooleanField(default=True, verbose_name=_("Publish"))
    is_proposal = models.BooleanField(
        default=False,
        verbose_name=_("Public proposal"),
        help_text=_(
            "Event submitted via the public proposal wizard, "
            "awaiting admin validation."
        ),
    )
    archived = models.BooleanField(default=False, verbose_name=_("Archive"))
    private = models.BooleanField(default=False, verbose_name=_("Non-federable event"),
                                  help_text=_("Will not be displayed on shared calendars."))

    # Champs INTERNES : affichés seulement dans l'admin, jamais publiés.
    # Les serializers d'API et l'export CSV listent leurs champs un par un :
    # ne pas ajouter commentaire_interne ni statut_communication à ces listes.
    # / INTERNAL fields: admin only, never published. API serializers and the
    # CSV export list their fields explicitly: do not add commentaire_interne
    # or statut_communication there.
    commentaire_interne = models.TextField(
        blank=True,
        default="",
        verbose_name=_("Commentaire interne"),
        help_text=_("Notes pour l'équipe. Jamais publiées : visibles seulement dans l'administration."),
    )

    # Le statut de la communication de l'événement sur les réseaux sociaux.
    # Posés par une personne :
    # N : pas besoin de com' (valeur par défaut).
    # A : com' à faire. On attend les images, les textes, etc. Rien ne part.
    # R : à programmer. Les textes sont prêts : à l'enregistrement, Lespass
    #     programme les publications.
    # Posés par Lespass (reseaux_sociaux/programmation.py et publication.py) :
    # P : programmée. Les publications sont créées.
    # F : publiée. La dernière annonce prévue est partie.
    # E : en erreur. Une publication a échoué, ou la reprogrammation après un
    #     changement de date a été refusée. Pour relancer, une personne repasse
    #     l'événement à « À programmer ».
    # Sans le module « Réseaux sociaux », l'admin propose N, A et F (pas R, P, E) :
    # voir EventAdmin.formfield_for_choice_field (Administration/admin_tenant.py).
    # / Communication status on social networks. Set by a person: N, A, R.
    # Set by Lespass: P, F, E. Without the module, the admin offers N, A and F.
    COMMUNICATION_PAS_BESOIN = "N"
    COMMUNICATION_A_FAIRE = "A"
    COMMUNICATION_A_PROGRAMMER = "R"
    COMMUNICATION_PROGRAMMEE = "P"
    COMMUNICATION_FAITE = "F"
    COMMUNICATION_EN_ERREUR = "E"
    CHOIX_DU_STATUT_DE_COMMUNICATION = [
        (COMMUNICATION_PAS_BESOIN, _("Pas besoin de com'")),
        (COMMUNICATION_A_FAIRE, _("Com' à faire")),
        (COMMUNICATION_A_PROGRAMMER, _("À programmer")),
        (COMMUNICATION_PROGRAMMEE, _("Programmée")),
        (COMMUNICATION_FAITE, _("Publiée")),
        (COMMUNICATION_EN_ERREUR, _("En erreur")),
    ]
    statut_communication = models.CharField(
        max_length=1,
        choices=CHOIX_DU_STATUT_DE_COMMUNICATION,
        default=COMMUNICATION_PAS_BESOIN,
        verbose_name=_("Statut de la com'"),
    )

    # Ressource du module réservation occupée par l'événement (ex : la salle de
    # répétition pendant un concert). Ses créneaux qui chevauchent l'événement
    # deviennent complets : voir booking/booking_engine.py, compute_slots().
    # La date de fin est alors obligatoire (EventForm.clean, admin).
    # / Booking resource occupied by the event: overlapping slots become full.
    ressource_bloquee = models.ForeignKey(
        "booking.Resource",
        on_delete=SET_NULL,
        blank=True,
        null=True,
        related_name="evenements_qui_bloquent",
        verbose_name=_("Ressource bloquée"),
        help_text=_(
            "Les créneaux de cette ressource qui chevauchent l'événement ne sont plus réservables. "
            "La date de fin devient obligatoire."
        ),
    )

    # Reste vers Product, pas vers le proxy TicketProduct : pour un M2M, le proxy
    # renommerait la colonne product_id de la table de liaison dans chaque tenant.
    # limit_choices_to fait le filtre (formulaires, autocomplete admin, full_clean).
    # / Stays on Product: a proxy target would rename the M2M column in every tenant.
    products = models.ManyToManyField(
        Product,
        blank=True,
        verbose_name=_("Products"),
        limit_choices_to={"categorie_article__in": [Product.BILLET, Product.FREERES]},
    )

    tag = models.ManyToManyField(Tag, blank=True, related_name="events", verbose_name=_("Tags"))

    # Badges donnés à l'acheteur d'un billet de cet événement (app openbadge).
    # / Badges given to the buyer of a ticket for this event (openbadge app).
    badges_a_donner = models.ManyToManyField(
        "openbadge.Badge",
        blank=True,
        related_name="evenements",
        verbose_name=_("Groupes à rejoindre"),
        help_text=_("La personne entre dans ces groupes quand elle réserve pour cet événement."),
    )

    thematique = models.ForeignKey(
        Tag,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='events_thematique',
        verbose_name=_("Thématique"),
        help_text=_("Valide uniquement pour le thème graphique Faire Festival"),
    )

    options_radio = models.ManyToManyField(OptionGenerale, blank=True, related_name="options_radio",
                                           verbose_name=_("Single choice menu"),
                                           help_text=_(
                                               "Des cases à cocher pendant la reservation. Un seul choix possible.")
                                           )
    options_checkbox = models.ManyToManyField(OptionGenerale, blank=True, related_name="options_checkbox",
                                              verbose_name=_(
                                                  "Des cases à cocher pendant la reservation. Plusieurs choix possibles."), )

    # cashless = models.BooleanField(default=False, verbose_name="Proposer la recharge cashless")
    minimum_cashless_required = models.SmallIntegerField(default=0,
                                                         verbose_name=_(
                                                             "Minimum value of cashless refill"))

    reservation_button_name = models.CharField(max_length=150, blank=True, null=True,
                                               verbose_name=_("Button name for reservation"),
                                               help_text=_("If empty : I want to reserve one or more seats."))

    # Faux par défaut : le panier est proposé sur tous les événements.
    # Vrai : les billets de cet événement se réservent seulement en direct.
    # Le refus est aussi fait côté serveur (PanierSession.add_ticket).
    # / False by default: the cart is offered. True: direct booking only, enforced server-side.
    panier_desactive = models.BooleanField(
        default=False,
        verbose_name=_("Désactiver le panier"),
        help_text=_("Les billets de cet événement ne peuvent pas être ajoutés au panier : réservation directe uniquement."),
    )

    img = StdImageField(upload_to='images/',
                        blank=True, null=True,
                        variations={
                            'fhd': (1920, 1920),
                            'hdr': (1280, 1280),
                            'med': (480, 480),
                            'thumbnail': (150, 90),
                            'crop_hdr': (960, 540, True),
                            'crop': (480, 270, True),
                            'social_card': (1200, 630, True),
                        },
                        delete_orphans=True, verbose_name=_("Main image"),
                        help_text=_(
                            "The main image of the event, displayed in the head of the event page and for social shares. If empty, the address image is displayed.")
                        )

    sticker_img = StdImageField(upload_to='images/',
                                blank=True, null=True,
                                variations={
                                    'fhd': (1920, 1920),
                                    'hdr': (1280, 1280),
                                    'med': (480, 480),
                                    'thumbnail': (150, 90),
                                    'crop_hdr': (960, 540, True),
                                    'crop': (480, 270, True),
                                },
                                delete_orphans=True, verbose_name=_("Sticker image"),
                                help_text=_(
                                    "The small image displayed in the events list. If None, img will be displayed. 4x3 ratio.")
                                )

    show_time = models.BooleanField(default=True, verbose_name=_("Afficher l'heure de l'évènement"))

    # Lu par la page de l'événement (EventMVT.retrieve). Le bouton n'apparaît que si un
    # planning bénévole actif a un besoin à venir le même jour (booking/benevolat.py).
    # / Read by the event page. The button shows only if an active volunteer planning
    # has an upcoming need on the same day.
    afficher_invitation_benevolat = models.BooleanField(
        default=True,
        verbose_name=_("Afficher une invitation au planning bénévole"),
        help_text=_(
            "Si un planning bénévole a des créneaux le jour de l'évènement, la page de "
            "l'évènement affiche le bouton « Je veux être bénévole sur cet évènement »."
        ),
    )

    def image_de_l_evenement_ou_de_sa_galerie(self):
        """
        Renvoie l'image principale de l'événement.
        Sans image principale, renvoie la première image de sa galerie (Event.carrousel).
        Sans image dans la galerie, renvoie None.
        / Returns the event's main image, else the first gallery image, else None.

        LOCALISATION : BaseBillet/models.py

        Cette méthode ne regarde ni le lieu ni la configuration : c'est le rôle de
        get_img() et de get_social_card(), qui l'appellent en premier.
        Elle sert aussi directement aux endroits qui n'affichent une image que si
        l'événement a la sienne (e-mail de réservation, bloc LISTE du skin classic).

        La « première » image est celle de plus petit poids (`order`), comme dans les
        publications Mastodon et Instagram (reseaux_sociaux/publication.py).
        Le champ Carrousel.img a les mêmes variations qu'Event.img (social_card, crop…) :
        l'image renvoyée s'utilise donc comme Event.img.

        :return: StdImageFieldFile ou None
        """
        if self.img:
            return self.img

        premiere_image_de_la_galerie = self.carrousel.order_by("order", "pk").first()
        if premiere_image_de_la_galerie:
            return premiere_image_de_la_galerie.img

        return None

    def get_social_card(self):
        # Cache key based on instance ID and method name
        cache_key = f'event_get_social_card_{self.pk}'
        cached_result = cache.get(cache_key)
        if cached_result is not None:
            return cached_result

        # Repli : image de l'événement, sinon 1re image de sa galerie, sinon image du
        # lieu, sinon image de la configuration. Même ordre que get_img().
        # / Fallback: event image, else first gallery image, else venue, else config.
        result = None
        image_de_l_evenement = self.image_de_l_evenement_ou_de_sa_galerie()
        if image_de_l_evenement:
            result = image_de_l_evenement.social_card.url
        elif self.postal_address:
            if self.postal_address.img:
                result = self.postal_address.img.social_card.url
        if not result:
            config = Configuration.get_solo()
            if config.img:
                result = config.img.social_card.url

        if result:
            # Cache the result for 1 hour (3600 seconds)
            cache.set(cache_key, result, 3600)
        return result

    def get_img(self):
        # Cache key based on instance ID and method name
        cache_key = f'event_get_img_{self.pk}'
        cached_result = cache.get(cache_key)

        if cached_result is not None:
            return cached_result

        # Chaine de repli : l'image de l'evenement, sinon la PREMIERE IMAGE DE SA GALERIE
        # (image_de_l_evenement_ou_de_sa_galerie), sinon celle du LIEU, sinon celle de la
        # CONFIGURATION du tenant. Un evenement finit donc toujours par avoir une image,
        # tant que le tenant en a une.
        #
        # ATTENTION au piege corrige ici : ecrire `elif self.postal_address:` avec un `if`
        # imbrique rend le `else` (l'image de configuration) INATTEIGNABLE des que
        # l'evenement a une adresse SANS image. Or Event.save() assigne d'office l'adresse
        # de la configuration quand elle est vide — l'evenement en a donc presque toujours
        # une, et le troisieme niveau ne servait JAMAIS.
        # Il faut tester `postal_address ET son image` d'un seul tenant pour que le repli
        # continue jusqu'a la configuration.
        #
        # / Fallback: event image, else first GALLERY image, else VENUE image, else CONFIG.
        # Beware: `elif self.postal_address:` with a nested `if` makes the config branch
        # UNREACHABLE as soon as the event has an address without an image — and save()
        # always assigns one. Test address AND its image together.
        result = None
        image_de_l_evenement = self.image_de_l_evenement_ou_de_sa_galerie()
        if image_de_l_evenement:
            result = image_de_l_evenement
        elif self.postal_address and self.postal_address.img:
            result = self.postal_address.img
        else:
            config = Configuration.get_solo()
            if config.img:
                result = config.img

        # Cache the result for 1 hour (3600 seconds)
        cache.set(cache_key, result, 3600)
        return result

    def get_sticker_img(self):
        # Cache key based on instance ID and method name
        cache_key = f'event_get_sticker_img_{self.pk}'
        cached_result = cache.get(cache_key)

        if cached_result is not None:
            return cached_result

        # Algo pour récupérer l'image à afficher.
        if self.sticker_img:
            result = self.sticker_img
        elif self.postal_address and self.postal_address.sticker_img:
            result = self.postal_address.sticker_img
        else:
            config = Configuration.get_solo()
            if config.logo:
                result = config.logo
            else:
                # Au cas ou aucune image précédente, on prend les img classiques
                result = self.get_img()

        # Cache the result for 1 hour (3600 seconds)
        cache.set(cache_key, result, 3600)
        return result

    carrousel = models.ManyToManyField(Carrousel, blank=True, verbose_name=_("Carousel slides"),
                                       related_name='events',
                                       help_text=_("Images that will be displayed in the program section."))

    CONCERT = "LIV"
    FESTIVAL = "FES"
    REUNION = "REU"
    CONFERENCE = "CON"
    RESTAURATION = "RES"
    CHANTIER = "CHT"
    ACTION = "ACT"
    TYPE_CHOICES = [
        (CONCERT, _('Concert')),
        (FESTIVAL, _('Festival')),
        (REUNION, _('Meeting')),
        (CONFERENCE, _('Conference')),
        (RESTAURATION, _('Catering')),
        (CHANTIER, _('Workcamp')),
        (ACTION, _('Volunteering')),
    ]

    categorie = models.CharField(max_length=3, choices=TYPE_CHOICES, default=CONCERT,
                                 verbose_name=_("Event category"))

    # La relation parent / enfant
    parent = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        related_name='children',
        on_delete=models.CASCADE
    )

    refund_deadline = models.PositiveSmallIntegerField(default=7, verbose_name=_("Refund deadline (days)"),
                                                       help_text=_(
                                                           "Number of days before the event to obtain a refund."))

    # Lu avant tout remboursement par Reservation.cancel_and_refund_resa et
    # cancel_and_refund_ticket. L'administration n'est jamais bloquée.
    # / Read before any refund by the cancellation methods. The admin is never blocked.
    annulation_par_le_client_desactivee = models.BooleanField(
        default=False,
        verbose_name=_("Refuser l'annulation par le client"),
        help_text=_(
            "Le client ne peut pas annuler depuis son compte, et il en est informé avant l'achat. "
            "L'annulation reste possible depuis l'administration. "
            "S'applique aussi aux réservations déjà faites."
        ),
    )

    # Affichée dans le formulaire de réservation, le panier et le mail de confirmation.
    # / Shown in the booking form, the cart and the confirmation email.
    MENTION_ANNULATION_REFUSEE = _(
        "Billet daté, non échangeable et non remboursable "
        "(sauf annulation ou report de l'événement par l'organisateur)."
    )

    easy_reservation = models.BooleanField(default=False, verbose_name=_("Quick booking"),
                                           help_text=_("One-click booking for logged-in user."))

    custom_confirmation_message = models.TextField(blank=True, null=True,
                                                   verbose_name=_(
                                                       "Personalized text in the booking confirmation e-mail."),
                                                   help_text=_(
                                                       "Not required: You can add additional information to be sent by e-mail."))

    booking = models.BooleanField(default=False, verbose_name=_("Restaurant mode / scheduler"),
                                  help_text=_(
                                      "The event will be visible at the top of the home page, allowing the user to book a specific date."))

    """ Pour signer les tickets """
    rsa_key = models.OneToOneField(RsaKey, on_delete=models.SET_NULL, null=True, related_name='event')

    def get_private_key(self):
        if not self.rsa_key:
            self.rsa_key = RsaKey.generate()
            self.save()

        private_key = serialization.load_pem_private_key(
            self.rsa_key.private_pem.encode('utf-8'),
            password=settings.SECRET_KEY.encode('utf-8'),
        )
        return private_key

    def get_public_pem(self):
        if not self.rsa_key:
            self.rsa_key = RsaKey.generate()
            self.save()
        return self.rsa_key.public_pem

    def get_public_key(self):
        # Charger la clé publique au format PEM
        public_key = serialization.load_pem_public_key(
            self.get_public_pem().encode('utf-8'),
            backend=default_backend()
        )
        return public_key

    """ END Pour signer les tickets """

    def reservation_solo(self):
        if self.max_per_user == 1:
            if self.products.all().count() == 1:
                if self.products.first().prices.filter(archived=False).count() == 1:
                    return True
        return False

    def url(self):
        return f"https://{connection.tenant.get_primary_domain().domain}/event/{self.slug}/"

    # noinspection PyUnresolvedReferences
    def img_variations(self):
        if self.img:
            return {
                'fhd': self.img.fhd.url,
                'hdr': self.img.hdr.url,
                'med': self.img.med.url,
                'thumbnail': self.img.thumbnail.url,
                'crop_hdr': self.img.crop_hdr.url,
                'crop': self.img.crop.url,
            }
        elif self.artists.all().count() > 0:
            artist_on_event: Artist_on_event = self.artists.all()[0]
            tenant: Client = artist_on_event.artist
            with tenant_context(tenant):
                img = Configuration.get_solo().img

            return {
                'fhd': img.fhd.url,
                'hdr': img.hdr.url,
                'med': img.med.url,
                'thumbnail': img.thumbnail.url,
                'crop_hdr': img.crop_hdr.url,
                'crop': img.crop.url,
            }
        else:
            return {}

    def valid_tickets_count(self):
        """
        Renvoie la quantité de tous les ticket valide d'un évènement.
        Compte les billets achetés/réservés.
        """
        return Ticket.objects.filter(reservation__event__pk=self.pk,
                                     status__in=[Ticket.SCANNED, Ticket.NOT_SCANNED]) \
            .distinct().count()

    def under_purchase(self):
        # Compte les billets en cours de paiement (depuis moins de DUREE_D_UN_PAIEMENT_EN_COURS)
        # / Counts tickets being paid (for less than DUREE_D_UN_PAIEMENT_EN_COURS)
        return Ticket.objects.filter(reservation__event__pk=self.pk,
                                     status__in=[Ticket.CREATED, Ticket.NOT_ACTIV],
                                     reservation__datetime__gt=timezone.localtime() - DUREE_D_UN_PAIEMENT_EN_COURS
                                     ).distinct().count()

    def complet(self):
        """
        Un booléen pour savoir si l'évènement est complet ou pas.
        Compte aussi les billets en cours de paiement (voir under_purchase).
        """

        valid_tickets_count = self.valid_tickets_count()
        under_purchase = self.under_purchase()

        if valid_tickets_count + under_purchase >= self.jauge_max:
            return True
        else:
            return False

    def places_restantes(self):
        """
        Nombre de places encore réservables, affiché dans le talon de la page
        événement (partials/reservation_declencheur.html).
        Même calcul que complet() : les billets en cours de paiement sont déjà
        retirés, sinon le chiffre surestime pendant un rush. Jamais négatif.
        / Seats still bookable. Same count as complet(): tickets being paid are
        already taken out. Never negative.
        """
        places_prises = self.valid_tickets_count() + self.under_purchase()
        places_restantes = self.jauge_max - places_prises
        if places_restantes < 0:
            return 0
        return places_restantes

    def jauge_presque_pleine(self):
        """
        Vrai quand il reste 15 % de la jauge ou moins : le talon ajoute alors
        une pastille d'alerte (zanana) devant « Places restantes ».
        / True when 15% of the capacity or less is left.
        """
        if not self.jauge_max:
            return False
        part_restante = self.places_restantes() / self.jauge_max
        return part_restante <= 0.15

    def a_des_codes_promo(self):
        """
        Vrai si au moins un produit de l'événement a un code promo. Le formulaire de
        réservation n'affiche alors qu'UN champ « Code promo » : le serveur lit un seul code
        par envoi et l'applique au produit auquel il est lié.
        / True if at least one product of the event has a promo code (one field in the form).
        """
        return PromotionalCode.objects.filter(product__in=self.products.all()).exists()

    def delai_d_annulation_depasse(self):
        """
        Vrai si le délai de remboursement (`refund_deadline`, en jours avant le début)
        est dépassé : le client ne peut plus annuler lui-même, seul l'admin le peut.
        / True when the refund deadline is over: only the admin can cancel.

        LOCALISATION : BaseBillet/models.py
        """
        fin_du_delai = self.datetime - timedelta(days=self.refund_deadline)
        return timezone.localtime() >= fin_du_delai

    def est_termine(self):
        """
        Vrai si l'événement est fini. Sans date de fin, il est considéré fini 24 heures après
        son début (l'agenda l'affiche jusqu'au lendemain). Un événement commencé mais pas
        terminé (2e jour d'un festival) n'est pas fini.
        Règle de date de la vente, pour tous les parcours (front, panier, API v2, caisse).
        / True when the event is over. Without an end date, it ends 24 hours after its start.
        """
        fin_de_l_evenement = self.end_datetime
        if not fin_de_l_evenement:
            fin_de_l_evenement = self.datetime + timedelta(hours=24)
        return fin_de_l_evenement < timezone.now()

    def n_est_plus_en_vente(self):
        """
        Vrai si on ne peut plus prendre de billet depuis le front ou le panier : événement
        archivé ou terminé. Un événement non publié reste réservable par lien direct (le champ
        prévu pour cacher un événement est `private`).
        / True when no ticket can be taken from the front or the cart: archived or ended.
        An unpublished event stays bookable through a direct link.
        """
        return self.archived or self.est_termine()

    def max_per_user_reached_on_this_event(self, user):
        if not self.max_per_user:
            return False  # Aucune limite

        return Ticket.objects.filter(
            reservation__user_commande=user,
            reservation__event__pk=self.pk,
            status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED]
        ).count() >= self.max_per_user

    def next_datetime(self):
        # Création de la liste des prochaines récurences
        if self.recurrent.all().count() > 0:
            jours_recurence = [day.day for day in self.recurrent.all().order_by('day')]
            dates = [datetime.combine((timezone.localdate() + relativedelta(weekday=day)),
                                      self.datetime.time(), self.datetime.tzinfo)
                     for day in jours_recurence]
            dates.sort()
            return dates

        return [self.datetime, ]

    def published_prices(self) -> QuerySet:
        return Price.objects.filter(product__in=self.products.all(), publish=True)

    @property
    def pricesold_for_sections(self):
        from django.db.models import Case, F, Count, Sum, Value, When, Window
        from django.db.models import DecimalField
        # Tickets-based rows: one row per price (using Ticket queryset with window aggregates)
        # Les billets offerts (payment_method="NA") comptent pour 0€
        valid_statuses = [Ticket.NOT_SCANNED, Ticket.SCANNED]
        return (
            Ticket.objects
            .filter(reservation__event=self, status__in=valid_statuses)
            .select_related('pricesold__price')
            .annotate(
                section_price_uuid=F('pricesold__price__uuid'),
                section_price_name=F('pricesold__price__name'),
                section_qty_reserved=Window(
                    expression=Count('pk'),
                    partition_by=[F('pricesold__price_id')],
                ),
                _ticket_prix=Case(
                    When(payment_method="NA", then=Value(0)),
                    default=F('pricesold__prix'),
                    output_field=DecimalField(),
                ),
                section_euros_total=Window(
                    expression=Sum('_ticket_prix'),
                    partition_by=[F('pricesold__price_id')],
                ),
            )
            .order_by('pricesold__price_id')
            .distinct('pricesold__price_id')
        )

    @property
    def children_pricesold_for_sections(self):
        from django.db.models import F, Count, Window
        # Render only when there are children; otherwise return empty queryset.
        #
        # On lit d'abord l'annotation « section_children_count », posee par
        # EventAdmin.get_queryset(). Sans elle, ce exists() partait UNE FOIS PAR
        # LIGNE de la changelist — et il repartait ici meme apres l'optimisation
        # de ChildActionsSummaryTable.render(), qui ne couvrait que le cas « pas
        # d'enfant ». La N+1 n'etait donc corrigee qu'a moitie.
        # / Read the annotation first; without it this exists() ran once per row,
        #   even after the section-level fix, which only covered the childless case.
        nombre_d_enfants = getattr(self, "section_children_count", None)
        if nombre_d_enfants is not None:
            if not nombre_d_enfants:
                return Ticket.objects.none()
        else:
            # Hors changelist annotee (fiche, appel direct) : ancien comportement.
            # / Outside the annotated changelist: previous behaviour.
            try:
                if not self.children.exists():
                    return Ticket.objects.none()
            except Exception:
                return Ticket.objects.none()

        valid_statuses = [Ticket.NOT_SCANNED, Ticket.SCANNED]
        return (
            Ticket.objects
            .filter(reservation__event__parent=self, status__in=valid_statuses)
            .select_related('pricesold__price')
            .annotate(
                section_price_uuid=F('pricesold__price__uuid'),
                section_price_name=F('pricesold__price__name'),
                section_qty_reserved=Window(
                    expression=Count('pk'),
                    partition_by=[F('pricesold__price_id')],
                ),
            )
            .order_by('pricesold__price_id')
            .distinct('pricesold__price_id')
        )

    def clean(self):
        """
        Verifie que la fin de l'evenement n'est pas avant son debut.
        / Checks that the event end is not before its start.

        LOCALISATION : BaseBillet/models.py

        Appelee automatiquement par les ModelForm (admin Unfold : EventForm).
        Les serializers DRF ne l'appellent PAS. L'API v2 a donc sa propre
        verification, avec le meme message :
        - api_v2/serializers.py : EventCreateSerializer.validate
        Une fin egale au debut est acceptee.
        """
        super().clean()

        # La fin est facultative : sans fin, rien a verifier.
        # / End is optional: nothing to check without it.
        le_debut_est_renseigne = self.datetime is not None
        la_fin_est_renseignee = self.end_datetime is not None
        if not le_debut_est_renseigne or not la_fin_est_renseignee:
            return

        la_fin_est_avant_le_debut = self.end_datetime < self.datetime
        if la_fin_est_avant_le_debut:
            raise ValidationError({
                "end_datetime": _("La fin de l'évènement doit être après son début."),
            })

    def full_clean(self, exclude=None, validate_unique=True, validate_constraints=True):
        """
        Valide l'evenement. Deplace l'erreur de date de fin en erreur generale
        quand le champ de fin n'est pas dans le formulaire.
        / Validates the event. Moves the end date error to a non-field error
        when the end field is not in the form.

        LOCALISATION : BaseBillet/models.py

        INDISPENSABLE : un ModelForm leve ValueError (« has no field named
        'end_datetime' ») si clean() rattache une erreur a un champ absent du
        formulaire. C'est le cas de la liste admin des evenements : la case
        « publie » est modifiable (list_editable), et son formulaire ne contient
        que `published`. Un evenement deja en base avec une fin avant le debut
        ferait planter la page en 500 au lieu d'afficher l'erreur.
        Les champs absents du formulaire sont ceux de `exclude`.
        """
        try:
            super().full_clean(
                exclude=exclude,
                validate_unique=validate_unique,
                validate_constraints=validate_constraints,
            )
        except ValidationError as erreurs_du_modele:
            le_champ_de_fin_est_hors_du_formulaire = (
                exclude is not None and "end_datetime" in exclude
            )
            il_y_a_une_erreur_sur_la_fin = "end_datetime" in erreurs_du_modele.error_dict
            if not le_champ_de_fin_est_hors_du_formulaire or not il_y_a_une_erreur_sur_la_fin:
                raise

            # L'erreur de fin devient une erreur generale, affichee sur la ligne.
            # / The end error becomes a non-field error, shown on the row.
            erreurs_par_champ = dict(erreurs_du_modele.error_dict)
            erreurs_sur_la_fin = erreurs_par_champ.pop("end_datetime")
            erreurs_generales = erreurs_par_champ.get(NON_FIELD_ERRORS, [])
            erreurs_par_champ[NON_FIELD_ERRORS] = erreurs_generales + erreurs_sur_la_fin
            raise ValidationError(erreurs_par_champ)

    def save(self, *args, **kwargs):
        """
        Transforme le titre de l'evenemennt en slug, pour en faire une url lisible
        """
        config = Configuration.get_solo()
        timezone = config.get_tzinfo()
        if not self.uuid:
            self.uuid = uuid.uuid4()
        self.slug = slugify(
            f"{self.name} {self.datetime.astimezone(timezone).strftime('%y%m%d-%H%M')} {self.pk.hex[:8]}")

        # Génère l'url de l'évènement si il n'est pas externe.
        # Nécéssaire pour le prefetch multi tenant
        if not self.is_external:
            self.full_url = f"https://{connection.tenant.get_primary_domain().domain}/event/{self.slug}/"

        if not self.postal_address:
            if config.postal_address:
                self.postal_address = config.postal_address

        # Si parent, on force la catégorie ACTION
        if self.parent:
            self.categorie = Event.ACTION
            self.easy_reservation = True

        super().save(*args, **kwargs)

        # Clear the cache for get_img and get_sticker_img methods
        vider_le_cache_des_images_des_evenements([self.pk])

        # Invalide TOUTES les variantes du cache de la liste des évènements de ce tenant :
        # la page principale ET chaque page filtrée par date.
        # On réécrit un jeton de version aléatoire : les clés construites avec l'ancien jeton
        # ne sont plus lues et expirent seules (TTL). Pas de cache.incr (piège memcached).
        # Voir EventMVT.federated_events_filter pour la construction des clés.
        # / Invalidate ALL event-list cache variants (main page + every per-date page) by
        # / rewriting a random version token. Old keys are abandoned and expire via TTL.
        cache.set(f'event_list_version_{connection.tenant.uuid}', uuid4().hex, None)

    # def get_absolute_url(self):
    #     return reverse("event-detail", args=[self.slug])

    def __str__(self):
        return f"{self.datetime.strftime('%d/%m')} {self.name}"

    class Meta:
        unique_together = ('name', 'datetime')
        ordering = ('datetime',)
        verbose_name = _('Event')
        verbose_name_plural = _('Events')


def vider_le_cache_des_images_des_evenements(uuids_des_evenements):
    """
    Efface le cache des images de ces événements (get_img, get_sticker_img,
    get_social_card). Le prochain appel recalcule l'image.
    / Clears the image cache of these events; the next call recomputes it.

    LOCALISATION : BaseBillet/models.py

    Appelée par Event.save() et par les signaux de la galerie juste en dessous.
    / Called by Event.save() and by the gallery signals below.

    :param uuids_des_evenements: liste des clés primaires (uuid) des événements
    """
    for uuid_de_l_evenement in uuids_des_evenements:
        cache.delete(f'event_get_img_{uuid_de_l_evenement}')
        cache.delete(f'event_get_sticker_img_{uuid_de_l_evenement}')
        cache.delete(f'event_get_social_card_{uuid_de_l_evenement}')


@receiver(m2m_changed, sender=Event.carrousel.through)
def vider_le_cache_quand_la_galerie_d_un_evenement_change(sender, instance, action, reverse, pk_set, **kwargs):
    """
    Une image est ajoutée ou retirée de la galerie d'un événement.
    Sans image principale, la première image de la galerie sert d'image de
    l'événement (Event.image_de_l_evenement_ou_de_sa_galerie). Le cache est donc vidé.
    / A gallery image is added or removed: clear the event image cache.

    LOCALISATION : BaseBillet/models.py

    reverse=False : la modification part de l'événement (event.carrousel.add(...)),
    `instance` est l'événement.
    reverse=True (la modification part de l'image) n'est pas traité : aucun code ne
    modifie la galerie depuis l'image (CarrouselAdmin n'affiche pas `events`).
    / reverse=False: instance is the event. reverse=True is not handled: nothing
    edits the gallery from the image side.

    La liste de l'agenda est aussi en cache, avec l'image de chaque événement :
    on réécrit son jeton de version, comme Event.save().
    / The agenda list is cached with each event image: rewrite its version token.
    """
    if action not in ("post_add", "post_remove", "post_clear") or reverse:
        return

    vider_le_cache_des_images_des_evenements([instance.pk])
    cache.set(f'event_list_version_{connection.tenant.uuid}', uuid4().hex, None)


@receiver(post_save, sender=Carrousel)
@receiver(pre_delete, sender=Carrousel)
def vider_le_cache_quand_une_image_de_galerie_change(sender, instance, **kwargs):
    """
    Une image de galerie est modifiée ou supprimée.
    Les événements qui l'affichent comme image principale doivent la recalculer.
    / A gallery image is changed or deleted: clear the cache of its events.

    LOCALISATION : BaseBillet/models.py

    pre_delete et non post_delete : après la suppression, le lien vers les
    événements n'existe plus, et on ne saurait plus quels caches vider.
    / pre_delete, not post_delete: after deletion the link to the events is gone.

    La liste de l'agenda est aussi en cache, avec l'image de chaque événement :
    on réécrit son jeton de version, comme Event.save().
    / The agenda list is cached with each event image: rewrite its version token.
    """
    uuids_des_evenements_de_cette_image = list(instance.events.values_list("pk", flat=True))
    if not uuids_des_evenements_de_cette_image:
        return
    vider_le_cache_des_images_des_evenements(uuids_des_evenements_de_cette_image)
    cache.set(f'event_list_version_{connection.tenant.uuid}', uuid4().hex, None)


class EvenementDuPass(models.Model):
    """
    Un événement couvert par un pass, avec sa part du prix du pass.
    À l'achat, l'événement reçoit son billet et sa ligne de vente à ce prix.
    / An event covered by a pass, with its share of the pass price.

    LOCALISATION : BaseBillet/models.py
    """
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False)

    produit = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="evenements_du_pass",
        verbose_name=_("Pass"),
    )

    # PROTECT : supprimer l'événement changerait le prix du pass sans prévenir.
    # / PROTECT: deleting the event would silently change the pass price.
    evenement = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="lignes_de_pass",
        verbose_name=_("Événement"),
    )

    prix = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        verbose_name=_("Prix dans le pass"),
        help_text=_("La part du prix du pass qui revient à cet événement."),
    )

    def __str__(self):
        return f"{self.produit.name} - {self.evenement}"

    class Meta:
        unique_together = ('produit', 'evenement')
        verbose_name = _("Événement du pass")
        verbose_name_plural = _("Événements du pass")


"""
@receiver(post_save, sender=Event)
def add_to_public_event_directory(sender, instance: Event, created, **kwargs):
    '''
    Vérifie que le priceSold est créé pour chaque price de chaque product présent dans l'évènement
    L'objet PriceSold est nécéssaire pour la création d'un ticket.
    '''
    for product in instance.products.all():
        # On va chercher le stripe id du product
        productsold, created = ProductSold.objects.get_or_create(
            event=instance,
            product=product
        )

        if created:
            productsold.get_id_product_stripe()
        logger.info(
            f"productsold {productsold.nickname()} created : {created}")

        for price in product.prices.all():
            # On va chercher le stripe id du price

            pricesold, created = PriceSold.objects.get_or_create(
                productsold=productsold,
                prix=price.prix,
                price=price,
            )

            if created:
                pricesold.get_id_price_stripe()
            logger.info(f"pricesold {pricesold.price.name} created : {created} - {pricesold.get_id_price_stripe()}")
"""


class Artist_on_event(models.Model):
    artist = models.ForeignKey(Client, on_delete=models.PROTECT)
    datetime = models.DateTimeField()
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="artists")

    def configuration(self):
        with tenant_context(self.artist):
            return Configuration.get_solo()


#
# @receiver(post_save, sender=Artist_on_event)
# def event_productsold_create(sender, instance: Artist_on_event, created, **kwargs):
#     place = connection.tenant
#     artist = instance.artist
#     with schema_context('public'):
#         event_directory, created = EventDirectory.objects.get_or_create(
#             datetime=instance.datetime,
#             event_uuid=instance.event.uuid,
#             place=place,
#             artist=artist,
#         )


class ProductSold(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid4)

    id_product_stripe = models.CharField(max_length=30, null=True, blank=True)
    event = models.ForeignKey(Event, on_delete=models.PROTECT, null=True, blank=True)

    product = models.ForeignKey(Product, on_delete=models.PROTECT)

    categorie_article = models.CharField(max_length=3, choices=Product.CATEGORIE_ARTICLE_CHOICES, default=Product.NONE,
                                         verbose_name=_("Product type"))

    def __str__(self):
        return self.product.name

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):
        if self.categorie_article == Product.NONE and self.product:
            self.categorie_article = self.product.categorie_article
        super().save(force_insert, force_update, using, update_fields)

    def img(self):
        if self.product.img:
            return self.product.img
        elif self.event:
            # Image de l'événement, sinon 1re image de sa galerie.
            # / Event image, else first gallery image.
            image_de_l_evenement = self.event.image_de_l_evenement_ou_de_sa_galerie()
            if image_de_l_evenement:
                return image_de_l_evenement

        return Configuration.get_solo().img

    def nickname(self):
        if self.product.categorie_article == Product.BILLET:
            return f"{self.event.name} {self.event.datetime.strftime('%D')} - {self.product.name}"
        else:
            return f"{self.product.name}"

    def get_id_product_stripe(self,
                              force=False,
                              stripe_key=None,
                              ):

        if self.id_product_stripe and not force:
            return self.id_product_stripe

        stripe_key = RootConfiguration.get_solo().get_stripe_api()
        stripe.api_key = stripe_key

        client = connection.tenant
        # On est en mode test :
        domain_url = "lespass.tibillet.localhost" if type(client) == FakeTenant else client.get_primary_domain()

        # noinspection PyUnresolvedReferences
        images = []
        if self.img():
            try:
                images = [f"https://{domain_url}{self.img().med.url}", ]
            except Exception:
                images = []

        product = stripe.Product.create(
            name=f"{self.nickname()}",
            stripe_account=Configuration.get_solo().get_stripe_connect_account(),
            images=images
        )

        logger.info(f"product {product.name} created : {product.id}")
        self.id_product_stripe = product.id

        # On répertorie tout les produit pour savoir lequel incrémenter en cas de stripe webhook
        # Non utile en test
        # if type(connection.tenant) != FakeTenant:
        #     with schema_context('public'):
        #         product_directory, created = ProductDirectory.objects.get_or_create(
        #             place=client,
        #             product_sold_stripe_id=product.id,
        #         )

        self.save()
        return self.id_product_stripe

    def reset_id_stripe(self):
        self.id_product_stripe = None
        self.pricesold_set.all().update(id_price_stripe=None)
        self.save()


# Montant maximum d'un prix vendu, en euros.
# La colonne PriceSold.prix a 6 chiffres, dont 2 après la virgule : 9 999,99 euros au plus.
# Au-delà, PostgreSQL refuse l'écriture (« numeric field overflow ») et la requête plante.
# Tout montant choisi librement (prix libre, API) est comparé à cette borne AVANT l'écriture.
# Si une migration élargit PriceSold.prix, cette borne doit monter en même temps.
# Les gabarits écrivent la même valeur en dur dans leur attribut max.
# / Maximum sold price, in euros. PriceSold.prix is numeric(6, 2): anything above overflows.
PRIX_VENDU_MAXIMUM = Decimal("9999.99")


class PriceSold(models.Model):
    '''
    Un objet article vendu. Ne change pas si l'article original change.
    Différente de LigneArticle qui est la ligne comptable
    '''
    uuid = models.UUIDField(primary_key=True, default=uuid4)

    id_price_stripe = models.CharField(max_length=30, null=True, blank=True)

    productsold = models.ForeignKey(ProductSold, on_delete=models.PROTECT, verbose_name=_("Product"))
    price = models.ForeignKey(Price, on_delete=models.PROTECT)

    # TODO: A virer, inutile ici, c'est ligne article qui comptabilise les qty
    qty_solded = models.SmallIntegerField(default=0)

    prix = models.DecimalField(max_digits=6, decimal_places=2)
    gift = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)

    def __str__(self):
        if self.productsold.event:
            str_name = f"{self.productsold.event.datetime.strftime('%d/%m')} - {self.productsold.event.name} - {self.price.name}"
        else:
            str_name = self.price.name

        if not self.price.free_price:
            str_name += f" - {self.price.prix}€"
        return str_name

    def get_id_price_stripe(self, force=False):
        logger.info("get_id_price_stripe")
        if self.id_price_stripe and not force:
            return self.id_price_stripe

        config = Configuration.get_solo()
        currency_code = config.currency_code.lower()
        stripe_account = Configuration.get_solo().get_stripe_connect_account()

        stripe_key = RootConfiguration.get_solo().get_stripe_api()
        stripe.api_key = stripe_key

        try:
            product_stripe = self.productsold.get_id_product_stripe()
            stripe.Product.retrieve(product_stripe)
        except InvalidRequestError:
            product_stripe = self.productsold.get_id_product_stripe(force=True)

        data_stripe = {
            "unit_amount": f"{int(Decimal(self.prix) * 100)}",
            "currency": currency_code,
            "product": product_stripe,
            "stripe_account": stripe_account,
            "nickname": f"{self.price.name}",
        }

        if self.price.recurring_payment:
            data_stripe["recurring"] = {
                "interval_count": 1
            }
            if self.price.subscription_type == Price.DAY:
                data_stripe["recurring"]["interval"] = "day"
            elif self.price.subscription_type == Price.HOUR:
                data_stripe["recurring"]["interval"] = "hour"
            elif self.price.subscription_type == Price.WEEK:
                data_stripe["recurring"]["interval"] = "week"
            elif self.price.subscription_type in [Price.MONTH, Price.CAL_MONTH]:
                data_stripe["recurring"]["interval"] = "month"
            elif self.price.subscription_type == Price.YEAR:
                data_stripe["recurring"]["interval"] = "year"

        price = stripe.Price.create(**data_stripe)

        self.id_price_stripe = price.id
        self.save()
        return self.id_price_stripe

    def reset_id_stripe(self):
        self.id_price_stripe = None
        self.save()

    # def total(self):
    #     return Decimal(self.prix) * Decimal(self.qty_solded)
    # class meta:
    #     unique_together = [['productsold', 'price']]


# @receiver(post_save, sender=OptionGenerale)
# def poids_option_generale(sender, instance: OptionGenerale, created, **kwargs):

# def save(self, force_insert=False, force_update=False, using=None,
#          update_fields=None):
#     if not self.id_price_stripe :
#         logger.info(f"PriceSold : {self.price.name} - Stripe : {self.get_id_price_stripe()}")

def billet_d_un_tarif_accompagne(billet):
    """Vrai si le billet est d'un tarif « Ne peut pas être vendu seul ».
    / True if the ticket has an accompanied-only price."""
    return billet.pricesold_id is not None and billet.pricesold.price.vendu_seulement_accompagne


def billets_annules_ensemble(billets_de_depart):
    """
    Tous les billets à annuler avec ceux de départ (eux compris, encore actifs) :
    - les autres billets de leurs passes : le pass est indivisible ;
    - les billets « Ne peut pas être vendu seul » d'une réservation qui n'aurait plus aucun
      billet actif d'un tarif non coché. Une réservation, c'est l'achat sur un événement :
      le panier en crée une par événement, la réservation directe ne vise qu'un événement.
    On recommence tant qu'on en trouve : un billet accompagné peut être un pass.
    / Every ticket to cancel with the starting ones: their passes' tickets, and the
    accompanied-only tickets left alone in a reservation. Repeated until stable.

    LOCALISATION : BaseBillet/models.py

    :return: liste de Ticket, dans l'ordre des réservations (verrouillage sans blocage)
    """
    billets_par_identifiant = {}
    for billet in billets_de_depart:
        if billet.status != Ticket.CANCELED:
            billets_par_identifiant[billet.pk] = billet

    nombre_de_billets_avant = -1
    while nombre_de_billets_avant != len(billets_par_identifiant):
        nombre_de_billets_avant = len(billets_par_identifiant)

        identifiants_des_passes = set()
        for billet in billets_par_identifiant.values():
            if billet.pass_vendu is not None:
                identifiants_des_passes.add(billet.pass_vendu)
        billets_des_passes = (
            Ticket.objects.filter(pass_vendu__in=identifiants_des_passes)
            .exclude(status=Ticket.CANCELED)
            .select_related("reservation", "pricesold__price")
        )
        for billet_du_pass in billets_des_passes:
            billets_par_identifiant.setdefault(billet_du_pass.pk, billet_du_pass)

        reservations_touchees = set()
        for billet in billets_par_identifiant.values():
            reservations_touchees.add(billet.reservation_id)
        for identifiant_de_la_reservation in reservations_touchees:
            billets_qui_resteraient = []
            billets_actifs_de_la_reservation = (
                Ticket.objects.filter(reservation_id=identifiant_de_la_reservation)
                .exclude(status=Ticket.CANCELED)
                .select_related("reservation", "pricesold__price")
            )
            for billet in billets_actifs_de_la_reservation:
                if billet.pk not in billets_par_identifiant:
                    billets_qui_resteraient.append(billet)
            il_reste_un_accompagnant = False
            for billet in billets_qui_resteraient:
                if not billet_d_un_tarif_accompagne(billet):
                    il_reste_un_accompagnant = True
            if not il_reste_un_accompagnant:
                for billet_reste_seul in billets_qui_resteraient:
                    billets_par_identifiant.setdefault(billet_reste_seul.pk, billet_reste_seul)

    billets_a_annuler = list(billets_par_identifiant.values())
    billets_a_annuler.sort(key=lambda billet: (str(billet.reservation_id), str(billet.pk)))
    return billets_a_annuler


def verifier_qu_aucun_billet_lie_n_est_scanne(billets_lies):
    """
    Refuse l'annulation si un billet à annuler avec elle est déjà scanné : un billet d'un
    pass (indivisible), ou un billet accompagné qui resterait seul. À appeler avant tout
    remboursement.
    / Refuses if a linked ticket is scanned (pass or accompanied). Call before any refund.

    LOCALISATION : BaseBillet/models.py
    """
    for billet_lie in billets_lies:
        if billet_lie.status != Ticket.SCANNED:
            continue
        if billet_lie.pass_vendu is not None:
            raise Exception(
                _("Un billet de ce pass a déjà été scanné : le pass ne peut plus être annulé.")
            )
        raise Exception(
            _(
                "Un billet « %(tarif)s » de cet achat a déjà été scanné : il ne peut pas rester "
                "sans accompagnant, l'annulation est refusée."
            )
            % {"tarif": billet_lie.pricesold.price.name}
        )


def lignes_stripe_des_billets(billets):
    """
    Les lignes Stripe à rembourser pour ces billets (pass, billets annulés en cascade),
    chacune avec sa quantité à rendre (`to_refund_qty`, un billet = 1). Un billet payé par
    Stripe sans ligne trouvée fait refuser l'annulation, AVANT tout remboursement.
    / The Stripe lines to refund for these tickets (one ticket = 1); a Stripe-paid ticket
    without a line refuses the cancellation before any refund.

    LOCALISATION : BaseBillet/models.py
    """
    lignes_par_identifiant = {}
    quantites_prevues_par_ligne = {}
    for billet in billets:
        reservation = billet.reservation
        if reservation._montant_paye_par_stripe() <= 0:
            continue
        ligne_payee_par_stripe = reservation.lignearticles.filter(paiement_stripe__isnull=False).first()
        ligne = reservation._ligne_stripe_du_billet_avec_une_quantite_a_rendre(
            ligne_payee_par_stripe.paiement_stripe, billet, quantites_prevues_par_ligne
        )
        if ligne is None:
            raise Exception(_("Ticket does not have a matching LigneArticle."))
        lignes_par_identifiant.setdefault(ligne.pk, ligne)
        quantites_prevues_par_ligne[ligne.pk] = quantites_prevues_par_ligne.get(ligne.pk, 0) + 1
        lignes_par_identifiant[ligne.pk].to_refund_qty = quantites_prevues_par_ligne[ligne.pk]
    return list(lignes_par_identifiant.values())


def rembourser_les_lignes_stripe(lignes):
    """
    Rembourse ces lignes Stripe : UN appel à Stripe par paiement. Un pass payé en ligne
    passe par le panier : tous ses billets sont sur le même paiement, donc un seul appel,
    tout ou rien. partial_refund_payment relit les quantités sous verrou avant Stripe.
    / Refunds these Stripe lines: ONE Stripe call per payment (one for an online pass).

    LOCALISATION : BaseBillet/models.py
    """
    if not lignes:
        return
    config = Configuration.get_solo()
    stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
    lignes_par_paiement = {}
    for ligne in lignes:
        lignes_par_paiement.setdefault(ligne.paiement_stripe_id, []).append(ligne)
    for lignes_du_paiement in lignes_par_paiement.values():
        partial_refund_payment(lignes_du_paiement[0].paiement_stripe, config, lignes_du_paiement)


def reservations_concernees_par_l_annulation(reservation, ticket=None):
    """
    Les réservations que touche l'annulation d'un billet (`ticket`) ou de toute la
    réservation : elle-même, plus celles des billets annulés avec elle (billets_annules_ensemble :
    passes, billets accompagnés restés seuls). À lire AVANT d'annuler : après, les billets ne
    sont plus actifs. Sert à mesurer ce que l'annulation a rendu, pour le mail.
    / The reservations a cancellation touches. Read before cancelling.

    LOCALISATION : BaseBillet/models.py
    """
    if ticket is not None:
        billets_de_depart = [ticket]
    else:
        billets_de_depart = list(reservation.tickets.exclude(status=Ticket.CANCELED))

    reservations_par_identifiant = {reservation.pk: reservation}
    for billet in billets_annules_ensemble(billets_de_depart):
        reservations_par_identifiant.setdefault(billet.reservation_id, billet.reservation)
    return list(reservations_par_identifiant.values())


def montant_paye_par_les_reservations(reservations):
    """
    Ce que ces réservations ont payé, remboursements déduits (somme des total_paid).
    / What these reservations paid, refunds deducted.

    LOCALISATION : BaseBillet/models.py
    """
    montant_paye = Decimal("0")
    for reservation in reservations:
        montant_paye += reservation.total_paid()
    return montant_paye


def verrouiller_les_reservations(identifiants_des_reservations):
    """
    Verrouille ces réservations, toujours dans l'ordre de leur identifiant : deux
    annulations simultanées du même pass attendent l'une l'autre sans se bloquer.
    / Locks these reservations, always in id order (no deadlock between two cancels).

    LOCALISATION : BaseBillet/models.py
    """
    for identifiant_de_la_reservation in sorted(set(identifiants_des_reservations)):
        Reservation.objects.select_for_update().get(pk=identifiant_de_la_reservation)


class Reservation(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True, db_index=True)
    datetime = models.DateTimeField(auto_now=True, verbose_name=_("Date et heure"))
    created_at = models.DateTimeField(auto_now_add=True, null=True, verbose_name=_("Créée le"))
    annulee_le = models.DateTimeField(null=True, blank=True, editable=False, verbose_name=_("Annulée le"))

    user_commande: AuthBillet.models.TibilletUser = models.ForeignKey(settings.AUTH_USER_MODEL,
                                                                      on_delete=models.PROTECT,
                                                                      related_name='reservations',
                                                                      verbose_name=_("Personne qui réserve"))

    event = models.ForeignKey(
        Event, on_delete=models.PROTECT, related_name="reservation", verbose_name=_("Évènement"))

    # FK optionnelle vers la commande qui regroupe cette reservation avec d'autres
    # (billets d'autres events + adhésions). Nullable pour que les flows directs
    # existants (mono-event sans panier) continuent de fonctionner sans régression.
    # / Optional FK to the order that groups this reservation with others
    # (tickets from other events + memberships). Nullable so that existing
    # direct flows (mono-event without cart) continue to work without regression.
    commande = models.ForeignKey(
        "Commande",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reservations",
        verbose_name=_("Order"),
        help_text=_(
            "Renseignée uniquement si la reservation a été créée via un panier multi-items. "
            "/ Only set if the reservation was created via a multi-item cart."
        ),
    )

    CANCELED, CREATED, UNPAID, FREERES, FREERES_USERACTIV, PAID, PAID_ERROR, PAID_NOMAIL, VALID, = 'C', 'R', 'U', 'F', 'FA', 'P', 'PE', 'PN', 'V'
    TYPE_CHOICES = [
        (CANCELED, _('Cancelled')),
        (CREATED, _('Created')),
        (UNPAID, _('Payment still pending')),
        (FREERES, _('Email verification still pending')),
        (FREERES_USERACTIV, _('Email verified')),
        (PAID, _('Payment confirmed')),
        (PAID_ERROR, _('Payment confirmed but invalid email')),
        (PAID_NOMAIL, _('Payment confirmed but email not sent')),
        (VALID, _('Confirmed')),
    ]

    status = models.CharField(max_length=3, choices=TYPE_CHOICES, default=CREATED,
                              verbose_name=_("Order status"))

    # Doit-on envoyer le ticket par mail ?
    to_mail = models.BooleanField(default=True, verbose_name=_("Envoi des billets par e-mail"))

    # Mail bien parti ?
    mail_send = models.BooleanField(default=False, verbose_name=_("E-mail envoyé"))

    # Mail parti, mais retour en erreur ?
    mail_error = models.BooleanField(default=False, verbose_name=_("E-mail en erreur"))

    # paiement = models.OneToOneField(Paiement_stripe, on_delete=models.PROTECT, blank=True, null=True,
    #                                 related_name='reservation')

    options = models.ManyToManyField(OptionGenerale, blank=True)
    custom_form = models.JSONField(null=True, blank=True, verbose_name=_('Custom Form'))

    class Meta:
        ordering = ('-datetime',)

    def user_mail(self):
        return self.user_commande.email

    def paiements_paid(self):
        return self.paiements.filter(
            Q(status=Paiement_stripe.PAID) | Q(status=Paiement_stripe.VALID)
        )

    def articles_paid(self):
        """
        Toutes les lignes comptables payees, confirmees, remboursees ou en avoir de cette reservation.
        Utilise la FK directe si elle existe, sinon fallback sur paiement_stripe (anciennes donnees).
        / All paid, confirmed, refunded or credited accounting lines for this reservation.
        Uses direct FK if available, otherwise falls back to paiement_stripe (legacy data).
        """
        # Lignes liees directement a cette reservation (nouvelles donnees)
        # / Lines linked directly to this reservation (new data)
        lignes_directes = list(self.lignearticles.filter(
            status__in=[LigneArticle.PAID, LigneArticle.VALID, LigneArticle.REFUNDED, LigneArticle.CREDIT_NOTE]
        ))
        if lignes_directes:
            return lignes_directes

        # Fallback : anciennes lignes liees via paiement_stripe (avant la FK reservation)
        # / Fallback: legacy lines linked via paiement_stripe (before reservation FK)
        articles_paid = []
        for paiement in self.paiements.all():
            for ligne in paiement.lignearticles.filter(status__in=[
                LigneArticle.PAID, LigneArticle.VALID, LigneArticle.REFUNDED, LigneArticle.CREDIT_NOTE
            ]):
                articles_paid.append(ligne)
        return articles_paid

    def noms_des_codes_promo(self):
        """
        Les noms des codes promo utilisés dans cette réservation, séparés par une virgule,
        ou "" s'il n'y en a pas.
        / The names of the promo codes used in this reservation, comma separated, or "".

        LOCALISATION : BaseBillet/models.py

        Les codes sont lus sur les lignes de vente de la réservation
        (`LigneArticle.promotional_code`). Une réservation peut en avoir plusieurs :
        un code promo est lié à un seul produit.
        Une seule requête. Appelé par l'admin des réservations.
        """
        codes_promo_de_la_reservation = PromotionalCode.objects.filter(
            lignearticles__reservation=self,
        ).distinct().order_by("name")

        noms_des_codes = []
        for code_promo in codes_promo_de_la_reservation:
            noms_des_codes.append(code_promo.name)
        return ", ".join(noms_des_codes)

    def valid_tickets(self):
        return self.tickets.filter(status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED])

    def canceled_tickets(self):
        return self.tickets.filter(status__in=[Ticket.CANCELED])


    def total_paid(self):
        """
        Le montant payé pour cette réservation : la somme des nets vendus (`total_ttc`,
        centimes entiers) de ses lignes payées, avoirs et remboursements compris (ils
        sont négatifs). Une ligne entièrement offerte vaut 0.
        / The amount paid: sum of the net sold (`total_ttc`) of the paid lines, credit
        notes and refunds included. A fully offered line counts 0.
        """
        total_paid = 0
        for ligne_article in self.articles_paid():
            total_paid += ligne_article.total_ttc
        return dround(total_paid)

    def contient_des_billets_de_pass(self):
        """
        Vrai si la réservation a un billet de pass actif (avertissement d'annulation).
        / True if the reservation holds an active pass ticket.

        LOCALISATION : BaseBillet/models.py
        """
        return self.tickets.filter(pass_vendu__isnull=False).exclude(status=Ticket.CANCELED).exists()

    def annulation_par_le_client_refusee(self):
        """
        Vrai si le client ne peut pas annuler cette réservation : son événement le refuse,
        ou l'un des événements de ses passes (le pass est indivisible).
        / True if the customer cannot cancel: its event, or an event of its passes, refuses.

        LOCALISATION : BaseBillet/models.py
        """
        if self.event.annulation_par_le_client_desactivee:
            return True

        identifiants_des_passes_de_la_reservation = (
            self.tickets.filter(pass_vendu__isnull=False)
            .exclude(status=Ticket.CANCELED)
            .values("pass_vendu")
        )
        return (
            Ticket.objects.filter(
                pass_vendu__in=identifiants_des_passes_de_la_reservation,
                reservation__event__annulation_par_le_client_desactivee=True,
            )
            .exclude(status=Ticket.CANCELED)
            .exists()
        )

    def delai_d_annulation_depasse(self):
        """
        Vrai si le délai d'annulation de cet événement, ou de l'un des événements de ses
        passes, est dépassé (le pass est indivisible : le premier délai compte).
        / True if the deadline of its event, or of an event of its passes, is over.

        LOCALISATION : BaseBillet/models.py
        """
        if self.event.delai_d_annulation_depasse():
            return True
        identifiants_des_passes_de_la_reservation = (
            self.tickets.filter(pass_vendu__isnull=False)
            .exclude(status=Ticket.CANCELED)
            .values("pass_vendu")
        )
        billets_des_passes = (
            Ticket.objects.filter(pass_vendu__in=identifiants_des_passes_de_la_reservation)
            .exclude(status=Ticket.CANCELED)
            .select_related("reservation__event")
        )
        for billet_du_pass in billets_des_passes:
            if billet_du_pass.reservation.event.delai_d_annulation_depasse():
                return True
        return False

    def message_d_annulation_refusee(self):
        """
        Pourquoi le client ne peut pas annuler lui-même, ou "" s'il le peut : délai
        dépassé, ou annulation par le client désactivée sur l'événement.
        / Why the customer cannot cancel, or "" when they can.

        LOCALISATION : BaseBillet/models.py
        """
        if self.delai_d_annulation_depasse():
            return _("Le délai d'annulation est dépassé : contactez l'organisateur.")
        if self.annulation_par_le_client_refusee():
            return _("Annulation en ligne impossible : contactez l'organisateur.")
        return ""

    def can_refund(self):
        return not self.delai_d_annulation_depasse()

    def cancel_text(self):
        if self.can_refund():
            return self.texte_d_annulation_remboursee()
        else:
            return _("The deadline for getting a refund has passed.")

    def texte_d_annulation_remboursee(self):
        """
        Le texte d'une annulation remboursée (confirmation, mail). Le mail d'annulation
        l'utilise quand de l'argent a vraiment été rendu, même après le délai.
        / The text of a refunded cancellation, used by the mail when money was given back.

        LOCALISATION : BaseBillet/models.py
        """
        return _("You will be refunded to the credit card used to make the reservation.")

    def _lignes_hors_stripe(self, price_ids=None):
        """
        Lignes VALID/PAID sans paiement Stripe (espèces, chèque…) de CETTE réservation,
        pas encore entièrement créditées. Seule la FK directe compte : la vente d'une
        autre réservation n'est jamais touchée.
        / VALID/PAID non-Stripe lines (cash, check…) of THIS reservation, not yet fully
        credited. Only the direct FK counts: another reservation's sale is never touched.

        `price_ids` limite aux lignes de ces tarifs (`Price`). On compare le tarif, jamais
        le tarif vendu (`PriceSold`) : la caisse écrit sa ligne et ses billets sur deux
        `PriceSold` différents du même `Price` (laboutik/views.py).
        / `price_ids` keeps the lines of these Prices. The Price is compared, never the
        PriceSold: the register writes its line and its tickets on two PriceSold.

        Chaque ligne renvoyée porte `quantite_restante` : la quantité pas encore créditée.
        / Each returned line carries `quantite_restante`: the quantity not yet credited.
        """
        lignes_vendues_hors_stripe = self.lignearticles.filter(
            paiement_stripe__isnull=True,
            status__in=[LigneArticle.VALID, LigneArticle.PAID],
        ).select_related('pricesold', 'pricesold__productsold')

        if price_ids is not None:
            lignes_vendues_hors_stripe = lignes_vendues_hors_stripe.filter(
                pricesold__price_id__in=price_ids
            )

        lignes_a_crediter = []
        for ligne in lignes_vendues_hors_stripe:
            # Les avoirs ont une quantité négative : on les ajoute à la quantité vendue.
            # / Credit notes have a negative quantity: they are added to the sold quantity.
            quantite_restante = ligne.qty
            for avoir in ligne.credit_notes.all():
                quantite_restante += avoir.qty

            if quantite_restante > 0:
                ligne.quantite_restante = quantite_restante
                lignes_a_crediter.append(ligne)

        return lignes_a_crediter

    def _montant_paye_par_stripe(self):
        """
        Le montant payé par Stripe pour cette réservation, en centimes : les lignes
        payées (et leurs remboursements) qui portent un paiement Stripe.
        / The amount paid through Stripe for this reservation, in cents.

        Sert à la garde « payée mais rien de remboursable » de l'utilisateur : elle ne
        regarde que l'argent payé par Stripe (D31 ne vise que l'argent hors Stripe).
        / Used by the user's "paid but nothing refundable" guard: Stripe money only.
        """
        montant_paye_par_stripe = 0
        for ligne_payee in self.articles_paid():
            if ligne_payee.paiement_stripe_id is not None:
                montant_paye_par_stripe += ligne_payee.total_ttc
        return montant_paye_par_stripe

    @staticmethod
    def _quantite_pas_encore_rendue(ligne):
        """
        La quantité d'une ligne vendue qui n'est pas encore rendue : sa quantité, moins
        ses avoirs et remboursements (lignes qui la citent dans `credit_note_for`, de
        quantité négative). Lecture simple : `partial_refund_payment` la relit sous
        verrou avant Stripe.
        / The not yet given back quantity of a sold line (plain read; re-read under lock
        by partial_refund_payment).
        """
        quantite_pas_encore_rendue = ligne.qty
        for ligne_qui_rend_une_partie in ligne.credit_notes.all():
            quantite_pas_encore_rendue += ligne_qui_rend_une_partie.qty
        return quantite_pas_encore_rendue

    def _poser_les_quantites_a_rendre_des_lignes_stripe(
        self, lignes, billets_actifs_deja_repartis_par_tarif_vendu
    ):
        """
        Pose `to_refund_qty` sur chaque ligne Stripe : les billets actifs de son tarif
        vendu, RÉPARTIS entre les lignes. Le même tarif vendu peut être sur plusieurs
        lignes (panier, deux billets à prix libre saisis au même montant) : une ligne ne
        reçoit jamais plus que ce qu'il lui reste à rendre, ni les billets déjà donnés
        à une ligne précédente. Sans cela, chaque ligne recevrait tous les billets du
        tarif, et `partial_refund_payment` refuserait (plus que la quantité restante).
        Le code d'aujourd'hui n'écrit jamais un billet annulé sans son remboursement sur
        une ligne Stripe : chaque billet est remboursé d'abord. Le plafond par ligne
        suffit alors. Le décompte des billets déjà répartis protège les données
        anciennes (reprise des ventes existantes), où un billet peut être annulé sans
        remboursement relié à sa ligne.
        / Sets `to_refund_qty` on each Stripe line: its PriceSold's active tickets,
        SPREAD between the lines; a line never gets more than it has left to give back.
        Today's code never cancels a ticket on a Stripe line without refunding it first;
        the spreading protects old data (imported sales).

        LOCALISATION : BaseBillet/models.py

        :param lignes: les lignes Stripe (VALID / PAID) à rembourser
        :param billets_actifs_deja_repartis_par_tarif_vendu: dict {pricesold_id: nombre},
            mis à jour ici (partagé entre les paiements de la réservation)
        """
        for ligne in lignes:
            nombre_de_billets_actifs_du_tarif_vendu = self.tickets.filter(
                status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
                pricesold=ligne.pricesold,
            ).count()
            billets_deja_repartis = billets_actifs_deja_repartis_par_tarif_vendu.get(
                ligne.pricesold_id, 0
            )
            billets_pas_encore_repartis = (
                nombre_de_billets_actifs_du_tarif_vendu - billets_deja_repartis
            )
            quantite_a_rendre = min(
                self._quantite_pas_encore_rendue(ligne), billets_pas_encore_repartis
            )
            if quantite_a_rendre < 0:
                quantite_a_rendre = 0
            ligne.to_refund_qty = quantite_a_rendre
            billets_actifs_deja_repartis_par_tarif_vendu[ligne.pricesold_id] = (
                billets_deja_repartis + quantite_a_rendre
            )

    def _ligne_stripe_du_billet_avec_une_quantite_a_rendre(
        self, paiement, ticket, quantites_deja_prevues_par_ligne=None
    ):
        """
        La ligne de ce paiement, du tarif vendu du billet, qui a ENCORE une quantité à
        rendre ; None s'il n'y en a pas. Le même tarif vendu peut être sur plusieurs
        lignes (panier, prix libre) : la première ligne trouvée peut être déjà toute
        rendue. `quantites_deja_prevues_par_ligne` ({pk: quantité}) : ce que d'autres
        billets du même remboursement prennent déjà sur chaque ligne.
        / This payment's line of the ticket's PriceSold that still has something to give
        back (minus what other tickets of the same refund already take); None if none.
        """
        if quantites_deja_prevues_par_ligne is None:
            quantites_deja_prevues_par_ligne = {}
        lignes_du_tarif_vendu = paiement.lignearticles.filter(
            pricesold=ticket.pricesold,
            status__in=[LigneArticle.PAID, LigneArticle.VALID],
        ).order_by("datetime", "pk")
        for ligne in lignes_du_tarif_vendu:
            quantite_deja_prevue = quantites_deja_prevues_par_ligne.get(ligne.pk, 0)
            if self._quantite_pas_encore_rendue(ligne) - quantite_deja_prevue > 0:
                return ligne
        return None

    @atomic
    def cancel_and_refund_resa(self, annulation_par_l_admin=False, moyen_rembourse=None):
        """
        Annule la réservation, puis les billets liés des autres réservations
        (billets_annules_ensemble : billets du même pass, billets « Ne peut pas être vendu
        seul » restés sans accompagnant). Rien n'est annulé si l'un d'eux est scanné.
        / Cancels the reservation, then the linked tickets of other reservations.

        LOCALISATION : BaseBillet/models.py

        Appelée par BaseBillet/views.py (cancel_reservation) et les actions admin.
        Paramètres et message : ceux de _annuler_et_rembourser_la_reservation_seule.
        """
        if not annulation_par_l_admin:
            message_de_refus = self.message_d_annulation_refusee()
            if message_de_refus:
                raise Exception(message_de_refus)

        billets_actifs_de_la_reservation = list(self.tickets.exclude(status=Ticket.CANCELED))
        billets_lies = self._billets_lies_hors_de_la_reservation(billets_actifs_de_la_reservation)
        if not billets_lies:
            return self._annuler_et_rembourser_la_reservation_seule(
                annulation_par_l_admin=annulation_par_l_admin,
                moyen_rembourse=moyen_rembourse,
            )

        # Verrouiller, puis relire : une autre annulation a pu changer les billets liés.
        # / Lock, then read again: another cancellation may have changed the linked tickets.
        identifiants_des_reservations = [self.pk]
        for billet_lie in billets_lies:
            identifiants_des_reservations.append(billet_lie.reservation_id)
        verrouiller_les_reservations(identifiants_des_reservations)
        billets_actifs_de_la_reservation = list(self.tickets.exclude(status=Ticket.CANCELED))
        billets_lies = self._billets_lies_hors_de_la_reservation(billets_actifs_de_la_reservation)
        verifier_qu_aucun_billet_lie_n_est_scanne(billets_lies)

        # Un seul remboursement Stripe couvre cette réservation et les billets liés.
        # Ensuite, chacun est annulé sans être remboursé une seconde fois.
        # / One Stripe refund for this reservation and the linked tickets, then each is
        # cancelled without a second refund.
        lignes_stripe_a_rembourser = self._lignes_stripe_de_toute_la_reservation()
        lignes_stripe_a_rembourser += lignes_stripe_des_billets(billets_lies)
        rembourser_les_lignes_stripe(lignes_stripe_a_rembourser)
        reservations_remboursees_par_stripe = set()
        for ligne in lignes_stripe_a_rembourser:
            reservations_remboursees_par_stripe.add(ligne.reservation_id)

        message_pour_la_personne = self._annuler_et_rembourser_la_reservation_seule(
            annulation_par_l_admin=annulation_par_l_admin,
            moyen_rembourse=moyen_rembourse,
            remboursement_stripe_deja_fait=self.pk in reservations_remboursees_par_stripe,
        )
        for billet_lie in billets_lies:
            billet_lie.reservation._annuler_et_rembourser_un_seul_billet(
                billet_lie,
                annulation_par_l_admin=annulation_par_l_admin,
                moyen_rembourse=moyen_rembourse,
                remboursement_stripe_deja_fait=billet_lie.reservation_id in reservations_remboursees_par_stripe,
            )
        return message_pour_la_personne

    def _billets_lies_hors_de_la_reservation(self, billets_de_la_reservation):
        """Les billets annulés avec ceux-ci (billets_annules_ensemble), hors de cette réservation.
        / The tickets cancelled with these ones, outside this reservation."""
        billets_lies = []
        for billet in billets_annules_ensemble(billets_de_la_reservation):
            if billet.reservation_id != self.pk:
                billets_lies.append(billet)
        return billets_lies

    def _lignes_stripe_de_toute_la_reservation(self):
        """
        Les lignes Stripe de cette réservation passée par le panier, chacune avec la
        quantité de ses billets encore actifs (`to_refund_qty`). Vide si elle n'est pas
        payée par Stripe, ou pas passée par le panier (un pass passe toujours par lui).
        / This cart reservation's Stripe lines with their active tickets quantity.

        LOCALISATION : BaseBillet/models.py
        """
        if self._montant_paye_par_stripe() <= 0 or not self.commande:
            return []
        lignes = list(
            self.lignearticles.filter(
                status__in=[LigneArticle.VALID, LigneArticle.PAID],
                paiement_stripe__isnull=False,
            )
        )
        self._poser_les_quantites_a_rendre_des_lignes_stripe(lignes, {})
        return lignes

    @atomic
    def _annuler_et_rembourser_la_reservation_seule(
        self, annulation_par_l_admin=False, moyen_rembourse=None, remboursement_stripe_deja_fait=False
    ):
        """
        Annule toute la réservation et rembourse ce qui reste à rembourser, sans toucher
        aux billets de pass des autres réservations (voir cancel_and_refund_resa).
        / Cancels the whole reservation and refunds what is left to refund.

        LOCALISATION : BaseBillet/models.py

        FLUX :
        0. La réservation et ses billets sont verrouillés (`select_for_update`) et
           relus : une seconde demande simultanée attend, puis voit la réservation
           annulée et est refusée.
        1. Payée par Stripe : remboursement des billets encore actifs, RÉPARTIS entre
           les lignes du même tarif vendu (`_poser_les_quantites_a_rendre_des_lignes_stripe`)
           (partial_refund_payment écrit sa vente AVOIR, lignes REFUNDED).
        2. Vente hors Stripe (espèces, chèque…) :
           - par l'ADMIN : un avoir par ligne, de la quantité pas encore créditée
             (`ecrire_la_vente_d_avoir_d_une_ligne`, BaseBillet/services_vente.py),
             l'argent rendu au moyen `moyen_rembourse` ;
           - par l'UTILISATEUR (D31) : AUCUN avoir. L'argent reste acquis ; si le lieu
             rembourse, l'admin fait un avoir.
        3. Garde « payée mais rien de remboursable » : erreur, rien n'est annulé.
           L'admin la voit sur tout l'argent payé ; l'utilisateur seulement sur l'argent
           payé par Stripe.
        4. La réservation et tous ses billets passent CANCELED.

        Appelée par : cancel_and_refund_resa.
        / Called by cancel_and_refund_resa.

        :param annulation_par_l_admin: True quand l'admin annule
        :param moyen_rembourse: `PaymentMethod` de l'argent hors Stripe rendu par
            l'admin ; vide permis quand les lignes hors Stripe sont entièrement offertes
        :param remboursement_stripe_deja_fait: True quand l'appelant a déjà remboursé par
            Stripe (pass : un seul appel pour tous ses billets)
        :return: le message pour la personne
        """
        # Import local : services_vente importe ce module au chargement.
        # / Local import: services_vente imports this module when it loads.
        from BaseBillet.services_vente import (
            ecrire_la_vente_d_avoir_d_une_ligne,
            ligne_sans_argent_a_rendre,
        )

        # 0. Verrou puis relecture : la réservation, puis ses billets (toujours dans cet
        # ordre, comme `cancel_and_refund_ticket`). L'objet reçu peut être périmé : une
        # autre demande a pu annuler entre-temps. Le statut relu fait foi.
        # / 0. Lock then read again: the reservation, then its tickets (always in this
        # order). The object may be stale: the status read again decides.
        Reservation.objects.select_for_update().get(pk=self.pk)
        list(Ticket.objects.select_for_update().filter(reservation_id=self.pk))
        self.refresh_from_db()

        if self.status == Reservation.CANCELED:
            raise Exception(_("This reservation has already been canceled."))

        if self.tickets.filter(status=Ticket.SCANNED).exists():
            raise Exception(_("You cannot cancel a reservation that has been scanned."))

        montant_paye = self.total_paid()
        montant_paye_par_stripe = self._montant_paye_par_stripe()
        remboursement_stripe_effectue = remboursement_stripe_deja_fait
        avoir_hors_stripe_ecrit = False
        # Par tarif vendu : les billets actifs déjà donnés à rendre aux lignes Stripe
        # précédentes (le même tarif vendu peut être sur plusieurs lignes).
        # / Per PriceSold: active tickets already given to previous Stripe lines.
        billets_actifs_deja_repartis_par_tarif_vendu = {}

        # 1) Remboursement Stripe, avec ou sans panier. Déjà fait par cancel_and_refund_resa
        # pour une réservation qui contient un pass (un seul appel pour tout le pass).
        # / Stripe refund, with or without cart (already done for a pass, in one call).
        if montant_paye > 0 and not remboursement_stripe_deja_fait:
            config = Configuration.get_solo()
            # stripe.api_key = config.get_stripe_api()
            stripe.api_key = RootConfiguration.get_solo().get_stripe_api()

            # Si la commande est faite AVEC le panier, récupère la lignearticle depuis self
            if self.commande and self.lignearticles:
                # Récupère le paiement et les lignes articles
                paiement = self.lignearticles.first().paiement_stripe
                lignes = self.lignearticles.filter(status__in=[LigneArticle.VALID, LigneArticle.PAID])

                # Chaque ligne reçoit sa part des billets actifs de son tarif vendu.
                # / Each line gets its share of its PriceSold's active tickets.
                self._poser_les_quantites_a_rendre_des_lignes_stripe(
                    lignes, billets_actifs_deja_repartis_par_tarif_vendu
                )

                # Appel la fonction helper pour gérer le refund
                partial_refund_payment(paiement, config, lignes)
                remboursement_stripe_effectue = True

            # Si la commande est faite SANS le panier, récupère la lignearticle depuis le paiement
            elif self.paiements.count() > 0:
                # PARTIALLY_REFUNDED : un paiement déjà remboursé en partie reste remboursable.
                # / PARTIALLY_REFUNDED: a partly refunded payment remains refundable.
                for paiement in self.paiements.filter(status__in=[Paiement_stripe.VALID,
                                                                  Paiement_stripe.PAID,
                                                                  Paiement_stripe.NOTSYNC,
                                                                  Paiement_stripe.PARTIALLY_REFUNDED,
                                                                  ]):

                    lignes = paiement.lignearticles.filter(status__in=[LigneArticle.VALID, LigneArticle.PAID])
                    # Chaque ligne reçoit sa part des billets actifs de son tarif vendu.
                    # / Each line gets its share of its PriceSold's active tickets.
                    self._poser_les_quantites_a_rendre_des_lignes_stripe(
                        lignes, billets_actifs_deja_repartis_par_tarif_vendu
                    )

                    partial_refund_payment(paiement, config, lignes)
                    remboursement_stripe_effectue = True

        # 2) Lignes hors Stripe (réservations admin, caisse : chèque, espèces, offert…).
        # L'admin écrit un avoir par ligne ; l'utilisateur n'en écrit aucun (D31).
        # / Non-Stripe lines: the admin writes one credit note per line; the user none.
        lignes_hors_stripe_a_crediter = self._lignes_hors_stripe()
        # Par tarif (`Price`) : les billets actifs déjà rendus par les lignes précédentes.
        # / Per Price: the active tickets already given back by the previous lines.
        billets_actifs_deja_credites_par_tarif = {}
        if annulation_par_l_admin:
            for ligne in lignes_hors_stripe_a_crediter:
                # L'avoir ne rend que les billets ENCORE ACTIFS du tarif, comme le chemin
                # Stripe : un billet annulé par l'utilisateur (sans avoir, D31) n'est pas
                # rendu. La quantité pas encore créditée borne aussi : un billet déjà
                # remboursé un par un par l'admin n'est jamais rendu deux fois.
                # On compare le TARIF (`Price`), pas le tarif vendu : la caisse écrit sa
                # ligne et ses billets sur deux `PriceSold` différents (laboutik/views.py).
                # Le même tarif peut être vendu sur plusieurs lignes : les billets actifs
                # déjà rendus par une ligne précédente sont retirés, sinon un même billet
                # serait rendu une fois par ligne.
                # / Only still active tickets are given back (like the Stripe path),
                # capped by the not yet credited quantity: never refunded twice. The
                # Price is compared, not the PriceSold (the register uses two of them).
                # Tickets already given back by a previous line of the same Price are
                # taken off.
                tarif_de_la_ligne = ligne.pricesold.price_id
                nombre_de_billets_actifs_du_tarif = self.tickets.filter(
                    status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
                    pricesold__price_id=tarif_de_la_ligne,
                ).count()
                billets_actifs_deja_credites = billets_actifs_deja_credites_par_tarif.get(
                    tarif_de_la_ligne, Decimal("0")
                )
                billets_actifs_pas_encore_credites = (
                    Decimal(nombre_de_billets_actifs_du_tarif) - billets_actifs_deja_credites
                )
                quantite_a_crediter = min(
                    ligne.quantite_restante, billets_actifs_pas_encore_credites
                )
                if quantite_a_crediter <= 0:
                    continue
                ecrire_la_vente_d_avoir_d_une_ligne(
                    ligne,
                    quantite=quantite_a_crediter,
                    moyen_rembourse=moyen_rembourse,
                    origine=SaleOrigin.ADMIN,
                )
                billets_actifs_deja_credites_par_tarif[tarif_de_la_ligne] = (
                    billets_actifs_deja_credites + quantite_a_crediter
                )
                avoir_hors_stripe_ecrit = True
                logger.info(f"Credit note created for non-Stripe line {ligne.uuid}")

        # 3) Payée mais rien de remboursable : on refuse d'annuler plutôt que de garder
        # l'argent en silence. L'utilisateur n'est arrêté que pour l'argent payé par Stripe.
        # / 3) Paid but nothing refundable: refuse. The user only for Stripe money.
        if annulation_par_l_admin:
            rien_de_rembourse = not remboursement_stripe_effectue and not avoir_hors_stripe_ecrit
            if montant_paye > 0 and rien_de_rembourse:
                raise Exception(_("Aucun paiement remboursable n'a été trouvé. Rien n'a été annulé."))
        else:
            if montant_paye_par_stripe > 0 and not remboursement_stripe_effectue:
                raise Exception(_("Aucun paiement remboursable n'a été trouvé. Rien n'a été annulé."))

        # La date d'annulation sert au récap du matin.
        # / The cancellation date feeds the morning recap.
        self.annulee_le = timezone.now()
        self.status = Reservation.CANCELED
        for ticket in self.tickets.all():
            ticket.status = Ticket.CANCELED
            ticket.save()
        self.save()

        # L'utilisateur qui annule un achat réglé sur place en ARGENT ne reçoit rien :
        # le message le lui dit. La vue écrit déjà « … has been cancelled. » devant :
        # on ne rend que la phrase complémentaire. Un achat entièrement offert (ou payé
        # en jetons cadeau) garde le message d'avant.
        # / A user cancelling an on-site money purchase is told who to contact (the view
        # already prefixes "cancelled"); a fully offered (or token paid) purchase keeps
        # the old message.
        if not annulation_par_l_admin:
            for ligne in lignes_hors_stripe_a_crediter:
                ligne_avec_de_l_argent = ligne.total_ttc > 0 and not ligne_sans_argent_a_rendre(ligne)
                if ligne_avec_de_l_argent:
                    return _("Réglé sur place : pour un éventuel remboursement, contactez l'organisateur.")
        return self.cancel_text()

    @atomic
    def cancel_and_refund_ticket(self, ticket, annulation_par_l_admin=False, moyen_rembourse=None):
        """
        Annule et rembourse un billet, et les billets liés (billets_annules_ensemble) : tout
        son pass, et les billets « Ne peut pas être vendu seul » de l'achat qui resteraient
        sans accompagnant. Chaque billet sur sa réservation, au prix de sa ligne. Rien n'est
        annulé si un billet lié est scanné.
        / Cancels a ticket and its linked tickets (its pass, accompanied tickets left alone).

        LOCALISATION : BaseBillet/models.py

        Un seul remboursement Stripe couvre tous les billets (tout ou rien). Les
        réservations sont verrouillées dans l'ordre : deux annulations simultanées ne se
        bloquent pas.
        Appelée par BaseBillet/views.py (cancel_ticket) et l'action admin « Cancel and refund ».
        Paramètres et message : ceux de _annuler_et_rembourser_un_seul_billet.
        """
        if not annulation_par_l_admin:
            message_de_refus = ticket.message_d_annulation_refusee()
            if message_de_refus:
                raise Exception(message_de_refus)

        billets_a_annuler = billets_annules_ensemble([ticket])
        billet_sans_lien = len(billets_a_annuler) <= 1
        if billet_sans_lien:
            return self._annuler_et_rembourser_un_seul_billet(
                ticket,
                annulation_par_l_admin=annulation_par_l_admin,
                moyen_rembourse=moyen_rembourse,
            )

        if ticket.reservation_id != self.pk:
            raise Exception(_("Ticket does not belong to this reservation."))

        # Verrouiller, puis relire : une autre annulation a pu changer les billets liés.
        # / Lock, then read again: another cancellation may have changed the linked tickets.
        identifiants_des_reservations = []
        for billet in billets_a_annuler:
            identifiants_des_reservations.append(billet.reservation_id)
        verrouiller_les_reservations(identifiants_des_reservations)
        ticket.refresh_from_db()
        if ticket.status == Ticket.CANCELED:
            raise Exception(_("This ticket has already been canceled."))
        billets_a_annuler = billets_annules_ensemble([ticket])
        billets_lies = []
        for billet in billets_a_annuler:
            if billet.pk != ticket.pk:
                billets_lies.append(billet)
        # Un billet seul déjà scanné reste annulable. Un pass, non, même par le billet
        # cliqué : il est indivisible.
        # / A lone scanned ticket stays cancellable; a pass doesn't, even the clicked ticket.
        if ticket.pass_vendu is not None:
            verifier_qu_aucun_billet_lie_n_est_scanne(billets_a_annuler)
        else:
            verifier_qu_aucun_billet_lie_n_est_scanne(billets_lies)

        # Un seul remboursement Stripe pour tous les billets, puis chacun est annulé sans
        # être remboursé une seconde fois.
        # / One Stripe refund for all the tickets, then each is cancelled.
        lignes_stripe_a_rembourser = lignes_stripe_des_billets(billets_a_annuler)
        rembourser_les_lignes_stripe(lignes_stripe_a_rembourser)
        reservations_remboursees_par_stripe = set()
        for ligne in lignes_stripe_a_rembourser:
            reservations_remboursees_par_stripe.add(ligne.reservation_id)

        message_pour_la_personne = None
        for billet in billets_a_annuler:
            message_du_billet = billet.reservation._annuler_et_rembourser_un_seul_billet(
                billet,
                annulation_par_l_admin=annulation_par_l_admin,
                moyen_rembourse=moyen_rembourse,
                remboursement_stripe_deja_fait=billet.reservation_id in reservations_remboursees_par_stripe,
            )
            if billet.pk == ticket.pk:
                message_pour_la_personne = message_du_billet
        return message_pour_la_personne

    @atomic
    def _annuler_et_rembourser_un_seul_billet(
        self, ticket, annulation_par_l_admin=False, moyen_rembourse=None, remboursement_stripe_deja_fait=False
    ):
        """
        Annule et rembourse UN billet de cette réservation, sans toucher aux autres
        billets d'un pass (voir cancel_and_refund_ticket).
        / Cancels and refunds ONE ticket of this reservation.

        LOCALISATION : BaseBillet/models.py

        FLUX :
        0. La réservation puis le billet sont verrouillés (`select_for_update`) et
           relus : une seconde demande simultanée pour le même billet attend, puis voit
           le billet annulé et est refusée, avant tout remboursement.
        1. Payé par Stripe : remboursement Stripe du prix d'un billet, sur une ligne de
           son tarif vendu qui a ENCORE une quantité à rendre
           (partial_refund_payment écrit sa vente AVOIR, ligne REFUNDED).
        2. Sinon, vente hors Stripe (espèces, chèque…) :
           - par l'ADMIN : avoir d'UN billet sur la ligne de la réservation
             (`ecrire_la_vente_d_avoir_d_une_ligne`), au moyen `moyen_rembourse` ;
           - par l'UTILISATEUR (D31) : AUCUN avoir.
        3. Garde « payée mais rien de remboursable » : erreur, le billet n'est pas
           annulé. L'admin la voit sur tout l'argent payé ; l'utilisateur seulement sur
           l'argent payé par Stripe.
        4. Le billet passe CANCELED.
        5. S'il ne reste aucun billet non annulé, la réservation passe CANCELED.

        Appelée par : cancel_and_refund_ticket et cancel_and_refund_resa.
        / Called by cancel_and_refund_ticket and cancel_and_refund_resa.

        :param ticket: le `Ticket` à annuler
        :param annulation_par_l_admin: True quand l'admin annule
        :param moyen_rembourse: `PaymentMethod` de l'argent hors Stripe rendu par
            l'admin ; vide permis quand la ligne est entièrement offerte
        :param remboursement_stripe_deja_fait: True quand l'appelant a déjà remboursé par
            Stripe (pass : un seul appel pour tous ses billets)
        :return: le message pour la personne
        """
        # Import local : services_vente importe ce module au chargement.
        # / Local import: services_vente imports this module when it loads.
        from BaseBillet.services_vente import (
            ecrire_la_vente_d_avoir_d_une_ligne,
            ligne_sans_argent_a_rendre,
        )

        # 0. Verrou puis relecture : la réservation, puis le billet (toujours dans cet
        # ordre, comme `cancel_and_refund_resa`). Les objets reçus peuvent être périmés :
        # une autre demande (autre onglet, l'admin) a pu annuler ce billet entre-temps.
        # Sans ce verrou, les deux demandes voient le billet actif et le remboursent
        # deux fois. Le statut relu fait foi.
        # / 0. Lock then read again: the reservation, then the ticket. The objects may be
        # stale; without this lock two requests would refund the same ticket twice.
        Reservation.objects.select_for_update().get(pk=self.pk)
        Ticket.objects.select_for_update().get(pk=ticket.pk)
        self.refresh_from_db()
        ticket.refresh_from_db()

        # Garde-fous / Basic guards
        if ticket.status == Ticket.CANCELED:
            raise Exception(_("This ticket has already been canceled."))
        if ticket.reservation != self:
            raise Exception(_("Ticket does not belong to this reservation."))
        if ticket.status == Ticket.SCANNED:
            raise Exception(_("You cannot cancel a ticket that has been scanned."))

        refund = remboursement_stripe_deja_fait
        montant_paye = self.total_paid()
        montant_paye_par_stripe = self._montant_paye_par_stripe()
        # 1) Réservation payée : remboursement Stripe d'un billet. Déjà fait par
        # cancel_and_refund_ticket pour un billet de pass (un seul appel pour tout le pass).
        # / Paid reservation: Stripe refund of one ticket (already done for a pass).
        if montant_paye > 0 and not remboursement_stripe_deja_fait:
            config = Configuration.get_solo()
            stripe.api_key = RootConfiguration.get_solo().get_stripe_api()


            if self.commande and self.lignearticles:
                paiement = self.lignearticles.first().paiement_stripe
                ligne = self._ligne_stripe_du_billet_avec_une_quantite_a_rendre(
                    paiement, ticket
                )
                if not ligne:
                    raise Exception(_("Ticket does not have a matching LigneArticle."))

                # Rembourse un seul billet de la ligne (specified_quantity=1).
                # / Refunds only one ticket from the line.
                partial_refund_payment(paiement, config, [ligne], specified_quantity=1)
                refund = True
                logger.info(f"Partial refund stripe for one ticket")
            elif self.paiements.count() > 0:

                # Cherche le paiement et la ligne de ce billet.
                # PARTIALLY_REFUNDED : un paiement déjà remboursé en partie reste remboursable.
                # / Finds this ticket's payment and line. A partly refunded payment remains refundable.
                for paiement in self.paiements.filter(status__in=[Paiement_stripe.VALID,
                                                                  Paiement_stripe.PAID,
                                                                  Paiement_stripe.NOTSYNC,
                                                                  Paiement_stripe.PARTIALLY_REFUNDED,
                                                                  ]):


                    ligne = self._ligne_stripe_du_billet_avec_une_quantite_a_rendre(
                        paiement, ticket
                    )
                    if not ligne:
                        raise Exception(_("Ticket does not have a matching LigneArticle."))

                    # Rembourse un seul billet de la ligne (specified_quantity=1).
                    # / Refunds only one ticket from the line.
                    partial_refund_payment(paiement, config, [ligne], specified_quantity=1)
                    refund = True
                    logger.info(f"Partial refund stripe for one ticket")

                    break

        remboursement_stripe_effectue = refund

        # 2) Lignes hors Stripe (billet admin, caisse : chèque, espèces, offert…).
        # L'admin écrit l'avoir d'UN billet ; l'utilisateur n'en écrit aucun (D31).
        # La ligne du billet est cherchée par son tarif (`Price`) : la caisse écrit sa
        # ligne et ses billets sur deux tarifs vendus différents.
        # / Non-Stripe lines: the admin writes ONE ticket's credit note; the user none.
        # The ticket's line is found by its Price (the register uses two PriceSold).
        lignes_hors_stripe_du_billet = []
        if not refund:
            lignes_hors_stripe_du_billet = self._lignes_hors_stripe(
                price_ids=[ticket.pricesold.price_id]
            )
            if annulation_par_l_admin:
                for ligne in lignes_hors_stripe_du_billet:
                    ecrire_la_vente_d_avoir_d_une_ligne(
                        ligne,
                        quantite=Decimal("1"),
                        moyen_rembourse=moyen_rembourse,
                        origine=SaleOrigin.ADMIN,
                    )
                    logger.info(f"Credit note created for non-Stripe line {ligne.uuid} (single ticket cancel)")
                    refund = True
                    break  # Un seul avoir pour un seul ticket

        # Payé mais rien de remboursable : on refuse d'annuler plutôt que de garder
        # l'argent en silence. L'utilisateur n'est arrêté que pour l'argent payé par Stripe.
        # / Paid but nothing refundable: refuse. The user only for Stripe money.
        if annulation_par_l_admin:
            if montant_paye > 0 and not refund:
                raise Exception(_("Aucun paiement remboursable n'a été trouvé. Rien n'a été annulé."))
        else:
            if montant_paye_par_stripe > 0 and not remboursement_stripe_effectue:
                raise Exception(_("Aucun paiement remboursable n'a été trouvé. Rien n'a été annulé."))

        ticket.status = Ticket.CANCELED
        ticket.save()

        # Plus aucun billet non annulé : la réservation entière est annulée.
        # update_fields : ne réécrit ni `datetime` (auto_now) ni `mail_send`, qui peut avoir changé.
        # / No uncancelled ticket left: the whole reservation is cancelled.
        # update_fields: rewrites neither `datetime` (auto_now) nor `mail_send`, which may have changed.
        if not self.tickets.exclude(status=Ticket.CANCELED).exists():
            # La date d'annulation sert au récap du matin.
            # / The cancellation date feeds the morning recap.
            self.annulee_le = timezone.now()
            self.status = Reservation.CANCELED
            self.save(update_fields=["status", "annulee_le"])

        # L'utilisateur qui annule un billet réglé sur place en ARGENT ne reçoit rien :
        # le message le lui dit. La vue écrit déjà « … has been cancelled. » devant :
        # on ne rend que la phrase complémentaire. Un billet entièrement offert (ou payé
        # en jetons cadeau) garde le message d'avant.
        # / A user cancelling an on-site money ticket is told who to contact (the view
        # already prefixes "cancelled"); a fully offered (or token paid) ticket keeps the
        # old message.
        if not annulation_par_l_admin:
            for ligne in lignes_hors_stripe_du_billet:
                ligne_avec_de_l_argent = ligne.total_ttc > 0 and not ligne_sans_argent_a_rendre(ligne)
                if ligne_avec_de_l_argent:
                    return _("Réglé sur place : pour un éventuel remboursement, contactez l'organisateur.")
        return self.cancel_text() if refund else _("Ticket cancelled.")

    def __str__(self):
        return f"{self.user_commande.email} - {str(self.uuid).partition('-')[0]}"

    # def total_billet(self):
    #     total = 0
    #     for ligne in self.paiements.all():
    #         if ligne.billet:
    #             total += ligne.qty
    #     return total
    #
    # def total_prix(self):
    #     total = 0
    #     for ligne in self.paiements.all():
    #         if ligne.product:
    #             total += ligne.qty * ligne.product.prix
    #
    #     return total
    #
    # def _options_(self):
    #     return " - ".join([f"{option.name}" for option in self.options.all()])
    #


### Pour App de scan Android

class ScannerAPIKey(AbstractAPIKey):
    class Meta:
        ordering = ("-created",)
        # unique_together = [['place', 'user', 'name']]


### Pour terminaux LaBoutik (appairage via Discovery PIN)

class LaBoutikAPIKey(AbstractAPIKey):
    """
    Clé API LaBoutik liée à un TermUser (flow bridge V2).
    / LaBoutik API key linked to a TermUser (V2 bridge flow).

    Le champ `user` est nullable pour compat V1 (clés créées avant le bridge).
    / The `user` field is nullable for V1 compat (keys created before bridge).
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='laboutik_api_key',
        null=True, blank=True,
        verbose_name=_("Terminal user"),
        help_text=_("TermUser linked (V2 bridge flow). Null for legacy V1 keys."),
    )

    class Meta:
        ordering = ("-created",)
        verbose_name = "LaBoutik API Key"
        verbose_name_plural = "LaBoutik API Keys"


class ScanApp(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    name = models.CharField(max_length=30, verbose_name=_("Nom de l'application"))
    key = models.OneToOneField(ScannerAPIKey,
                               on_delete=models.CASCADE,
                               blank=True, null=True,
                               related_name="scan_app",
                               )

    archive = models.BooleanField(default=False, verbose_name=_("Archivée"))
    qrcode = models.CharField(max_length=255, null=True, blank=True)
    claimed = models.BooleanField(default=False, verbose_name=_("Appairée"))

    def __str__(self):
        return self.name


class Ticket(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True, db_index=True)

    first_name = models.CharField(max_length=200, blank=True, null=True, verbose_name=_("First name"))
    last_name = models.CharField(max_length=200, blank=True, null=True, verbose_name=_("Last name"))

    reservation = models.ForeignKey(Reservation, on_delete=models.CASCADE, related_name="tickets")

    pricesold = models.ForeignKey(PriceSold, on_delete=models.CASCADE, blank=True, null=True)

    CREATED, NOT_ACTIV, NOT_SCANNED, SCANNED, CANCELED = 'C', 'N', 'K', 'S', 'R'
    SCAN_CHOICES = [
        (CREATED, _('Created')),
        (NOT_ACTIV, _('Inactive')),
        (NOT_SCANNED, _('Valid and not scanned')),
        (SCANNED, _('Valid and scanned')),
        (CANCELED, _('Canceled')),
    ]

    status = models.CharField(max_length=1, choices=SCAN_CHOICES, default=CREATED,
                              verbose_name=_("Scanning status"))

    seat = models.CharField(max_length=20, default=_('L'))

    sale_origin = models.CharField(max_length=2, choices=SaleOrigin.choices, default=SaleOrigin.LESPASS,
                                   verbose_name=_("Payment source"))
    payment_method = models.CharField(max_length=2, choices=PaymentMethod.choices, blank=True, null=True,
                                      verbose_name=_("Payment method"))

    # L'appareil (application Scan) qui a scanné le billet.
    # / The device (Scan app) that scanned the ticket.
    scanned_by = models.ForeignKey(ScanApp, on_delete=models.PROTECT, blank=True, null=True, )

    # Le compte qui a scanné le billet depuis l'admin. Vide pour un scan par l'application :
    # l'application Scan n'a pas de compte, seulement une clé d'appareil.
    # / The account that scanned the ticket from the admin. Empty for an app scan.
    scanned_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="+",
        verbose_name=_("Scanné par (compte)"),
    )

    # Date et heure du scan. Vide pour un billet pas encore scanné.
    # / Date and time of the scan. Empty for an unscanned ticket.
    scanned_at = models.DateTimeField(blank=True, null=True, verbose_name=_("Scanné le"))

    metadata = models.JSONField(null=True, blank=True, verbose_name=_('Metadata'), help_text=_('Custom metadata'))

    # Identifiant commun aux billets d'un même pass vendu, vide pour un billet normal.
    # Annuler un de ces billets annule tous les autres.
    # / Shared id of one sold pass's tickets; empty for a normal ticket.
    pass_vendu = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
        db_index=True,
        verbose_name=_("Pass vendu"),
    )

    def annulation_par_le_client_refusee(self):
        """
        Vrai si le client ne peut pas annuler ce billet. Pour un billet de pass, un seul
        événement du pass qui refuse suffit (le pass est indivisible).
        / True if the customer cannot cancel this ticket; a pass counts all its events.

        LOCALISATION : BaseBillet/models.py
        """
        billet_hors_pass = self.pass_vendu is None
        if billet_hors_pass:
            return self.reservation.event.annulation_par_le_client_desactivee

        return (
            Ticket.objects.filter(
                pass_vendu=self.pass_vendu,
                reservation__event__annulation_par_le_client_desactivee=True,
            )
            .exclude(status=Ticket.CANCELED)
            .exists()
        )

    def delai_d_annulation_depasse(self):
        """
        Vrai si le délai d'annulation de son événement est dépassé. Pour un billet de pass,
        celui de n'importe quel événement du pass suffit (le pass est indivisible).
        / True if its event's deadline is over; for a pass, any of its events.

        LOCALISATION : BaseBillet/models.py
        """
        billet_hors_pass = self.pass_vendu is None
        if billet_hors_pass:
            return self.reservation.event.delai_d_annulation_depasse()
        billets_du_pass = (
            Ticket.objects.filter(pass_vendu=self.pass_vendu)
            .exclude(status=Ticket.CANCELED)
            .select_related("reservation__event")
        )
        for billet_du_pass in billets_du_pass:
            if billet_du_pass.reservation.event.delai_d_annulation_depasse():
                return True
        return False

    def message_d_annulation_refusee(self):
        """
        Pourquoi le client ne peut pas annuler ce billet lui-même, ou "" s'il le peut.
        / Why the customer cannot cancel this ticket, or "" when they can.

        LOCALISATION : BaseBillet/models.py
        """
        if self.delai_d_annulation_depasse():
            return _("Le délai d'annulation est dépassé : contactez l'organisateur.")
        if self.annulation_par_le_client_refusee():
            return _("Annulation en ligne impossible : contactez l'organisateur.")
        return ""

    def paid(self):
        # Billet offert = 0€
        if self.payment_method == PaymentMethod.FREE:
            return 0
        if self.pricesold:
            return self.pricesold.prix
        return 0

    def ligne_de_vente(self):
        """
        La ligne de vente (`LigneArticle`) qui a vendu ce billet, ou None.
        / The sale line that sold this ticket, or None.

        LOCALISATION : BaseBillet/models.py

        On cherche, dans les lignes de la réservation, celle qui a le même tarif vendu
        (`pricesold`) que le billet. Les lignes d'avoir sont écartées.
        Le tarif vendu porte le prix après remise : un billet vendu avec un code promo
        et un billet plein tarif n'ont donc pas la même ligne.

        Ne trouve rien pour un billet de caisse : la caisse écrit sa ligne et ses billets
        sur deux tarifs vendus différents. Un billet de caisse porte lui-même son moyen
        de paiement (`payment_method`), et la caisse ne prend pas de code promo.

        On parcourt `reservation.lignearticles.all()` : l'admin des billets le précharge
        (TicketAdmin.get_queryset), la liste et l'export ne font donc pas une requête
        par billet.

        Appelé par : code_promo(), moyen_de_paiement(), l'export et l'admin des billets.
        """
        for ligne in self.reservation.lignearticles.all():
            meme_tarif_vendu = ligne.pricesold_id == self.pricesold_id
            est_un_avoir = ligne.credit_note_for_id is not None
            if meme_tarif_vendu and not est_un_avoir:
                return ligne
        return None

    def code_promo(self):
        """
        Le code promo utilisé pour acheter ce billet, ou None.
        / The promo code used to buy this ticket, or None.
        """
        ligne = self.ligne_de_vente()
        if ligne is None:
            return None
        return ligne.promotional_code

    def moyen_de_paiement(self):
        """
        Le moyen de paiement du billet, en texte lisible, ou "".
        / The ticket's payment method, as readable text, or "".

        Le billet porte son moyen quand il vient de la caisse ou de l'admin.
        Un billet vendu en ligne ne le porte pas : on le lit sur sa ligne de vente.
        """
        if self.payment_method:
            return self.get_payment_method_display()
        ligne = self.ligne_de_vente()
        if ligne is not None and ligne.payment_method:
            return ligne.get_payment_method_display()
        return ""

    def pdf_filename(self):
        first_name = f"{self.first_name.upper()}" if self.first_name else ""
        last_name = f"{self.last_name.upper()}" if self.last_name else ""

        config = Configuration.get_solo()
        organisation = config.organisation.upper()
        event_name = self.reservation.event.name
        event_date = self.reservation.event.datetime.astimezone().strftime('%d-%m-%Y')
        status = self.status
        uuid_short = self.numero_uuid()
        seat = self.seat if self.seat else ""

        filename = f"{organisation} {event_name} {event_date} {first_name} {last_name} {status}-{uuid_short}-{seat}.pdf"

        # Remove non-ascii characters and other problematic characters for filenames in email headers
        import unicodedata
        import re
        # Normalize to decomposed form to separate accents from letters
        filename = unicodedata.normalize('NFKD', filename)
        # Keep only ascii, replace spaces with underscores or just keep them if they are safe
        # But safest is to remove everything non-ascii and non-alphanumeric (keeping spaces and dots/dashes)
        filename = filename.encode('ascii', 'ignore').decode('ascii')
        # Replace problematic characters for headers: ; , ? : @ = & /
        filename = re.sub(r'[;,?:@=&/]', '', filename)
        # Replace multiple spaces with one
        filename = re.sub(r'\s+', ' ', filename).strip()

        return filename

    def pdf_url(self):
        domain = connection.tenant.domains.all().first().domain
        api_pdf = reverse("ticket_uuid_to_pdf", args=[f"{self.uuid}"])
        protocol = "https://"
        port = ""
        # if settings.DEBUG:
        #     protocol = "http://"
        #     port = ":8002"
        return f"{protocol}{domain}{port}{api_pdf}"

    def event_name(self):
        return self.reservation.event.name

    def event(self):
        return self.reservation.event

    event.allow_tags = True
    event.short_description = _('Event')
    event.admin_order_field = 'reservation__event'

    def datetime(self):
        return self.reservation.datetime

    datetime.allow_tags = True
    datetime.short_description = _('Booking date')
    datetime.admin_order_field = 'reservation__datetime'

    def numero_uuid(self):
        return f"{self.uuid}".split('-')[0]

    def nom_de_qui_a_scanne(self):
        """
        Nom de qui a scanné le billet : le nom de l'application Scan, ou l'e-mail du
        compte admin. None si personne n'est connu (billet pas scanné, ou scanné
        avant que ce suivi existe).
        / Who scanned the ticket: Scan app name or admin e-mail, None if unknown.

        LOCALISATION : BaseBillet/models.py
        Utilisé par l'API Scan (BaseBillet/views_scan.py) et la liste des billets
        de l'admin (Administration/admin_tenant.py, TicketAdmin).
        """
        if self.scanned_by is not None:
            return self.scanned_by.name
        if self.scanned_by_user is not None:
            return self.scanned_by_user.email
        return None

    def options(self):
        return " - ".join([option.name for option in self.reservation.options.all()])

    def qrcode(self, cle_privee_de_l_evenement=None):
        """
        Rend le contenu signé du QR code du billet.
        / Returns the signed QR code content of the ticket.

        Charger la clé privée de l'événement coûte environ 50 ms : elle est chiffrée.
        Une vue qui signe plusieurs billets du même événement (liste et recherche de
        l'application Scan, BaseBillet/views_scan.py) charge la clé une seule fois,
        puis la passe ici. Sans clé donnée, on la charge depuis l'événement.
        / Callers signing many tickets of one event pass the preloaded private key.
        """
        if cle_privee_de_l_evenement is None:
            cle_privee_de_l_evenement = self.reservation.event.get_private_key()

        qrcode_data = data_to_b64({'uuid': str(self.uuid), })
        signature = sign_message(
            qrcode_data,
            cle_privee_de_l_evenement,
        ).decode('utf-8')

        # Ici, on s'autovérifie :
        # Assert volontaire. Si non effectué en prod, ce n'est pas grave.
        # logger.debug("_post verify_signature start")
        if not verify_signature(self.reservation.event.get_public_key(),
                                qrcode_data,
                                signature):
            raise Exception("Signature self-check failed")

        return f"{qrcode_data.decode('utf8')}:{signature}"

    class Meta:
        verbose_name = _('Ticket')
        verbose_name_plural = _('Tickets')


class FedowTransaction(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False, db_index=False)
    hash = models.CharField(max_length=64, unique=True, editable=False)
    datetime = models.DateTimeField()


class Paiement_stripe(models.Model):
    """
    La commande
    """
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False, unique=True, db_index=True)
    detail = models.CharField(max_length=50, blank=True, null=True)
    datetime = models.DateTimeField(auto_now=True)

    checkout_session_id_stripe = models.CharField(max_length=80, blank=True, null=True)
    checkout_session_url = models.URLField(
        max_length=1024,
        blank=True,
        null=True,
        verbose_name=_("Stripe checkout URL"),
        help_text=_(
            "URL Stripe Checkout persistée après création — permet de rediriger "
            "l'utilisateur vers le paiement sans rappeler Stripe. "
            "/ Stripe Checkout URL persisted after creation — allows redirecting "
            "the user to payment without recalling Stripe."
        ),
    )
    payment_intent_id = models.CharField(max_length=80, blank=True, null=True)
    metadata_stripe = JSONField(blank=True, null=True)
    customer_stripe = models.CharField(max_length=20, blank=True, null=True)  # pas utile
    invoice_stripe = models.CharField(max_length=27, blank=True, null=True)
    subscription = models.CharField(max_length=28, blank=True, null=True)

    order_date = models.DateTimeField(auto_now_add=True, verbose_name="Order date")
    last_action = models.DateTimeField(auto_now=True)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, blank=True, null=True, verbose_name=_("Utilisateur·ice"))

    NON, OPEN, PENDING, EXPIRE, FAILED, PAID, VALID, NOTSYNC, CANCELED, REFUNDED, PARTIALLY_REFUNDED = 'N', 'O', 'W', 'E', 'F', 'P', 'V', 'S', 'C', 'R', 'H'
    STATUS_CHOICES = (
        (NON, _('Payment link not generated')),
        (OPEN, _('Sent to Stripe')),
        (PENDING, _('Waiting for payment')),
        (EXPIRE, _('Expired')),
        (FAILED, _('Failed')),
        (PAID, _('Paid')),
        (VALID, _('Paid and confirmed')),  # envoyé sur serveur cashless
        (NOTSYNC, _('Paid but issues with LaBoutik sync')),  # envoyé sur serveur cashless qui retourne une erreur
        (CANCELED, _('Cancelled')),
        (REFUNDED, _('Refunded')),
        (PARTIALLY_REFUNDED, _("Partiellement remboursé"))
    )
    status = models.CharField(max_length=1, choices=STATUS_CHOICES, default=NON, verbose_name="Order status")

    traitement_en_cours = models.BooleanField(default=False)
    NA, WEBHOOK, GET, WEBHOOK_INVOICE = 'N', 'W', 'G', 'I'

    SOURCE_CHOICES = (
        (NA, _('No processing ongoing')),
        (WEBHOOK, _('From Stripe webhook')),
        (GET, _('From Get')),
        (WEBHOOK_INVOICE, _('From invoice webhook')),
    )
    source_traitement = models.CharField(max_length=1, choices=SOURCE_CHOICES, default=NA,
                                         verbose_name="Processing origin")

    reservation = models.ForeignKey(Reservation, on_delete=models.PROTECT, blank=True, null=True,
                                    related_name="paiements")

    booking = models.ForeignKey("booking.Booking", on_delete=models.PROTECT, blank=True, null=True, related_name="paiements")

    QRCODE, API_BILLETTERIE, FRONT_BILLETTERIE, FRONT_CROWDS, INVOICE, TRANSFERT = 'Q', 'B', 'F', 'C', 'I', 'T'
    SOURCE_CHOICES = (
        (QRCODE, _('From QR code scan')),  # ancien api. A virer ?
        (API_BILLETTERIE, _('From API')),
        (FRONT_BILLETTERIE, _('From ticketing app')),
        (FRONT_CROWDS, _('From Crowds app')),
        (INVOICE, _('From invoice')),
        (TRANSFERT, _('Stripe Transfert')),

    )
    source = models.CharField(max_length=1, choices=SOURCE_CHOICES, default=API_BILLETTERIE,
                              verbose_name="Order source")

    fedow_transactions = models.ManyToManyField(FedowTransaction, blank=True, related_name="paiement_stripe")

    # La vente d'origine de ce paiement (BaseBillet/models_vente.py), posée à l'ouverture
    # du checkout. Un paiement Stripe = une vente d'origine, plus ses avoirs éventuels.
    # Les ventes AVOIR d'un remboursement ne sont PAS rangées ici : elles pointent vers
    # la vente d'origine par `vente_liee`.
    # / The original sale of this payment. Credit-note sales are NOT stored here.
    vente = models.ForeignKey(
        "BaseBillet.Vente",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="paiements_stripe",
        verbose_name=_("Vente d'origine"),
    )

    # Le montant réellement encaissé, en centimes, tel que Stripe le renvoie.
    # C'est la source du montant du règlement Stripe.
    # / The amount really collected, in cents, as returned by Stripe.
    montant_encaisse = models.IntegerField(
        null=True,
        blank=True,
        verbose_name=_("Montant encaissé (centimes)"),
    )

    # Le moyen de ce paiement : carte (SN), prélèvement SEPA (SP), abonnement (SR).
    # C'est la seule source du moyen d'un règlement Stripe et du courriel « SEPA en
    # attente ». Posé par update_checkout_status() (SN, SP) et par la création du
    # paiement d'une facture d'abonnement (SR, PaiementStripe/views.py).
    # / The method of this payment. Set by update_checkout_status() and by the
    # subscription invoice payment creation.
    moyen = models.CharField(
        max_length=2,
        choices=[
            (PaymentMethod.STRIPE_NOFED.value, PaymentMethod.STRIPE_NOFED.label),
            (PaymentMethod.STRIPE_SEPA_NOFED.value, PaymentMethod.STRIPE_SEPA_NOFED.label),
            (PaymentMethod.STRIPE_RECURENT.value, PaymentMethod.STRIPE_RECURENT.label),
        ],
        null=True,
        blank=True,
        verbose_name=_("Moyen de paiement Stripe"),
    )

    def is_fully_refunded(self):
        # If total is 0, the paiement is totally refunded
        if self.total() == 0:
            return True

        # Else the paiement is fully refunded
        return False

    def total(self):
        """
        Le total du paiement, en euros (Decimal) : la somme des nets vendus
        (`total_ttc`) de ses lignes, remboursements compris (négatifs). Un transfert de
        compte Stripe lit son montant dans le message de Stripe.
        Le montant réellement encaissé par Stripe est `montant_encaisse` : une ligne
        « écart d'encaissement » n'a pas de paiement Stripe.
        / Payment total in euros: sum of the lines' net sold, refunds included. A
        Stripe account transfer reads its payload. The collected amount is
        `montant_encaisse`.

        Lu par `is_fully_refunded`, les mails d'échec et de refus de paiement
        (BaseBillet/tasks.py) et la facture (invoice.html).
        / Read by is_fully_refunded, the failure mails and the invoice.
        """
        if self.source == self.TRANSFERT:  # c'est un transfert de compte stripe
            payload = json.loads(self.metadata_stripe)
            return dround(payload["data"]["object"]["amount"])

        total = 0
        for ligne in self.lignearticles.all():
            total += ligne.total_ttc
        return dround(total)

    def uuid_8(self):
        return f"{self.uuid}".partition('-')[0]

    def invoice_number(self):
        date = self.order_date.strftime('%y%m%d')
        return f"{date}-{self.uuid_8()}"

    def __str__(self):
        return self.uuid_8()

    def articles(self):
        """
        Les articles du paiement en une phrase : « produit / tarif / net vendu€ »,
        séparés par « - ». Le montant est le net vendu de la ligne (`total_ttc`).
        / The payment's items in one sentence; the amount is the line's net sold.
        """
        textes_des_articles = []
        for ligne in self.lignearticles.all():
            nom_du_produit = ligne.pricesold.productsold.product.name
            nom_du_tarif = ligne.pricesold.price.name
            textes_des_articles.append(
                f"{nom_du_produit} / {nom_du_tarif} / {dround(ligne.total_ttc)}€"
            )
        return " - ".join(textes_des_articles)

    def get_checkout_session(self):
        self.config = Configuration.get_solo()
        # stripe.api_key = config.get_stripe_api()
        stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
        checkout_session = stripe.checkout.Session.retrieve(
            self.checkout_session_id_stripe,
            stripe_account=self.config.get_stripe_connect_account()
        )
        return checkout_session

    def update_checkout_status(self) -> str:
        """
        Fonction qui met à jour le statut juste après le webhook stripe de paiement reçu.
        """

        self.refresh_from_db()

        if self.status == Paiement_stripe.VALID:
            return self.status

        if self.traitement_en_cours:
            return self.status

        checkout_session = self.get_checkout_session()
        metadata = checkout_session.metadata

        # On vérifie le moyen de paiement. C'est peut être un SEPA
        if checkout_session.get('payment_method_types'):
            logger.info(f"checkout_session.get('payment_method_types') : {checkout_session.get('payment_method_types')}")
            if 'sepa_debit' in checkout_session.get('payment_method_types'):
                logger.info(f"sepa_debit detected")

                # uniquement si paiement direct.
                payment_intent_id = checkout_session.get('payment_intent')
                if payment_intent_id:
                    logger.info(f"payment_intent_id : {payment_intent_id}")
                    payment_intent = stripe.PaymentIntent.retrieve(
                        payment_intent_id,
                        stripe_account=self.config.get_stripe_connect_account()
                    )
                    if 'sepa_debit' in payment_intent.get(
                            'payment_method_options') and 'sepa_debit' in payment_intent.get('payment_method_types'):
                        self.lignearticles.update(payment_method=PaymentMethod.STRIPE_SEPA_NOFED)
                        logger.info(f"lignearticles set to PaymentMethod.STRIPE_SEPA_NOFED : {self.lignearticles}")
                        # Le moyen est aussi posé sur le paiement, enregistré par le save() final.
                        # / The method is also set on the payment, saved by the final save().
                        self.moyen = PaymentMethod.STRIPE_SEPA_NOFED

                # Pour subscription :
                # On ne lit l'abonnement que s'il existe deja cote Stripe.
                # Sur un retour navigateur trop precoce (F5, success_url avant
                # finalisation de la session par Stripe), checkout_session.subscription
                # vaut None : on saute cette passe, le webhook fera le traitement.
                # / Only read the subscription if Stripe already created it.
                # / On an early browser return it is None: skip, the webhook handles it.
                elif checkout_session.mode == 'subscription' and checkout_session.subscription:
                    subscription_stripe = stripe.Subscription.retrieve(
                        checkout_session.subscription,
                        stripe_account=self.config.get_stripe_connect_account()
                    )
                    paiement_method = stripe.PaymentMethod.retrieve(
                        subscription_stripe.default_payment_method,
                        stripe_account=self.config.get_stripe_connect_account(),
                    )
                    if paiement_method.type == 'sepa_debit':
                        self.lignearticles.update(payment_method=PaymentMethod.STRIPE_SEPA_NOFED)
                        # Le moyen est aussi posé sur le paiement, enregistré par le save() final.
                        # / The method is also set on the payment, saved by the final save().
                        self.moyen = PaymentMethod.STRIPE_SEPA_NOFED



        # Pas payé, on le met en attente
        if checkout_session.payment_status == "unpaid":
            self.status = Paiement_stripe.PENDING
            # Si le paiement est expiré
            if datetime.now().timestamp() > checkout_session.expires_at:
                self.status = Paiement_stripe.EXPIRE

        elif checkout_session.payment_status == "paid":
            # Cas particulier abonnement : Stripe peut renvoyer payment_status="paid"
            # alors que l'objet subscription n'est pas encore rattache a la session
            # (retour navigateur trop precoce / micro-decalage de propagation Stripe).
            # Il ne faut PAS figer le paiement dans ce cas : la garde
            # "if self.traitement_en_cours: return" en tete de methode empecherait
            # ensuite le webhook de finaliser, et self.subscription resterait vide a vie.
            # / Stripe may report "paid" before the subscription object is attached.
            # / Do not lock the payment then: the webhook must still be able to finalize it.
            subscription_attendue_mais_absente = (
                checkout_session.mode == 'subscription'
                and not checkout_session.subscription
            )

            if subscription_attendue_mais_absente:
                # On reste en attente : etat recuperable. Le webhook (ou un rechargement
                # ulterieur de la page de retour) finalisera quand l'abonnement sera rattache.
                # On loggue pour souligner l'anomalie sans bloquer l'utilisateur.
                # / Stay pending: recoverable. The webhook will finalize once the sub exists.
                logger.warning(
                    f"Checkout {self.uuid} : payment_status=paid mais subscription "
                    f"absente cote Stripe. Reste PENDING, le webhook finalisera."
                )
                self.status = Paiement_stripe.PENDING

            else:
                self.status = Paiement_stripe.PAID
                self.last_action = timezone.now()
                self.traitement_en_cours = True

                # Le montant réellement encaissé, en centimes, tel que Stripe l'annonce
                # (jamais le total du catalogue). Posé AVANT le save() final : ce save()
                # déclenche la transition vers PAID (pre_save), qui doit trouver le
                # montant déjà posé.
                # / The amount really collected, in cents, as Stripe announces it. Set
                # BEFORE the final save(), which triggers the PAID transition (pre_save).
                self.montant_encaisse = checkout_session.amount_total

                # Paiement constaté payé : s'il n'a pas été reconnu comme un SEPA plus
                # haut (ni à un passage précédent), c'est un paiement par carte.
                # / Payment seen as paid: card, unless it was recognised as SEPA.
                paiement_reconnu_comme_sepa = self.moyen == PaymentMethod.STRIPE_SEPA_NOFED
                if not paiement_reconnu_comme_sepa:
                    self.moyen = PaymentMethod.STRIPE_NOFED

                # Dans le cas d'un nouvel abonnement, on enregistre le numero
                # d'abonnement stripe et sa facture. On est ici certain que la
                # subscription existe (sinon on serait dans la branche ci-dessus).
                # / New subscription: store stripe subscription id and invoice.
                if checkout_session.mode == 'subscription':
                    self.subscription = checkout_session.subscription
                    # La récurrence max est géré dans le webhook de renouvellement : BaseBillet.triggers.update_membership_state_after_stripe_paiement
                    # Ajout des metadata du checkout pour les futurs webhook de renouvellement
                    subscription = stripe.Subscription.modify(
                        f"{checkout_session.subscription}",
                        stripe_account=Configuration.get_solo().get_stripe_connect_account(),
                        metadata=metadata,
                    )
                    self.invoice_stripe = subscription.latest_invoice


        else:
            self.status = Paiement_stripe.CANCELED

        # Le checkout est soumis mais le débit n'est pas encore confirmé (cas SEPA,
        # jusqu'à 14 jours) : l'adhésion passe en "paiement soumis" pour que son lien
        # de paiement ne génère plus de checkout, donc pas de 2e prélèvement.
        # `status == "complete"` est INDISPENSABLE : cancel_url pointe sur la même URL
        # que success_url (cf. BaseBillet.validators), donc un clic sur "retour" depuis
        # Stripe passe ici avec une session "open", alors que rien n'a été payé. Le
        # statut Paiement_stripe vaut PENDING dès la création du checkout : il ne
        # distingue pas les deux cas.
        # / SEPA: membership moves to "payment pending" so its link stops creating
        #   checkouts. "complete" is REQUIRED — cancel_url equals success_url.
        if self.status == Paiement_stripe.PENDING and checkout_session.status == "complete":
            for membership in self.membership.filter(status=Membership.ADMIN_VALID):
                membership.status = Membership.PAYMENT_PENDING
                membership.save(update_fields=['status'])

        # le .save() lance le process BaseBillet.triggers.TRIGGER_LigneArticlePaid_ActionByCategorie
        # qui modifie le status de chaque ligne

        # si validé par le serveur cashless, alors la ligne sera VALID.
        # Si toute les lignes sont VALID, le paiement_stripe sera aussi VALID
        # grace au post_save BaseBillet.models.check_status_stripe

        # Reservation.VALID lorsque le mail est envoyé et non en erreur
        # dict() et json.dumps sans indent : str() d'un objet Stripe est un JSON indente,
        # sur plusieurs lignes, que la supervision coupe en morceaux.
        # / dict() and json.dumps without indent: str() of a Stripe object is multi-line.
        logger.info(f"Update status stripe metadata : {json.dumps(dict(metadata))}")
        self.save()
        return self.status

    class Meta:
        verbose_name = _('Stripe payment')
        verbose_name_plural = _('Stripe payments')


class LigneArticle(models.Model):
    # editable=False est INDISPENSABLE à l'admin : les tableaux de lignes (fiches
    # adhésion et vente) sont en lecture seule. Django n'y écrit l'identifiant caché
    # de chaque ligne que si la clé n'est pas éditable. Sans lui, une fiche réaffichée
    # après une erreur de saisie fabrique des lignes vides et plante.
    # / editable=False is REQUIRED by the admin: read-only inlines only write each
    # line's hidden id when the pk is not editable.
    uuid = models.UUIDField(primary_key=True, db_index=True, default=uuid.uuid4, editable=False)
    datetime = models.DateTimeField(auto_now_add=True, verbose_name=_("Date et heure"))

    # L'objet price sold. Contient l'id Stripe
    pricesold = models.ForeignKey(PriceSold, on_delete=models.CASCADE, verbose_name=_("Product sold"))

    qty = models.DecimalField(max_digits=12, decimal_places=6)
    amount = models.IntegerField(default=0, verbose_name=_("Value"))  # Centimes en entier (50.10€ = 5010)

    vat = models.DecimalField(max_digits=4, decimal_places=2, default=0, verbose_name=_("VAT"))
    promotional_code = models.ForeignKey(PromotionalCode, on_delete=models.PROTECT, blank=True, null=True,
                                         verbose_name=_("Promotional code"), related_name="lignearticles")


    paiement_stripe = models.ForeignKey(Paiement_stripe, on_delete=models.PROTECT, blank=True, null=True,
                                        related_name="lignearticles")
    # Lien direct vers la reservation (nullable : adhesions, QR, NFC, crowdfunding n'ont pas de reservation)
    # / Direct link to reservation (nullable: memberships, QR, NFC, crowdfunding have no reservation)
    reservation = models.ForeignKey("Reservation", on_delete=models.PROTECT, blank=True, null=True,
                                     related_name="lignearticles", verbose_name=_("Reservation"))
    membership = models.ForeignKey("Membership", on_delete=models.PROTECT, blank=True, null=True,
                                   verbose_name=_("Linked subscription"), related_name="lignearticles")
    booking = models.ForeignKey("booking.Booking", on_delete=models.PROTECT, blank=True, null=True,
                                   verbose_name=_("Resources reservation"), related_name="lignearticles")


    ### INFO DE PAIEMENT
    sale_origin = models.CharField(max_length=2, choices=SaleOrigin.choices, default=SaleOrigin.LESPASS,
                                   verbose_name=_("Payment source"))
    payment_method = models.CharField(max_length=2, choices=PaymentMethod.choices, blank=True, null=True,
                                      verbose_name=_("Payment method"))
    asset = models.UUIDField(blank=True, null=True, verbose_name=_("Asset"))
    carte = models.ForeignKey(CarteCashless, on_delete=models.PROTECT, blank=True, null=True)
    wallet = models.ForeignKey("AuthBillet.Wallet", blank=True, null=True, on_delete=models.PROTECT,
                               verbose_name=_("Wallet from"))

    CANCELED, REFUNDED, CREATED = 'C', 'R', 'O',
    UNPAID, PAID, FREERES = 'U', 'P', 'F'
    VALID, FAILED = 'V', 'D'
    CREDIT_NOTE = 'N'  # Avoir comptable / Accounting credit note

    TYPE_CHOICES = [
        (CANCELED, _('Cancelled')),
        (REFUNDED, _('Refunded')),
        (CREDIT_NOTE, _('Credit note')),  # Avoir
        (CREATED, _('Not sent to payment')),
        (UNPAID, _('Not paid')),
        (FREERES, _('Free booking')),
        (PAID, _('Paid but not confirmed')),
        (VALID, _('Confirmed')),
        (FAILED, _('Failed')),
    ]

    status = models.CharField(max_length=3, choices=TYPE_CHOICES, default=CREATED,
                              verbose_name=_("Product entry status"))

    sended_to_laboutik = models.BooleanField(default=False, verbose_name=_("Sended to LaBoutik"))

    metadata = models.JSONField(blank=True, null=True)

    # Cle d'idempotence fournie par le client (header Idempotency-Key de l'API).
    # Sert a empecher les double-credits : une meme cle = une seule ligne.
    # NULL pour toutes les ventes classiques (billets, adhesions, POS) : la
    # contrainte d'unicite ne s'applique qu'aux lignes qui portent une cle.
    # / Client-provided idempotency key (API Idempotency-Key header). Prevents
    # double credits: one key = one line. NULL for all classic sales; the
    # unique constraint only applies to lines that carry a key.
    idempotency_key = models.CharField(
        max_length=255, blank=True, null=True, db_index=True,
        verbose_name=_("Idempotency key"),
    )

    # Avoir : lien vers la ligne originale / Credit note: link to original line
    credit_note_for = models.ForeignKey(
        'self', on_delete=models.PROTECT, blank=True, null=True,
        related_name='credit_notes',
        verbose_name=_("Credit note for"),  # Avoir pour
    )

    # Point de vente d'ou provient cette vente
    # / Point of sale where this sale originated
    point_de_vente = models.ForeignKey(
        "laboutik.PointDeVente",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="lignes_articles",
        verbose_name=_("Point of sale"),
        help_text=_(
            "Point de vente ou cette vente a ete realisee. "
            "/ Point of sale where this sale was made."
        ),
    )
    # Identifiant de transaction — regroupe les lignes d'un meme paiement.
    # Toutes les LigneArticle creees dans un meme paiement partagent ce UUID.
    # Permet de reconstruire un ticket pour re-impression.
    # / Transaction ID — groups lines from the same payment.
    # All LigneArticle created in one payment share this UUID.
    # Allows reconstructing a ticket for reprinting.
    uuid_transaction = models.UUIDField(
        blank=True,
        null=True,
        db_index=True,
        verbose_name=_("Transaction ID"),
        help_text=_("Groups all lines from the same payment for reprinting."),
    )
    # --- Chainage HMAC-SHA256 (conformite LNE exigence 8) ---
    # Chaque ligne est chainee avec la precedente via HMAC.
    # La cle secrete est par tenant (LaboutikConfiguration.hmac_key).
    # / HMAC-SHA256 chaining (LNE compliance requirement 8).
    # Each line is chained with the previous one via HMAC.
    # Secret key is per tenant (LaboutikConfiguration.hmac_key).
    hmac_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name=_("HMAC hash"),
        help_text=_(
            "HMAC-SHA256 de cette ligne, chainee avec la precedente. "
            "/ HMAC-SHA256 of this line, chained with the previous one."
        ),
    )
    previous_hmac = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name=_("Previous HMAC"),
        help_text=_(
            "HMAC de la LigneArticle precedente dans la chaine. "
            "/ HMAC of the previous LigneArticle in the chain."
        ),
    )
    # --- Donnee elementaire HT (conformite LNE exigence 3) ---
    # Le referentiel LNE exige le total HT comme donnee elementaire,
    # pas seulement comme valeur calculee.
    # / LNE requirement 3: HT must be stored as elementary data,
    # not just computed.
    total_ht = models.IntegerField(
        default=0,
        verbose_name=_("Total HT (cents)"),
        help_text=_(
            "Total hors taxes en centimes. "
            "Calcule : TTC / (1 + taux_tva/100). "
            "/ Total excluding tax in cents. "
            "Computed: TTC / (1 + vat_rate/100)."
        ),
    )
    # Quantite saisie par le caissier pour les ventes au poids/volume (en unite stock : g ou cl).
    # Null pour les ventes classiques (tarif fixe ou prix libre).
    # Donnee elementaire LNE (exigence 3) : necessaire au calcul du total HT.
    # / Weight/volume entered by cashier for weight-based sales (in stock unit: g or cl).
    # Null for standard sales (fixed or free price).
    # LNE elementary data (requirement 3): necessary to compute total excl. tax.
    weight_quantity = models.IntegerField(
        null=True,
        blank=True,
        verbose_name=_("Quantity by weight/volume"),
        help_text=_(
            "Amount entered by cashier in stock unit (g or cl). "
            "Null for standard sales."
        ),
    )

    # --- Montants de l'article, en centimes entiers, et sa vente ---
    # L'argent est écrit une seule fois, en centimes entiers, par la formule unique
    # `calculer_montants_article` (BaseBillet/services_vente.py), puis additionné.
    # Deux contraintes de base (Meta ci-dessous) refusent des montants qui ne se
    # tiennent pas, même écrits hors du service.
    # / Integer amounts of the item, written once by the single formula, then summed.

    # La vente de cet article (BaseBillet/models_vente.py). Vide pour une ligne qui n'a
    # pas été écrite par le service de vente (BaseBillet/services_vente.py).
    # / The sale of this item. Empty for a line not written by the sale service.
    vente = models.ForeignKey(
        "BaseBillet.Vente",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="articles",
        verbose_name=_("Vente"),
    )
    # Prix unitaire × quantité, arrondi une fois (demi-haut).
    # / Unit price × quantity, rounded once (half-up).
    total_catalogue = models.IntegerField(
        default=0,
        verbose_name=_("Total catalogue (centimes)"),
    )
    # Les centimes offerts sur cet article (bouton OFFRIR, recharge cadeau). Les jetons
    # cadeau dépensés ne sont pas de l'offert : voir `part_en_jetons`.
    # / The cents offered on this item. Spent gift tokens are not offered.
    part_offerte = models.IntegerField(
        default=0,
        verbose_name=_("Part offerte (centimes)"),
    )

    class SourceOffert(models.TextChoices):
        # OFFRIR : bouton du gérant, ou recharge cadeau émise.
        # JETONS : monnaie cadeau des bénévoles (LG).
        # / OFFRIR: manager button or gift top-up. JETONS: volunteers' gift currency.
        OFFRIR = "OFFRIR", _("Offert par le lieu")
        JETONS = "JETONS", _("Jetons cadeau")

    source_offert = models.CharField(
        max_length=10,
        choices=SourceOffert.choices,
        blank=True,
        default="",
        verbose_name=_("Source de l'offert"),
    )
    # La part du net payée en jetons cadeau (monnaie des bénévoles, moyen LG). Un jeton
    # dépensé est une vente ordinaire, dans le chiffre d'affaires, hors TVA (D8 bis) :
    # ce n'est PAS de l'offert. La TVA de la ligne porte sur le reste (net − jetons).
    # Entre 0 et le net (entre le net et 0 pour un avoir) ; 0 hors chiffre d'affaires.
    # / The part of the net paid in gift tokens: an ordinary sale without VAT, not an
    # offered part. The line's VAT is on the remainder.
    part_en_jetons = models.IntegerField(
        default=0,
        verbose_name=_("Part payée en jetons (centimes)"),
        help_text=_(
            "Centimes du net vendu payés en jetons cadeau. Cette part est vendue "
            "hors TVA ; la TVA de l'article porte sur le reste."
        ),
    )
    # Net vendu = total catalogue − part offerte.
    # / Net sold = catalogue total − offered part.
    total_ttc = models.IntegerField(
        default=0,
        verbose_name=_("Net vendu TTC (centimes)"),
    )
    # TVA de la ligne = net vendu − HT (jamais calculée à part).
    # / Line VAT = net − excl. tax (never computed on its own).
    total_tva = models.IntegerField(
        default=0,
        verbose_name=_("Total TVA (centimes)"),
    )
    # Coût d'achat figé à la vente : quantité réelle × prix d'achat du produit.
    # Vide quand le prix d'achat est inconnu (0) : ce n'est pas un coût nul.
    # / Purchase cost frozen at sale time. Empty when the purchase price is unknown.
    cout_achat = models.IntegerField(
        null=True,
        blank=True,
        verbose_name=_("Coût d'achat (centimes)"),
    )
    # Figé à la vente : vrai pour une recharge cashless (et les autres opérations hors
    # chiffre d'affaires). Le rapport lit ce champ, il ne recalcule pas la règle depuis
    # le produit.
    # / Frozen at sale time: true for a cashless top-up. Reports read this field.
    hors_chiffre_affaires = models.BooleanField(
        default=False,
        verbose_name=_("Hors chiffre d'affaires"),
    )

    class Meta:
        ordering = ('-datetime',)
        constraints = [
            # Unicite de la cle d'idempotence, uniquement quand elle est presente.
            # Le schema etant isole par tenant, l'unicite est de fait par tenant.
            # / Idempotency key uniqueness, only when present. Schema is isolated
            # per tenant, so uniqueness is effectively per tenant.
            models.UniqueConstraint(
                fields=['idempotency_key'],
                condition=Q(idempotency_key__isnull=False),
                name='unique_lignearticle_idempotency_key',
            ),
            # Le net vendu vaut toujours « catalogue − offert », pour toutes les lignes.
            # / Net sold always equals catalogue − offered, for every line.
            models.CheckConstraint(
                check=Q(total_ttc=F('total_catalogue') - F('part_offerte')),
                name='lignearticle_ttc_egal_catalogue_moins_offert',
            ),
            # « HT + TVA = net vendu », seulement pour une ligne rattachée à une vente.
            # Des lignes plus anciennes portent un `total_ht` sans `total_ttc` : la
            # condition sur `vente` les laisse passer tant que `vente` peut être vide.
            # / HT + VAT = net, only for a line attached to a sale: older lines carry a
            # total_ht without total_ttc.
            models.CheckConstraint(
                check=Q(vente__isnull=True) | Q(total_ttc=F('total_ht') + F('total_tva')),
                name='lignearticle_ht_plus_tva_egal_ttc_si_vente',
            ),
            # La part payée en jetons reste entre 0 et le net vendu, du même signe que
            # lui (un avoir a un net négatif) ; elle vaut 0 sur une ligne hors chiffre
            # d'affaires (une recharge n'est pas une vente).
            # / The token part stays between 0 and the net, same sign; 0 off revenue.
            models.CheckConstraint(
                check=(
                    (
                        Q(total_ttc__gte=0)
                        & Q(part_en_jetons__gte=0)
                        & Q(part_en_jetons__lte=F('total_ttc'))
                    )
                    | (
                        Q(total_ttc__lt=0)
                        & Q(part_en_jetons__lte=0)
                        & Q(part_en_jetons__gte=F('total_ttc'))
                    )
                )
                & (Q(hors_chiffre_affaires=False) | Q(part_en_jetons=0)),
                name='lignearticle_part_en_jetons_entre_zero_et_le_net',
            ),
        ]

    def uuid_8(self):
        return f"{self.uuid}".partition('-')[0]

    def __str__(self):
        return self.uuid_8()

    # -- TVA auto-fill on creation only --
    def _compute_default_vat(self) -> Decimal:
        """
        Determine default VAT for this line from related Product TVA if available,
        otherwise fallback to global configuration, else 0.00.
        """
        # Une ligne offerte (FREE) ou payee en points / temps (NON_MONETAIRE)
        # n'est pas une vente en argent : pas de TVA. Sans cette regle, save()
        # pose la TVA du produit sur une ligne creee sans TVA, et l'archive
        # fiscale exporterait une TVA inventee.
        # Limite : la regle joue a la CREATION seulement, et pas si l'appelant
        # passe lui-meme une TVA non nulle.
        # / A gifted or points/time line is not a money sale: no VAT (on creation only).
        if self.payment_method in (PaymentMethod.FREE, PaymentMethod.NON_MONETAIRE):
            return Decimal("0.00")

        # 1) Product TVA via PriceSold -> ProductSold -> Product
        try:
            if self.pricesold and self.pricesold.productsold and self.pricesold.productsold.product:
                product = self.pricesold.productsold.product
                if getattr(product, 'tva', None):
                    return Decimal(product.tva.tva_rate)
        except Exception:
            pass

        # 2) Fallback to Configuration default VAT
        try:
            return Decimal(Configuration.get_solo().vat_taxe)
        except Exception:
            return Decimal('0.00')

    def save(self, *args, **kwargs):
        # Garde d'immutabilité : une ligne d'une vente REGLEE (en base) refuse tout
        # changement de son argent, de son tarif vendu et de sa vente. Les autres champs
        # restent libres : la machine à statuts (`status`) et les tâches Celery
        # (`sended_to_laboutik`, `metadata`, liens `reservation` / `membership` /
        # `booking`) les écrivent encore après la vente.
        # `.update()` ne passe pas par `save()` : l'empreinte de la vente couvre ce cas.
        # La suppression d'une ligne réglée est refusée par la garde `pre_delete`
        # juste après cette classe (`refuser_la_suppression_d_un_article_d_une_vente_reglee`).
        # / Immutability guard: a line of a SETTLED sale refuses money changes. Status
        # and task fields stay free. .update() is covered by the sale fingerprint.
        # Deleting a settled line is refused by the pre_delete guard after this class.
        ligne_deja_en_base = not self._state.adding
        if ligne_deja_en_base:
            # Import local : `models_vente` importe ce fichier à son chargement.
            # / Local import: models_vente imports this file when it loads.
            from BaseBillet.models_vente import Vente

            champs_figes_d_une_ligne_reglee = [
                'amount', 'qty', 'vat',
                'total_catalogue', 'part_offerte', 'part_en_jetons',
                'total_ttc', 'total_ht', 'total_tva',
                'pricesold_id', 'vente_id',
            ]
            # On relit la ligne EN BASE : sa vente d'aujourd'hui et ses valeurs figées.
            # / Read the line back from the database: its current sale and frozen values.
            ligne_en_base = LigneArticle.objects.filter(pk=self.pk).values(
                'vente__statut', *champs_figes_d_une_ligne_reglee
            ).first()
            ligne_d_une_vente_reglee = (
                ligne_en_base is not None
                and ligne_en_base['vente__statut'] == Vente.Statut.REGLEE
            )
            if ligne_d_une_vente_reglee:
                champs_modifies = []
                for nom_du_champ in champs_figes_d_une_ligne_reglee:
                    valeur_en_base = ligne_en_base[nom_du_champ]
                    valeur_en_memoire = getattr(self, nom_du_champ)

                    # Un champ décimal se compare tel que la base le stocke. En mémoire,
                    # `qty` peut porter 28 décimales (Decimal(500) / Decimal(350)) ; la
                    # colonne n'en garde que `decimal_places` (6). Django passe la valeur
                    # brute à PostgreSQL, qui l'arrondit à ses décimales, 0,5 s'éloignant
                    # de zéro. On fait le même arrondi : `to_python()` (Django) rend un
                    # Decimal, puis `quantize` à `decimal_places` en ROUND_HALF_UP (en
                    # Python, 0,5 s'éloigne aussi de zéro). Sans cet arrondi, un `save()`
                    # du statut sur l'instance rendue par le service est refusé à tort.
                    # Les champs entiers et les clés étrangères se comparent tels quels.
                    # / A decimal field is compared as the database stores it: rounded
                    # to its decimal_places, half away from zero, like PostgreSQL.
                    champ_du_modele = LigneArticle._meta.get_field(nom_du_champ)
                    champ_decimal = isinstance(champ_du_modele, models.DecimalField)
                    if champ_decimal and valeur_en_memoire is not None:
                        pas_de_la_colonne = Decimal(1).scaleb(
                            -champ_du_modele.decimal_places
                        )
                        valeur_en_memoire = champ_du_modele.to_python(
                            valeur_en_memoire
                        ).quantize(pas_de_la_colonne, rounding=ROUND_HALF_UP)

                    if valeur_en_memoire != valeur_en_base:
                        champs_modifies.append(nom_du_champ)
                if champs_modifies:
                    raise ValueError(
                        f"La ligne {self.uuid} appartient à une vente réglée : ces "
                        f"champs ne peuvent plus changer : {', '.join(champs_modifies)}."
                    )

        # Le service de vente (BaseBillet/services_vente.py) pose `_tva_explicite = True`
        # avant de créer la ligne : sa TVA, même 0 (recharge), est alors gardée telle
        # quelle. Les autres producteurs ne passent souvent pas `vat` : ils gardent la
        # TVA par défaut ci-dessous. Le champ `vat` vaut 0 par défaut, jamais None : on ne
        # peut donc pas distinguer « 0 voulu » de « non fourni » sans ce marqueur.
        # / The sale service sets `_tva_explicite = True`: its VAT, even 0, is kept.
        tva_posee_par_le_service_de_vente = getattr(self, '_tva_explicite', False)

        # Run only on creation; do not impact updates
        if getattr(self._state, 'adding', False) and not tva_posee_par_le_service_de_vente:
            try:
                current_vat = Decimal(self.vat) if self.vat is not None else None
            except Exception:
                current_vat = None

            if current_vat is None or current_vat == Decimal('0.00'):
                self.vat = self._compute_default_vat()

        super().save(*args, **kwargs)

    def total(self) -> int:
        """
        Montant de la ligne en centimes : prix unitaire x quantite, ARRONDI au
        centime le plus proche (0,5 → 1, comme Round() de PostgreSQL dans les
        rapports). Jamais tronque : une quantite repartie sur deux moyens de
        paiement (6 decimales) donne 499,99985 centimes, qui valent 500.
        / Line amount in cents: unit price x qty, ROUNDED half-up, never truncated.
        """
        montant_exact = Decimal(self.amount) * Decimal(self.qty)
        return int(montant_exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    def total_decimal(self):
        """
        Le net vendu de la ligne (`total_ttc`), en euros. Lu par la facture d'adhésion
        (invoice.html), le formulaire d'annulation d'adhésion (cancel_form.html) et
        l'onglet des ventes de la fiche adhésion (Administration/admin_tenant.py).
        / The line's net sold, in euros. Read by the invoice, the membership
        cancellation form and the membership sales tab.
        """
        return dround(self.total_ttc)

    def moyens_de_paiement_de_sa_vente(self):
        """
        « Payé comment » : les noms des moyens nets de la vente de la ligne, après ses
        corrections, sans l'offert (`noms_des_moyens_nets_de_la_vente`,
        laboutik/affichage_des_ventes.py, la seule règle). Liste vide pour une ligne
        sans vente. Sert à AFFICHER ; une décision lit le règlement elle-même.
        Un règlement cashless s'écrit par le nom de son moyen : les noms des monnaies
        demanderaient des requêtes par ligne.
        / "Paid how": the net method names of the line's sale (single rule in
        laboutik/affichage_des_ventes.py). Empty without a sale. Display only.

        Lu par la fiche utilisateur, la liste des ventes et l'onglet des ventes de la
        fiche adhésion (Administration/admin_tenant.py), et l'export des lignes
        (Administration/importers/lignearticle_exporter.py). Précharger `vente`,
        `vente__reglements` et `vente__ventes_derivees__reglements` évite des requêtes
        par ligne.
        / Read by the admin screens and the lines export. Prefetch the sale, its
        payments and its derived sales' payments.
        """
        # Import local INDISPENSABLE : laboutik/affichage_des_ventes.py importe ce
        # module au chargement (cycle).
        # / Required local import: that module imports this one when it loads.
        from laboutik.affichage_des_ventes import noms_des_moyens_nets_de_la_vente

        if self.vente_id is None:
            return []
        return noms_des_moyens_nets_de_la_vente(self.vente, {})

    def get_stripe_checkout_session(self):
        paiement_stripe = self.paiement_stripe
        checkout_session = paiement_stripe.get_checkout_session()
        return checkout_session

    def amount_decimal(self):
        return dround(self.amount)

    def status_stripe(self):
        if self.paiement_stripe:
            return self.paiement_stripe.status
        else:
            return _('No Stripe send')

    # def user_uuid_wallet(self):
    #     if self.paiement_stripe:
    #         user: "HumanUser" = self.paiement_stripe.user
    #         user.refresh_from_db()
    #         return user.wallet.uuid
    #     elif self.membership:
    #         user: "HumanUser" = self.membership.user
    #         user.refresh_from_db()
    #         return user.wallet.uuid
    #     return None

    def paiement_stripe_uuid(self):
        # LaBoutik récupère cet uuid comme commande
        # Si la vente à été prise dans l'admin, on prend l'uuid de l'objet
        if self.paiement_stripe:
            return f"{self.paiement_stripe.uuid}"
        return f"{self.uuid}"

    def user_email(self):
        # Vente liée à une réservation (billetterie, y compris vente via l'admin).
        # / Sale linked to a reservation (ticketing, including admin sale).
        if self.reservation and self.reservation.user_commande:
            return self.reservation.user_commande.email
        # Adhésion / Membership.
        if self.membership and self.membership.user:
            return self.membership.user.email
        # Paiement en ligne Stripe / Online Stripe payment.
        if self.paiement_stripe and self.paiement_stripe.user:
            return self.paiement_stripe.user.email
        return None


@receiver(pre_delete, sender=LigneArticle)
def refuser_la_suppression_d_un_article_d_une_vente_reglee(sender, instance, **kwargs):
    """
    Garde de suppression : un article d'une vente RÉGLÉE ne se supprime jamais.
    / Delete guard: an item of a SETTLED sale is never deleted.

    LOCALISATION : BaseBillet/models.py (à côté de la garde d'immutabilité de
    `LigneArticle.save()`, qui protège l'argent d'une ligne réglée).

    POURQUOI : une vente réglée est scellée. Son total est égal à la somme de ses
    articles et à la somme de ses règlements, et son empreinte LNE couvre ses articles.
    Supprimer un article casse cette égalité, rend l'empreinte fausse et fausse les
    rapports. Une erreur se corrige par un avoir, jamais en effaçant.
    / WHY: a settled sale is sealed (totals, LNE fingerprint, reports). A mistake is
    corrected by a credit note, never by deleting.

    `LigneArticle.objects.filter(...).delete()` passe aussi par ici : dès qu'un
    receveur `pre_delete` existe, Django n'efface plus en une seule requête, il envoie
    `pre_delete` pour chaque ligne. La suppression en cascade (un `PriceSold` effacé)
    aussi. Seul du SQL brut y échappe.
    / Queryset deletes and cascades also call pre_delete for each row. Only raw SQL
    escapes it.

    Un article d'une vente EN ATTENTE ou ANNULÉE, ou sans vente, se supprime toujours.
    On lit le statut EN BASE, pas celui de l'objet en mémoire.
    / An item of a pending or cancelled sale, or without a sale, can still be deleted.
    The status is read from the database.

    On lève `ProtectedError`, l'erreur de Django pour une suppression interdite
    (celle d'un `on_delete=PROTECT`) : le code qui gère déjà une suppression refusée
    la reconnaît.
    / Raises ProtectedError, Django's error for a forbidden delete.
    """
    article_sans_vente = instance.vente_id is None
    if article_sans_vente:
        return

    # Import local : `models_vente` importe ce fichier à son chargement.
    # / Local import: models_vente imports this file when it loads.
    from BaseBillet.models_vente import Vente

    vente_reglee = Vente.objects.filter(
        pk=instance.vente_id, statut=Vente.Statut.REGLEE
    ).first()
    if vente_reglee is None:
        return

    raise ProtectedError(
        f"L'article {instance.uuid} appartient à la vente réglée "
        f"{vente_reglee.pk} : il ne peut pas être supprimé. "
        f"Pour corriger une vente réglée, faire un avoir.",
        {vente_reglee},
    )


class Membership(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                             related_name='memberships', blank=True, null=True)
    annulee_le = models.DateTimeField(null=True, blank=True, editable=False, verbose_name=_("Annulée le"))
    price = models.ForeignKey(Price, on_delete=models.PROTECT, related_name='membership',
                              verbose_name=_('Product / price'),
                              null=True, blank=True)

    # FK optionnelle vers la commande qui regroupe cette adhésion avec d'autres
    # items (billets, autres adhésions). Nullable pour que les flows directs
    # existants (adhésion isolée via MembershipValidator) continuent de fonctionner.
    # / Optional FK to the order that groups this membership with other items
    # (tickets, other memberships). Nullable so that existing direct flows
    # (standalone membership via MembershipValidator) continue to work.
    commande = models.ForeignKey(
        "Commande",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        # Asymétrique avec Reservation.commande (related_name="reservations") :
        # "memberships" est déjà pris par le FK user → Membership.
        # / Asymmetric with Reservation.commande: "memberships" already taken by user FK.
        related_name="memberships_commande",
        verbose_name=_("Order"),
        help_text=_(
            "Renseignée uniquement si l'adhésion a été créée via un panier multi-items. "
            "/ Only set if the membership was created via a multi-item cart."
        ),
    )


    asset_fedow = models.UUIDField(null=True, blank=True)
    card_number = models.CharField(max_length=16, null=True, blank=True, verbose_name=_("Numéro de carte"))

    date_added = models.DateTimeField(auto_now_add=True, verbose_name=_('Date added'))

    last_contribution = models.DateTimeField(null=True, blank=True, verbose_name=_("Payment date"))
    first_contribution = models.DateTimeField(null=True, blank=True)  # utilisé dans le cas des iterations max
    max_iteration = models.IntegerField(null=True, blank=True)
    current_iteration = models.IntegerField(null=True, blank=True)

    last_action = models.DateTimeField(auto_now=True, verbose_name=_("Presence"))
    contribution_value = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                             verbose_name=_("Contribution"))

    payment_method = models.CharField(max_length=2, choices=PaymentMethod.choices, blank=True, null=True,
                                      verbose_name=_("Payment method"))

    deadline = models.DateTimeField(null=True, blank=True, verbose_name=_("End of current subscription"))

    first_name = models.CharField(
        db_index=True,
        max_length=200,
        verbose_name=_("First name"),
        null=True, blank=True
    )

    last_name = models.CharField(
        max_length=200,
        verbose_name=_("Last name"),
        null=True, blank=True
    )

    pseudo = models.CharField(max_length=50, null=True, blank=True)

    newsletter = models.BooleanField(
        default=False, verbose_name=_("I want to receive the collective's newsletter."))
    postal_code = models.IntegerField(null=True, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    phone = models.CharField(max_length=20, null=True, blank=True)
    commentaire = models.TextField(null=True, blank=True)

    # Dynamic membership form data
    custom_form = models.JSONField(null=True, blank=True, verbose_name=_('Custom Form'))

    ### Pour le cas des adhésions à validation manuelle
    # TODO: A VIRER, un seul state ?
    WAITING_PAYMENT, ADMIN_CANCELED, ADMIN_VALID, ADMIN_WAITING, PAID_BY_USER, NO_ADMIN_VALID = "WP", "CA", "VA", "WA", "PA", "AU"
    STATE_CHOICES = [
        (WAITING_PAYMENT, _("Waiting for payment")),
        (ADMIN_CANCELED, _('Cancelled')),
        (ADMIN_WAITING, _('Waiting for admin validation')),
        (ADMIN_VALID, _('Confirmed by admin, waiting for payment')),
        (PAID_BY_USER, _('Paid by user')),
        (NO_ADMIN_VALID, _('Confirmed by system')),
    ]
    state = models.CharField(max_length=2, choices=STATE_CHOICES, default=WAITING_PAYMENT,
                             verbose_name=_("State"))


    WAITING_PAYMENT = 'WP'
    ADMIN, IMPORT, LABOUTIK = 'D', 'I', 'L'
    ADMIN_WAITING, ADMIN_VALID = 'AW', 'AV'
    # Le membre a soumis son paiement (checkout validé) mais le débit n'est pas
    # encore confirmé. Cas typique : prélèvement SEPA, qui prend jusqu'à 14 jours.
    # Tant que l'adhésion est dans cet état, le lien de paiement ne doit plus
    # générer de nouveau checkout (protection contre les doubles prélèvements).
    # / Member submitted payment (checkout completed) but debit not confirmed yet.
    # Typical case: SEPA direct debit (up to 14 days). While in this state, the
    # payment link must not generate a new checkout (duplicate debit protection).
    PAYMENT_PENDING = 'PP'
    ONCE, AUTO =  'A', 'O'
    CANCELED, ADMIN_CANCELED = 'C', 'AC'

    # Adhésions engagées mais pas encore payées : elles n'ont PAS de deadline
    # (posée par TRIGGER_A au paiement) et doivent quand même compter dans
    # max_per_user, sinon la personne en relance une seconde et déclenche un 2e
    # prélèvement.
    # WAITING_PAYMENT est volontairement ABSENT : c'est l'état d'un checkout
    # Stripe ouvert, et rien ne purge les paniers abandonnés. Le compter
    # bloquerait à vie toute personne ayant fermé l'onglet Stripe. Le cas
    # "validation manuelle" est déjà couvert par ADMIN_WAITING (cf.
    # BaseBillet.validators : le statut est réécrit avant le premier save).
    # / Committed but unpaid memberships have no deadline yet and must still
    #   count towards max_per_user. WAITING_PAYMENT is excluded on purpose:
    #   abandoned Stripe carts are never purged, counting it would lock the
    #   person out forever.
    STATUTS_EN_COURS = [ADMIN_WAITING, ADMIN_VALID, PAYMENT_PENDING]

    STATUS_CHOICES = [
        (WAITING_PAYMENT, _("En attente de paiement")),

        (ADMIN, _("Créé via l'administration")),
        (IMPORT, _("Importé depuis un fichier")),
        (LABOUTIK, _('Créé via la caisse')),

        # Pour les validations manuelles
        (ADMIN_WAITING, _('En attente de validation par un admin')),
        (ADMIN_VALID, _('Confirmé par un admin, en attente de paiement')),
        (PAYMENT_PENDING, _('Paiement soumis, en attente de validation bancaire')),

        (ONCE, _('Payé en ligne')),
        (AUTO, _('Payé en ligne (récurrent)')),

        (CANCELED, _("Annulé par l'utilisateur")),
        (ADMIN_CANCELED, _('Annulé par un admin')),
    ]

    status = models.CharField(max_length=2, choices=STATUS_CHOICES, default=ONCE,
                              verbose_name=_("State"))

    stripe_paiement = models.ManyToManyField(Paiement_stripe, blank=True, related_name="membership")
    stripe_id_subscription = models.CharField(
        max_length=28,
        null=True, blank=True
    )

    last_stripe_invoice = models.CharField(
        max_length=278,
        null=True, blank=True
    )

    fedow_transactions = models.ManyToManyField(FedowTransaction, blank=True, related_name="membership")

    # Options
    option_generale = models.ManyToManyField(OptionGenerale,
                                             blank=True,
                                             related_name="membership_options")

    archiver = models.BooleanField(default=False)

    class Meta:
        # unique_together = ('user', 'price')
        verbose_name = _('Adhésion / Abonnement / Pass')
        verbose_name_plural = _('Adhésion / Abonnement / Pass')

    def email(self):
        self.user: "HumanUser"
        if self.user:
            return str(self.user.email).lower()
        if self.card_number:
            return _('Anonymous ') + self.card_number
        return f'Anonymous'

    def member_name(self):
        if self.pseudo:
            return self.pseudo
        return f"{self.last_name} {self.first_name}"

    def set_deadline(self):
        deadline = None
        dt = self.last_contribution
        tenant_tzinfo = Configuration.get_solo().get_tzinfo()
        if self.last_contribution and self.price:
            if self.price.subscription_type == Price.HOUR:
                deadline = dt + timedelta(hours=1)
            elif self.price.subscription_type == Price.DAY:
                deadline = dt + timedelta(days=1)
            elif self.price.subscription_type == Price.WEEK:
                deadline = dt + timedelta(weeks=1)
            elif self.price.subscription_type == Price.MONTH:
                deadline = dt + relativedelta(months=1)
            elif self.price.subscription_type == Price.CAL_MONTH:  # Valide uniquement jusqu'a la fin du mois en cours
                last_day = calendar.monthrange(dt.year, dt.month)[1]
                deadline = datetime(dt.year, dt.month, last_day, 23, 59, 59, 999999, tzinfo=tenant_tzinfo)
            elif self.price.subscription_type == Price.YEAR:
                deadline = dt + relativedelta(months=12)
            elif self.price.subscription_type == Price.CIVIL:
                # jusqu'au 31 decembre de cette année (tz-aware, fin de journée)
                deadline = datetime(dt.year, 12, 31, 23, 59, 59, 999999, tzinfo=tenant_tzinfo)
            elif self.price.subscription_type == Price.SCHOLAR:
                # Si la date de contribustion est avant septembre, alors on prend l'année de la contribution.
                if dt.month < 9:
                    year = dt.year
                # Si elle est après septembre, on prend l'année prochaine
                else:
                    year = dt.year + 1
                # Fin de l'année scolaire au 31 août 23:59:59.999999 (tz-aware)
                deadline = datetime(year, 8, 31, 23, 59, 59, 999999, tzinfo=tenant_tzinfo)
            elif self.price.subscription_type == Price.LIFE:
                deadline = dt + relativedelta(months=1200)

        self.deadline = deadline
        self.save()
        return deadline

    def get_deadline(self):
        if not self.deadline:
            return self.set_deadline()
        return self.deadline

    def get_iteration_end_date(self, dt0=None):
        # Si pas de récurrence, pas d'itération max
        if not self.price or not self.price.recurring_payment:
            return None

        iteration: int | None = getattr(self.price, 'iteration', None)
        if not iteration or iteration < 1:
            return None

        # Date de premier paiement
        if not dt0:  # peut être appellé avec l'argument lors du retour webhook de stripe
            dt0 = self.first_contribution
        if not dt0:
            return None

        # Pour calculer la date de fin de la dernière itération, on réplique
        # la logique de set_deadline, en l'appliquant sur la "dernière"
        # contribution théorique.
        tenant_tzinfo = Configuration.get_solo().get_tzinfo()

        # Raccourcis
        sub = self.price.subscription_type

        # Cas simples: on additionne la période "iteration" fois à la
        # première contribution (car set_deadline fait dt + période).
        if sub == Price.HOUR:
            return dt0 + timedelta(hours=iteration)
        if sub == Price.DAY:
            return dt0 + timedelta(days=iteration)
        if sub == Price.WEEK:
            return dt0 + timedelta(weeks=iteration)
        if sub == Price.MONTH:
            return dt0 + relativedelta(months=iteration)
        if sub == Price.YEAR:
            return dt0 + relativedelta(months=12 * iteration)

        # Cas spéciaux alignés sur set_deadline
        if sub == Price.CAL_MONTH:
            # Dernière contribution se produit le (iteration-1)-ième mois après dt0
            target = dt0 + relativedelta(months=iteration - 1)
            last_day = calendar.monthrange(target.year, target.month)[1]
            return datetime(target.year, target.month, last_day, 23, 59, 59, 999999, tzinfo=tenant_tzinfo)

        if sub == Price.CIVIL:
            # Fin au 31/12 de l'année de la dernière itération, tz-aware fin de journée
            target_year = dt0.year + (iteration - 1)
            return datetime(target_year, 12, 31, 23, 59, 59, 999999, tzinfo=tenant_tzinfo)

        if sub == Price.SCHOLAR:
            # Année scolaire se terminant le 31/08.
            # Si contribution avant septembre -> fin 31/08 de la même année
            # Sinon -> 31/08 de l'année suivante. Puis + (iteration-1) années scolaires.
            base_year = dt0.year if dt0.month < 9 else dt0.year + 1
            target_year = base_year + (iteration - 1)
            # Retour tz-aware à la fin de la journée
            return datetime(target_year, 8, 31, 23, 59, 59, 999999, tzinfo=tenant_tzinfo)

        # Par défaut (NA ou autre): aucune itération applicable
        return None

    @property
    def est_renouvellement_auto(self):
        """
        L'adhesion est-elle en prelevement automatique Stripe ?
        / Is this membership on Stripe auto-renewal ?

        A utiliser dans les gabarits, qui ne peuvent pas lire `Membership.AUTO`.
        Les constantes sont piegeuses a lire (`ONCE, AUTO = 'A', 'O'`) : comparer
        la valeur en dur dans un gabarit a deja produit un bug ou le bouton
        d'arret du prelevement n'etait affiche pour personne.
        Simple lecture d'un champ : aucune requete, aucun save, donc sans danger
        hors d'un `tenant_context` (cf. tests/PIEGES.md 9.114).
        / Use this in templates: they cannot read `Membership.AUTO`. Plain field
        read, so no query and no save - safe outside a tenant_context.
        """
        return self.status == Membership.AUTO

    @property
    def est_resiliee_en_cours(self):
        """
        L'adherent a arrete son prelevement, mais sa periode court encore ?
        / Auto-renewal stopped, but the paid period is still running?

        Sert aux gabarits a distinguer « resiliee, encore valable jusqu'au X »
        de « expiree ». Les deux sont des adhesions CANCELED : seule la
        deadline les separe.
        Simple lecture de champs : aucune requete, aucun save, donc sans
        danger hors d'un `tenant_context` (cf. tests/PIEGES.md 9.114).
        / Lets templates tell "cancelled, still valid until X" from "expired".
        Plain field read: no query, no save.
        """
        return (
            self.status == Membership.CANCELED
            and bool(self.deadline)
            and timezone.localtime() <= self.deadline
        )

    def is_valid(self):
        # Annulation administrative : effet IMMEDIAT. L'action admin archive
        # l'adhesion et peut emettre un avoir (remboursement) : laisser l'acces
        # reviendrait a offrir l'adhesion.
        # / Admin cancellation takes effect IMMEDIATELY: the admin action
        # archives the membership and may issue a credit note, so keeping
        # access would mean giving the membership away.
        if self.status == Membership.ADMIN_CANCELED:
            return False

        # Resiliation par l'adherent : seul le renouvellement automatique
        # s'arrete. La periode deja payee court jusqu'a son terme, comme le
        # fait Stripe avec cancel_at_period_end=True.
        # On lit `deadline` et non `get_deadline()` : ce dernier appelle
        # set_deadline(), donc un save() (cf. tests/PIEGES.md 9.114). Une
        # adhesion resiliee sans deadline n'a jamais ete payee : invalide.
        # / Member-initiated cancellation only stops auto-renewal: the paid
        # period runs to its end, mirroring Stripe's cancel_at_period_end.
        # We read `deadline`, not `get_deadline()`, which would save().
        if self.status == Membership.CANCELED:
            return bool(self.deadline) and timezone.localtime() <= self.deadline

        if self.get_deadline():
            if timezone.localtime() <= self.deadline:
                return True
        return False

    is_valid.boolean = True

    def price_name(self):
        if self.price:
            return self.price.name
        return None

    def unite_de_la_contribution(self):
        """
        L'unite de `contribution_value` : « € » pour une cotisation en argent, le
        nom de la monnaie pour une adhesion payee en points ou en temps a la caisse
        (moyen NON_MONETAIRE : `contribution_value` est alors en unites de la
        monnaie, 300 = 300 points).
        / Unit of contribution_value: "€" for money, the currency name for a
          membership paid in points or time.
        """
        if self.payment_method != PaymentMethod.NON_MONETAIRE:
            return "€"
        if self.price and self.price.asset:
            return self.price.asset.name
        return str(_("Points ou temps"))

    def product_name(self):
        if self.price:
            if self.price.product:
                return self.price.product.name
        return None

    def product_uuid(self):
        if self.price:
            if self.price.product:
                return self.price.product.uuid
        return None

    def product_img(self):
        if self.price:
            if self.price.product:
                return self.price.product.img
        return None

    def options(self):
        return " - ".join([option.name for option in self.option_generale.all()])

    def payment_method_name(self):
        return self.get_payment_method_display()

    def status_name(self):
        return self.get_status_display()

    def __str__(self):
        if self.pseudo:
            return self.pseudo
        elif self.first_name:
            return f"{self.last_name} {self.first_name}"
        elif self.last_name:
            return f"{self.last_name}"
        elif self.user:
            return f"{self.user}"
        else:
            return "Anonymous"


#### MODEL POUR INTEROP ####

class ExternalApiKey(models.Model):
    name = models.CharField(max_length=30, unique=True, verbose_name=_("Nom de la clé"))
    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE,
                             blank=True, null=True,
                             help_text=_("User who created this key."), verbose_name=_("Utilisateur·ice"))

    key = models.OneToOneField(APIKey,
                               on_delete=models.CASCADE,
                               blank=True, null=True,
                               related_name="api_key",
                               help_text=_(
                                   "Confirm to generate key. It will not appear before."), verbose_name=_("Clé"))

    ip = models.GenericIPAddressField(
        blank=True, null=True,
        verbose_name=_("Ip source"),
        help_text=_("API key works with any IP unless specified.")
    )

    # auto_now : ce champ se reecrit a CHAQUE save(), ce n'est pas une date de
    # creation. Il est affiche en list_display et en readonly : le libeller
    # « Creee le » affirmait quelque chose de faux a l'ecran.
    # / auto_now rewrites on every save; this is not a creation date.
    created = models.DateTimeField(auto_now=True, verbose_name=_("Dernière modification"))

    # read = models.BooleanField(default=True, verbose_name=_("Lecture"))

    # Droit des routes API (nom de variable doit être le basename de la route url vers le viewset)
    event = models.BooleanField(default=False, verbose_name=_("Events"))
    product = models.BooleanField(default=False, verbose_name=_("Products"))

    reservation = models.BooleanField(default=False, verbose_name=_("Bookings"))
    ticket = models.BooleanField(default=False, verbose_name=_("Tickets"))
    membership = models.BooleanField(default=False, verbose_name=_("Memberships"))

    wallet = models.BooleanField(default=False, verbose_name=_("Wallets"))
    # Nouvelle route API pour les ventes (LigneArticle)
    sale = models.BooleanField(default=False, verbose_name=_("Sales"))
    crowd = models.BooleanField(default=False, verbose_name=_("Crowds"))

    # Droit sur l'API du site web (app pages) : ouvre la creation/edition des
    # Pages ET des Blocs (un seul booleen pour fabriquer un site via l'API).
    # / Website API right (pages app): opens create/edit of Pages AND Blocs.
    page = models.BooleanField(default=False, verbose_name=_("Pages / Site web"))

    # Droit de lecture de la comptabilite : la liste des clotures, leurs ecritures
    # (JSON et fichier FEC) et le plan comptable du lieu. C'est la cle d'un logiciel
    # comptable (Dolibarr, Paheko...) qui vient chercher les clotures chaque nuit.
    # / Accounting read right: closures, their entries (JSON and FEC file) and the
    # venue's chart of accounts. The key of an accounting software.
    comptabilite = models.BooleanField(default=False, verbose_name=_("Comptabilité (lecture)"))

    # Bénévolat : tâches, plannings, besoins et inscriptions (/api/v2/volunteer-*).
    # Un seul droit pour les quatre routes, comme « page » pour pages et blocs.
    # / Volunteering: one right for the four /api/v2/volunteer-* routes.
    volunteering = models.BooleanField(default=False, verbose_name=_("Bénévolat"))

    # Demandes de paiement (/api/v2/payment-requests/) : un outil extérieur (par
    # exemple CoopCircuit) demande au lieu d'encaisser un montant auprès d'un client.
    # / Payment requests: an outside tool asks the venue to collect an amount.
    payment_request = models.BooleanField(default=False, verbose_name=_("Demandes de paiement"))

    # Asset cadeau (TNF) que cette cle peut recharger via /api/v2/wallet-refills/.
    # La presence de cet asset sert a la fois d'interrupteur du droit "walletrefill"
    # et de restriction : la cle ne peut recharger QUE cet asset.
    # / Gift asset (TNF) this key can top-up via the wallet-refill route.
    # Its presence both enables the "walletrefill" permission and restricts it to this asset.
    gift_asset = models.ForeignKey(
        "fedow_public.AssetFedowPublic",
        on_delete=models.SET_NULL, blank=True, null=True,
        # Confort admin : filtre le widget sur les categories rechargeables.
        # La source de verite est AssetFedowPublic.REFILLABLE_CATEGORIES, et la
        # securite reelle est la validation dans la vue (cf api_v2/views.py).
        # Monnaies NON adossees a l'euro : cadeau (TNF), temps (TIM),
        # fidelite (FID), badgeuse (BDG).
        # / Admin convenience filter; canonical set is
        # AssetFedowPublic.REFILLABLE_CATEGORIES, enforced in the view.
        limit_choices_to={"category__in": ["TNF", "TIM", "FID", "BDG"]},
        related_name="api_keys_gift_refill",
        verbose_name=_("Wallet refill (asset)"),
        help_text=_("If set, this key can top-up this asset (gift, time, loyalty or badge — non-fiat) via /api/v2/wallet-refills/."),
    )

    def api_permissions(self):
        return {
            # Basename ( regarder dans utils.py -> user_apikey_valid pour comprendre le mecanisme )
            "event": self.event,
            # Autoriser l'accès aux adresses postales via la même permission que les events (pas de champ dédié)
            "postaladdress": self.event,
            "product": self.product,
            "price": self.product,
            "reservation": self.reservation,
            "membership": self.membership,
            "ticket": self.ticket,
            "wallet": self.wallet,
            # Basename de la route des ventes
            "sale": self.sale,
            "crowd": self.crowd,
            # Site web (app pages) : meme droit pour pages et blocs.
            # / Website (pages app): same right for pages and blocs.
            "page": self.page,
            "bloc": self.page,
            # Comptabilite : meme droit pour les clotures et le plan comptable.
            # / Accounting: same right for closures and the chart of accounts.
            "closure": self.comptabilite,
            "account": self.comptabilite,
            # Bénévolat : meme droit pour les quatre routes.
            # / Volunteering: same right for the four routes.
            "volunteertask": self.volunteering,
            "volunteerplanning": self.volunteering,
            "volunteerneed": self.volunteering,
            "volunteersignup": self.volunteering,
            # Demandes de paiement : les deux adresses (clé dans l'en-tête ou dans
            # l'adresse) partagent ce basename.
            # / Payment requests: both addresses share this basename.
            "paymentrequest": self.payment_request,
            # Recharge cadeau : autorisee seulement si un asset cadeau est defini
            # / Gift refill: allowed only if a gift asset is set
            "walletrefill": bool(self.gift_asset_id),
        }

    class Meta:
        verbose_name = _('Api key')
        verbose_name_plural = _('Api keys')

    def __str__(self):
        return f"{self.name} - {self.user} - {self.created.astimezone().strftime('%d-%m-%Y %H:%M:%S')}"


class Webhook(models.Model):
    active = models.BooleanField(default=False, verbose_name=_("Actif"))
    url = models.URLField(
        help_text=_(
            "Astuce Dev' : pour tester un webhook, lancez un petit serveur HTTP qui affiche le contenu de la requete : https://gist.github.com/mdonkers/63e115cc0c79b4f6b8b3a6b797e485c7"
        ), verbose_name=_("URL de destination"))

    RESERVATION_V, MEMBERSHIP_V = "RV", "MV"
    EVENT_CHOICES = [
        (MEMBERSHIP_V, _('Confirmed subscription')),
        (RESERVATION_V, _('Confirmed booking')),
    ]

    event = models.CharField(max_length=2, choices=EVENT_CHOICES, default=RESERVATION_V,
                             verbose_name=_("Event"))
    last_response = models.TextField(null=True, blank=True, verbose_name=_("Dernière réponse"))

### Fédérations

class FederationConfiguration(SingletonModel):
    """
    Options d'affichage de la page Autour de nous (/federation/) pour ce tenant.
    Singleton tenant : 1 instance par schema. Lu par FederationViewset.list.
    / Display options for this tenant's Local network page (/federation/).
    Tenant singleton: 1 row per schema. Read by FederationViewset.list.

    LOCALISATION : BaseBillet/models.py

    Toutes les options s'appliquent à la CONSOMMATION (la vue), pas au cache
    SEO pré-calculé (refresh_seo_cache). Additif, zéro migration de cache.
    / All options apply at CONSUMPTION time (the view), not to the pre-computed
    SEO cache. Additive, no cache migration.
    """

    # Tri de la liste des lieux / Sort order of the venues list
    TRI_ALPHABETIQUE = "alpha"
    TRI_EVENTS_A_VENIR = "events"
    TRI_CHOICES = [
        (TRI_ALPHABETIQUE, _("Alphabétique")),
        (TRI_EVENTS_A_VENIR, _("Par prochain événement")),
    ]

    afficher_lieux_sans_adresse = models.BooleanField(
        default=True,
        verbose_name=_("Afficher les lieux sans adresse"),
        help_text=_(
            "Si activé, la liste inclut aussi les lieux du réseau sans adresse "
            "géolocalisée (ils apparaissent dans la liste mais pas sur la carte)."
        ),
    )
    afficher_seulement_lieux_avec_event = models.BooleanField(
        default=False,
        verbose_name=_("Afficher seulement les lieux avec un événement à venir"),
        help_text=_(
            "Si activé, seuls les lieux ayant au moins un événement publié à venir "
            "sont affichés."
        ),
    )
    afficher_lieux_entrants = models.BooleanField(
        default=True,
        verbose_name=_("Afficher les lieux qui me fédèrent"),
        help_text=_(
            "Si activé, affiche aussi les lieux qui m'ont ajouté à leur réseau, "
            "même si je ne les ai pas ajoutés au mien."
        ),
    )
    texte_introduction = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("Texte d'introduction"),
        help_text=_("Texte affiché en haut de la page Autour de nous."),
    )
    tri_des_lieux = models.CharField(
        max_length=10,
        choices=TRI_CHOICES,
        default=TRI_ALPHABETIQUE,
        verbose_name=_("Tri des lieux"),
        help_text=_("Ordre d'affichage de la liste des lieux."),
    )

    # --- Federation automatique des evenements par tags ---
    # Le tenant s'abonne a des tags : les evenements de TOUT le reseau TiBillet
    # portant un de ces tags apparaissent dans son agenda ET sa carte, en plus
    # de sa federation habituelle (FederatedPlace). Le veto private est respecte
    # (un event private d'un autre tenant n'est jamais affiche). Vide = inactif.
    # / Tag-based auto federation: the tenant subscribes to tags; events from the
    # WHOLE TiBillet network carrying one of these tags show up in its agenda and
    # map, on top of its usual federation. The private veto is enforced. Empty = off.
    tags_federation = models.ManyToManyField(
        "BaseBillet.Tag",
        blank=True,
        related_name="federation_configs_auto",
        verbose_name=_("Fédérer automatiquement tous les évènements avec ces tags"),
        help_text=_("Affiche dans votre agenda et votre carte les évènements de tout le "
                    "réseau TiBillet portant un de ces tags, en plus de votre fédération "
                    "habituelle. Laisser vide pour ne rien ajouter."),
    )

    # --- Agenda participatif ---
    # Le formulaire public de proposition d'evenement sur la page agenda.
    # S'active ici (plus dans le dashboard des modules). Les propositions sont
    # creees non publiees et doivent etre validees par un admin.
    # / Participatory agenda: public event-proposal form on the agenda page.
    # Enabled here (no longer in the modules dashboard). Proposals are created
    # unpublished and must be validated by an admin.
    module_agenda_participatif = models.BooleanField(
        default=False,
        verbose_name=_("Activer l'agenda participatif"),
        help_text=_("Affiche un formulaire sur la page agenda pour que le public "
                    "propose des évènements. Les propositions sont à valider dans l'admin."),
    )
    # Autorise les visiteurs NON connectes a proposer un evenement.
    # Necessite module_agenda_participatif. Si False : connexion requise.
    # / Allow anonymous (logged-out) visitors to propose an event.
    # Requires module_agenda_participatif. If False: login required.
    proposition_anonyme_autorisee = models.BooleanField(
        default=False,
        verbose_name=_("Autoriser les propositions anonymes"),
        help_text=_("Si activé, les visiteurs non connectés peuvent proposer des évènements "
                    "(nécessite l'agenda participatif)."),
    )
    # Formulaire d'evenement (wizard) : les evenements prennent l'adresse du lieu
    # (Configuration.postal_address). Coche : le lien « Modifier » ouvre le formulaire
    # de selection ou de creation d'un autre lieu. Decoche : l'adresse du lieu est
    # imposee. Meme regle pour le staff et le public (BaseBillet/views.py, EventWizard).
    # / Event form: events get the venue's address. Checked: "Modifier" opens the
    # select/create place form. Unchecked: the venue's address is imposed. Same rule
    # for staff and public.
    autoriser_un_autre_lieu = models.BooleanField(
        default=False,
        verbose_name=_("Permettre de choisir ou de créer un autre lieu"),
        help_text=_(
            "Si coché, le formulaire d'évènement permet de choisir une autre adresse ou "
            "de créer un nouveau lieu. Si décoché, les évènements prennent l'adresse "
            "de votre lieu."
        ),
    )
    # Tag ajoute automatiquement aux evenements PROPOSES (is_proposal=True).
    # / Tag automatically added to PROPOSED events.
    tag_auto_proposition = models.ForeignKey(
        "BaseBillet.Tag",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="config_tag_auto_proposition",
        verbose_name=_("Tag automatique des évènements proposés"),
        help_text=_("Tag ajouté automatiquement aux évènements proposés via l'agenda participatif."),
    )

    class Meta:
        verbose_name = _("Options de fédération")
        verbose_name_plural = _("Options de fédération")

    def __str__(self):
        return str(_("Options de fédération"))

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Changer les options de federation (surtout tags_federation) doit
        # rafraichir l'agenda du tenant tout de suite. On regenere le jeton de
        # version du cache liste d'evenements, comme Event.save().
        # / Changing federation options (esp. tags_federation) must refresh the
        # tenant agenda right away. Regenerate the event-list cache version token,
        # like Event.save().
        try:
            cache.set(f'event_list_version_{connection.tenant.uuid}', uuid4().hex, None)
        except Exception:
            # Hors contexte tenant (ex: schema public) : rien a invalider.
            # / Outside a tenant context (e.g. public schema): nothing to do.
            pass


class FederatedPlace(models.Model):
    tenant = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="Collective", verbose_name=_("Lieu"))
    tag_filter = models.ManyToManyField(Tag, blank=True, related_name="filtred", verbose_name=_("Tag filters"),
                                        help_text=_("Show only these tags."))

    tag_exclude = models.ManyToManyField(Tag, blank=True, related_name="excluded", verbose_name=_("Excluded tags"),
                                         help_text=_("Exclude those tags."))

    membership_visible = models.BooleanField(default=False, verbose_name=_("Federate memberships and subscriptions"),
                                             help_text=_("Display memberships and subscriptions for this site."))

    # initiative_visible = models.BooleanField(default=False, verbose_name=_("Federate initiatives"),
    #                                          help_text=_("Display the need for contributions from federated structures."))

    class Meta:
        verbose_name = _('Federated space')
        verbose_name_plural = _('Federated spaces')

    def __str__(self):
        return self.tenant.name

    def save(self, *args, **kwargs):
        cache.delete(f"federated_places")
        super().save(*args, **kwargs)


class History(models.Model):
    """
    Track change on user profile, event or membership
    """
    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True)
    event = models.ForeignKey(Event, on_delete=models.SET_NULL, blank=True, null=True)
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, blank=True, null=True)
    datetime = models.DateTimeField(auto_now_add=True)
    description = models.TextField(null=True, blank=True)
    link = models.URLField(null=True, blank=True)


### APP EXTERNE ###

class GhostConfig(SingletonModel):
    """
    Utilisé pour envoyer le mail des nouveaux adhérants automatiquement.
    Trigger : pre save adhésion sur BasBillet.triggers.LigneArticlePaid_ActionByCategorie.trigger_A
    Méthode async celery : BaseBillet.tasks.send_to_ghost
    """

    ghost_url = models.URLField(blank=True, null=True, verbose_name="Ghost API URL")
    ghost_key = models.CharField(max_length=400, blank=True, null=True, verbose_name="Ghost Admin API key")
    ghost_last_log = models.TextField(blank=True, null=True, verbose_name=_("Dernier journal Ghost"))

    def get_api_key(self):
        return fernet_decrypt(self.ghost_key) if self.ghost_key else None

    def set_api_key(self, string):
        self.ghost_key = fernet_encrypt(string)
        self.save()
        return True


# class DokosConfig(SingletonModel):
#     @classmethod
#     def get_cache_key(cls) -> str:
#         prefix = slugify(connection.tenant.pk)
#         return f"{prefix}:{cls.__module__.lower()}:{cls.__name__.lower()}"

#     dokos_id = models.CharField(max_length=100, blank=True, null=True, editable=False)


class BrevoConfig(SingletonModel):
    api_key = models.CharField(max_length=400, blank=True, null=True)
    last_log = models.TextField(blank=True, null=True, verbose_name=_("Dernier journal"))

    # Le dossier Brevo « TiBillet » qui range les listes des badges (openbadge/tasks.py).
    # Chez Brevo, une liste doit être dans un dossier. Vide = pas encore créé.
    # / The "TiBillet" Brevo folder holding the badge lists. Empty = not created yet.
    brevo_folder_id = models.PositiveIntegerField(
        null=True, blank=True, editable=False, verbose_name=_("Dossier Brevo des groupes"))

    def get_api_key(self):
        return fernet_decrypt(self.api_key) if self.api_key else None

    def set_api_key(self, string):
        self.api_key = fernet_encrypt(string)
        self.save()
        return True

    class Meta:
        verbose_name = _('Brevo setting')
        verbose_name_plural = _('Brevo settings')


class ProductFormField(models.Model):
    """Definition de champs dynamiques pour les produits d'adhésion.
    Ces champs seront affichés dans le formulaire d'adhésion (offcanvas) et
    les réponses seront stockées dans Membership.custom_form (JSON).
    """

    class FieldType(models.TextChoices):
        SHORT_TEXT = 'ST', _('Short text')  # ex: pseudo
        LONG_TEXT = 'LT', _('Long text')  # ex: description 300 caractères
        SINGLE_SELECT = 'SS', _('Single select (menu)')  # sélecteur solo (menu déroulant)
        RADIO_SELECT = 'SR', _('Single select (radio)')  # sélection unique via boutons radio
        MULTI_SELECT = 'MS', _('Multiple select')  # sélecteur multiple
        BOOLEAN = 'BL', _('Switch on/off')  # question oui/non
        # Le navigateur affiche son calendrier. La réponse est rangée au format ISO :
        # « 2026-12-12 » pour une date, « 2026-12-12T14:30 » pour une date et heure.
        # / The browser shows its own picker. The answer is stored as an ISO string.
        DATE = 'DT', _('Date')  # input type="date"
        DATETIME = 'DH', _('Date et heure')  # input type="datetime-local"

    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False, unique=True, db_index=True)

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='form_fields',
        verbose_name=_('Product')
    )

    # Identifiant machine lisible de la question/champ (clé utilisée dans le JSON Membership.custom_form)
    name = models.SlugField(max_length=64, verbose_name=_('Key'), help_text=_('Unique per product'), editable=False)

    # Libellé affiché à l’utilisateur
    label = models.CharField(max_length=255, verbose_name=_('Label'))

    help_text = models.CharField(max_length=500, blank=True, null=True, verbose_name=_('Help text'))
    # placeholder = models.CharField(max_length=255, blank=True, null=True, verbose_name=_('Placeholder'))

    field_type = models.CharField(max_length=2, choices=FieldType.choices, verbose_name=_('Field type'))
    required = models.BooleanField(default=False, verbose_name=_('Required'))

    # Ordre d’affichage
    order = models.PositiveSmallIntegerField(default=0, verbose_name=_('Display order'), db_index=True)

    # Pour les champs de type sélecteur: options affichées. Liste de valeurs.
    # Exemple: ["Rock", "Electro", "Jazz"]
    options = models.JSONField(blank=True, null=True, verbose_name=_('Options'))

    class Meta:
        ordering = ('order', 'uuid')
        verbose_name = _('Dynamic form field')
        verbose_name_plural = _('Dynamic form fields')
        constraints = [
            models.UniqueConstraint(fields=['product', 'name'], name='uniq_product_formfield_key')
        ]

    def __str__(self):
        return f"{self.product} • {self.label}"

    def save(self, *args, **kwargs):
        # Genere le nom machine a partir du label si absent
        # Derive the machine key from the label only if it doesn't exist yet
        if not self.name:
            base = slugify(self.label or "")[:50] if self.label else ""
            candidate = base or "field"
            # Si le slug existe deja pour ce produit, on ajoute un fragment du uuid (unique par nature)
            # If the slug already exists for this product, append a uuid fragment (unique by design)
            if ProductFormField.objects.filter(product=self.product, name=candidate).exclude(pk=self.pk).exists():
                uuid_short = str(self.pk).replace("-", "")[:8]
                candidate = f"{base}-{uuid_short}"
            self.name = candidate
        super().save(*args, **kwargs)


class DemandeDePaiement(models.Model):
    """
    Une demande d'encaisser un montant auprès d'un client, envoyée par un outil
    extérieur (par exemple CoopCircuit / OpenFoodNetwork) à l'API v2.
    / A request to collect an amount from a customer, sent by an outside tool
    (e.g. CoopCircuit / OpenFoodNetwork) to the API v2.

    FLUX :
    1. La vue api_v2/views_payment_requests.py crée la demande, sans utilisateur.
       Elle répond avec le lien de paiement.
    2. Optionnel : Pour OFN, une tâche Celery `envoyer_la_demande_de_paiement`
       trouve ou crée l'utilisateur à partir de l'e-mail, puis lui envoie le lien.
       Elle remplit alors `date_envoi`.
    3. Le client paie depuis le lien : `statut` passe à PaymentComplete.

    Une seule demande par référence dans le lieu : la contrainte d'unicité bloque les
    doublons, même si deux requêtes arrivent en même temps.
    / One request per reference in the venue: the unique constraint blocks
    duplicates, even when two requests arrive at the same time.
    """

    # Le statut du paiement. Les valeurs sont celles de schema.org/PaymentStatusType,
    # telles quelles : l'API v2 les renvoie sans les traduire dans `paymentStatus`.
    # Ne pas les renommer : les outils extérieurs lisent ces valeurs.
    # / Payment status: schema.org PaymentStatusType values, as is. The API v2 returns
    # them unchanged in `paymentStatus`. Do not rename: outside tools read them.
    PAYMENT_DUE = "PaymentDue"
    PAYMENT_COMPLETE = "PaymentComplete"
    STATUTS = [
        (PAYMENT_DUE, _("À payer")),
        (PAYMENT_COMPLETE, _("Payé")),
    ]

    # L'uuid sert aussi dans le lien de paiement : il est aléatoire et impossible
    # à deviner.
    # / The uuid is also used in the payment link: random and unguessable.
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False)

    # La référence donnée par l'outil : le numéro de commande pour OFN, par exemple
    # "R555555555". Unique dans le lieu, et non par clé : si une clé est remplacée,
    # les demandes renvoyées avec la nouvelle clé restent des doublons.
    # / The tool's reference (the order number for OFN). Unique in the venue, not
    # per key: requests resent with a new key are still duplicates.
    reference = models.CharField(
        max_length=50,
        unique=True,
        verbose_name=_("Référence"),
    )

    # Le montant à encaisser, au plus 9 999,99 (la limite de PriceSold.prix).
    # / The amount to collect, at most 9,999.99 (the PriceSold.prix limit).
    montant = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        verbose_name=_("Montant"),
    )

    # L'adresse e-mail du client : c'est là que le lien est envoyé.
    # / The customer's e-mail address: the link is sent there.
    email = models.EmailField(verbose_name=_("E-mail"))

    # Ce que le client paie, repris dans l'e-mail. Pour OFN :
    # « Votre commande chez <entreprise> ».
    # / What the customer pays for, shown in the e-mail.
    libelle = models.CharField(
        max_length=255,
        verbose_name=_("Libellé"),
    )

    # Vide à la création : la tâche Celery le remplit.
    # SET_NULL : supprimer un compte ne doit pas effacer la trace d'un paiement.
    # / Empty at creation: the Celery task fills it.
    # SET_NULL: deleting an account must not erase a payment record.
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="demandes_de_paiement",
        verbose_name=_("Utilisateur·ice"),
    )

    statut = models.CharField(
        max_length=20,
        choices=STATUTS,
        default=PAYMENT_DUE,
        verbose_name=_("Statut"),
    )

    # Vide tant que l'e-mail avec le lien n'est pas parti. La tâche Celery le
    # remplit. Elle le lit aussi pour ne pas renvoyer l'e-mail si elle est relancée.
    # / Empty until the e-mail with the link is sent. The Celery task fills it, and
    # reads it so a retried task does not send the e-mail twice.
    date_envoi = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Date d'envoi de l'e-mail"),
    )

    # La clé d'API qui a créé la demande, pour savoir d'où elle vient.
    # SET_NULL : supprimer une clé (par exemple après une fuite) garde la demande.
    # / The API key that created the request. SET_NULL: deleting a key keeps it.
    cle_api = models.ForeignKey(
        ExternalApiKey,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="demandes_de_paiement",
        verbose_name=_("Clé d'API"),
    )

    date_creation = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Date de création"),
    )

    class Meta:
        verbose_name = _("Demande de paiement")
        verbose_name_plural = _("Demandes de paiement")

    def __str__(self):
        return f"{self.reference} - {self.montant} - {self.get_statut_display()}"

    def lien_de_paiement(self):
        """
        Le lien que le client ouvre pour payer. Il se calcule à partir de l'uuid :
        rien n'est stocké.
        / The link the customer opens to pay, computed from the uuid.

        C'est le lien de paiement QR de `QrCodeScanPay.process_qrcode`
        (BaseBillet/views.py) : la demande a une ligne de paiement QR avec le même
        uuid, créée en même temps qu'elle. Le client paie avec son portefeuille.
        / It is the QR payment link: the request has a QR payment line with the same
        uuid. The customer pays with their wallet.

        LOCALISATION : BaseBillet/models.py

        Utilisé par la réponse de l'API (api_v2/views_payment_requests.py) et par
        l'e-mail de la tâche Celery `envoyer_la_demande_de_paiement`. La tâche n'a
        pas de requête HTTP : le domaine vient donc du lieu (tenant), comme pour
        les liens de paiement des adhésions.
        / Used by the API response and the Celery e-mail. The task has no request,
        so the domain comes from the tenant.

        Doit tourner dans le contexte du lieu (`connection.tenant` réel, pas un
        FakeTenant de `schema_context`).
        / Must run in the tenant context.
        """
        domaine_du_lieu = connection.tenant.get_primary_domain().domain
        return f"https://{domaine_du_lieu}/qrcodescanpay/{self.uuid.hex}/process_qrcode/"


# Les modèles `Vente` et `Reglement` vivent dans BaseBillet/models_vente.py (ce fichier
# dépasse 4 000 lignes). Cet import les fait connaître à Django. Il reste à la TOUTE FIN
# du fichier : `models_vente` importe `SaleOrigin` et `PaymentMethod` d'ici, qui doivent
# déjà être définis. Le nom importé n'est utilisé nulle part ici : ne pas le supprimer.
# / Registers Vente and Reglement with Django. Must stay at the very end of this file.
from BaseBillet.models_vente import PartDesArticles, Reglement, Vente  # noqa: E402, F401
