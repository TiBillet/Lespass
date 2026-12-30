from decimal import Decimal
from typing import Any, Dict, List, Optional
import random
import string
import uuid

from rest_framework import serializers
from rest_framework.fields import empty
from rest_framework.utils import html
from django.db import connection, transaction
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from django.db.models import Max

from BaseBillet.models import Configuration, Event, PostalAddress, Tag, OptionGenerale, LigneArticle, Price, PriceSold, Product, ProductFormField, Reservation, Membership, PRIX_VENDU_MAXIMUM
from BaseBillet.models_vente import Vente
from booking.models import Resource
from BaseBillet.services_vente import (
    ajouter_article,
    ajouter_reglement,
    encaisser_vente,
    ouvrir_vente,
)
from comptabilite.ventilation import _fuseau_de_la_cloture, date_de_debut_de_service
from crowds.models import Initiative, BudgetItem, Participation
from laboutik.views import _taux_tva_de_la_ligne_de_caisse
from laboutik.plan_comptable import (
    CompteComptableManquant,
    ConsigneRembourseeManquante,
    compte_pour_produit,
    est_une_vente_pour_la_comptabilite,
    taux_de_tva_du_produit,
)
from fedow_connect.utils import dround
from Administration.utils import (
    clean_html,
    normaliser_html_editeur,
    texte_brut_vers_html,
    url_a_schema_dangereux,
)
from django.db.models.fields.files import FieldFile

# Image validation utilities
from PIL import Image, UnidentifiedImageError


def _url_absolue_du_media(chemin_du_media, domaine_primaire=None):
    """
    Transforme un chemin de media en URL ABSOLUE sur le domaine du tenant courant.
    / Turn a media path into an ABSOLUTE URL on the current tenant's domain.

    LOCALISATION : api_v2/serializers.py

    "/media/images/concert.jpg" -> "https://mon-lieu.tibillet.coop/media/images/concert.jpg"

    POURQUOI : `FieldFile.url` renvoie un chemin RELATIF. Pour un client d'API externe —
    un site tiers, une newsletter, une appli mobile — c'est inexploitable : il ne peut pas
    deviner sur quel domaine le resoudre. On prefixe donc par le domaine primaire du tenant.
    / WHY: FieldFile.url returns a RELATIVE path, unusable by an external API client.

    On passe par connection.tenant (et non par la requete HTTP) pour que ca marche aussi
    hors contexte web : tache Celery, management command, generation de newsletter.
    / We use connection.tenant, not the HTTP request, so it also works outside a web
    context: Celery task, management command, newsletter generation.

    :param chemin_du_media: le chemin renvoye par FieldFile.url, ex "/media/images/x.jpg"
    :param domaine_primaire: le domaine primaire du tenant, s'il est deja connu (une liste
        le lit une seule fois pour tous ses elements) ; sinon il est lu ici.
    :return: l'URL absolue, ou le chemin d'origine si le tenant n'a pas de domaine
    """
    if not chemin_du_media:
        return None

    # Deja absolue (stockage S3, CDN...) : on n'y touche pas.
    # / Already absolute (S3, CDN...): leave it alone.
    if chemin_du_media.startswith("http://") or chemin_du_media.startswith("https://"):
        return chemin_du_media

    if domaine_primaire is None:
        domaine_primaire = connection.tenant.get_primary_domain()
    if not domaine_primaire:
        # Tenant sans domaine primaire : on degrade proprement plutot que de planter.
        # / Tenant with no primary domain: degrade gracefully instead of crashing.
        return chemin_du_media

    return f"https://{domaine_primaire.domain}{chemin_du_media}"


# Formats d'image acceptes, et l'extension donnee au fichier enregistre.
# Pillow lit certaines photos d'appareil comme MPO (un JPEG qui contient
# plusieurs images) : on les accepte, et on les enregistre en .jpg.
# / Accepted image formats, and the extension given to the stored file.
# Some camera photos are read as MPO (multi-picture JPEG): accepted, as .jpg.
EXTENSION_PAR_FORMAT_IMAGE_ACCEPTE = {
    "JPEG": ".jpg",
    "MPO": ".jpg",
    "PNG": ".png",
    "GIF": ".gif",
    "WEBP": ".webp",
}

# Au-dela de cette taille en pixels, une image est refusee. Une photo de
# telephone en 48 Mpx passe. Plus grand, les variations calculees par stdimage
# PENDANT la requete decodent trop de memoire : un fichier leger en octets peut
# faire tomber un worker.
# / Above this pixel count an image is refused: the stdimage variations decoded
# during the request would use too much memory.
NOMBRE_MAX_DE_PIXELS_PAR_IMAGE = 50_000_000

# Plus grande valeur d'une colonne PositiveSmallIntegerField (« smallint » PostgreSQL).
# Au-dela, PostgreSQL refuse l'enregistrement. Voir EventCreateSerializer.validate().
# / Largest value of a positive smallint column; PostgreSQL rejects anything above.
PLUS_GRANDE_VALEUR_D_UN_SMALLINT = 32767

MESSAGE_IMAGE_TROP_GRANDE_EN_PIXELS = _("Image trop grande en pixels (50 mégapixels au maximum).")


def _validate_uploaded_image(file_obj) -> str:
    """
    Verifie qu'un fichier envoye est une vraie image, et renvoie l'extension de
    son format REEL (".jpg", ".png", ".gif" ou ".webp").
    / Checks an uploaded file is a real image and returns its REAL format's extension.

    LOCALISATION : api_v2/serializers.py

    Controles, dans l'ordre :
    - type declare `image/*` (quand le client le donne) ;
    - taille <= 10 Mo ;
    - format reel lu par Pillow : JPEG (ou MPO), PNG, GIF ou WebP seulement ;
    - au plus NOMBRE_MAX_DE_PIXELS_PAR_IMAGE pixels (lus dans l'en-tete, rien
      n'est decode) ;
    - structure verifiee par Pillow (`verify()`).
    Le curseur du fichier est remis a sa place a la fin.

    L'extension renvoyee sert a nommer le fichier cote serveur : le nom et
    l'extension envoyes par le client ne sont jamais gardes (voir
    api_v2/views.py:_appliquer_fichiers_multipart et ImageDeGalerieCreateSerializer).

    Appelants : events et adresses (img, sticker_img), blocs de page.
    """
    MAX_BYTES = 10 * 1024 * 1024  # 10 MiB

    # Some storages/adapters set content_type, some don't (e.g., tests)
    content_type = getattr(file_obj, 'content_type', None)
    if content_type and not str(content_type).lower().startswith('image/'):
        raise serializers.ValidationError('Only image files are allowed (image/*).')

    # Check size from UploadedFile when available
    size = getattr(file_obj, 'size', None)
    if size is None:
        # try to derive size from stream if possible without consuming
        try:
            if hasattr(file_obj, 'seek') and hasattr(file_obj, 'tell'):
                pos = file_obj.tell()
                file_obj.seek(0, 2)  # seek to end
                end = file_obj.tell()
                file_obj.seek(pos)
                size = end
        except Exception:
            size = None
    if size is not None and int(size) > MAX_BYTES:
        raise serializers.ValidationError('Image exceeds maximum size of 10 MiB.')

    # Verification par Pillow : format reel, dimensions, structure.
    # / Pillow check: real format, dimensions, structure.
    pos = None
    try:
        if hasattr(file_obj, 'tell'):
            pos = file_obj.tell()
        with Image.open(file_obj) as image_ouverte:
            format_reel = image_ouverte.format
            if format_reel not in EXTENSION_PAR_FORMAT_IMAGE_ACCEPTE:
                raise serializers.ValidationError(
                    _("Format d'image refusé : JPEG, PNG, GIF ou WebP seulement."))
            largeur, hauteur = image_ouverte.size
            if largeur * hauteur > NOMBRE_MAX_DE_PIXELS_PAR_IMAGE:
                raise serializers.ValidationError(MESSAGE_IMAGE_TROP_GRANDE_EN_PIXELS)
            image_ouverte.verify()
    except Image.DecompressionBombError:
        # INDISPENSABLE a part : cette erreur n'herite PAS d'OSError. Sans ce
        # `except`, une image annoncee au-dela de 178 Mpx sortirait en 500.
        # / REQUIRED separately: not an OSError subclass, it would become a 500.
        raise serializers.ValidationError(MESSAGE_IMAGE_TROP_GRANDE_EN_PIXELS)
    except (UnidentifiedImageError, OSError):
        raise serializers.ValidationError('Invalid image file.')
    finally:
        try:
            if hasattr(file_obj, 'seek') and pos is not None:
                file_obj.seek(pos)
        except Exception:
            pass

    return EXTENSION_PAR_FORMAT_IMAGE_ACCEPTE[format_reel]


def nommer_le_fichier_image_cote_serveur(fichier_image):
    """
    Valide un fichier image envoye et lui donne un nom choisi par le serveur :
    un identifiant aleatoire + l'extension de son format reel.
    / Validates an uploaded image file and gives it a server-chosen name.

    LOCALISATION : api_v2/serializers.py

    Le nom envoye par le client n'est jamais garde : il pourrait porter une
    extension trompeuse (`photo.php`, `logo.pdf`) servie telle quelle depuis
    /media, dossier partage par tous les lieux.
    Appelants : api_v2/views.py:_appliquer_fichiers_multipart et
    ImageDeGalerieCreateSerializer.
    """
    extension_du_format_reel = _validate_uploaded_image(fichier_image)
    fichier_image.name = uuid.uuid4().hex + extension_du_format_reel
    return fichier_image


class PostalAddressAsSchemaSerializer(serializers.ModelSerializer):
    class Meta:
        model = PostalAddress
        fields = (
            "name",
            "street_address",
            "address_locality",
            "address_region",
            "postal_code",
            "address_country",
            "latitude",
            "longitude",
        )

    def _image_urls(self, instance: PostalAddress) -> List[str]:
        """
        Les images du lieu, en URL ABSOLUE.
        / The venue's images, as ABSOLUTE URLs.

        Meme correction que pour Event : `FieldFile.url` renvoie un chemin RELATIF,
        inexploitable par un client d'API externe. Voir _url_absolue_du_media.
        / Same fix as for Event: FieldFile.url returns a RELATIVE path.
        """
        urls: List[str] = []
        try:
            if instance.img:
                urls.append(_url_absolue_du_media(instance.img.url))
        except Exception:
            pass
        try:
            if instance.sticker_img:
                urls.append(_url_absolue_du_media(instance.sticker_img.url))
        except Exception:
            pass
        return [url for url in urls if url]

    def to_representation(self, instance: PostalAddress) -> Dict[str, Any]:
        data = super().to_representation(instance)
        # Map to schema.org/PostalAddress
        result: Dict[str, Any] = {
            "@type": "PostalAddress",
            # L'id de l'adresse : celui qu'attendent /postal-addresses/{id}/ et
            # le postalAddressId de /events/{uuid}/link-address/.
            # / The address id expected by /postal-addresses/{id}/ and link-address.
            "identifier": instance.pk,
            "name": data.get("name"),
            "streetAddress": data.get("street_address"),
            "addressLocality": data.get("address_locality"),
            "addressRegion": data.get("address_region"),
            "postalCode": data.get("postal_code"),
            "addressCountry": data.get("address_country"),
        }
        # Add geo if present
        lat = data.get("latitude")
        lon = data.get("longitude")
        if lat is not None and lon is not None:
            result["geo"] = {
                "@type": "GeoCoordinates",
                "latitude": float(lat),
                "longitude": float(lon),
            }
        # Add image URLs if available
        images = self._image_urls(instance)
        if images:
            result["image"] = images
        return result


# Mapping between internal category codes and schema.org Event subtypes
CATEGORY_TO_SCHEMA_TYPE = {
    Event.CONCERT: "MusicEvent",
    Event.FESTIVAL: "Festival",
    Event.REUNION: "SocialEvent",
    Event.CONFERENCE: "EducationEvent",
    Event.RESTAURATION: "FoodEvent",
    Event.CHANTIER: "Event",  # no precise subtype, keep generic
    Event.ACTION: "Event",     # action slot; modeled as Event + superEvent
}
SCHEMA_TYPE_TO_CATEGORY = {
    "musicevent": Event.CONCERT,
    "festival": Event.FESTIVAL,
    "socialevent": Event.REUNION,
    "educationevent": Event.CONFERENCE,
    "foodevent": Event.RESTAURATION,
    "event": Event.CHANTIER,  # default mapping to generic
}

# Build a normalized mapping from translated display label -> internal code
# so that clients may pass additionalType with the human-readable label.
def _display_norm(s):
    return str(s).strip().lower() if s is not None else ""


DISPLAY_TO_CATEGORY = { _display_norm(lbl): code for code, lbl in Event.TYPE_CHOICES }


class EventSchemaSerializer(serializers.ModelSerializer):
    postal_address = PostalAddressAsSchemaSerializer(read_only=True)

    class Meta:
        model = Event
        fields = (
            "uuid",
            "name",
            "short_description",
            "long_description",
            "datetime",
            "end_datetime",
            "full_url",
            "postal_address",
        )

    def _image_urls(self, instance: Event) -> List[str]:
        """
        Les images de l'evenement, en URL ABSOLUE, avec le fallback du moteur.
        / The event's images, as ABSOLUTE URLs, with the engine's fallback.

        LOCALISATION : api_v2/serializers.py

        DEUX CORRECTIONS PAR RAPPORT A L'ANCIEN COMPORTEMENT :

        1. On passe par `instance.get_img()`, et non `instance.img` brut. C'est la methode
           qu'utilise le moteur d'evenements du site : elle retombe sur l'image du LIEU,
           puis sur celle de la CONFIGURATION du tenant. Un evenement sans image propre a
           donc une image sur le site — il en a maintenant une dans l'API aussi.

        2. Les URLs sont ABSOLUES. `instance.img.url` renvoie "/media/images/x.jpg" : un
           client d'API externe ne peut pas savoir sur quel domaine le resoudre. On prefixe
           par le domaine primaire du tenant.

        / 1. Use get_img() (venue then tenant-config fallback), like the site's event engine.
        / 2. Return ABSOLUTE URLs: a relative "/media/..." is unusable for an API client.
        """
        urls: List[str] = []
        domaine_primaire = self._domaine_primaire_du_lieu()

        # L'image principale, avec le fallback lieu -> configuration.
        # / The main image, with the venue -> config fallback.
        try:
            image_principale = instance.get_img()
            if image_principale:
                urls.append(_url_absolue_du_media(image_principale.url, domaine_primaire))
        except Exception:
            pass

        # La vignette d'agenda : pas de fallback, elle est facultative par nature.
        # / The agenda thumbnail: no fallback, it is optional by design.
        try:
            if instance.sticker_img:
                urls.append(_url_absolue_du_media(instance.sticker_img.url, domaine_primaire))
        except Exception:
            pass

        return [url for url in urls if url]

    def _domaine_primaire_du_lieu(self):
        """
        Le domaine primaire du tenant, lu UNE fois par sérialisation : le contexte est
        partagé par tous les événements d'une liste (EventViewSet.list). Sans cela, chaque
        événement relirait le domaine en base.
        / The tenant's primary domain, read ONCE per serialization (shared list context).
        """
        if "domaine_primaire_du_lieu" not in self.context:
            self.context["domaine_primaire_du_lieu"] = connection.tenant.get_primary_domain()
        return self.context["domaine_primaire_du_lieu"]

    def _additional_properties(self, instance: Event) -> List[Dict[str, Any]]:
        props: List[Dict[str, Any]] = []
        # Options et tags lus par .all() : ils profitent du prefetch_related de la liste
        # (EventViewSet.list). values_list() interrogerait la base pour chaque événement.
        # / Options and tags read through .all() to use the list's prefetch_related.
        # optionsRadio
        radio_values = [option.name for option in instance.options_radio.all()] if hasattr(instance, "options_radio") else []
        if radio_values:
            props.append({
                "@type": "PropertyValue",
                "name": "optionsRadio",
                "value": radio_values,
            })
        # optionsCheckbox
        checkbox_values = [option.name for option in instance.options_checkbox.all()] if hasattr(instance, "options_checkbox") else []
        if checkbox_values:
            props.append({
                "@type": "PropertyValue",
                "name": "optionsCheckbox",
                "value": checkbox_values,
            })
        # custom confirmation message
        if getattr(instance, "custom_confirmation_message", None):
            props.append({
                "@type": "PropertyValue",
                "name": "customConfirmationMessage",
                "value": instance.custom_confirmation_message,
            })
        # La ressource bloquée par l'évènement (id de /booking/<id>/resource/).
        # On lit ressource_bloquee_id, la colonne : aucune requête en plus dans une liste.
        # / The resource blocked by the event. Reads the column: no extra query in a list.
        if instance.ressource_bloquee_id:
            props.append({
                "@type": "PropertyValue",
                "name": "blockedResource",
                "value": instance.ressource_bloquee_id,
            })
        return props

    def to_representation(self, instance: Event) -> Dict[str, Any]:
        data = super().to_representation(instance)

        # Choose the best description
        description = data.get("long_description") or data.get("short_description")

        # Build schema.org JSON-LD for Event
        # Determine schema.org subtype from internal category
        schema_type = CATEGORY_TO_SCHEMA_TYPE.get(getattr(instance, "categorie", None), "Event")
        payload: Dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": schema_type,
            # expose semantic additionalType with the human-readable category label
            "additionalType": getattr(instance, "get_categorie_display")() if hasattr(instance, "get_categorie_display") else None,
            "identifier": str(data.get("uuid")) if data.get("uuid") else None,
            "name": data.get("name"),
            "description": description,
            "disambiguatingDescription": data.get("short_description") or None,
            "startDate": data.get("datetime"),
            "endDate": data.get("end_datetime"),
            # location may be a Place with address
            "location": None,
            "url": data.get("full_url"),
            # parent event (schema.org: superEvent)
            "superEvent": ({
                "@type": "Event",
                "identifier": str(getattr(instance.parent, "uuid", "")),
                "name": getattr(instance.parent, "name", None),
            } if getattr(instance, "parent", None) else None),
            # extra mapped fields
            "maximumAttendeeCapacity": getattr(instance, "jauge_max", None),
            "image": self._image_urls(instance) or None,
            "sameAs": data.get("full_url") if getattr(instance, "is_external", False) else None,
            "eventStatus": "https://schema.org/EventScheduled" if getattr(instance, "published", True) else "https://schema.org/EventCancelled",
            "audience": {"@type": "Audience", "audienceType": "private"} if getattr(instance, "private", False) else None,
            "keywords": [tag.name for tag in instance.tag.all()] if hasattr(instance, "tag") else None,
            "offers": {
                "@type": "Offer",
                "eligibleQuantity": {
                    "@type": "QuantitativeValue",
                    "maxValue": getattr(instance, "max_per_user", None),
                },
                "returnPolicy": {
                    "@type": "MerchantReturnPolicy",
                    "merchantReturnDays": getattr(instance, "refund_deadline", None),
                },
            },
            "additionalProperty": self._additional_properties(instance) or None,
        }

        # Map location if available
        address = data.get("postal_address")
        if address:
            payload["location"] = {
                "@type": "Place",
                "address": address,
            }

        # Remove nulls for cleanliness (and clean nested offers if empty)
        clean_payload = {k: v for k, v in payload.items() if v not in (None, "", [])}
        # Clean offers substructure if all values are None
        offers = clean_payload.get("offers")
        if isinstance(offers, dict):
            # prune None in eligibleQuantity
            if isinstance(offers.get("eligibleQuantity"), dict):
                if offers["eligibleQuantity"].get("maxValue") in (None, ""):
                    offers.pop("eligibleQuantity", None)
            # prune returnPolicy if days None
            if isinstance(offers.get("returnPolicy"), dict):
                if offers["returnPolicy"].get("merchantReturnDays") in (None, ""):
                    offers.pop("returnPolicy", None)
            if not offers:
                clean_payload.pop("offers", None)
        return clean_payload


MESSAGE_RESSOURCE_A_BLOQUER_INTROUVABLE = _("Ressource à bloquer introuvable : %(identifiant)s.")
MESSAGE_FIN_AVANT_LE_DEBUT = _("La fin de l'évènement doit être après son début.")
MESSAGE_FIN_OBLIGATOIRE_POUR_BLOQUER = _("Une date de fin est obligatoire pour bloquer une ressource.")
MESSAGE_NOM_ET_DATE_DEJA_PRIS = _("Un évènement porte déjà ce nom à cette date et cette heure.")


def _trouver_la_ressource_a_bloquer(identifiant_de_la_ressource):
    """
    Cherche la ressource du module réservation à bloquer par un évènement.
    / Finds the booking resource an event should block.

    LOCALISATION : api_v2/serializers.py

    L'identifiant est celui de l'URL /booking/<id>/resource/. Il peut arriver en
    nombre (JSON) ou en texte (multipart) : int() accepte les deux.
    Utilisée par EventCreateSerializer et EventPatchSerializer.

    :param identifiant_de_la_ressource: l'id envoyé dans « blockedResource »
    :return: la Resource, ou None si l'id ne correspond à aucune ressource
    """
    try:
        return Resource.objects.get(pk=int(identifiant_de_la_ressource))
    except (TypeError, ValueError, Resource.DoesNotExist):
        return None


def _valider_les_bornes_des_offres(offres):
    """
    Refuse les valeurs de « offers » qui ne tiennent pas dans leur colonne.
    / Rejects "offers" values that do not fit in their column.

    LOCALISATION : api_v2/serializers.py

    Deux valeurs de « offers » vont dans des colonnes « smallint positif » :
    - eligibleQuantity.maxValue -> Event.max_per_user ;
    - returnPolicy.merchantReturnDays -> Event.refund_deadline.
    Ces colonnes vont de 0 à 32767. Une valeur hors bornes ferait planter
    l'enregistrement (erreur 500) : on la refuse ici, avec une erreur 400.
    Utilisée par EventCreateSerializer et EventPatchSerializer.
    / Two "offers" values go to positive smallint columns (0..32767).
    Out of bounds would crash the insert (500): reject it here (400).

    :param offres: le dictionnaire « offers » reçu
    :raises serializers.ValidationError: sur la clé « offers »
    """
    valeurs_a_borner = [
        ("eligibleQuantity", "maxValue"),
        ("returnPolicy", "merchantReturnDays"),
    ]
    for nom_du_bloc, nom_de_la_valeur in valeurs_a_borner:
        bloc = offres.get(nom_du_bloc)
        if not isinstance(bloc, dict):
            continue
        valeur_recue = bloc.get(nom_de_la_valeur)
        if valeur_recue is None:
            continue

        try:
            valeur_entiere = int(valeur_recue)
        except (TypeError, ValueError):
            valeur_entiere = None

        valeur_dans_les_bornes = (
            valeur_entiere is not None
            and 0 <= valeur_entiere <= PLUS_GRANDE_VALEUR_D_UN_SMALLINT
        )
        if not valeur_dans_les_bornes:
            raise serializers.ValidationError({
                "offers": _("%(champ)s doit être un nombre entier entre 0 et %(maximum)s.") % {
                    "champ": f"{nom_du_bloc}.{nom_de_la_valeur}",
                    "maximum": PLUS_GRANDE_VALEUR_D_UN_SMALLINT,
                },
            })


def _le_nom_et_la_date_sont_deja_pris(nom, date_de_debut, evenement_a_ignorer=None):
    """
    Dit si un autre évènement porte déjà ce nom à cette date de début.
    / Tells whether another event already has this name at this start date.

    LOCALISATION : api_v2/serializers.py

    Event impose unique_together = ('name', 'datetime'). Sans cette vérification,
    PostgreSQL refuse l'enregistrement et l'API renvoie une erreur 500.

    :param evenement_a_ignorer: l'évènement modifié par un PATCH (il ne compte pas)
    :return: True si le couple est déjà pris
    """
    evenements_avec_ce_nom_et_cette_date = Event.objects.filter(
        name=nom,
        datetime=date_de_debut,
    )
    if evenement_a_ignorer is not None:
        evenements_avec_ce_nom_et_cette_date = evenements_avec_ce_nom_et_cette_date.exclude(
            pk=evenement_a_ignorer.pk,
        )
    return evenements_avec_ce_nom_et_cette_date.exists()


class EventCreateSerializer(serializers.Serializer):
    """
    schema.org/Event input serializer for creation (semantic fields only) + semantic @type mapping and optional 'superEvent'.

    Accepted (schema.org) fields:
      - name: Text (required)
      - startDate: DateTime (required)
      - endDate: DateTime (optional)
      - url: URL (optional)
      - sameAs: URL (optional; canonical external URL)
      - maximumAttendeeCapacity: Integer (maps to jauge_max)
      - disambiguatingDescription: Text (maps to short_description)
      - description: Text (maps to long_description)
      - eventStatus: URL or Text (e.g. https://schema.org/EventScheduled)
      - audience: { "@type": "Audience", "audienceType": "private"|"public" }
      - keywords: [Text, ...] (tags)
      - image: [URL or ImageObject] (ignored on create for now)
      - offers: {
          "eligibleQuantity": {"maxValue": int},
          "returnPolicy": {"merchantReturnDays": int}
        }
      - additionalProperty: [
          {"name":"optionsRadio","value":["OptionName", ...]},
          {"name":"optionsCheckbox","value":["OptionName", ...]},
          {"name":"customConfirmationMessage","value":"..."},
          {"name":"blockedResource","value":<booking Resource id>}  (endDate required)
        ]
    """
    # Core fields
    name = serializers.CharField(max_length=200)
    startDate = serializers.DateTimeField()
    endDate = serializers.DateTimeField(required=False, allow_null=True)
    # Optional parent (schema.org superEvent) — UUID string; required if mapped category is ACTION
    superEvent = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    # Simple mappings
    url = serializers.URLField(required=False, allow_blank=True, allow_null=True)
    sameAs = serializers.URLField(required=False, allow_blank=True, allow_null=True)
    # Bornes de la colonne jauge_max (smallint positif) : voir Event.JAUGE_MAXIMALE_POSSIBLE.
    # Sans elles, une valeur hors bornes passe la validation et PostgreSQL renvoie une 500.
    # / Bounds of the jauge_max column (positive smallint). Without them: a 500 from PostgreSQL.
    maximumAttendeeCapacity = serializers.IntegerField(
        required=False, allow_null=True,
        min_value=0, max_value=Event.JAUGE_MAXIMALE_POSSIBLE,
        error_messages={
            "max_value": _("La jauge ne peut pas dépasser {max_value} places."),
        },
    )
    disambiguatingDescription = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    eventStatus = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    audience = serializers.DictField(required=False)
    keywords = serializers.ListField(child=serializers.CharField(), required=False)

    # Nested structures
    image = serializers.ListField(child=serializers.CharField(), required=False)
    offers = serializers.DictField(required=False)
    additionalProperty = serializers.ListField(child=serializers.DictField(), required=False)

    # Semantic category display label (schema.org/Thing.additionalType)
    additionalType = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate(self, attrs: Dict[str, Any]) -> Dict[str, Any]:
        # Strictly validate uploaded images if present in request.FILES
        req = self.context.get("request") if hasattr(self, 'context') else None
        if req is not None and hasattr(req, 'FILES'):
            for fname in ("img", "sticker_img"):
                f = req.FILES.get(fname)
                if f:
                    _validate_uploaded_image(f)

        # La fin ne peut pas etre avant le debut. Meme regle que Event.clean(),
        # que DRF n'appelle pas.
        # / End cannot be before start. Same rule as Event.clean(), not called by DRF.
        date_de_debut = attrs.get("startDate")
        date_de_fin = attrs.get("endDate")
        if date_de_debut and date_de_fin and date_de_fin < date_de_debut:
            raise serializers.ValidationError({
                "endDate": MESSAGE_FIN_AVANT_LE_DEBUT,
            })

        # additionalProperty "blockedResource" = l'id d'une ressource du module
        # réservation (celui de l'URL /booking/<id>/resource/). L'événement occupe
        # la ressource : ses créneaux qui chevauchent l'événement ne sont plus
        # réservables. Même règle que l'admin (EventForm.clean) : sans date de fin,
        # on ne sait pas jusqu'à quand bloquer.
        # / "blockedResource" = a booking Resource id. Same rule as the admin: end date
        # required.
        attrs["ressource_a_bloquer"] = None
        for propriete in attrs.get("additionalProperty") or []:
            if str(propriete.get("name")).lower() != "blockedresource":
                continue

            identifiant_de_la_ressource = propriete.get("value")
            ressource_a_bloquer = _trouver_la_ressource_a_bloquer(identifiant_de_la_ressource)
            if ressource_a_bloquer is None:
                raise serializers.ValidationError({
                    "additionalProperty": MESSAGE_RESSOURCE_A_BLOQUER_INTROUVABLE % {
                        "identifiant": identifiant_de_la_ressource,
                    },
                })

            if not date_de_fin:
                raise serializers.ValidationError({
                    "endDate": MESSAGE_FIN_OBLIGATOIRE_POUR_BLOQUER,
                })

            attrs["ressource_a_bloquer"] = ressource_a_bloquer
            break

        _valider_les_bornes_des_offres(attrs.get("offers") or {})

        return attrs

    def validate_description(self, value):
        # Description longue affichée en HTML sur la page de l'évènement. Un
        # texte brut est d'abord converti en HTML (sauts de ligne, liens). Puis
        # on nettoie comme l'admin (Administration/admin/site.py), contre le XSS,
        # et on range le HTML (lignes vides, listes coupées).
        # / Plain text becomes HTML, then sanitize and tidy it like the admin.
        if not value:
            return value
        return normaliser_html_editeur(clean_html(texte_brut_vers_html(value)))

    def create(self, validated_data: Dict[str, Any]) -> Event:
        # Extract top-level fields
        name: str = validated_data["name"]
        start = validated_data["startDate"]
        end = validated_data.get("endDate")
        url = validated_data.get("url")
        same_as = validated_data.get("sameAs")
        max_cap = validated_data.get("maximumAttendeeCapacity")
        short_desc = validated_data.get("disambiguatingDescription")
        long_desc = validated_data.get("description")
        # Determine internal category code from semantic @type
        requested_type = (self.initial_data.get("@type") or "Event").strip()
        cat_code = SCHEMA_TYPE_TO_CATEGORY.get(requested_type.lower(), Event.CHANTIER)
        # Allow clients to explicitly set a human-readable category via additionalType (display label)
        addl_type_label = validated_data.get("additionalType")
        if addl_type_label:
            mapped = DISPLAY_TO_CATEGORY.get(str(addl_type_label).strip().lower())
            if mapped:
                cat_code = mapped
        super_event_uuid = validated_data.get("superEvent")
        event_status = (validated_data.get("eventStatus") or "").lower() if validated_data.get("eventStatus") else None
        audience = validated_data.get("audience") or {}
        keywords: List[str] = validated_data.get("keywords") or []
        offers = validated_data.get("offers") or {}
        add_props: List[Dict[str, Any]] = validated_data.get("additionalProperty") or []

        # eventStatus → published
        published = True
        if event_status:
            if "eventscheduled" in event_status:
                published = True
            elif "eventcancelled" in event_status:
                published = False
            else:
                # default to True if unrecognized
                published = True

        # audience → private
        private = False
        try:
            aud_type = (audience.get("audienceType") or "").lower()
            private = aud_type == "private"
        except Exception:
            private = False

        # offers mapping
        max_per_user: Optional[int] = None
        refund_days: Optional[int] = None
        try:
            elig = offers.get("eligibleQuantity") or {}
            max_per_user = elig.get("maxValue")
        except Exception:
            pass
        try:
            ret = offers.get("returnPolicy") or {}
            refund_days = ret.get("merchantReturnDays")
        except Exception:
            pass

        # full_url / external
        full_url = same_as or url
        is_external = bool(same_as)

        # Validate category & parent (semantic rule: ACTION requires superEvent)
        parent_obj = None
        # If superEvent provided with generic Event, we treat it as ACTION
        if super_event_uuid and cat_code == Event.CHANTIER and requested_type.lower() in ("event", "socialevent"):
            cat_code = Event.ACTION
        if cat_code == Event.ACTION and not super_event_uuid:
            raise serializers.ValidationError({"superEvent": "Ce champ est requis quand la catégorie est ACTION."})
        if super_event_uuid:
            try:
                parent_obj = Event.objects.get(uuid=super_event_uuid)
            except Event.DoesNotExist:
                raise serializers.ValidationError({"superEvent": "Evènement parent introuvable."})

        # Le couple nom + date de début est unique (Event.unique_together) : sans ce
        # contrôle, PostgreSQL refuse l'insertion et l'API renvoie une 500. Il est fait
        # ici et non dans validate() : validate() reste sans requête sur les évènements,
        # ce qui permet de tester la validation seule, hors d'un lieu.
        # / name + start date is unique. Checked here, not in validate(), so that
        # validate() runs no event query and can be tested outside a tenant.
        if _le_nom_et_la_date_sont_deja_pris(name, start):
            raise serializers.ValidationError({"name": MESSAGE_NOM_ET_DATE_DEJA_PRIS})

        # Generate a unique slug from name to avoid unique constraint violations on repeated tests
        base_slug = slugify(name) or "event"
        slug_value = base_slug
        # If collision, append a short random suffix
        while Event.objects.filter(slug=slug_value).exists():
            suffix = "-" + "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
            slug_value = f"{base_slug}{suffix}"

        # Create Event
        create_kwargs = {
            "name": name,
            "slug": slug_value,
            "datetime": start,
            "end_datetime": end,
            "full_url": full_url,
            "is_external": is_external,
            "short_description": short_desc,
            "long_description": long_desc,
            "published": published,
            "archived": False,
            "private": private,
            "categorie": cat_code,
            "parent": parent_obj,
            "ressource_bloquee": validated_data.get("ressource_a_bloquer"),
        }
        if max_cap is not None:
            create_kwargs["jauge_max"] = max_cap
        if max_per_user is not None:
            create_kwargs["max_per_user"] = max_per_user
        if refund_days is not None:
            create_kwargs["refund_deadline"] = refund_days

        event = Event.objects.create(**create_kwargs)

        # keywords → tags
        if keywords:
            for tag_name in keywords:
                if not tag_name:
                    continue
                tag_obj, _ = Tag.objects.get_or_create(name=str(tag_name).strip())
                event.tag.add(tag_obj)

        # additionalProperty → options & custom message
        def _extract_values(prop_name: str) -> List[str]:
            for p in add_props:
                if str(p.get("name")).lower() == prop_name.lower():
                    v = p.get("value")
                    if isinstance(v, list):
                        return [str(x) for x in v]
                    if isinstance(v, str):
                        return [v]
            return []

        radio_names = _extract_values("optionsRadio")
        if radio_names:
            for opt_name in radio_names:
                try:
                    opt = OptionGenerale.objects.get(name=opt_name)
                except OptionGenerale.DoesNotExist:
                    # Create missing options to keep API v2 setup simple
                    # Cree l'option si elle n'existe pas (FALC)
                    opt = OptionGenerale.objects.create(name=opt_name)
                event.options_radio.add(opt)

        checkbox_names = _extract_values("optionsCheckbox")
        if checkbox_names:
            for opt_name in checkbox_names:
                try:
                    opt = OptionGenerale.objects.get(name=opt_name)
                except OptionGenerale.DoesNotExist:
                    # Create missing options to keep API v2 setup simple
                    # Cree l'option si elle n'existe pas (FALC)
                    opt = OptionGenerale.objects.create(name=opt_name)
                event.options_checkbox.add(opt)

        # customConfirmationMessage
        for p in add_props:
            if str(p.get("name")).lower() == "customconfirmationmessage":
                val = p.get("value")
                if isinstance(val, str) and val.strip():
                    event.custom_confirmation_message = val.strip()
                    event.save(update_fields=["custom_confirmation_message"])
                break

        return event


class ObjetImbriqueAbsentEnMultipart(serializers.DictField):
    """
    DictField qui reste ABSENT en multipart quand le client ne l'envoie pas.
    / DictField that stays ABSENT in multipart when the client does not send it.

    LOCALISATION : api_v2/serializers.py

    INDISPENSABLE pour un PATCH : en multipart, DictField.get_value renvoie
    toujours un dictionnaire vide, même si le champ n'est pas envoyé. Le PATCH
    croirait alors recevoir « audience » ou « offers » vides. Ici, sans aucune
    clé « <nom>.xxx » dans la requête, le champ vaut `empty` (absent).
    S'il est envoyé en multipart, il arrive vide et le serializer le refuse.
    / In multipart DictField.get_value always returns an empty dict. Without any
    "<name>.xxx" key, this field is `empty` (absent) instead.
    """

    def get_value(self, dictionary):
        if html.is_html_input(dictionary):
            prefixe_du_champ = f"{self.field_name}."
            for cle_recue in dictionary:
                if cle_recue.startswith(prefixe_du_champ):
                    return super().get_value(dictionary)
            return empty
        return super().get_value(dictionary)


class EventPatchSerializer(serializers.Serializer):
    """
    Modifie une partie d'un évènement (PATCH /api/v2/events/{uuid ou slug}/).
    / Partially updates an event.

    LOCALISATION : api_v2/serializers.py
    Appelé par : api_v2/views.py:EventViewSet.partial_update

    RÈGLE : seuls les champs ENVOYÉS changent. Un champ absent garde sa valeur.

    CHAMPS (vocabulaire schema.org -> champ du modèle Event) :
    - name -> name ; startDate -> datetime ; endDate -> end_datetime (null = sans fin)
    - maximumAttendeeCapacity -> jauge_max
    - disambiguatingDescription -> short_description
    - description -> long_description, nettoyée par clean_html (contre le XSS)
    - eventStatus : EventScheduled = publié, EventCancelled = non publié
    - audience.audienceType : « private » = non fédérable, « public » = fédérable
    - keywords : REMPLACE tous les tags ([] les retire tous)
    - offers.eligibleQuantity.maxValue -> max_per_user (null = sans limite)
    - offers.returnPolicy.merchantReturnDays -> refund_deadline
    - additionalType : le libellé d'une catégorie (« Concert », « Workcamp »…)
    - additionalProperty :
        blockedResource (id de ressource, null ou "" = libérer la ressource),
        customConfirmationMessage ("" = retirer le message),
        optionsRadio / optionsCheckbox (REMPLACENT la liste d'options)
    - fichiers img et sticker_img (multipart)

    `@type` n'est PAS lu : un client renvoie souvent « Event » par habitude, ce qui
    changerait la catégorie sans le vouloir. La catégorie change par additionalType.
    / `@type` is NOT read: the category changes through additionalType only.

    Les règles de la création s'appliquent aux valeurs FINALES (existant + modif) :
    la fin après le début, une date de fin si une ressource est bloquée, et un
    couple nom + date de début libre.
    / Creation rules apply to the FINAL values (existing + patch).

    FORMAT : JSON pour tous les champs. En multipart, DRF reçoit les objets imbriqués
    (audience, offers) VIDES : ils sont refusés par une erreur 400, jamais ignorés.
    Envoyer les fichiers en multipart, et le reste en JSON.
    / Multipart drops nested objects: they are rejected (400), never silently ignored.
    """

    name = serializers.CharField(max_length=200, required=False)
    startDate = serializers.DateTimeField(required=False)
    endDate = serializers.DateTimeField(required=False, allow_null=True)
    maximumAttendeeCapacity = serializers.IntegerField(
        required=False,
        min_value=0,
        max_value=Event.JAUGE_MAXIMALE_POSSIBLE,
    )
    disambiguatingDescription = serializers.CharField(
        max_length=250, required=False, allow_blank=True, allow_null=True,
    )
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    eventStatus = serializers.CharField(required=False)
    audience = ObjetImbriqueAbsentEnMultipart(required=False)
    keywords = serializers.ListField(child=serializers.CharField(), required=False, allow_empty=True)
    offers = ObjetImbriqueAbsentEnMultipart(required=False)
    additionalType = serializers.CharField(required=False)
    additionalProperty = serializers.ListField(child=serializers.DictField(), required=False)

    def validate_description(self, value):
        # Même conversion et même nettoyage qu'à la création.
        # / Same conversion and sanitizing as on creation.
        if not value:
            return value
        return normaliser_html_editeur(clean_html(texte_brut_vers_html(value)))

    def validate_eventStatus(self, value):
        # Renvoie True (publié) ou False (non publié).
        # / Returns True (published) or False (unpublished).
        statut_en_minuscules = value.lower()
        if "eventscheduled" in statut_en_minuscules:
            return True
        if "eventcancelled" in statut_en_minuscules:
            return False
        raise serializers.ValidationError(
            _("eventStatus doit valoir https://schema.org/EventScheduled ou https://schema.org/EventCancelled.")
        )

    def validate_audience(self, value):
        # Renvoie True (non fédérable) ou False (fédérable).
        # Un dictionnaire vide arrive aussi quand audience est envoyé en multipart.
        # / Returns True (non-federable) or False (federable).
        type_de_public = value.get("audienceType")
        if type_de_public not in ("private", "public"):
            raise serializers.ValidationError(
                _("audience.audienceType doit valoir « private » ou « public ». En multipart, envoyez audience en JSON.")
            )
        return type_de_public == "private"

    def validate_offers(self, value):
        # Un dictionnaire vide arrive aussi quand offers est envoyé en multipart.
        # / An empty dict also arrives when offers is sent as multipart.
        if not value:
            raise serializers.ValidationError(
                _("offers est vide. En multipart, envoyez offers en JSON.")
            )
        return value

    def validate_additionalType(self, value):
        # Renvoie le code interne de la catégorie (ex : « LIV » pour Concert).
        # / Returns the internal category code.
        code_de_la_categorie = DISPLAY_TO_CATEGORY.get(_display_norm(value))
        if code_de_la_categorie is None:
            libelles_acceptes = ", ".join(sorted(DISPLAY_TO_CATEGORY.keys()))
            raise serializers.ValidationError(
                _("Catégorie inconnue : %(libelle)s. Catégories possibles : %(liste)s.") % {
                    "libelle": value,
                    "liste": libelles_acceptes,
                }
            )
        return code_de_la_categorie

    def validate_additionalProperty(self, value):
        """
        Transforme la liste de PropertyValue en dictionnaire « champ du modèle -> valeur ».
        Un nom de propriété inconnu est refusé, pour ne jamais ignorer une modification.
        / Turns the PropertyValue list into a "model field -> value" dict.
        """
        proprietes_a_modifier = {}
        for propriete in value:
            nom_de_la_propriete = str(propriete.get("name") or "")
            valeur_de_la_propriete = propriete.get("value")
            nom_en_minuscules = nom_de_la_propriete.lower()

            if nom_en_minuscules == "blockedresource":
                # Vide ou null : l'évènement libère la ressource.
                # / Empty or null: the event releases the resource.
                if valeur_de_la_propriete in (None, ""):
                    proprietes_a_modifier["ressource_bloquee"] = None
                    continue
                ressource_a_bloquer = _trouver_la_ressource_a_bloquer(valeur_de_la_propriete)
                if ressource_a_bloquer is None:
                    raise serializers.ValidationError(
                        MESSAGE_RESSOURCE_A_BLOQUER_INTROUVABLE % {
                            "identifiant": valeur_de_la_propriete,
                        }
                    )
                proprietes_a_modifier["ressource_bloquee"] = ressource_a_bloquer

            elif nom_en_minuscules == "customconfirmationmessage":
                message_nettoye = str(valeur_de_la_propriete or "").strip()
                proprietes_a_modifier["custom_confirmation_message"] = message_nettoye or None

            elif nom_en_minuscules in ("optionsradio", "optionscheckbox"):
                if not isinstance(valeur_de_la_propriete, list):
                    raise serializers.ValidationError(
                        _("%(nom)s doit être une liste de noms d'options.") % {
                            "nom": nom_de_la_propriete,
                        }
                    )
                noms_des_options = []
                for nom_d_option in valeur_de_la_propriete:
                    noms_des_options.append(str(nom_d_option))
                if nom_en_minuscules == "optionsradio":
                    proprietes_a_modifier["options_radio"] = noms_des_options
                else:
                    proprietes_a_modifier["options_checkbox"] = noms_des_options

            else:
                raise serializers.ValidationError(
                    _("Propriété inconnue : %(nom)s. Propriétés possibles : blockedResource, "
                      "customConfirmationMessage, optionsRadio, optionsCheckbox.") % {
                        "nom": nom_de_la_propriete,
                    }
                )
        return proprietes_a_modifier

    def validate(self, attrs):
        evenement = self.instance

        # Les images envoyées en multipart : mêmes contrôles qu'à la création.
        # / Multipart images: same checks as on creation.
        requete = self.context.get("request")
        if requete is not None:
            for nom_du_fichier in ("img", "sticker_img"):
                fichier_envoye = requete.FILES.get(nom_du_fichier)
                if fichier_envoye:
                    _validate_uploaded_image(fichier_envoye)

        if "offers" in attrs:
            _valider_les_bornes_des_offres(attrs["offers"])
            # refund_deadline n'accepte pas null (max_per_user, si : null = sans limite).
            # / refund_deadline is not nullable (max_per_user is: null = no limit).
            politique_de_remboursement = attrs["offers"].get("returnPolicy")
            if (
                isinstance(politique_de_remboursement, dict)
                and "merchantReturnDays" in politique_de_remboursement
                and politique_de_remboursement["merchantReturnDays"] is None
            ):
                raise serializers.ValidationError({
                    "offers": _("returnPolicy.merchantReturnDays ne peut pas être vide."),
                })

        # Les valeurs FINALES : celle envoyée si elle est là, sinon celle en base.
        # / FINAL values: the one sent if present, otherwise the stored one.
        date_de_debut_finale = attrs.get("startDate", evenement.datetime)
        if "endDate" in attrs:
            date_de_fin_finale = attrs["endDate"]
        else:
            date_de_fin_finale = evenement.end_datetime

        if date_de_fin_finale and date_de_fin_finale < date_de_debut_finale:
            raise serializers.ValidationError({"endDate": MESSAGE_FIN_AVANT_LE_DEBUT})

        proprietes_a_modifier = attrs.get("additionalProperty") or {}
        if "ressource_bloquee" in proprietes_a_modifier:
            une_ressource_sera_bloquee = proprietes_a_modifier["ressource_bloquee"] is not None
        else:
            une_ressource_sera_bloquee = evenement.ressource_bloquee_id is not None
        if une_ressource_sera_bloquee and not date_de_fin_finale:
            raise serializers.ValidationError({"endDate": MESSAGE_FIN_OBLIGATOIRE_POUR_BLOQUER})

        nom_final = attrs.get("name", evenement.name)
        if _le_nom_et_la_date_sont_deja_pris(nom_final, date_de_debut_finale, evenement_a_ignorer=evenement):
            raise serializers.ValidationError({"name": MESSAGE_NOM_ET_DATE_DEJA_PRIS})

        # La catégorie « Volunteering » (ACTION) exige un évènement parent.
        # / The ACTION category requires a parent event.
        if attrs.get("additionalType") == Event.ACTION and evenement.parent_id is None:
            raise serializers.ValidationError({
                "additionalType": _("La catégorie bénévolat demande un évènement parent."),
            })

        return attrs

    def update(self, evenement, validated_data):
        """
        Applique les champs reçus, puis enregistre une seule fois.
        Les tags et les options (ManyToMany) sont posés après l'enregistrement.
        / Applies the received fields, saves once, then sets the ManyToMany relations.
        """
        with transaction.atomic():
            if "name" in validated_data:
                evenement.name = validated_data["name"]
            if "startDate" in validated_data:
                evenement.datetime = validated_data["startDate"]
            if "endDate" in validated_data:
                evenement.end_datetime = validated_data["endDate"]
            if "maximumAttendeeCapacity" in validated_data:
                evenement.jauge_max = validated_data["maximumAttendeeCapacity"]
            if "disambiguatingDescription" in validated_data:
                evenement.short_description = validated_data["disambiguatingDescription"]
            if "description" in validated_data:
                evenement.long_description = validated_data["description"]
            if "eventStatus" in validated_data:
                evenement.published = validated_data["eventStatus"]
            if "audience" in validated_data:
                evenement.private = validated_data["audience"]
            if "additionalType" in validated_data:
                evenement.categorie = validated_data["additionalType"]

            offres = validated_data.get("offers") or {}
            quantite_eligible = offres.get("eligibleQuantity")
            if isinstance(quantite_eligible, dict) and "maxValue" in quantite_eligible:
                evenement.max_per_user = quantite_eligible["maxValue"]
            politique_de_remboursement = offres.get("returnPolicy")
            if isinstance(politique_de_remboursement, dict) and "merchantReturnDays" in politique_de_remboursement:
                evenement.refund_deadline = politique_de_remboursement["merchantReturnDays"]

            proprietes_a_modifier = validated_data.get("additionalProperty") or {}
            if "ressource_bloquee" in proprietes_a_modifier:
                evenement.ressource_bloquee = proprietes_a_modifier["ressource_bloquee"]
            if "custom_confirmation_message" in proprietes_a_modifier:
                evenement.custom_confirmation_message = proprietes_a_modifier["custom_confirmation_message"]

            # Fichiers multipart, déjà contrôlés dans validate().
            # / Multipart files, already checked in validate().
            requete = self.context.get("request")
            if requete is not None:
                image_principale = requete.FILES.get("img")
                if image_principale:
                    evenement.img = image_principale
                vignette = requete.FILES.get("sticker_img")
                if vignette:
                    evenement.sticker_img = vignette

            # Event.save() recalcule le slug et l'URL à partir du nom et de la date.
            # / Event.save() recomputes the slug and URL from the name and date.
            evenement.save()

            if "keywords" in validated_data:
                tags_de_l_evenement = []
                for nom_du_tag in validated_data["keywords"]:
                    nom_du_tag_nettoye = str(nom_du_tag).strip()
                    if not nom_du_tag_nettoye:
                        continue
                    tag, tag_cree = Tag.objects.get_or_create(name=nom_du_tag_nettoye)
                    tags_de_l_evenement.append(tag)
                evenement.tag.set(tags_de_l_evenement)

            for nom_du_champ in ("options_radio", "options_checkbox"):
                if nom_du_champ not in proprietes_a_modifier:
                    continue
                options_de_l_evenement = []
                for nom_d_option in proprietes_a_modifier[nom_du_champ]:
                    # Option créée si elle n'existe pas, comme à la création.
                    # / Option created if missing, like on creation.
                    option, option_creee = OptionGenerale.objects.get_or_create(name=nom_d_option)
                    options_de_l_evenement.append(option)
                getattr(evenement, nom_du_champ).set(options_de_l_evenement)

        return evenement


class PostalAddressCreateSerializer(serializers.Serializer):
    """
    schema.org/PostalAddress input serializer for creation.

    Accepted fields (schema.org names):
      - name (optional, Text) → internal name helper
      - streetAddress (required, Text)
      - addressLocality (required, Text)
      - addressRegion (optional, Text)
      - postalCode (required, Text)
      - addressCountry (required, Text)
      - geo (optional) { "latitude": number, "longitude": number }
    """

    # Optional label for quick finding later (maps to model.name)
    name = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=400)

    # Required address lines
    streetAddress = serializers.CharField()
    addressLocality = serializers.CharField()
    addressRegion = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    postalCode = serializers.CharField()
    addressCountry = serializers.CharField()

    geo = serializers.DictField(required=False)

    def validate(self, attrs: Dict[str, Any]) -> Dict[str, Any]:
        # Validate uploaded images if provided via multipart request
        req = self.context.get("request") if hasattr(self, 'context') else None
        if req is not None and hasattr(req, 'FILES'):
            for fname in ("img", "sticker_img"):
                f = req.FILES.get(fname)
                if f:
                    _validate_uploaded_image(f)
        return attrs

    def create(self, validated_data: Dict[str, Any]) -> PostalAddress:
        geo = validated_data.pop("geo", {}) or {}
        lat = geo.get("latitude")
        lon = geo.get("longitude")
        return PostalAddress.objects.create(
            name=validated_data.get("name") or None,
            street_address=validated_data["streetAddress"],
            address_locality=validated_data["addressLocality"],
            address_region=validated_data.get("addressRegion"),
            postal_code=validated_data["postalCode"],
            address_country=validated_data["addressCountry"],
            latitude=lat,
            longitude=lon,
        )




class SemanticProductFromSaleLineSerializer(serializers.Serializer):
    """
    Sérializer sémantique (schema.org) pour une ligne de vente.

    Objectif:
    - Prendre les mêmes données métier qu'un `LigneArticleSerializer` (même instance source),
      mais produire une représentation sémantique lisible par humains et machines.
    - Sortie au format schema.org avec `@type: Product`.

    Remarques FALC (Facile À Lire et à Comprendre):
    - On décrit le produit de la ligne (Product) avec ses infos principales.
    - On ajoute une offre (Offer) avec le prix unitaire et la devise.
    - On inclut des infos utiles en plus (TVA, quantité, UUID de la ligne) dans `additionalProperty`.
    - Cette classe n'altère pas la donnée en base; elle ne fait que formater la réponse.
    """

    # Ce Serializer est « read-only » et reconstruit un dict sémantique depuis l'instance

    def _absolute_url(self, relative_url: str) -> str:
        request = self.context.get('request')
        if request and relative_url:
            try:
                return request.build_absolute_uri(relative_url)
            except Exception:
                return relative_url
        return relative_url

    def to_representation(self, instance: LigneArticle) -> Dict[str, Any]:
        # Sécurise les accès aux relations
        productsold: PriceSold | None = getattr(instance, 'pricesold', None)
        product: Product | None = None
        if productsold and getattr(productsold, 'productsold', None):
            product = productsold.productsold.product

        # Nom et descriptions
        name = product.name if (product and product.name) else _('Product')
        short_desc = getattr(product, 'short_description', None) if product else None
        long_desc = getattr(product, 'long_description', None) if product else None
        description = long_desc or short_desc

        # Image (si présente)
        image_url = None
        if product and getattr(product, 'img', None):
            try:
                # Tente d'utiliser une variante raisonnable si dispo
                if hasattr(product.img, 'med') and hasattr(product.img.med, 'url'):
                    image_url = self._absolute_url(product.img.med.url)
                elif hasattr(product.img, 'url'):
                    image_url = self._absolute_url(product.img.url)
            except Exception:
                image_url = None

        # Prix unitaire TTC (à partir de LigneArticle.amount en centimes)
        price_unit_eur = None
        if instance.amount is not None:
            try:
                price_unit_eur = str(Decimal(instance.amount) / Decimal('100'))
            except Exception:
                price_unit_eur = None

        # Catégorie (affichage lisible si disponible)
        category = None
        if product and hasattr(product, 'get_categorie_article_display'):
            try:
                category = product.get_categorie_article_display()
            except Exception:
                category = None

        # Identifiants
        sku = str(product.uuid) if product else None
        product_id = str(product.uuid) if product else None

        # Offre schema.org (simplifiée)
        offers = None
        if price_unit_eur is not None:
            offers = {
                "@type": "Offer",
                # Prix TTC unitaire au moment de la vente
                "price": price_unit_eur,
                "priceCurrency": "EUR",
            }

        # Propriétés additionnelles utiles (claires et FALC)
        additional_property = [
            {
                "@type": "PropertyValue",
                "name": "sale_line_uuid",
                "value": str(instance.uuid),
                "description": "Identifiant unique de la ligne de vente",
            },
            {
                "@type": "PropertyValue",
                "name": "quantity",
                "value": str(instance.qty),
                "description": "Quantité vendue",
            },
            {
                "@type": "PropertyValue",
                "name": "vat",
                "value": str(instance.vat),
                "description": "TVA appliquée en pourcentage",
            },
        ]

        if getattr(instance, 'payment_method', None):
            additional_property.append({
                "@type": "PropertyValue",
                "name": "payment_method",
                "value": instance.payment_method,
                "description": "Méthode de paiement",
            })

        if getattr(instance, 'status', None):
            additional_property.append({
                "@type": "PropertyValue",
                "name": "status",
                "value": instance.status,
                "description": "Statut de la ligne",
            })

        # Construction finale schema.org/Product
        data: Dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": name,
            "sku": sku,
            "category": category,
            "description": description,
            "productID": product_id,
            "datePublished": instance.datetime.isoformat() if instance.datetime else None,
            "offers": offers,
            # Informations complémentaires simples et utiles
            "additionalProperty": additional_property,
        }

        if image_url:
            data["image"] = image_url

        return data


class ProductSchemaSerializer(serializers.Serializer):
    """
    schema.org/Product output serializer for API v2 product resources.
    Sortie schema.org/Product pour les produits API v2.

    MODE COMPTABLE (`context["pour_la_comptabilite"]`, route `?accounting=true`, fiche
    06-C §5.2) : tous les tarifs, archivés compris, lus dans `tous_les_tarifs` (un
    `Prefetch` de la vue), et les propriétés comptables du produit et de ses tarifs.
    La vue met aussi dans le contexte `taux_de_tva_du_lieu` et
    `comptes_du_plan_par_defaut` : lus une fois pour tout le catalogue.
    / Accounting mode: every price, and the accounting properties.
    """

    def to_representation(self, instance: Product) -> Dict[str, Any]:
        description = instance.long_description or instance.short_description
        category = instance.get_categorie_article_display() if hasattr(instance, "get_categorie_article_display") else None
        pour_la_comptabilite = self.context.get("pour_la_comptabilite", False)

        if pour_la_comptabilite:
            tarifs_du_produit = instance.tous_les_tarifs
        else:
            tarifs_du_produit = instance.prices.filter(archived=False).select_related("asset").order_by("order")

        offers: List[Dict[str, Any]] = []
        for price in tarifs_du_produit:
            # Un tarif en points ou en temps porte le code de sa monnaie, pas EUR.
            # / A points or time price carries its currency code, not EUR.
            code_de_la_monnaie = "EUR"
            if price.asset is not None:
                code_de_la_monnaie = price.asset.currency_code
            offer: Dict[str, Any] = {
                "@type": "Offer",
                "identifier": str(price.uuid),
                "name": price.name,
                "price": str(price.prix),
                "priceCurrency": code_de_la_monnaie,
                "freePrice": bool(price.free_price),
            }

            # Optional semantic helpers
            if price.stock is not None:
                offer["inventoryLevel"] = {
                    "@type": "QuantitativeValue",
                    "value": price.stock,
                }
            if price.max_per_user is not None:
                offer["eligibleQuantity"] = {
                    "@type": "QuantitativeValue",
                    "maxValue": price.max_per_user,
                }

            additional_property = []
            if price.recurring_payment:
                additional_property.append({
                    "@type": "PropertyValue",
                    "name": "recurringPayment",
                    "value": True,
                })
                additional_property.append({
                    "@type": "PropertyValue",
                    "name": "subscriptionType",
                    "value": price.subscription_type,
                })
            # .all() lit le préchargement du catalogue comptable (values_list l'ignore).
            # / .all() uses the accounting catalogue's prefetch (values_list ignores it).
            adhesion_ids = [adhesion.pk for adhesion in price.adhesions_obligatoires.all()]
            if adhesion_ids:
                additional_property.append({
                    "@type": "PropertyValue",
                    "name": "membershipRequiredProducts",
                    "value": [str(pk) for pk in adhesion_ids],
                })
            if price.manual_validation:
                additional_property.append({
                    "@type": "PropertyValue",
                    "name": "manualValidation",
                    "value": True,
                })
            if pour_la_comptabilite:
                additional_property.append(_propriete_schema("archived", bool(price.archived)))
                additional_property.append(
                    _propriete_schema("soldByWeightOrVolume", bool(price.poids_mesure))
                )
            if additional_property:
                offer["additionalProperty"] = additional_property

            offers.append(offer)

        data: Dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "Product",
            "identifier": str(instance.uuid),
            "sku": str(instance.uuid),
            "name": instance.name,
            "description": description,
            "category": category,
            "offers": offers,
        }
        if pour_la_comptabilite:
            data["additionalProperty"] = self._proprietes_comptables(instance)

        return {k: v for k, v in data.items() if v not in (None, "", [])}

    def _proprietes_comptables(self, produit: Product) -> List[Dict[str, Any]]:
        """
        Ce qu'un logiciel comptable doit savoir d'un produit pour le recopier (fiche
        06-C §5.2) : type, catégorie de caisse, TVA effective, compte de vente, s'il
        s'agit d'une vente, s'il est archivé. Une règle qui ne répond pas (compte ou
        TVA inconnus) donne sa phrase à la place de la valeur : le reste du catalogue
        est rendu quand même.
        / What an accounting software needs to copy a product. A rule that cannot
        answer gives its sentence instead of the value.

        LOCALISATION : api_v2/serializers.py
        """
        proprietes = []

        # Le libellé du type « N » est la consigne d'un menu (« Sélectionner une
        # catégorie ») : le logiciel comptable en ferait une catégorie. C'est le type
        # par défaut de tout article de caisse.
        # / Type "N"'s label is a menu prompt; it is the default of every POS item.
        if produit.categorie_article == Product.NONE:
            libelle_du_type = _("Article de caisse")
        else:
            libelle_du_type = produit.get_categorie_article_display()
        proprietes.append(_propriete_schema("productType", {
            "code": produit.categorie_article,
            "label": str(libelle_du_type),
        }))

        categorie_de_caisse = produit.categorie_pos
        if categorie_de_caisse is not None:
            proprietes.append(_propriete_schema("posCategory", {
                "identifier": str(categorie_de_caisse.uuid),
                "name": categorie_de_caisse.name,
                "order": categorie_de_caisse.poid_liste,
            }))

        try:
            taux_de_tva = taux_de_tva_du_produit(
                produit, self.context.get("taux_de_tva_du_lieu")
            )
            proprietes.append(
                _propriete_schema("vatRate", str(taux_de_tva.quantize(Decimal("0.01"))))
            )
        except ConsigneRembourseeManquante as erreur:
            proprietes.append(_propriete_schema("vatRateError", str(erreur)))

        try:
            compte_de_vente = compte_pour_produit(
                produit, self.context.get("comptes_du_plan_par_defaut")
            )
            proprietes.append(_propriete_schema("accountingAccount", {
                "number": compte_de_vente.numero_de_compte,
                "label": compte_de_vente.libelle_du_compte,
            }))
        except CompteComptableManquant as erreur:
            proprietes.append(_propriete_schema("accountingAccountError", str(erreur)))

        proprietes.append(_propriete_schema(
            "forAccountingSync", est_une_vente_pour_la_comptabilite(produit)
        ))
        proprietes.append(_propriete_schema("archived", bool(produit.archive)))
        return proprietes


def _propriete_schema(nom, valeur):
    """
    Une propriété schema.org (`PropertyValue`) : `{"@type", "name", "value"}`.
    / A schema.org PropertyValue.

    LOCALISATION : api_v2/serializers.py
    """
    return {"@type": "PropertyValue", "name": nom, "value": valeur}


class ProductCreateSerializer(serializers.Serializer):
    """
    schema.org/Product input serializer for product creation with prices and form fields.
    Serializer simple pour creer un produit, ses tarifs, et son formulaire dynamique.
    """

    name = serializers.CharField(max_length=500)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    category = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    offers = serializers.ListField(child=serializers.DictField(), required=True)
    additionalProperty = serializers.ListField(child=serializers.DictField(), required=False)
    isRelatedTo = serializers.JSONField(required=False)

    def validate_description(self, value):
        # Description longue affichée en HTML (|safe) : formulaire d'adhésion,
        # cartes d'adhésion, page Badgeuse. Même conversion et même nettoyage
        # que pour les events, contre le XSS.
        # / Long description rendered as HTML: same conversion and sanitizing as events.
        if not value:
            return value
        return normaliser_html_editeur(clean_html(texte_brut_vers_html(value)))

    def _normalize_category(self, raw: Optional[str]) -> str:
        if not raw:
            return Product.BILLET

        normalized = str(raw).strip().lower()

        display_to_code = {
            str(label).strip().lower(): code
            for code, label in Product.CATEGORIE_ARTICLE_CHOICES
        }

        synonyms = {
            "ticket": Product.BILLET,
            "ticket booking": Product.BILLET,
            "billet": Product.BILLET,
            "free booking": Product.FREERES,
            "reservation gratuite": Product.FREERES,
            "subscription or membership": Product.ADHESION,
            "membership": Product.ADHESION,
            "adhesion": Product.ADHESION,
            Product.BILLET.lower(): Product.BILLET,
            Product.FREERES.lower(): Product.FREERES,
            Product.ADHESION.lower(): Product.ADHESION,
        }

        if normalized in display_to_code:
            return display_to_code[normalized]
        if normalized in synonyms:
            return synonyms[normalized]

        raise serializers.ValidationError({"category": "Unknown category. Use a known label or code."})

    def _extract_additional_property(self, add_props: List[Dict[str, Any]], key: str) -> Any:
        for prop in add_props:
            name = str(prop.get("name", "")).strip().lower()
            if name == key.lower():
                return prop.get("value")
        return None

    def _extract_one_event_uuid(self, element: Any) -> Optional[str]:
        """
        Extrait l'UUID d'un seul element isRelatedTo (string ou objet schema.org).
        / Extract the UUID from a single isRelatedTo element (string or object).
        """
        if isinstance(element, str):
            valeur = element.strip()
            return valeur or None
        if isinstance(element, dict):
            identifier = element.get("identifier") or element.get("id") or element.get("uuid")
            if identifier:
                valeur = str(identifier).strip()
                return valeur or None
        return None

    def _extract_event_uuids(self, related: Any, add_props: List[Dict[str, Any]]) -> List[str]:
        """
        Retourne la liste des UUID d'evenements a relier au produit.
        / Return the list of event UUIDs to link to the product.

        isRelatedTo accepte trois formes :
        - une string (un seul event)              -> ["uuid"]
        - un objet schema.org {identifier: ...}   -> ["uuid"]
        - une liste de strings et/ou d'objets     -> ["uuidA", "uuidB", ...]
        En dernier recours, on lit additionalProperty["eventUuid"].
        / isRelatedTo accepts a string, a schema.org object, or a list of both.
        Falls back to additionalProperty["eventUuid"].
        """
        uuids: List[str] = []

        # Cas liste : on parcourt chaque element / List case: iterate each element
        if isinstance(related, list):
            for element in related:
                uuid_trouve = self._extract_one_event_uuid(element)
                if uuid_trouve:
                    uuids.append(uuid_trouve)
        # Cas simple : string ou objet unique / Single case: string or object
        else:
            uuid_trouve = self._extract_one_event_uuid(related)
            if uuid_trouve:
                uuids.append(uuid_trouve)

        # Repli : additionalProperty["eventUuid"] (string unique)
        # / Fallback: additionalProperty["eventUuid"] (single string)
        if not uuids:
            fallback = self._extract_additional_property(add_props, "eventUuid")
            if isinstance(fallback, str) and fallback.strip():
                uuids.append(fallback.strip())

        # Dedoublonnage en gardant l'ordre d'apparition
        # / De-duplicate while keeping the order of appearance
        uuids_uniques = list(dict.fromkeys(uuids))
        return uuids_uniques

    def _parse_form_fields(self, add_props: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        raw_fields = self._extract_additional_property(add_props, "formFields")
        if raw_fields is None:
            return []
        if isinstance(raw_fields, dict):
            return [raw_fields]
        if isinstance(raw_fields, list):
            return raw_fields
        return []

    def _extract_offer_property(self, offer: Dict[str, Any], key: str) -> Any:
        # Read from offer.additionalProperty (schema.org PropertyValue list)
        add_props = offer.get("additionalProperty") or []
        if isinstance(add_props, dict):
            add_props = [add_props]
        if isinstance(add_props, list):
            for prop in add_props:
                name = str(prop.get("name", "")).strip().lower()
                if name == key.lower():
                    return prop.get("value")
        return None

    def create(self, validated_data: Dict[str, Any]) -> Product:
        name = validated_data["name"]
        description = validated_data.get("description")
        category_raw = validated_data.get("category")
        offers = validated_data.get("offers") or []
        add_props = validated_data.get("additionalProperty") or []
        related = validated_data.get("isRelatedTo")

        if not offers:
            raise serializers.ValidationError({"offers": "At least one offer is required."})

        category_code = self._normalize_category(category_raw)

        form_fields = self._parse_form_fields(add_props)
        field_type_map = {
            "shorttext": ProductFormField.FieldType.SHORT_TEXT,
            "longtext": ProductFormField.FieldType.LONG_TEXT,
            "singleselect": ProductFormField.FieldType.SINGLE_SELECT,
            "radioselect": ProductFormField.FieldType.RADIO_SELECT,
            "multiselect": ProductFormField.FieldType.MULTI_SELECT,
            "boolean": ProductFormField.FieldType.BOOLEAN,
            "date": ProductFormField.FieldType.DATE,
            "datetime": ProductFormField.FieldType.DATETIME,
        }

        with transaction.atomic():
            product = Product.objects.create(
                name=name,
                long_description=description,
                publish=True,
                archive=False,
                categorie_article=category_code,
            )

            # Product-level max per user (semantic)
            # Maximum par utilisateur (niveau produit)
            max_per_user = self._extract_additional_property(add_props, "maxPerUser")
            if max_per_user is not None:
                try:
                    product.max_per_user = int(max_per_user)
                    product.save(update_fields=["max_per_user"])
                except Exception:
                    raise serializers.ValidationError({"maxPerUser": "Invalid value for maxPerUser."})

            for idx, offer in enumerate(offers):
                offer_name = offer.get("name")
                offer_price = offer.get("price")
                if not offer_name:
                    raise serializers.ValidationError({"offers": "Each offer must include a name."})
                if offer_price in (None, ""):
                    raise serializers.ValidationError({"offers": "Each offer must include a price."})

                order = int(offer.get("order") or (100 + idx))
                stock = offer.get("stock")
                max_per_user = offer.get("maxPerUser")

                # Support schema.org-like fields
                # inventoryLevel.value -> stock
                inventory_level = offer.get("inventoryLevel")
                if isinstance(inventory_level, dict):
                    inv_val = inventory_level.get("value")
                    if inv_val is not None:
                        stock = inv_val

                # eligibleQuantity.maxValue -> max_per_user
                eligible_quantity = offer.get("eligibleQuantity")
                if isinstance(eligible_quantity, dict):
                    max_val = eligible_quantity.get("maxValue")
                    if max_val is not None:
                        max_per_user = max_val

                # recurring payment and subscription type
                recurring_payment = offer.get("recurringPayment")
                if recurring_payment is None:
                    recurring_payment = self._extract_offer_property(offer, "recurringPayment")
                recurring_payment = bool(recurring_payment)

                subscription_type = offer.get("subscriptionType")
                if subscription_type is None:
                    subscription_type = self._extract_offer_property(offer, "subscriptionType")
                subscription_type = str(subscription_type or "").strip().upper() or None
                if subscription_type and subscription_type not in dict(Price.SUB_CHOICES):
                    raise serializers.ValidationError({"subscriptionType": "Invalid subscription type."})

                # Required membership product for this price
                # Can be passed as offer.membershipRequiredProduct or additionalProperty
                membership_required = offer.get("membershipRequiredProduct")
                if membership_required is None:
                    membership_required = self._extract_offer_property(offer, "membershipRequiredProduct")

                # Manual validation flag
                manual_validation = offer.get("manualValidation")
                if manual_validation is None:
                    manual_validation = self._extract_offer_property(offer, "manualValidation")
                manual_validation = bool(manual_validation)

                price_obj = Price.objects.create(
                    product=product,
                    name=str(offer_name),
                    prix=offer_price,
                    order=order,
                    free_price=bool(offer.get("freePrice")),
                    publish=True,
                    stock=stock,
                    max_per_user=max_per_user,
                    recurring_payment=recurring_payment,
                    subscription_type=subscription_type or Price.NA,
                    manual_validation=manual_validation,
                )

                # Link required membership product if requested
                if membership_required:
                    try:
                        membership_product = Product.objects.get(uuid=str(membership_required))
                    except Product.DoesNotExist:
                        raise serializers.ValidationError({"membershipRequiredProduct": "Product not found."})
                    if membership_product.categorie_article != Product.ADHESION:
                        raise serializers.ValidationError({"membershipRequiredProduct": "Product must be a membership."})
                    price_obj.adhesions_obligatoires.add(membership_product)

            for idx, field in enumerate(form_fields):
                label = field.get("label")
                field_type_raw = field.get("fieldType")
                if not label or not field_type_raw:
                    raise serializers.ValidationError({"formFields": "Each field needs label and fieldType."})

                field_type = field_type_map.get(str(field_type_raw).strip().lower())
                if not field_type:
                    raise serializers.ValidationError({"formFields": f"Unknown fieldType: {field_type_raw}"})

                ProductFormField.objects.create(
                    product=product,
                    label=str(label),
                    field_type=field_type,
                    required=bool(field.get("required")),
                    options=field.get("options"),
                    order=int(field.get("order") or (idx + 1)),
                    help_text=field.get("helpText"),
                )

            # On relie le produit a un ou plusieurs evenements.
            # Un meme produit peut etre partage sur N evenements (M2M Event.products).
            # / Link the product to one or several events.
            # The same product can be shared across N events (M2M Event.products).
            event_uuids = self._extract_event_uuids(related, add_props)
            for event_uuid in event_uuids:
                try:
                    event = Event.objects.get(uuid=event_uuid)
                except Event.DoesNotExist:
                    raise serializers.ValidationError(
                        {"isRelatedTo": f"Event not found: {event_uuid}"}
                    )
                event.products.add(product)

        return product


class ReservationCreateSerializer(serializers.Serializer):
    """
    schema.org/Reservation input serializer for API v2.
    Serializer d'entree pour creer une reservation via API v2.
    """

    # reservationFor est optionnel : si absent, l'événement est déduit
    # à partir des tarifs demandés (cas de la caisse LaBoutik qui ne
    # connaît que le tarif, pas l'événement).
    # / reservationFor is optional: if missing, the event is resolved
    # / from the requested prices (LaBoutik POS only knows the price).
    reservationFor = serializers.DictField(required=False)
    underName = serializers.DictField(required=True)
    reservedTicket = serializers.ListField(child=serializers.DictField(), required=True)
    additionalProperty = serializers.ListField(child=serializers.DictField(), required=False)

    def _extract_property(self, add_props: List[Dict[str, Any]], key: str) -> Any:
        for prop in add_props:
            name = str(prop.get("name", "")).strip().lower()
            if name == key.lower():
                return prop.get("value")
        return None

    def _resolve_event_from_prices(self, reserved_tickets: List[Dict[str, Any]]) -> "Event":
        """
        Déduit l'événement à partir des tarifs demandés.
        / Resolves the event from the requested prices.

        LOCALISATION : api_v2/serializers.py

        Cas d'usage : la caisse LaBoutik vend un billet.
        Elle ne connaît que l'uuid du tarif (Price), pas l'événement.
        On cherche le prochain événement publié qui propose ce produit.

        Règles simples :
        - Aucun événement à venir trouvé : erreur claire.
        - Plusieurs événements possibles : erreur claire.
          L'appelant doit alors préciser reservationFor.
        - Un seul événement : on le retourne.
        """
        from datetime import timedelta
        from django.utils import timezone

        # On récupère les produits des tarifs demandés.
        # / Get the products of the requested prices.
        price_uuids = []
        for item in reserved_tickets:
            price_uuid = item.get("identifier") or item.get("id") or item.get("uuid")
            if price_uuid:
                price_uuids.append(str(price_uuid))

        products_of_requested_prices = Product.objects.filter(prices__uuid__in=price_uuids, prices__archived=False).distinct()
        if not products_of_requested_prices.exists():
            raise serializers.ValidationError({"reservedTicket": "No product found for the given prices."})

        # Événements publiés à venir qui proposent ces produits.
        # Même fenêtre que ReservationValidator : on garde la veille (J-1).
        # / Published upcoming events offering these products (same J-1 window as ReservationValidator).
        now_minus_one_day = timezone.now() - timedelta(days=1)
        candidate_events = Event.objects.filter(
            published=True,
            datetime__gte=now_minus_one_day,
            products__in=products_of_requested_prices,
        ).distinct().order_by("datetime")

        if candidate_events.count() == 0:
            raise serializers.ValidationError(
                {"reservationFor": "No upcoming event found for this product. Please provide reservationFor."})
        if candidate_events.count() > 1:
            raise serializers.ValidationError(
                {"reservationFor": "Several upcoming events match this product. Please provide reservationFor."})

        return candidate_events.first()

    def create(self, validated_data: Dict[str, Any]) -> Reservation:
        from django.contrib.auth.models import AnonymousUser
        from django.http import QueryDict
        from types import SimpleNamespace

        from decimal import InvalidOperation

        from BaseBillet.models import Reservation, Ticket, Price
        from BaseBillet.validators import QUANTITE_MAXIMUM_PAR_TARIF, ReservationValidator
        from ApiBillet.serializers import get_or_create_price_sold, dec_to_int
        from BaseBillet.models import LigneArticle, PaymentMethod, SaleOrigin

        reservation_for = validated_data.get("reservationFor") or {}
        under_name = validated_data.get("underName") or {}
        reserved_tickets = validated_data.get("reservedTicket") or []
        add_props = validated_data.get("additionalProperty") or []

        event_uuid = reservation_for.get("identifier") or reservation_for.get("id") or reservation_for.get("uuid")
        email = under_name.get("email")

        if not email:
            raise serializers.ValidationError({"underName": "email is required."})

        if event_uuid:
            try:
                event = Event.objects.get(uuid=str(event_uuid))
            except Event.DoesNotExist:
                raise serializers.ValidationError({"reservationFor": "Event not found."})
        else:
            # Pas d'événement fourni : on le déduit des tarifs demandés.
            # Cas de la caisse LaBoutik qui ne connaît que le tarif.
            # / No event given: resolve it from the requested prices (LaBoutik POS case).
            event = self._resolve_event_from_prices(reserved_tickets)

        # Billet déjà payé ailleurs (ex : en caisse LaBoutik) ?
        # additionalProperty paymentMethod = "cash" ou "card".
        # Dans ce cas : pas de checkout Stripe, la vente est valide tout de suite.
        # / Ticket already paid elsewhere (e.g., LaBoutik POS)?
        # / additionalProperty paymentMethod = "cash" or "card": no Stripe checkout.
        EXTERNAL_PAYMENT_METHODS = {
            "cash": PaymentMethod.CASH,
            "card": PaymentMethod.CC,
        }
        payment_method_property = self._extract_property(add_props, "paymentMethod")
        paid_externally = False
        external_payment_method = None
        if payment_method_property is not None:
            payment_method_key = str(payment_method_property).strip().lower()
            if payment_method_key not in EXTERNAL_PAYMENT_METHODS:
                raise serializers.ValidationError(
                    {"additionalProperty": "paymentMethod must be one of: cash, card."})
            paid_externally = True
            external_payment_method = EXTERNAL_PAYMENT_METHODS[payment_method_key]

        data = QueryDict(mutable=True)
        data.update({
            "email": email,
            "event": str(event.pk),
        })

        # Options (list of UUID)
        options = self._extract_property(add_props, "options") or []
        if options:
            for opt in options:
                data.update({"options": str(opt)})

        # Promo code
        promo_code = self._extract_property(add_props, "promotionalCode")
        if promo_code:
            data.update({"promotional_code": str(promo_code)})

        # Custom form (object)
        custom_form = self._extract_property(add_props, "customForm") or {}
        if isinstance(custom_form, dict):
            for key, value in custom_form.items():
                data.update({f"form__{key}": str(value)})

        # Reserved tickets (price uuid + qty + custom amount)
        price_qty_pairs = []
        for item in reserved_tickets:
            price_uuid = item.get("identifier") or item.get("id") or item.get("uuid")
            qty = item.get("ticketQuantity") or item.get("qty") or 1
            price_value = item.get("price")
            if not price_uuid:
                raise serializers.ValidationError({"reservedTicket": "identifier is required for each ticket."})

            # La quantité arrive en nombre ou en texte (JSON). Elle doit être un nombre
            # entier de billets : "2" donne 2, "2.5" est refusé. Ce contrôle a lieu AVANT
            # ReservationValidator, qui tronquerait 2.5 en 2 billets sans le dire, alors que
            # la ligne de vente garderait 2.5. Bornée avant int() (tests/PIEGES.md 13.17).
            # / The quantity must be a whole number, checked before ReservationValidator
            # (which would silently truncate it). Bounded before int().
            message_quantite_invalide = _("La quantité de billets doit être un nombre entier.")
            try:
                quantite_decimale = Decimal(str(qty).strip())
            except InvalidOperation:
                raise serializers.ValidationError({"reservedTicket": message_quantite_invalide})
            quantite_hors_bornes = (
                not quantite_decimale.is_finite()
                or quantite_decimale > QUANTITE_MAXIMUM_PAR_TARIF
                or quantite_decimale < -QUANTITE_MAXIMUM_PAR_TARIF
            )
            if quantite_hors_bornes:
                raise serializers.ValidationError({"reservedTicket": message_quantite_invalide})
            quantite_non_entiere = quantite_decimale != quantite_decimale.to_integral_value()
            if quantite_non_entiere:
                raise serializers.ValidationError({"reservedTicket": message_quantite_invalide})
            quantite_entiere = int(quantite_decimale)

            # Le prix (champ `price`, un texte en euros) devient un Decimal : il fixe le prix
            # de la ligne d'une « réservation gratuite » écrite plus bas. Un texte qui n'est
            # pas un montant positif est refusé, sinon l'écriture de la ligne planterait.
            # / The price (a text in euros) becomes a Decimal; invalid or negative is refused.
            prix_saisi = None
            if price_value is not None:
                message_prix_invalide = _("Le prix d'un billet doit être un montant positif en euros.")
                try:
                    prix_saisi = Decimal(str(price_value).strip().replace(',', '.'))
                except InvalidOperation:
                    raise serializers.ValidationError({"reservedTicket": message_prix_invalide})
                prix_hors_bornes = (
                    not prix_saisi.is_finite()
                    or prix_saisi < 0
                    or prix_saisi > PRIX_VENDU_MAXIMUM
                )
                if prix_hors_bornes:
                    raise serializers.ValidationError({"reservedTicket": message_prix_invalide})

            data.update({str(price_uuid): str(quantite_entiere)})
            price_qty_pairs.append((str(price_uuid), quantite_entiere, prix_saisi))
            if price_value is not None:
                data.update({f"custom_amount_{price_uuid}": str(price_value)})

        # Build a fake request for the validator
        fake_request = SimpleNamespace(user=AnonymousUser(), data=data)
        # L'API écrit encore des lignes après TicketCreator (les « réservations gratuites »,
        # plus bas) : c'est elle qui encaisse la vente gratuite, après la dernière ligne.
        # / The API still writes lines after TicketCreator: it settles the free sale itself.
        validator_context = {
            "request": fake_request,
            "sale_origin": SaleOrigin.API,
            "encaisser_la_vente_gratuite": False,
        }
        if paid_externally:
            # Vente déjà payée en caisse : origine LaBoutik,
            # le TicketCreator créera la ligne de vente en VALID sans Stripe.
            # / Already paid at the POS: LaBoutik origin, sale line created VALID, no Stripe.
            validator_context["sale_origin"] = SaleOrigin.LABOUTIK
            validator_context["paid_externally"] = True
            validator_context["external_payment_method"] = external_payment_method
        validator = ReservationValidator(data=data, context=validator_context)
        validator.is_valid(raise_exception=True)

        reservation = validator.reservation
        checkout_link = validator.checkout_link

        # Vente payée en caisse : tout est déjà créé et valide.
        # On ne passe pas par les blocs "gratuit" ci-dessous,
        # sinon une deuxième ligne de vente serait créée en double.
        # / Paid at the POS: everything is already created and valid.
        # / Skip the free-booking blocks below to avoid a duplicate sale line.
        # Les lignes payées sont les articles d'UNE vente (celle de TicketCreator). La
        # caisse a déjà reçu l'argent : UN règlement au moyen déclaré (espèces CA, carte
        # CC), du total net des lignes, puis l'encaissement, en dernier. Une « réservation
        # gratuite » du même appel n'écrit aucune ligne : elle n'entre pas dans la vente.
        # / The paid lines are the items of ONE sale. The register already got the money:
        # one payment at the declared method for the net total, then settle, last.
        if paid_externally:
            vente_payee_ailleurs = validator.tickets.vente
            if vente_payee_ailleurs is not None:
                total_net_des_lignes_payees = 0
                for article in vente_payee_ailleurs.articles.all():
                    total_net_des_lignes_payees += article.total_ttc
                if total_net_des_lignes_payees != 0:
                    ajouter_reglement(
                        vente_payee_ailleurs,
                        moyen=external_payment_method,
                        montant=total_net_des_lignes_payees,
                    )
                encaisser_vente(vente_payee_ailleurs)
            return reservation

        # Confirm free reservations (optional)
        confirmed = bool(self._extract_property(add_props, "confirmed"))
        if confirmed and not checkout_link:
            reservation.status = Reservation.VALID
            reservation.save(update_fields=["status"])
            reservation.tickets.all().update(status=Ticket.NOT_SCANNED)

        # Réservation gratuite : chaque tarif doit avoir SA ligne de vente. TicketCreator a
        # déjà créé (et validé sans Stripe) celles des tarifs « payants » à 0 € ; l'API crée
        # seulement celles des tarifs qui n'en ont pas encore (réservations gratuites).
        # En recréer une ferait compter la vente deux fois.
        # Toutes ces lignes sont les articles d'UNE vente : celle de TicketCreator s'il en a
        # ouvert une, sinon une vente ouverte ici (origine API) avant la première ligne.
        # Puis la vente est encaissée à 0, après la dernière ligne. Un prix non nul en
        # « offert » (FREE) suit la règle « offert à montant non nul » du service de vente :
        # part offerte totale et règlement FREE.
        # / Free booking: each price gets exactly one sale line, all in ONE sale (TicketCreator's,
        # else one opened here, API origin), settled at 0 after the last line.
        if not checkout_link:
            vente_de_la_reservation = validator.tickets.vente
            for price_uuid, qty, prix_saisi in price_qty_pairs:
                try:
                    price = Price.objects.get(uuid=price_uuid)
                except Price.DoesNotExist:
                    continue
                ce_tarif_a_deja_sa_ligne = reservation.lignearticles.filter(
                    pricesold__price=price
                ).exists()
                if ce_tarif_a_deja_sa_ligne:
                    continue
                price_sold = get_or_create_price_sold(price, event=event, custom_amount=prix_saisi)

                if vente_de_la_reservation is None:
                    vente_de_la_reservation = ouvrir_vente(
                        origine=SaleOrigin.API,
                        nature=Vente.Nature.VENTE,
                        client=reservation.user_commande,
                    )
                ajouter_article(
                    vente_de_la_reservation,
                    pricesold=price_sold,
                    quantite=qty,
                    prix_unitaire=dec_to_int(price_sold.prix),
                    taux_tva=_taux_tva_de_la_ligne_de_caisse(price.product, PaymentMethod.FREE),
                    payment_method=PaymentMethod.FREE,
                    sale_origin=SaleOrigin.API,
                    status=LigneArticle.FREERES,
                    reservation=reservation,
                    metadata={"source": "api"},
                )

            # Pas de vente sans ligne : une vente n'existe que si une ligne a été écrite.
            # / No sale without a line: a sale exists only if a line was written.
            if vente_de_la_reservation is not None:
                encaisser_vente(vente_de_la_reservation)

        return reservation


class ReservationSchemaSerializer(serializers.Serializer):
    """
    schema.org/Reservation output serializer.
    Serializer de sortie pour une reservation API v2.
    """

    def to_representation(self, instance: Reservation) -> Dict[str, Any]:
        # Build reserved tickets list (grouped by price)
        tickets = instance.tickets.all()
        grouped: Dict[str, int] = {}
        noms_des_tarifs: Dict[str, str] = {}
        for ticket in tickets:
            price_uuid = str(getattr(ticket.pricesold.price, "uuid", "")) if ticket.pricesold else ""
            grouped[price_uuid] = grouped.get(price_uuid, 0) + 1
            noms_des_tarifs[price_uuid] = getattr(ticket.pricesold.price, "name", "") if ticket.pricesold else ""

        reserved_ticket = []
        for price_uuid, qty in grouped.items():
            reserved_ticket.append({
                "@type": "Ticket",
                "identifier": price_uuid,
                "name": noms_des_tarifs[price_uuid],
                "ticketQuantity": qty,
            })

        # Statut TiBillet -> statut schema.org. Payee ou e-mail verifie : confirmee.
        # Annulee : annulee. Le reste (creee, paiement ou e-mail en attente) : en attente.
        # / TiBillet status -> schema.org status. Paid or e-mail verified: confirmed.
        status_map = {
            Reservation.VALID: "https://schema.org/ReservationConfirmed",
            Reservation.PAID: "https://schema.org/ReservationConfirmed",
            Reservation.PAID_ERROR: "https://schema.org/ReservationConfirmed",
            Reservation.PAID_NOMAIL: "https://schema.org/ReservationConfirmed",
            Reservation.FREERES_USERACTIV: "https://schema.org/ReservationConfirmed",
            Reservation.CANCELED: "https://schema.org/ReservationCancelled",
            Reservation.CREATED: "https://schema.org/ReservationPending",
            Reservation.UNPAID: "https://schema.org/ReservationPending",
            Reservation.FREERES: "https://schema.org/ReservationPending",
        }

        # Montant paye, en euros : lignes payees, moins les avoirs et les remboursements.
        # total_paid() renvoie l'entier 0 quand rien n'est paye : Decimal() le
        # ramene au format "0.00" des autres montants.
        # / Amount paid, in euros, credit notes and refunds deducted.
        montant_paye_en_euros = Decimal(instance.total_paid()).quantize(Decimal("0.01"))

        # Reponses au formulaire dynamique de l'evenement, rangees par libelle de question.
        # Meme nom "customForm" qu'a la creation (ReservationCreateSerializer).
        # / Dynamic form answers, keyed by question label. Same "customForm" name as on creation.
        proprietes_additionnelles = []
        if instance.custom_form:
            proprietes_additionnelles.append({
                "@type": "PropertyValue",
                "name": "customForm",
                "value": instance.custom_form,
            })

        # La date de l'évènement, à l'heure du lieu. / The event date, in venue local time.
        fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
        date_de_l_evenement = instance.event.datetime.astimezone(fuseau_du_lieu)

        return {
            "@context": "https://schema.org",
            "@type": "Reservation",
            "identifier": str(instance.uuid),
            "reservationFor": {
                "@type": "Event",
                "identifier": str(instance.event.uuid),
                "name": instance.event.name,
                "startDate": date_de_l_evenement.isoformat(),
            },
            "underName": {
                "@type": "Person",
                "email": instance.user_commande.email,
                "givenName": instance.user_commande.first_name or None,
                "familyName": instance.user_commande.last_name or None,
            },
            "reservationStatus": status_map.get(instance.status, "https://schema.org/ReservationPending"),
            "reservedTicket": reserved_ticket,
            "totalPrice": str(montant_paye_en_euros),
            "priceCurrency": "EUR",
            "additionalProperty": proprietes_additionnelles or None,
        }


class MembershipCreateSerializer(serializers.Serializer):
    """
    schema.org/ProgramMembership input serializer for API v2.
    Serializer d'entree pour creer une adhesion via API v2.
    """

    member = serializers.DictField(required=True)
    membershipPlan = serializers.DictField(required=False)
    additionalProperty = serializers.ListField(child=serializers.DictField(), required=False)
    validUntil = serializers.DateTimeField(required=False, allow_null=True)

    def _extract_property(self, add_props: List[Dict[str, Any]], key: str) -> Any:
        for prop in add_props:
            name = str(prop.get("name", "")).strip().lower()
            if name == key.lower():
                return prop.get("value")
        return None

    def create(self, validated_data: Dict[str, Any]) -> Membership:
        from django.contrib.auth.models import AnonymousUser
        from django.http import QueryDict
        from types import SimpleNamespace

        from BaseBillet.validators import MembershipValidator
        from BaseBillet.models import Membership, SaleOrigin

        member = validated_data.get("member") or {}
        plan = validated_data.get("membershipPlan") or {}
        add_props = validated_data.get("additionalProperty") or []
        valid_until = validated_data.get("validUntil")

        email = member.get("email")
        first_name = member.get("givenName") or member.get("firstName") or ""
        last_name = member.get("familyName") or member.get("lastName") or ""

        price_uuid = plan.get("identifier") or self._extract_property(add_props, "priceUuid")

        if not email:
            raise serializers.ValidationError({"member": "email is required."})
        if not price_uuid:
            raise serializers.ValidationError({"membershipPlan": "identifier (price UUID) is required."})

        data = QueryDict(mutable=True)
        data.update({
            "email": email,
            "firstname": first_name or "API",
            "lastname": last_name or "Member",
            "price": str(price_uuid),
            "newsletter": "0",
            "acknowledge": "1",
        })

        # Custom amount for free price
        custom_amount = self._extract_property(add_props, "customAmount")
        if custom_amount is not None:
            data.update({f"custom_amount_{price_uuid}": str(custom_amount)})

        # Options (list of UUID)
        options = self._extract_property(add_props, "options") or []
        if options:
            for opt in options:
                data.update({"options": str(opt)})

        # Custom form (object)
        custom_form = self._extract_property(add_props, "customForm") or {}
        if isinstance(custom_form, dict):
            for key, value in custom_form.items():
                data.update({f"form__{key}": str(value)})

        payment_mode = (self._extract_property(add_props, "paymentMode") or "FREE").upper()
        if payment_mode not in ["FREE", "STRIPE"]:
            raise serializers.ValidationError({"paymentMode": "Allowed values: FREE, STRIPE."})

        fake_request = SimpleNamespace(user=AnonymousUser(), data=data)
        validator = MembershipValidator(data=data, context={
            "request": fake_request,
            "payment_mode": payment_mode,
            "sale_origin": SaleOrigin.API,
        })
        validator.is_valid(raise_exception=True)

        membership = validator.membership

        # Optional status override (admin usage)
        override_status = self._extract_property(add_props, "status")
        if override_status:
            allowed = [choice[0] for choice in Membership.STATUS_CHOICES]
            if override_status not in allowed:
                raise serializers.ValidationError({"status": "Invalid membership status."})
            membership.status = override_status
            membership.save(update_fields=["status"])

        # Optional subscription id
        stripe_sub_id = self._extract_property(add_props, "stripeSubscriptionId")
        if stripe_sub_id:
            membership.stripe_id_subscription = str(stripe_sub_id)
            membership.save(update_fields=["stripe_id_subscription"])

        # Optional valid until
        if valid_until:
            membership.deadline = valid_until
            membership.save(update_fields=["deadline"])

        return membership


class MembershipSchemaSerializer(serializers.Serializer):
    """
    schema.org/ProgramMembership output serializer.
    Serializer de sortie pour une adhesion API v2.
    """

    def to_representation(self, instance: Membership) -> Dict[str, Any]:
        return {
            "@context": "https://schema.org",
            "@type": "ProgramMembership",
            "identifier": str(instance.uuid),
            "member": {
                "@type": "Person",
                "email": instance.user.email if instance.user else None,
                "givenName": instance.first_name,
                "familyName": instance.last_name,
            },
            "membershipPlan": {
                "@type": "Offer",
                "identifier": str(instance.price.uuid) if instance.price else None,
                "name": instance.price.name if instance.price else None,
            },
            "validUntil": instance.deadline.isoformat() if instance.deadline else None,
        }


class InitiativeSchemaSerializer(serializers.Serializer):
    """
    schema.org/Project output serializer for Crowds initiatives.
    """

    def to_representation(self, instance: Initiative) -> Dict[str, Any]:
        tags = list(instance.tags.values_list("name", flat=True))
        additional = [
            {"@type": "PropertyValue", "name": "voteEnabled", "value": bool(instance.vote)},
            {"@type": "PropertyValue", "name": "budgetContributif", "value": bool(instance.budget_contributif)},
            {"@type": "PropertyValue", "name": "directDebit", "value": bool(instance.direct_debit)},
        ]
        return {
            "@context": "https://schema.org",
            "@type": "Project",
            "identifier": str(instance.uuid),
            "name": instance.name,
            "description": instance.description,
            "disambiguatingDescription": instance.short_description,
            "dateCreated": instance.created_at.isoformat() if instance.created_at else None,
            "currency": instance.currency,
            "keywords": tags,
            "additionalProperty": additional,
        }


class InitiativeCreateSerializer(serializers.Serializer):
    """
    Input serializer for schema.org/Project creation.
    """
    name = serializers.CharField()
    description = serializers.CharField(required=False, allow_blank=True)
    disambiguatingDescription = serializers.CharField(required=False, allow_blank=True)
    keywords = serializers.ListField(child=serializers.CharField(), required=False)
    currency = serializers.CharField(required=False, allow_blank=True)
    voteEnabled = serializers.BooleanField(required=False)
    budgetContributif = serializers.BooleanField(required=False)
    directDebit = serializers.BooleanField(required=False)

    def validate_name(self, value: str) -> str:
        return clean_html(value or "")

    def validate_description(self, value: str) -> str:
        return clean_html(value or "")

    def validate_disambiguatingDescription(self, value: str) -> str:
        return clean_html(value or "")

    def save(self, **kwargs) -> Initiative:
        data = self.validated_data
        initiative = Initiative.objects.create(
            name=data["name"],
            description=data.get("description") or "",
            short_description=data.get("disambiguatingDescription") or "",
            currency=data.get("currency") or "€",
            vote=bool(data.get("voteEnabled", False)),
            budget_contributif=bool(data.get("budgetContributif", False)),
            direct_debit=bool(data.get("directDebit", False)),
        )
        keywords = data.get("keywords") or []
        for tag_name in keywords:
            if not str(tag_name).strip():
                continue
            tag, _ = Tag.objects.get_or_create(name=str(tag_name).strip())
            initiative.tags.add(tag)
        return initiative


class BudgetItemSchemaSerializer(serializers.Serializer):
    """
    Output serializer for BudgetItem using schema.org MonetaryAmount-like structure.
    """

    def to_representation(self, instance: BudgetItem) -> Dict[str, Any]:
        amount = dround(instance.amount)
        return {
            "@type": "MonetaryAmount",
            "identifier": str(instance.uuid),
            "name": instance.description,
            "value": str(amount) if amount is not None else None,
            "currency": instance.initiative.currency,
            "actionStatus": instance.state,
            "dateCreated": instance.created_at.isoformat() if instance.created_at else None,
        }


class BudgetItemCreateSerializer(serializers.Serializer):
    description = serializers.CharField(min_length=1)
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    actionStatus = serializers.ChoiceField(
        choices=[c[0] for c in BudgetItem.State.choices],
        required=False,
    )

    def validate_description(self, value: str) -> str:
        return clean_html(value or "")

    def validate_amount(self, value: Decimal) -> Decimal:
        self.amount = int(Decimal(value) * 100)
        return value


class ParticipationSchemaSerializer(serializers.Serializer):
    """
    Output serializer for Participation using schema.org Action-like fields.
    """

    def to_representation(self, instance: Participation) -> Dict[str, Any]:
        amount = dround(instance.amount) if instance.amount is not None else None
        payload = {
            "@type": "Action",
            "identifier": str(instance.uuid),
            "description": instance.description,
            "actionStatus": instance.state,
            "object": {
                "@type": "Project",
                "identifier": str(instance.initiative.uuid),
                "name": instance.initiative.name,
            },
            "agent": {
                "@type": "Person",
                "name": instance.participant.full_name_or_email_trunc(),
                "email": instance.participant.email,
            },
            "dateCreated": instance.created_at.isoformat() if instance.created_at else None,
        }
        if amount is not None:
            payload["amount"] = {
                "@type": "MonetaryAmount",
                "value": str(amount),
                "currency": instance.initiative.currency,
            }
        if instance.time_spent_minutes:
            payload["timeSpentMinutes"] = int(instance.time_spent_minutes)
        return payload


class ParticipationCreateSerializer(serializers.Serializer):
    description = serializers.CharField(min_length=1)
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)

    def validate_description(self, value: str) -> str:
        return clean_html(value or "")

    def validate_amount(self, value: Decimal) -> Decimal:
        if value is not None:
            self.amount = int(Decimal(value) * 100)
        return value


class WalletRefillCreateSerializer(serializers.Serializer):
    """
    Entree pour recharger des tokens cadeau (TNF) sur la tirelire d'un user.
    / Input serializer for gift token wallet refill (API v2).

    LOCALISATION : api_v2/serializers.py

    Le montant est en unite brute (entier) : il est transmis tel quel a Fedow.
    / Amount is a raw integer unit, passed as-is to Fedow.
    """
    email = serializers.EmailField(required=True)
    asset = serializers.UUIDField(required=True)
    amount = serializers.IntegerField(required=True, min_value=1)


class MembershipStatusSerializer(serializers.Serializer):
    """
    Sortie minimale du statut d'adhesion pour LaBoutik.
    / Minimal membership status output for LaBoutik.
    """
    product_name = serializers.SerializerMethodField()
    price_name = serializers.SerializerMethodField()
    member_name = serializers.SerializerMethodField()
    is_valid = serializers.SerializerMethodField()
    deadline = serializers.DateTimeField()

    def get_product_name(self, obj):
        return obj.price.product.name if obj.price and obj.price.product else None

    def get_price_name(self, obj):
        return obj.price.name if obj.price else None

    def get_member_name(self, obj: Membership):
        return obj.member_name()

    def get_is_valid(self, obj):
        return obj.is_valid()


# ---------------------------------------------------------------------------
# App pages : Bloc <-> schema.org/WebPageElement
# / pages app: Bloc <-> schema.org/WebPageElement
# ---------------------------------------------------------------------------
from pages.models import Bloc, ImageGalerie, Page, valider_slug_non_reserve
from pages.blocs_catalogue import (
    CHAMPS_BLOC_AUTORISES,
    CHAMPS_FICHIER,
    CHAMPS_IMAGE_URL,
    TYPES_AVEC_GALERIE,
    AFFICHAGES_AVEC_GALERIE,
    AFFICHAGES_SECTION_EN_GALERIE,
)

# Reponse a toute image envoyee autrement qu'en fichier. Le serveur ne
# telecharge aucune URL : c'est le client qui envoie les octets.
# Lu aussi par api_v2/views.py (PATCH d'un bloc, ajout d'un bloc en multipart).
# / Answer to any image not sent as a file: the server downloads no URL.
MESSAGE_IMAGES_EN_FICHIER = _(
    "Les images s'envoient en fichier : en multipart sur le bloc, ou par "
    "POST /api/v2/blocs/{uuid}/images/ pour une galerie, une équipe ou des "
    "ressources. Le serveur ne télécharge aucune URL."
)

# Champs « standard » schema.org mappes a un champ modele (les autres passent
# par additionalProperty). / schema.org standard fields mapped to a model field.
MAPPING_STANDARD_VERS_CHAMP = {
    "headline": "titre",
    "alternativeHeadline": "sous_titre",
    "text": "texte",
}
# Champs modele dont la valeur est du texte riche a nettoyer (clean_html).
# / Model fields whose value is rich text to sanitize.
CHAMPS_TEXTE_RICHE = {"texte"}

# Champs lien neutralises contre les schemas dangereux (anti-XSS au clic).
# / Link fields neutralized against dangerous schemes (anti-XSS on click).
CHAMPS_URL_A_NEUTRALISER = ("bouton_url", "bouton2_url", "embed_url")


class BlocSchemaSerializer(serializers.Serializer):
    """Represente un Bloc en JSON-LD schema.org/WebPageElement (lecture seule).
    / Renders a Bloc as schema.org/WebPageElement JSON-LD (read-only)."""

    def to_representation(self, instance: "Bloc") -> Dict[str, Any]:
        # Image principale -> URL (vide si pas d'image). / Main image -> URL.
        image_url = None
        try:
            if instance.image:
                image_url = instance.image.url
        except Exception:
            image_url = None

        # GALERIE / PARTENAIRES : on expose la liste d'images comme ImageObject[].
        # `url` = lien cible du logo (PARTENAIRES), absent si vide.
        # / GALLERY / PARTNERS: expose the image list as ImageObject[]. `url` = the
        # logo's target link (PARTNERS), omitted when empty.
        # EQUIPE / RESSOURCES : une ImageGalerie = un element (personne ou
        # ressource). `caption` = le nom ou le titre, `keywords` = les tags
        # (separes par des virgules), `url` = le lien. L'image est
        # facultative : un element sans image sort sans `contentUrl`.
        # / EQUIPE / RESSOURCES: one ImageGalerie = one item. caption = name
        # or title, keywords = comma-separated tags, url = link. Optional
        # image: no image, no contentUrl.
        section_a_elements_en_galerie = (
            instance.type_bloc == "SECTION"
            and instance.affichage in AFFICHAGES_SECTION_EN_GALERIE
        )
        if instance.type_bloc in TYPES_AVEC_GALERIE or section_a_elements_en_galerie:
            image_sortie = []
            for ig in instance.images_galerie.all().order_by("position"):
                if not ig.image and not section_a_elements_en_galerie:
                    continue
                image_object = {"@type": "ImageObject", "caption": ig.legende or None}
                if ig.image:
                    image_object["contentUrl"] = ig.image.url
                if ig.lien_url:
                    image_object["url"] = ig.lien_url
                if ig.tags:
                    image_object["keywords"] = ig.tags
                image_sortie.append(image_object)
        else:
            image_sortie = image_url

        # additionalProperty : tous les champs du catalogue NON mappes en standard,
        # exposes sous {"@type":"PropertyValue","name":<champ>,"value":..}.
        # / additionalProperty: all catalogue fields not in the standard mapping.
        champs_standard = set(MAPPING_STANDARD_VERS_CHAMP.values()) | {"image"}
        props: List[Dict[str, Any]] = []
        for nom_champ in CHAMPS_BLOC_AUTORISES:
            if nom_champ in champs_standard:
                continue
            valeur = getattr(instance, nom_champ, None)
            # Les FileField/StdImage exposent .url ; on serialise en URL.
            # hasattr() ne convient pas : .url peut lever ValueError (pas AttributeError).
            # / FileField/StdImage expose .url; hasattr won't work — .url may raise ValueError.
            if isinstance(valeur, FieldFile):
                try:
                    valeur = valeur.url if valeur else None
                except Exception:
                    valeur = None
            if valeur in (None, "", [], {}):
                continue
            props.append({"@type": "PropertyValue", "name": nom_champ, "value": valeur})

        payload = {
            "@context": "https://schema.org",
            "@type": "WebPageElement",
            "identifier": str(instance.uuid),
            "additionalType": instance.type_bloc,
            "headline": instance.titre or None,
            "alternativeHeadline": instance.sous_titre or None,
            "text": instance.texte or None,
            "image": image_sortie or None,
            "position": instance.position,
            "additionalProperty": props or None,
        }
        return {k: v for k, v in payload.items() if v not in (None, "", [])}


def _valider_le_bloc(bloc):
    """
    Passe un Bloc par la validation du modele et rend une erreur d'API lisible.
    / Runs a Bloc through model validation and raises a readable API error.

    LOCALISATION : api_v2/serializers.py

    Une `ValidationError` de Django qui remonte telle quelle a travers DRF
    devient un 500 : on la retraduit en erreur de serializer, donc en 400 avec
    le detail du champ fautif.
    / A Django `ValidationError` bubbling through DRF becomes a 500: it is
    translated into a serializer error, hence a 400 naming the offending field.
    """
    from django.core.exceptions import ValidationError as DjangoValidationError

    from pages.blocs_catalogue import CHAMPS_FICHIER

    # /!\ `CHAMPS_FICHIER` exclut aussi `video` de la validation, donc la liste
    # blanche d'extensions (pages.models.valider_extension_video) NE s'applique
    # PAS ici. C'est sans effet aujourd'hui : l'API n'accepte aucun upload
    # video (`_appliquer_fichiers_multipart` ne traite que les images). Si un
    # jour la video revient dans l'API, RETIRER `video` de cette exclusion —
    # sans quoi un fichier executable pourrait atterrir dans /media, qui est
    # partage par tous les tenants.
    # / `CHAMPS_FICHIER` also excludes `video`, so the extension whitelist does
    # NOT run here. Harmless today (the API accepts no video upload); if video
    # ever returns to the API, drop it from this exclusion.
    try:
        bloc.full_clean(exclude=["uuid", "page", *CHAMPS_FICHIER])
    except DjangoValidationError as erreur:
        raise serializers.ValidationError(erreur.message_dict)


class BlocCreateSerializer(serializers.Serializer):
    """Valide un WebPageElement entrant et cree un Bloc rattache a une Page.
    / Validates an incoming WebPageElement and creates a Bloc on a Page.

    Contexte requis : context={"page": <Page>}.
    """
    additionalType = serializers.CharField()  # type_bloc (pivot)
    headline = serializers.CharField(required=False, allow_blank=True)
    alternativeHeadline = serializers.CharField(required=False, allow_blank=True)
    text = serializers.CharField(required=False, allow_blank=True)
    # image : jamais une URL ni un fichier en JSON. Seule une liste d'objets
    # SANS contentUrl est acceptee, pour une SECTION Equipe ou Ressources (les
    # personnes ou les ressources, sans photo). Voir validate().
    # / image: never a URL nor a file in JSON. Only a list of objects WITHOUT
    # contentUrl, for an EQUIPE or RESSOURCES SECTION. See validate().
    image = serializers.JSONField(required=False, allow_null=True)
    position = serializers.IntegerField(required=False)
    additionalProperty = serializers.ListField(child=serializers.DictField(), required=False)

    def validate_additionalType(self, value: str) -> str:
        codes = {code for code, _ in Bloc.TYPE_BLOC_CHOICES}
        if value not in codes:
            raise serializers.ValidationError(
                _("Type de bloc inconnu : %(t)s") % {"t": value})
        return value

    @staticmethod
    def _affichage_demande(donnees_du_bloc: Dict[str, Any]) -> str:
        """L'affichage demande dans additionalProperty ("" s'il n'y en a pas).
        / The affichage requested in additionalProperty ("" if none)."""
        affichage_demande = ""
        for propriete in (donnees_du_bloc.get("additionalProperty") or []):
            if propriete.get("name") == "affichage":
                affichage_demande = propriete.get("value") or ""
        return affichage_demande

    def _est_une_section_a_elements(self, donnees_du_bloc: Dict[str, Any]) -> bool:
        """Vrai pour une SECTION en affichage EQUIPE ou RESSOURCES : ses elements
        (personnes, ressources) arrivent dans la liste `image`.
        / True for an EQUIPE or RESSOURCES SECTION: its items come in `image`."""
        return (
            donnees_du_bloc.get("additionalType") == "SECTION"
            and self._affichage_demande(donnees_du_bloc) in AFFICHAGES_SECTION_EN_GALERIE
        )

    def validate(self, attrs: Dict[str, Any]) -> Dict[str, Any]:
        """
        Refuse toute image envoyee autrement qu'en fichier.
        / Refuses any image sent other than as a file.

        LOCALISATION : api_v2/serializers.py

        Le serveur ne telecharge aucune URL. Une image arrive en fichier :
        multipart sur l'endpoint du bloc, ou POST /api/v2/blocs/{uuid}/images/
        pour une galerie, une equipe ou des ressources.

        La regle est une LISTE BLANCHE : seules les formes ci-dessous passent,
        tout le reste est refuse par un 400. Une liste noire laisserait passer
        en silence une forme oubliee (un dict, par exemple).
        - `image` absent, None, "" ou [] : rien (compatibilite) ;
        - `image` = liste d'objets SANS `contentUrl`, pour une SECTION Equipe
          ou Ressources : les elements, sans photo ;
        - dans additionalProperty, un champ image (image_secondaire,
          auteur_photo) n'accepte qu'une valeur vide.
        / Whitelist: only the shapes above pass, everything else is a 400.
        """
        valeur_image = attrs.get("image")
        image_vide = valeur_image is None or valeur_image == "" or valeur_image == []
        if not image_vide:
            liste_d_elements_acceptee = (
                isinstance(valeur_image, list) and self._est_une_section_a_elements(attrs)
            )
            if not liste_d_elements_acceptee:
                raise serializers.ValidationError({"image": [MESSAGE_IMAGES_EN_FICHIER]})
            for element in valeur_image:
                if not isinstance(element, dict):
                    raise serializers.ValidationError({"image": [
                        _("Équipe et Ressources : chaque élément doit être un objet ImageObject.")]})
                if element.get("contentUrl"):
                    raise serializers.ValidationError({"image": [MESSAGE_IMAGES_EN_FICHIER]})

        for propriete in (attrs.get("additionalProperty") or []):
            nom = propriete.get("name")
            valeur = propriete.get("value")
            valeur_vide = valeur is None or valeur == "" or valeur == [] or valeur == {}
            if nom in CHAMPS_IMAGE_URL and not valeur_vide:
                raise serializers.ValidationError({nom: [MESSAGE_IMAGES_EN_FICHIER]})
        return attrs

    def _persister(self, validated_data: Dict[str, Any], page) -> "Bloc":
        """Cree le bloc et, pour une SECTION Equipe ou Ressources, ses elements.
        A appeler dans une transaction. / Creates the block and, for an EQUIPE or
        RESSOURCES section, its items. Call inside a transaction.

        Appelants : create() ci-dessous, et PageCreateSerializer.create (blocs de hasPart).
        """
        bloc = Bloc(page=page, type_bloc=validated_data["additionalType"])
        if "position" in validated_data:
            bloc.position = validated_data["position"]

        # Champs standard -> champs modele. / Standard fields -> model fields.
        est_markdown = validated_data["additionalType"] == "TEXTE"
        for cle_std, nom_champ in MAPPING_STANDARD_VERS_CHAMP.items():
            if cle_std in validated_data:
                valeur = validated_data[cle_std]
                if nom_champ == "texte" and est_markdown:
                    # MARKDOWN : `texte` est de la SOURCE markdown, pas du HTML. On NE
                    # clean_html PAS (mutilerait autoliens/tableaux/code). Les images
                    # externes ![alt](https://...) restent telles quelles : elles ne
                    # sont pas importees. La securite est au rendu (rendre_markdown +
                    # nh3). Meme exception que BlocAdmin.save_model.
                    # / MARKDOWN: `texte` is markdown SOURCE, not HTML. No clean_html;
                    # external images are kept as-is, not imported.
                    valeur = valeur or ""
                elif nom_champ in CHAMPS_TEXTE_RICHE:
                    valeur = clean_html(valeur or "")
                setattr(bloc, nom_champ, valeur or "")

        # additionalProperty NON-fichier -> champs modele (whitelist stricte).
        # Un champ image non vide a deja ete refuse par validate().
        # / Non-file additionalProperty -> model fields. A non-empty image field
        # was already refused by validate().
        for prop in (validated_data.get("additionalProperty") or []):
            nom = prop.get("name")
            valeur = prop.get("value")
            if nom not in CHAMPS_BLOC_AUTORISES:
                continue
            if nom in ("points_gps", "contenu") and not isinstance(valeur, list):
                raise serializers.ValidationError(
                    {nom: _("Ce champ doit etre une liste.")})
            if nom in CHAMPS_FICHIER:
                continue  # securite : jamais de texte brut dans un champ fichier
            if nom in CHAMPS_TEXTE_RICHE:
                valeur = clean_html(valeur or "")
            setattr(bloc, nom, valeur)

        # Securite : vide les champs lien a schema dangereux. / Empty dangerous-scheme links.
        for champ_url in CHAMPS_URL_A_NEUTRALISER:
            if url_a_schema_dangereux(getattr(bloc, champ_url, "")):
                setattr(bloc, champ_url, "")

        # Validation du modele AVANT d'ecrire : c'est elle qui refuse un
        # affichage etranger au type. Sans elle, l'API stocke un couple que
        # AUCUN gabarit ne sait rendre, et la page publique qui porte ce bloc
        # sort en 500 — l'erreur apparait donc loin de l'appel qui l'a causee.
        # / Model validation BEFORE writing: it rejects an affichage foreign to
        # the type. Without it the API stores a pair NO template can render, and
        # the public page holding that block returns a 500 — far from the call
        # that caused it.
        _valider_le_bloc(bloc)

        bloc.save()

        # Elements d'une SECTION Equipe ou Ressources : une ImageGalerie par
        # personne ou par ressource, SANS image (la photo s'ajoute ensuite par
        # POST /api/v2/blocs/{uuid}/images/). La FK exige le bloc deja enregistre.
        # / EQUIPE or RESSOURCES items: one ImageGalerie each, WITHOUT image.
        valeur_image = validated_data.get("image")
        if isinstance(valeur_image, list) and self._est_une_section_a_elements(validated_data):
            for index, element in enumerate(valeur_image):
                nom_ou_titre = element.get("caption") or ""
                # keywords : texte « a, b » ou liste ["a", "b"] (schema.org).
                # / keywords: "a, b" text or ["a", "b"] list (schema.org).
                tags = element.get("keywords") or ""
                if isinstance(tags, list):
                    tags = ", ".join(str(tag) for tag in tags)
                # Le lien n'est rendu que par RESSOURCES. Schema dangereux
                # neutralise : l'ImageGalerie ne passe pas par full_clean ici.
                # / The link is only rendered by RESSOURCES. Dangerous scheme
                # neutralized: ImageGalerie skips full_clean here.
                lien = element.get("url") or ""
                if url_a_schema_dangereux(lien):
                    lien = ""
                # Un element sans image : un champ fichier vide s'ecrit "" (la
                # colonne refuse NULL). / No image: an empty file field is "".
                ImageGalerie.objects.create(
                    bloc=bloc, image="", legende=nom_ou_titre,
                    position=index, lien_url=str(lien), tags=str(tags))
        return bloc

    def create(self, validated_data: Dict[str, Any]) -> "Bloc":
        page = self.context["page"]
        with transaction.atomic():
            bloc = self._persister(validated_data, page)
        return bloc


class ImageDeGalerieCreateSerializer(serializers.Serializer):
    """
    Ajoute UNE image a la galerie d'un bloc (une ImageGalerie), en multipart.
    / Adds ONE image to a block's gallery (one ImageGalerie), as multipart.

    LOCALISATION : api_v2/serializers.py
    Utilise par api_v2/views.py:BlocViewSet.ajouter_image
    (POST /api/v2/blocs/{uuid}/images/). Contexte requis : {"bloc": <Bloc>}.

    Blocs acceptes : ceux qui AFFICHENT une galerie (AFFICHAGES_AVEC_GALERIE :
    IMAGES en GRILLE ou BANDE_LOGOS, SECTION en EQUIPE ou RESSOURCES) et les
    blocs TEXTE (image appelee dans le texte par ![legende](galerie:N)).
    Le fichier est obligatoire, sauf pour Equipe et Ressources (photo facultative).

    Champs : image (fichier), caption -> legende, url -> lien_url (schema
    dangereux vide, comme partout dans l'API), keywords -> tags.
    L'image s'ajoute a la FIN de la galerie.

    Reponse (to_representation) : un ImageObject. `galerieReference` donne la
    reference a ecrire dans le markdown d'un bloc TEXTE (`galerie:N`, N = rang
    de l'image, 1 = premiere : voir pages_tags.rendre_bloc_markdown).
    """
    # FileField refuse lui-meme un texte a la place d'un fichier (400).
    # / FileField itself refuses text instead of a file (400).
    image = serializers.FileField(required=False)
    caption = serializers.CharField(required=False, allow_blank=True)
    url = serializers.CharField(required=False, allow_blank=True)
    keywords = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs: Dict[str, Any]) -> Dict[str, Any]:
        bloc = self.context["bloc"]
        couple_type_affichage = (bloc.type_bloc, bloc.affichage)
        bloc_affiche_une_galerie = couple_type_affichage in AFFICHAGES_AVEC_GALERIE
        bloc_est_un_texte = bloc.type_bloc == "TEXTE"
        if not bloc_affiche_une_galerie and not bloc_est_un_texte:
            raise serializers.ValidationError(_(
                "Ce bloc n'affiche pas de galerie. Blocs acceptés : Images en grille ou "
                "en bande de logos, Section en Équipe ou Ressources, et Texte."))

        fichier_image = attrs.get("image")
        photo_facultative = bloc.type_bloc == "SECTION"
        if not fichier_image and not photo_facultative:
            raise serializers.ValidationError({"image": [_("Le fichier image est obligatoire.")]})
        if fichier_image:
            nommer_le_fichier_image_cote_serveur(fichier_image)
        return attrs

    def create(self, validated_data: Dict[str, Any]) -> "ImageGalerie":
        bloc = self.context["bloc"]

        lien = validated_data.get("url") or ""
        if url_a_schema_dangereux(lien):
            lien = ""

        # L'image va a la fin : une position de plus que la derniere.
        # / The image goes last: one position after the last one.
        derniere_position = bloc.images_galerie.aggregate(Max("position"))["position__max"]
        if derniere_position is None:
            position_de_la_nouvelle_image = 0
        else:
            position_de_la_nouvelle_image = derniere_position + 1

        image_de_galerie = ImageGalerie(
            bloc=bloc,
            image=validated_data.get("image") or "",
            legende=validated_data.get("caption") or "",
            lien_url=lien,
            tags=validated_data.get("keywords") or "",
            position=position_de_la_nouvelle_image,
        )
        # full_clean borne aussi la longueur de la legende et des tags. Son
        # erreur Django est traduite en 400 (sinon : 500).
        # / full_clean also bounds caption and tags length; translated to a 400.
        from django.core.exceptions import ValidationError as DjangoValidationError
        try:
            image_de_galerie.full_clean()
        except DjangoValidationError as erreur:
            raise serializers.ValidationError(erreur.message_dict)
        image_de_galerie.save()
        return image_de_galerie

    def to_representation(self, instance: "ImageGalerie") -> Dict[str, Any]:
        # Rang = nombre d'images apres l'ajout, puisque l'image est la derniere.
        # / Rank = image count after insertion, since the image is the last one.
        rang_dans_la_galerie = instance.bloc.images_galerie.count()
        image_object = {
            "@type": "ImageObject",
            "identifier": str(instance.uuid),
            "caption": instance.legende or None,
            "position": instance.position,
            "galerieReference": f"galerie:{rang_dans_la_galerie}",
        }
        if instance.image:
            image_object["contentUrl"] = instance.image.url
        if instance.lien_url:
            image_object["url"] = instance.lien_url
        if instance.tags:
            image_object["keywords"] = instance.tags
        return image_object

# ---------------------------------------------------------------------------
# App pages : Page <-> schema.org/WebPage
# / pages app: Page <-> schema.org/WebPage
# ---------------------------------------------------------------------------
from django.core.exceptions import ValidationError as DjangoValidationError

# Champs meta de Page acceptes via additionalProperty (whitelist).
# / Page meta fields accepted via additionalProperty (whitelist).
CHAMPS_PAGE_AUTORISES = frozenset({
    "slug", "position", "publie", "est_accueil", "noindex",
    "meta_title", "meta_description",
})


def _resoudre_page(identifiant):
    """Trouve une Page par uuid OU slug. Renvoie None si introuvable/vide.
    / Finds a Page by uuid OR slug. Returns None if not found/empty."""
    import uuid as _uuid_mod
    if not identifiant:
        return None
    try:
        _uuid_mod.UUID(str(identifiant))
        page = Page.objects.filter(uuid=identifiant).first()
        if page:
            return page
    except (ValueError, TypeError):
        pass
    return Page.objects.filter(slug=identifiant).first()


class PageSchemaSerializer(serializers.Serializer):
    """Represente une Page en JSON-LD schema.org/WebPage (lecture seule).
    / Renders a Page as schema.org/WebPage JSON-LD (read-only)."""

    def to_representation(self, instance: "Page") -> Dict[str, Any]:
        blocs = [BlocSchemaSerializer(b).data
                 for b in instance.blocs.all().order_by("position")]
        props: List[Dict[str, Any]] = []
        for nom_champ in CHAMPS_PAGE_AUTORISES:
            if nom_champ == "meta_description":
                continue  # expose en `description`
            valeur = getattr(instance, nom_champ, None)
            if valeur in (None, "", [], {}):
                continue
            props.append({"@type": "PropertyValue", "name": nom_champ, "value": valeur})

        # Page parente (schema.org isPartOf). Null si page de premier niveau.
        # / Parent page (schema.org isPartOf). Null if top-level page.
        parent = getattr(instance, "parent", None)
        is_part_of = None
        if parent:
            is_part_of = {
                "@type": "WebPage",
                "identifier": str(parent.uuid),
                "url": parent.get_absolute_url(),
                "name": parent.titre,
            }

        payload = {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "identifier": str(instance.uuid),
            "name": instance.titre,
            "url": instance.get_absolute_url(),
            "description": instance.meta_description or None,
            "isPartOf": is_part_of,
            "hasPart": blocs or None,
            "additionalProperty": props or None,
        }
        return {k: v for k, v in payload.items() if v not in (None, "", [])}


class PageCreateSerializer(serializers.Serializer):
    """Cree une Page et (option) ses blocs imbriques via hasPart.
    / Creates a Page and (optionally) its nested blocks via hasPart."""
    name = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True)
    # isPartOf : uuid ou slug de la page parente (schema.org). Vide = pas de parent.
    # / isPartOf: uuid or slug of the parent page (schema.org). Empty = no parent.
    isPartOf = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    additionalProperty = serializers.ListField(child=serializers.DictField(), required=False)
    hasPart = serializers.ListField(child=serializers.DictField(), required=False)

    def _meta_depuis_props(self, validated_data: Dict[str, Any]) -> Dict[str, Any]:
        # Deballe additionalProperty -> dict de champs meta autorises.
        # / Unpack additionalProperty -> dict of allowed meta fields.
        meta: Dict[str, Any] = {}
        for prop in (validated_data.get("additionalProperty") or []):
            nom = prop.get("name")
            if nom in CHAMPS_PAGE_AUTORISES:
                meta[nom] = prop.get("value")
        return meta

    def validate(self, attrs: Dict[str, Any]) -> Dict[str, Any]:
        meta = self._meta_depuis_props(attrs)
        slug = meta.get("slug")
        # Slug obligatoire (sinon collision/SlugField unique) + anti-reserve.
        # / Slug required + reserved check.
        if not slug:
            raise serializers.ValidationError({"slug": _("Le slug est obligatoire.")})
        try:
            valider_slug_non_reserve(slug)
        except DjangoValidationError as e:
            raise serializers.ValidationError({"slug": e.messages})
        return attrs

    def create(self, validated_data: Dict[str, Any]) -> "Page":
        # Valide TOUS les blocs avant la moindre ecriture : un bloc refuse
        # (image par URL, par exemple) arrete tout, sans page ni bloc crees.
        # / Validate EVERY block before any write: one refused block stops everything.
        meta = self._meta_depuis_props(validated_data)
        blocs_valides = []
        for index, donnees_bloc in enumerate(validated_data.get("hasPart") or []):
            donnees_bloc.setdefault("position", index)
            bloc_ser = BlocCreateSerializer(data=donnees_bloc, context={"page": None})
            bloc_ser.is_valid(raise_exception=True)
            blocs_valides.append(bloc_ser)

        with transaction.atomic():
            page = Page(titre=validated_data["name"])
            if validated_data.get("description"):
                page.meta_description = validated_data["description"]
            for nom_champ, valeur in meta.items():
                setattr(page, nom_champ, valeur)

            # Page parente (schema.org isPartOf) : uuid ou slug d'une autre page.
            # La validation de hierarchie (un seul niveau) est faite par page.full_clean() -> clean().
            # / Parent page (isPartOf): uuid or slug of another page. Hierarchy validation
            # (one level only) is enforced by page.full_clean() -> clean().
            identifiant_parent = validated_data.get("isPartOf")
            if identifiant_parent:
                parent = _resoudre_page(identifiant_parent)
                if not parent:
                    raise serializers.ValidationError(
                        {"isPartOf": _("Page parente introuvable : %(id)s") % {"id": identifiant_parent}})
                page.parent = parent

            try:
                page.full_clean(exclude=["uuid"])  # valide slug unique + reserves + hierarchie
            except DjangoValidationError as e:
                raise serializers.ValidationError(e.message_dict)
            page.save()
            for bloc_ser in blocs_valides:
                bloc_ser._persister(bloc_ser.validated_data, page)
        return page


# --------------------------------------------------------------------------- #
#  Comptabilite : clotures, ecritures, plan comptable (spec 06-A)             #
#  / Accounting: closures, entries, chart of accounts                         #
# --------------------------------------------------------------------------- #
#
# Lecture seule : ces serializers ne valident rien, ils mettent en forme.
# Les ecritures gardent les NOMS DES COLONNES DU FEC (JournalCode, CompteNum,
# Debit...) : schema.org n'a aucun type pour une ecriture comptable, et le FEC est
# la norme que tous les logiciels comptables francais connaissent (spec 06-A, A5).
# Les montants sont des centimes entiers (A6). Pas de ValidDate : l'ecriture arrive
# non verrouillee dans le logiciel du lieu (A7).
# / Read-only. Entries keep the FEC column names; amounts in whole cents; no ValidDate.


class LigneDEcritureComptableSerializer(serializers.Serializer):
    """
    Une ligne d'ecriture : un compte, son libelle, debit et credit en centimes.
    Lit un dict de `ventiler_cloture` : {"compte", "libelle", "debit", "credit"}.
    / One entry line: account, label, debit and credit in cents.
    """

    CompteNum = serializers.CharField(source="compte")
    CompteLib = serializers.CharField(source="libelle")
    Debit = serializers.IntegerField(source="debit")
    Credit = serializers.IntegerField(source="credit")


class EcritureComptableSerializer(serializers.Serializer):
    """
    Une ecriture (un journal d'une cloture J), aux noms du FEC, dates ISO.
    Lit un dict de `ecritures_de_l_export` : {"journal", "libelle_du_journal",
    "numero_d_ecriture", "date", "piece", "libelle", "lignes"}.
    / One entry (one journal of a J closure), FEC names, ISO dates.
    """

    JournalCode = serializers.CharField(source="journal")
    JournalLib = serializers.CharField(source="libelle_du_journal")
    EcritureNum = serializers.CharField(source="numero_d_ecriture")
    EcritureDate = serializers.DateField(source="date")
    PieceRef = serializers.CharField(source="piece")
    PieceDate = serializers.DateField(source="date")
    EcritureLib = serializers.CharField(source="libelle")
    lines = LigneDEcritureComptableSerializer(source="lignes", many=True)


class ClotureAImporterSerializer(serializers.Serializer):
    """
    Une cloture J de la liste a importer. `startDate` / `endDate` sont ecrites dans
    le fuseau fige dans le rapport de la J, comme `accountingDate` (la date des
    ecritures : le jour local de sa premiere vente, ou de son debut pour une J qui
    n'a que des avances sur additions). `entries` et `fec` sont les
    adresses des deux routes de la cloture.
    / A J closure of the list to import, dates in the J's frozen time zone.

    Contexte attendu : {"request": la requete DRF}.
    """

    uuid = serializers.UUIDField()
    number = serializers.IntegerField(source="numero_sequentiel")
    startDate = serializers.SerializerMethodField()
    endDate = serializers.SerializerMethodField()
    accountingDate = serializers.SerializerMethodField()
    entries = serializers.SerializerMethodField()
    fec = serializers.SerializerMethodField()

    def get_startDate(self, cloture):
        return cloture.datetime_debut.astimezone(_fuseau_de_la_cloture(cloture)).isoformat()

    def get_endDate(self, cloture):
        return cloture.datetime_fin.astimezone(_fuseau_de_la_cloture(cloture)).isoformat()

    def get_accountingDate(self, cloture):
        return date_de_debut_de_service(cloture).isoformat()

    def get_entries(self, cloture):
        requete = self.context["request"]
        return requete.build_absolute_uri(f"/api/v2/closures/{cloture.uuid}/entries/")

    def get_fec(self, cloture):
        requete = self.context["request"]
        return requete.build_absolute_uri(f"/api/v2/closures/{cloture.uuid}/fec/")


class CompteComptableSerializer(serializers.Serializer):
    """
    Un compte du plan comptable du lieu : numero, libelle, actif ou non. Un compte
    inactif est seulement cache des menus : il sert encore aux exports.
    `treasury` : l'argent d'une vente peut arriver sur ce compte (caisse, banque,
    monnaie, avances des clients). La vue passe ces numeros dans le contexte
    (`numeros_de_tresorerie`).
    / One account of the venue's chart: number, label, active or not, and whether a
    sale's money can land on it.
    """

    accountNumber = serializers.CharField(source="numero_de_compte")
    name = serializers.CharField(source="libelle_du_compte")
    active = serializers.BooleanField(source="est_actif")
    treasury = serializers.SerializerMethodField()

    def get_treasury(self, compte):
        numeros_de_tresorerie = self.context.get("numeros_de_tresorerie", set())
        return compte.numero_de_compte in numeros_de_tresorerie


def _numero_ou_rien(compte):
    """Le numéro d'un compte, ou None. / An account's number, or None."""
    if compte is None:
        return None
    return compte.numero_de_compte


class VenteAFacturerSerializer(serializers.Serializer):
    """
    Une vente d'une clôture J, découpée pour un logiciel de facturation (fiche 06-D).
    Lit un dict de `comptabilite.ventes_a_facturer.vente_a_facturer`. Montants en
    centimes ; comptes par leur numéro ; l'acheteur par son uuid et son e-mail SEULS
    (spec Q4).
    / A J closure's sale split for an invoicing software. Cents, account numbers,
    buyer by uuid and e-mail only.

    LOCALISATION : api_v2/serializers.py
    """

    def to_representation(self, decoupe):
        vente = decoupe["vente"]

        client = decoupe["client"]
        client_publie = None
        if client is not None:
            client_publie = {"identifier": str(client.pk), "email": client.email}

        vente_liee_publiee = None
        if vente.vente_liee is not None:
            vente_liee_publiee = {
                "identifier": str(vente.vente_liee.uuid),
                "orderNumber": vente.vente_liee.numero,
            }

        lignes_publiees = []
        for ligne in decoupe["lignes_de_la_facture"]:
            identifiant_du_tarif = None
            if ligne["tarif"] is not None:
                identifiant_du_tarif = str(ligne["tarif"].uuid)
            lignes_publiees.append(
                {
                    "priceIdentifier": identifiant_du_tarif,
                    "name": ligne["libelle"],
                    "quantity": str(Decimal(ligne["quantite"]).quantize(Decimal("0.000001"))),
                    "unitPrice": ligne["prix_unitaire_ttc"],
                    "totalTTC": ligne["total_ttc"],
                    "totalHT": ligne["total_ht"],
                    "totalVAT": ligne["total_tva"],
                    "vatRate": str(Decimal(ligne["taux_de_tva"]).quantize(Decimal("0.01"))),
                    "accountingAccount": ligne["compte"].numero_de_compte,
                    "vatAccountingAccount": _numero_ou_rien(ligne["compte_de_tva"]),
                }
            )

        paiements_publies = []
        for paiement in decoupe["paiements_de_la_facture"]:
            paiements_publies.append(
                {
                    "treasuryAccount": paiement["compte"].numero_de_compte,
                    "method": paiement["moyen"],
                    "amount": paiement["montant"],
                }
            )

        virements_publies = []
        for virement in decoupe["virements"]:
            virements_publies.append(
                {
                    "fromAccount": virement["depuis"].numero_de_compte,
                    "fromMethod": virement["moyen_depuis"],
                    "toAccount": virement["vers"].numero_de_compte,
                    "toMethod": virement["moyen_vers"],
                    "amount": virement["montant"],
                    "label": virement["libelle"],
                }
            )

        paiements_divers_publies = []
        for paiement_divers in decoupe["paiements_divers"]:
            paiements_divers_publies.append(
                {
                    "treasuryAccount": paiement_divers["compte_de_tresorerie"].numero_de_compte,
                    "method": paiement_divers["moyen"],
                    "amount": paiement_divers["montant"],
                    "counterpartAccount": paiement_divers["contrepartie"].numero_de_compte,
                    "label": paiement_divers["libelle"],
                }
            )

        return {
            "identifier": str(vente.uuid),
            "orderNumber": vente.numero,
            "nature": decoupe["nature"],
            "relatedSale": vente_liee_publiee,
            "customer": client_publie,
            "orderedItem": lignes_publiees,
            "invoicePayments": paiements_publies,
            "transfers": virements_publies,
            "variousPayments": paiements_divers_publies,
        }
