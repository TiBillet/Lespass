"""
API de l'application mobile Scan (routes /scan/*).
/ API of the Scan mobile app (/scan/* routes).

LOCALISATION : BaseBillet/views_scan.py

L'application Scan (dossier scan-app/) s'appaire au lieu par un QR code affiché dans
l'admin (ScanAppAdmin), puis envoie la clé reçue dans l'en-tête
`Authorization: Api-Key <clé>`. La permission HasScanApi (BaseBillet/permissions.py)
vérifie cette clé et pose l'appareil dans `request.scan_app`.

FORME DES RÉPONSES (contrat : TECH_DOC/SESSIONS/SCAN_APP/SPEC-V1.2.md) :
- Une erreur 400, 404 ou 406 vaut toujours {"success": false, "error": "<texte>",
  "code": "<code>"}. Le `code` est stable : l'application le lit. Le texte reste en
  anglais : les applications <= 1.1.2 comparent certains textes (« Event error »).
- Un refus de scan (billet déjà scanné, annulé, non payé) répond 200 avec
  "success": false, un "message" et un "code".
- Une clé inconnue, révoquée ou d'une application archivée répond 403 (HasScanApi).
- Une erreur inattendue n'est pas attrapée : elle remonte dans Sentry (500).
/ Errors are {"success": false, "error", "code"}; refusals are 200 with a code;
  unexpected errors are not caught so they reach Sentry.
"""
from datetime import timedelta
from uuid import UUID

from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db import transaction
from django.db.models import CharField, Q
from django.db.models.functions import Cast
from django.utils import timezone
from django.utils.http import urlsafe_base64_decode
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from BaseBillet.models import ScannerAPIKey, ScanApp, Ticket, Configuration, Event
from BaseBillet.permissions import HasScanApi
from fedow_connect.utils import b64_to_data, verify_signature


# Durée de validité du QR code d'appairage affiché dans l'admin, en secondes.
# L'admin (Administration/admin_tenant.py, ScanAppAdmin.pairing_code) affiche
# « QR valable 5 minutes » : garder les deux en accord.
# / Validity of the pairing QR code shown in the admin, in seconds.
DUREE_DE_VALIDITE_DU_QR_D_APPAIRAGE_EN_SECONDES = 300

# Nombre maximum d'événements renvoyés par GET /scan/events/.
# / Max number of events returned by GET /scan/events/.
NOMBRE_MAXIMUM_D_EVENEMENTS_A_SCANNER = 200

# Champs liés lus pour construire la réponse d'un billet, en une seule requête.
# / Related fields read to build a ticket response, in a single query.
CHAMPS_LIES_DU_BILLET = (
    'reservation',
    'reservation__event',
    'reservation__event__rsa_key',
    'reservation__user_commande',
    'pricesold',
    'pricesold__price',
    'pricesold__productsold',
    'pricesold__productsold__product',
    'scanned_by',
    'scanned_by_user',
)


# --------------------------------------------------------------------------
# Fonctions partagées par les routes de scan
# / Helpers shared by the scan routes
# --------------------------------------------------------------------------


def instruction_au_scan_du_billet(ticket):
    """
    Instruction du tarif du billet pour la personne qui scanne (ex. « Billet -12 ans »).
    Chaîne vide si le billet n'a pas de tarif ou si le tarif n'en a pas.
    / The ticket price's instruction for the scanning person; empty string if none.

    LOCALISATION : BaseBillet/views_scan.py
    """
    if ticket.pricesold is None:
        return ""
    return ticket.pricesold.price.instruction_au_scan


def etat_du_billet_pour_l_app_scan(billet):
    """
    État du billet, en mots fixes que l'application peut comparer.
    `status` est un libellé traduit dans la langue du lieu : l'application ne peut pas
    le comparer. Elle lit `state`.
    / Ticket state as fixed words the app can compare (`status` is translated).

    LOCALISATION : BaseBillet/views_scan.py

    - "not_scanned" : billet valide, pas encore scanné.
    - "scanned" : billet valide, déjà scanné.
    - "canceled" : billet annulé.
    - "not_valid" : billet créé (non payé) ou inactif.
    """
    if billet.status == Ticket.NOT_SCANNED:
        return "not_scanned"
    if billet.status == Ticket.SCANNED:
        return "scanned"
    if billet.status == Ticket.CANCELED:
        return "canceled"
    return "not_valid"


def bloc_du_billet_pour_l_app_scan(billet):
    """
    Construit le bloc « billet » renvoyé à l'application Scan.
    Le même bloc sert au scan, à la vérification, à la liste et à la recherche.
    / Builds the "ticket" block sent to the Scan app (scan, check, list, search).

    LOCALISATION : BaseBillet/views_scan.py

    Aucune clé ne doit être retirée ni renommée : les applications <= 1.1.2 les lisent.
    On peut seulement en ajouter.
    Le billet doit être lu avec `select_related(*CHAMPS_LIES_DU_BILLET)`, sinon chaque
    champ lié coûte une requête.
    / Never remove or rename a key: apps <= 1.1.2 read them. Only add keys.
    """
    nom_du_tarif = None
    nom_du_produit = None
    if billet.pricesold is not None:
        nom_du_tarif = billet.pricesold.price.name
        nom_du_produit = billet.pricesold.productsold.product.name

    identifiant_de_l_appareil_qui_a_scanne = None
    if billet.scanned_by is not None:
        identifiant_de_l_appareil_qui_a_scanne = str(billet.scanned_by.uuid)

    reservation = billet.reservation

    return {
        "uuid": str(billet.uuid),
        # Libellé traduit dans la langue du lieu, pour l'affichage seulement.
        # / Translated label, for display only.
        "status": billet.get_status_display(),
        "state": etat_du_billet_pour_l_app_scan(billet),
        # Booléen gardé pour les applications <= 1.1.2. Les suivantes lisent `state`.
        # / Boolean kept for apps <= 1.1.2. Newer apps read `state`.
        "is_scanned": billet.status == Ticket.SCANNED,
        "event": reservation.event.name,
        "first_name": billet.first_name,
        "last_name": billet.last_name,
        "email": reservation.user_commande.email,
        "price": nom_du_tarif,
        "product": nom_du_produit,
        "number": billet.numero_uuid().upper(),
        "scanned_by": identifiant_de_l_appareil_qui_a_scanne,
        "scanned_by_name": billet.nom_de_qui_a_scanne(),
        "scanned_at": billet.scanned_at,
        "scan_instruction": instruction_au_scan_du_billet(billet),
        "reservation_uuid": str(reservation.uuid),
        "reservation_datetime": reservation.datetime,
        # TODO : rendre le formulaire avec les clés lisibles (non « sluggées »).
        # / TODO: render the custom form with readable (non-slugged) keys.
        "custom_form": reservation.custom_form,
    }


def bloc_de_la_reservation_pour_l_app_scan(reservation):
    """
    Construit le bloc « réservation » des réponses de scan.
    / Builds the "reservation" block of scan responses.

    LOCALISATION : BaseBillet/views_scan.py

    - tickets_count : tous les billets de la réservation, quel que soit leur état.
    - remaining_count : billets valides pas encore scannés. L'application s'en sert pour
      proposer « Valider les N autres billets » (POST /scan/validate_reservation/).
    """
    nombre_de_billets_de_la_reservation = reservation.tickets.count()
    nombre_de_billets_restant_a_scanner = reservation.tickets.filter(
        status=Ticket.NOT_SCANNED
    ).count()
    return {
        "uuid": str(reservation.uuid),
        "tickets_count": nombre_de_billets_de_la_reservation,
        "remaining_count": nombre_de_billets_restant_a_scanner,
    }


def reponse_d_erreur_du_scan(texte_de_l_erreur, code_de_l_erreur, statut_http, donnees_en_plus=None):
    """
    Réponse d'erreur au format de l'API Scan : {"success": false, "error", "code"}.
    / Error response in the Scan API format.

    LOCALISATION : BaseBillet/views_scan.py
    """
    contenu_de_la_reponse = {
        "success": False,
        "error": texte_de_l_erreur,
        "code": code_de_l_erreur,
    }
    if donnees_en_plus is not None:
        contenu_de_la_reponse.update(donnees_en_plus)
    return Response(contenu_de_la_reponse, status=statut_http)


# Texte et code d'erreur de chaque champ envoyé par l'application.
# « absent » : champ manquant ou vide. « mal_forme » : valeur refusée par le validateur.
# Les textes existants sont gardés tels quels (les applications <= 1.1.2 les affichent).
# / Error text and code for each field: "absent" (missing/empty) or "mal_forme" (invalid).
ERREURS_DES_CHAMPS_DU_SCAN = {
    "event_uuid": {
        "absent": ("Event uuid is required", "missing_event_uuid"),
        "mal_forme": ("Invalid event uuid", "invalid_uuid"),
    },
    "ticket_uuid": {
        "absent": ("Ticket uuid is required", "missing_ticket_uuid"),
        "mal_forme": ("Invalid ticket uuid", "invalid_uuid"),
    },
    "qrcode_data": {
        "absent": ("QR code data is required", "missing_qrcode"),
        "mal_forme": ("Invalid QR code format", "invalid_qrcode"),
    },
    "search": {
        "absent": ("Search string is required", "missing_search"),
        "mal_forme": ("Invalid search string", "invalid_parameter"),
    },
}

# Codes d'erreur DRF qui veulent dire « le champ manque ou est vide ».
# / DRF error codes meaning "the field is missing or empty".
CODES_DRF_D_UN_CHAMP_ABSENT = ("required", "blank", "null")


def reponse_pour_un_validateur_invalide(
    validateur, statut_http_si_un_champ_manque=status.HTTP_400_BAD_REQUEST
):
    """
    Transforme la première erreur d'un validateur en réponse d'erreur de l'API Scan.
    On ne renvoie jamais les erreurs brutes du serializer : l'application lit `code`.
    / Turns the validator's first error into a Scan API error response.

    Un champ mal formé répond toujours 400. Un champ manquant répond
    `statut_http_si_un_champ_manque` : 400 par défaut, 406 pour check_ticket (statut
    historique de cette route).
    / Malformed field: always 400. Missing field: 400, or 406 for check_ticket.

    LOCALISATION : BaseBillet/views_scan.py

    Les erreurs suivent l'ordre de déclaration des champs du validateur : le premier
    champ déclaré est signalé en premier.
    / Errors follow the field declaration order of the validator.
    """
    for nom_du_champ, erreurs_du_champ in validateur.errors.items():
        premiere_erreur_du_champ = erreurs_du_champ[0]
        le_champ_est_absent = premiere_erreur_du_champ.code in CODES_DRF_D_UN_CHAMP_ABSENT

        erreurs_connues_du_champ = ERREURS_DES_CHAMPS_DU_SCAN.get(nom_du_champ)
        if erreurs_connues_du_champ is None:
            # Champ de pagination ou de tri (page, page_size, order_by, order_dir).
            # / Pagination or ordering field.
            return reponse_d_erreur_du_scan(
                f"Invalid parameter: {nom_du_champ}",
                "invalid_parameter",
                status.HTTP_400_BAD_REQUEST,
            )

        if le_champ_est_absent:
            texte_de_l_erreur, code_de_l_erreur = erreurs_connues_du_champ["absent"]
            statut_http = statut_http_si_un_champ_manque
        else:
            texte_de_l_erreur, code_de_l_erreur = erreurs_connues_du_champ["mal_forme"]
            statut_http = status.HTTP_400_BAD_REQUEST
        return reponse_d_erreur_du_scan(texte_de_l_erreur, code_de_l_erreur, statut_http)


def lire_le_qrcode_du_billet(qrcode_data):
    """
    Découpe et décode le QR code d'un billet.
    / Splits and decodes a ticket QR code.

    LOCALISATION : BaseBillet/views_scan.py

    Le QR code vaut « <données en base64 urlsafe>:<signature> ». Les données sont un JSON
    {"uuid": "<uuid du billet>"} (voir Ticket.qrcode dans BaseBillet/models.py).

    Rend un tuple (qrcode_lu, reponse_d_erreur) :
    - qrcode_lu : {"donnees_en_base64", "signature", "uuid_du_billet"}, ou None ;
    - reponse_d_erreur : une réponse 400 prête à renvoyer, ou None.
    / Returns (decoded QR dict, None) or (None, 400 error response).
    """
    morceaux_du_qrcode = qrcode_data.split(':')
    if len(morceaux_du_qrcode) != 2:
        reponse = reponse_d_erreur_du_scan(
            "Invalid QR code format", "invalid_qrcode", status.HTTP_400_BAD_REQUEST
        )
        return None, reponse
    donnees_en_base64, signature = morceaux_du_qrcode

    # b64_to_data lève une ValueError (ou une de ses sous-classes : binascii.Error,
    # UnicodeDecodeError, json.JSONDecodeError) si le texte n'est pas du base64,
    # pas de l'UTF-8 ou pas du JSON.
    # / b64_to_data raises a ValueError subclass on bad base64, UTF-8 or JSON.
    try:
        donnees_du_qrcode = b64_to_data(donnees_en_base64)
    except ValueError:
        reponse = reponse_d_erreur_du_scan(
            "Error decoding QR code data", "invalid_qrcode", status.HTTP_400_BAD_REQUEST
        )
        return None, reponse

    uuid_lu_dans_le_qrcode = None
    if isinstance(donnees_du_qrcode, dict):
        uuid_lu_dans_le_qrcode = donnees_du_qrcode.get('uuid')
    if not uuid_lu_dans_le_qrcode:
        reponse = reponse_d_erreur_du_scan(
            "Ticket UUID not found in QR code data", "invalid_qrcode", status.HTTP_400_BAD_REQUEST
        )
        return None, reponse

    try:
        uuid_du_billet = UUID(str(uuid_lu_dans_le_qrcode))
    except ValueError:
        reponse = reponse_d_erreur_du_scan(
            "Invalid ticket uuid", "invalid_uuid", status.HTTP_400_BAD_REQUEST
        )
        return None, reponse

    qrcode_lu = {
        "donnees_en_base64": donnees_en_base64,
        "signature": signature,
        "uuid_du_billet": uuid_du_billet,
    }
    return qrcode_lu, None


def la_signature_du_qrcode_est_valide(billet, qrcode_lu):
    """
    Vérifie la signature du QR code avec la clé publique de l'événement du billet.
    / Checks the QR code signature with the event's public key.

    LOCALISATION : BaseBillet/views_scan.py

    verify_signature (fedow_connect/utils.py) décode la signature en base64 : une
    signature qui n'est pas du base64 lève une ValueError (binascii.Error en est une
    sous-classe). C'est un QR faux, pas une panne : on répond « signature invalide ».
    / A signature that is not base64 raises ValueError: treated as an invalid signature.
    """
    donnees_signees = qrcode_lu["donnees_en_base64"].encode('utf-8')
    try:
        return verify_signature(
            billet.reservation.event.get_public_key(),
            donnees_signees,
            qrcode_lu["signature"],
        )
    except ValueError:
        return False


def reponse_billet_d_un_autre_evenement(billet):
    """
    Réponse 406 : le billet appartient à un autre événement que celui choisi dans l'app.
    Le texte « Event error » ne change pas : l'application 1.1.2 le teste.
    `ticket_event` dit au portier à quel événement le billet appartient.
    / 406: ticket from another event. Keep the "Event error" text (app 1.1.2 tests it).

    LOCALISATION : BaseBillet/views_scan.py
    """
    evenement_du_billet = billet.reservation.event
    return reponse_d_erreur_du_scan(
        "Event error",
        "wrong_event",
        status.HTTP_406_NOT_ACCEPTABLE,
        donnees_en_plus={
            "ticket_event": {
                "name": evenement_du_billet.name,
                "datetime": evenement_du_billet.datetime,
            },
        },
    )


def chercher_le_billet_verrouille(uuid_du_billet):
    """
    Lit le billet et verrouille sa ligne jusqu'à la fin de la transaction.
    À appeler dans un `transaction.atomic()`. Rend None si le billet n'existe pas
    dans ce lieu.
    / Reads the ticket and locks its row until the end of the transaction.

    LOCALISATION : BaseBillet/views_scan.py

    Le verrou empêche deux appareils de scanner le même billet en même temps : le
    second attend, puis relit le statut « scanné ».
    `of=("self",)` est obligatoire : sans lui, Postgres refuse de verrouiller une
    requête avec des jointures externes (pricesold, scanned_by, scanned_by_user peuvent
    être vides), et chaque scan tomberait en erreur 500.
    / The lock stops two devices scanning the same ticket at once.
    `of=("self",)` is required: Postgres refuses FOR UPDATE on outer joins.
    """
    return (
        Ticket.objects.select_for_update(of=("self",))
        .select_related(*CHAMPS_LIES_DU_BILLET)
        .filter(uuid=uuid_du_billet)
        .first()
    )


def passer_le_billet_en_scanne_s_il_est_valide(billet_verrouille, appareil_qui_scanne):
    """
    Passe le billet à « scanné » s'il est valide et pas encore scanné.
    Rend True si le billet vient d'être scanné, False sinon.
    / Marks the ticket as scanned if it is valid and unscanned. Returns True if done.

    LOCALISATION : BaseBillet/views_scan.py

    Le billet doit venir de chercher_le_billet_verrouille() : son statut est relu sur la
    ligne verrouillée.
    On garde l'appareil et l'heure du scan.

    INDISPENSABLE : `save(update_fields=...)`, jamais `Ticket.objects.update()`.
    `update()` ne déclenche pas le signal pre_save (BaseBillet/signals.py,
    pre_save_signal_status → check_reward). C'est ce signal qui verse la récompense
    Fedow au scan du billet.
    / Must use save(update_fields=...), never .update(): update() skips the pre_save
    signal that pays the scan reward.

    TODO : check_reward (BaseBillet/signals.py) lance la tâche de récompense par
    `.delay()` pendant le pre_save, donc AVANT le commit de la transaction du scan. Si la
    transaction est annulée, la récompense part quand même. Il faut lancer la tâche dans
    `transaction.on_commit(...)`.
    / TODO: the reward task is started before commit; use transaction.on_commit in signals.py.
    """
    if billet_verrouille.status != Ticket.NOT_SCANNED:
        return False

    billet_verrouille.status = Ticket.SCANNED
    billet_verrouille.scanned_by = appareil_qui_scanne
    billet_verrouille.scanned_at = timezone.now()
    billet_verrouille.save(update_fields=["status", "scanned_by", "scanned_at"])
    return True


def reponse_du_scan_du_billet(billet, billet_vient_d_etre_scanne):
    """
    Réponse 200 d'un scan (par QR code ou depuis la liste).
    / 200 response of a scan (by QR code or from the list).

    LOCALISATION : BaseBillet/views_scan.py

    Seul un billet valide et pas encore scanné peut entrer.
    L'application 1.1.2 affiche « Billet refusé : <message> », sauf pour
    « Ticket already scanned » qu'elle reconnaît : ce texte ne doit pas changer.
    / Only a valid, unscanned ticket may enter. Never change "Ticket already scanned".
    """
    if billet_vient_d_etre_scanne:
        succes_du_scan = True
        message_du_scan = "Ticket successfully scanned"
        code_du_scan = "ticket_scanned"
    elif billet.status == Ticket.SCANNED:
        succes_du_scan = False
        message_du_scan = "Ticket already scanned"
        code_du_scan = "ticket_already_scanned"
    elif billet.status == Ticket.CANCELED:
        succes_du_scan = False
        message_du_scan = "Ticket canceled"
        code_du_scan = "ticket_canceled"
    else:
        succes_du_scan = False
        message_du_scan = "Ticket not valid"
        code_du_scan = "ticket_not_valid"

    return Response({
        "success": succes_du_scan,
        "message": message_du_scan,
        "code": code_du_scan,
        "ticket": bloc_du_billet_pour_l_app_scan(billet),
        "reservation": bloc_de_la_reservation_pour_l_app_scan(billet.reservation),
    }, status=status.HTTP_200_OK)


def reponse_evenement_introuvable():
    """Réponse 404 : événement inconnu dans ce lieu. / 404: unknown event in this venue."""
    return reponse_d_erreur_du_scan(
        "Event not found", "event_not_found", status.HTTP_404_NOT_FOUND
    )


def reponse_billet_introuvable():
    """Réponse 404 : billet inconnu dans ce lieu. / 404: unknown ticket in this venue."""
    return reponse_d_erreur_du_scan(
        "Ticket not found", "ticket_not_found", status.HTTP_404_NOT_FOUND
    )


# --------------------------------------------------------------------------
# Validateurs des données envoyées par l'application
# / Validators of the data sent by the app
# --------------------------------------------------------------------------


class ScanParQrcodeValidator(serializers.Serializer):
    """
    Données de POST /scan/ticket/. L'ordre des champs fixe l'ordre des erreurs :
    l'événement manquant est signalé avant le QR code manquant.
    / Data of POST /scan/ticket/. Field order sets the error order.
    """
    event_uuid = serializers.UUIDField()
    qrcode_data = serializers.CharField()


class VerificationParQrcodeValidator(serializers.Serializer):
    """Données de POST /scan/check_ticket/. / Data of POST /scan/check_ticket/."""
    qrcode_data = serializers.CharField()


class BilletEtEvenementValidator(serializers.Serializer):
    """
    Données de POST /scan/validate_ticket/ et /scan/validate_reservation/.
    / Data of POST /scan/validate_ticket/ and /scan/validate_reservation/.
    """
    event_uuid = serializers.UUIDField()
    ticket_uuid = serializers.UUIDField()


class EvenementValidator(serializers.Serializer):
    """Données de POST /scan/event_stats/. / Data of POST /scan/event_stats/."""
    event_uuid = serializers.UUIDField()


class RechercheDeBilletValidator(serializers.Serializer):
    """
    Données de POST /scan/search_ticket/. Les espaces autour du texte sont retirés :
    un texte fait seulement d'espaces compte comme absent.
    / Data of POST /scan/search_ticket/. Whitespace-only search counts as missing.
    """
    event_uuid = serializers.UUIDField()
    search = serializers.CharField()


# Champs de tri autorisés pour la liste des billets. La liste est fermée : un nom de
# champ envoyé par l'application ne va jamais tel quel dans order_by().
# / Allowed ordering fields for the ticket list: a closed list, never raw input.
ALLOWED_ORDER_FIELDS = (
    'reservation__datetime',
    'last_name',
    'first_name',
    'uuid',
    'status',
    'reservation__uuid',
)


class ListTicketsValidator(serializers.Serializer):
    """
    Données de POST /scan/list_tickets/.
    / Data of POST /scan/list_tickets/.

    LOCALISATION : BaseBillet/views_scan.py

    - event_uuid (requis) : l'événement dont on liste les billets.
    - page (défaut 1) et page_size (défaut 40, au plus 200) : la pagination.
    - order_by (défaut « reservation__datetime ») : un champ de ALLOWED_ORDER_FIELDS.
    - order_dir (défaut « desc ») : « asc » ou « desc ».
    """
    event_uuid = serializers.UUIDField(required=True)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=200, default=40)
    order_by = serializers.ChoiceField(required=False, choices=ALLOWED_ORDER_FIELDS, default='reservation__datetime')
    order_dir = serializers.ChoiceField(required=False, choices=("asc", "desc"), default='desc')


# --------------------------------------------------------------------------
# Routes
# / Routes
# --------------------------------------------------------------------------


class check_allow_any(APIView):
    permission_classes = [AllowAny]
    def get(self, request):
        response = Response({"allow_any": True})
        return response

class check_allow_any_widlcard(APIView):
    permission_classes = [AllowAny]
    def get(self, request):
        response = Response({"allow_any": True})
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        return response

class check_api_scan(APIView):
    permission_classes = [HasScanApi]

    def get(self, request):
        """Retrieve a project based on the request API key."""
        key = request.META["HTTP_AUTHORIZATION"].split()[1]
        api_key = ScannerAPIKey.objects.get_from_key(key)
        response = Response({"scan_app": api_key.scan_app.name})
        return response


class Pair(APIView):
    """
    GET /scan/<jeton>/pair/ : appaire un appareil Scan et lui donne sa clé API.
    / Pairs a Scan device and gives it its API key.

    LOCALISATION : BaseBillet/views_scan.py

    Le jeton vient du QR code affiché dans l'admin (ScanAppAdmin.pairing_code,
    Administration/admin_tenant.py). C'est l'uuid de l'appareil, signé et horodaté.
    Il vaut DUREE_DE_VALIDITE_DU_QR_D_APPAIRAGE_EN_SECONDES et sert une seule fois.

    Erreurs (400) : pairing_invalid (jeton illisible, signature fausse, texte signé qui
    n'est pas un uuid, appareil inconnu ou archivé), pairing_expired (jeton trop vieux), pairing_already_used (déjà appairé).
    / Errors (400): pairing_invalid, pairing_expired, pairing_already_used.
    """
    permission_classes = [AllowAny]

    def get(self, request, pk):
        # Le jeton est du base64 urlsafe. Un texte qui n'en est pas lève une ValueError,
        # un contenu qui n'est pas de l'UTF-8 lève une UnicodeDecodeError.
        # / The token is urlsafe base64.
        try:
            contenu_signe_du_jeton = urlsafe_base64_decode(pk).decode('utf8')
        except (ValueError, UnicodeDecodeError):
            return reponse_d_erreur_du_scan(
                "Invalid pairing code", "pairing_invalid", status.HTTP_400_BAD_REQUEST
            )

        # SignatureExpired est une sous-classe de BadSignature : elle passe en premier.
        # / SignatureExpired subclasses BadSignature: it must come first.
        signataire = TimestampSigner()
        try:
            uuid_de_l_appareil_signe = signataire.unsign(
                contenu_signe_du_jeton,
                max_age=DUREE_DE_VALIDITE_DU_QR_D_APPAIRAGE_EN_SECONDES,
            )
        except SignatureExpired:
            return reponse_d_erreur_du_scan(
                "Pairing code expired", "pairing_expired", status.HTTP_400_BAD_REQUEST
            )
        except BadSignature:
            return reponse_d_erreur_du_scan(
                "Invalid pairing code", "pairing_invalid", status.HTTP_400_BAD_REQUEST
            )

        # Une signature valide prouve seulement que le texte vient du serveur. Le même
        # secret (TimestampSigner sans sel) signe d'autres textes ailleurs, par exemple
        # dans onboard/views.py. Le texte n'est donc pas forcément un uuid : on le vérifie.
        # / A valid signature only proves the server wrote the text; it may not be a uuid.
        try:
            uuid_de_l_appareil = UUID(uuid_de_l_appareil_signe)
        except ValueError:
            return reponse_d_erreur_du_scan(
                "Invalid pairing code", "pairing_invalid", status.HTTP_400_BAD_REQUEST
            )

        appareil_a_appairer = ScanApp.objects.filter(uuid=uuid_de_l_appareil).first()
        if appareil_a_appairer is None:
            return reponse_d_erreur_du_scan(
                "Unknown device", "pairing_invalid", status.HTTP_400_BAD_REQUEST
            )
        # Un appareil archivé dans l'admin ne reçoit pas de clé.
        # / An archived device gets no key.
        if appareil_a_appairer.archive:
            return reponse_d_erreur_du_scan(
                "Archived device", "pairing_invalid", status.HTTP_400_BAD_REQUEST
            )
        if appareil_a_appairer.claimed:
            return reponse_d_erreur_du_scan(
                "Device already paired", "pairing_already_used", status.HTTP_400_BAD_REQUEST
            )

        # TODO : deux appairages simultanés du même jeton créent deux clés (pas de verrou).
        # / TODO: two simultaneous pairings with the same token create two keys (no lock).
        cle_api, cle_api_en_clair = ScannerAPIKey.objects.create_key(
            name=f"{appareil_a_appairer.uuid}"
        )
        appareil_a_appairer.claimed = True
        appareil_a_appairer.key = cle_api
        appareil_a_appairer.save()

        configuration_du_lieu = Configuration.get_solo()
        return Response({
            "success": True,
            "tenant_name": configuration_du_lieu.organisation,
            "message": "Device successfully paired",
            "api_key": cle_api_en_clair,
            "device_uuid": str(appareil_a_appairer.uuid),
            "device_name": appareil_a_appairer.name
        }, status=status.HTTP_200_OK)


class check_ticket(APIView):
    """
    POST /scan/check_ticket/ : lit les informations d'un billet par son QR code,
    sans le scanner.
    / Reads a ticket's information from its QR code, without scanning it.

    LOCALISATION : BaseBillet/views_scan.py

    Un QR code manquant répond 406 (et non 400) : c'est le statut historique de cette
    route, gardé pour les clients existants. Un QR code mal formé répond 400.
    / A missing QR code answers 406 (historical status, kept); a malformed one 400.
    """
    permission_classes = [HasScanApi]

    def post(self, request):
        validateur = VerificationParQrcodeValidator(data=request.data)
        if not validateur.is_valid():
            return reponse_pour_un_validateur_invalide(
                validateur, statut_http_si_un_champ_manque=status.HTTP_406_NOT_ACCEPTABLE
            )

        qrcode_lu, reponse_d_erreur = lire_le_qrcode_du_billet(
            validateur.validated_data['qrcode_data']
        )
        if reponse_d_erreur is not None:
            return reponse_d_erreur

        billet = (
            Ticket.objects.select_related(*CHAMPS_LIES_DU_BILLET)
            .filter(uuid=qrcode_lu["uuid_du_billet"])
            .first()
        )
        if billet is None:
            return reponse_billet_introuvable()

        if not la_signature_du_qrcode_est_valide(billet, qrcode_lu):
            return reponse_d_erreur_du_scan(
                "Invalid ticket signature", "invalid_signature", status.HTTP_400_BAD_REQUEST
            )

        return Response({
            "success": True,
            "message": "Ticket information retrieved",
            "code": "ticket_found",
            "ticket": bloc_du_billet_pour_l_app_scan(billet),
            "reservation": bloc_de_la_reservation_pour_l_app_scan(billet.reservation),
        }, status=status.HTTP_200_OK)


class ticket(APIView):
    """
    POST /scan/ticket/ : scanne un billet par son QR code.
    / Scans a ticket from its QR code.

    LOCALISATION : BaseBillet/views_scan.py

    FLUX :
    1. Valide event_uuid et qrcode_data (400 missing_* / invalid_uuid).
    2. Décode le QR code (400 invalid_qrcode / invalid_uuid).
    3. Dans une transaction : lit le billet verrouillé (404 ticket_not_found),
       vérifie la signature (400 invalid_signature) puis l'événement (406 wrong_event),
       puis passe le billet à « scanné » s'il est valide.
    4. Répond 200 : ticket_scanned, ou un refus (déjà scanné, annulé, non valide).
    """
    permission_classes = [HasScanApi]

    def post(self, request):
        validateur = ScanParQrcodeValidator(data=request.data)
        if not validateur.is_valid():
            return reponse_pour_un_validateur_invalide(validateur)

        uuid_de_l_evenement_choisi = validateur.validated_data['event_uuid']
        qrcode_lu, reponse_d_erreur = lire_le_qrcode_du_billet(
            validateur.validated_data['qrcode_data']
        )
        if reponse_d_erreur is not None:
            return reponse_d_erreur

        with transaction.atomic():
            billet = chercher_le_billet_verrouille(qrcode_lu["uuid_du_billet"])
            if billet is None:
                return reponse_billet_introuvable()

            # La signature est vérifiée AVANT l'événement : un QR code forgé n'apprend
            # rien de l'événement du billet (406 et `ticket_event` le diraient).
            # / Signature first: a forged QR code learns nothing about the ticket's event.
            if not la_signature_du_qrcode_est_valide(billet, qrcode_lu):
                return reponse_d_erreur_du_scan(
                    "Invalid ticket signature", "invalid_signature", status.HTTP_400_BAD_REQUEST
                )

            if billet.reservation.event_id != uuid_de_l_evenement_choisi:
                return reponse_billet_d_un_autre_evenement(billet)

            billet_vient_d_etre_scanne = passer_le_billet_en_scanne_s_il_est_valide(
                billet, request.scan_app
            )

        return reponse_du_scan_du_billet(billet, billet_vient_d_etre_scanne)


class validate_ticket(APIView):
    """
    POST /scan/validate_ticket/ : scanne un billet par son uuid, depuis la liste.
    / Scans a ticket by its uuid, from the list.

    LOCALISATION : BaseBillet/views_scan.py

    Même traitement et même réponse que POST /scan/ticket/, sans QR code ni signature :
    l'appareil, authentifié par sa clé, connaît déjà le billet par la liste.
    Corps : {"ticket_uuid": "…", "event_uuid": "…"}.
    Erreurs : 400 missing_* / invalid_uuid, 404 event_not_found / ticket_not_found,
    406 wrong_event.
    """
    permission_classes = [HasScanApi]

    def post(self, request):
        validateur = BilletEtEvenementValidator(data=request.data)
        if not validateur.is_valid():
            return reponse_pour_un_validateur_invalide(validateur)

        uuid_de_l_evenement_choisi = validateur.validated_data['event_uuid']
        uuid_du_billet = validateur.validated_data['ticket_uuid']

        evenement_existe = Event.objects.filter(uuid=uuid_de_l_evenement_choisi).exists()
        if not evenement_existe:
            return reponse_evenement_introuvable()

        with transaction.atomic():
            billet = chercher_le_billet_verrouille(uuid_du_billet)
            if billet is None:
                return reponse_billet_introuvable()

            if billet.reservation.event_id != uuid_de_l_evenement_choisi:
                return reponse_billet_d_un_autre_evenement(billet)

            billet_vient_d_etre_scanne = passer_le_billet_en_scanne_s_il_est_valide(
                billet, request.scan_app
            )

        return reponse_du_scan_du_billet(billet, billet_vient_d_etre_scanne)


class validate_reservation(APIView):
    """
    POST /scan/validate_reservation/ : scanne d'un coup tous les billets valides et pas
    encore scannés de la réservation d'un billet.
    / Scans at once every valid, unscanned ticket of a ticket's reservation.

    LOCALISATION : BaseBillet/views_scan.py

    Corps : {"ticket_uuid": "…", "event_uuid": "…"}.
    Réponse : `tickets` (bloc de chaque billet scanné ici), `validated_count`,
    `reservation`. Rien à scanner : "success": false, "code": "nothing_to_validate".
    Erreurs : les mêmes que POST /scan/validate_ticket/.

    Chaque billet passe par save() : si plusieurs tarifs versent une récompense au scan,
    l'acheteur reçoit une récompense par billet, comme pour N scans un par un.
    / Each ticket goes through save(): one reward per ticket, like N single scans.
    """
    permission_classes = [HasScanApi]

    def post(self, request):
        validateur = BilletEtEvenementValidator(data=request.data)
        if not validateur.is_valid():
            return reponse_pour_un_validateur_invalide(validateur)

        uuid_de_l_evenement_choisi = validateur.validated_data['event_uuid']
        uuid_du_billet = validateur.validated_data['ticket_uuid']

        evenement_existe = Event.objects.filter(uuid=uuid_de_l_evenement_choisi).exists()
        if not evenement_existe:
            return reponse_evenement_introuvable()

        billet_de_depart = (
            Ticket.objects.select_related('reservation', 'reservation__event')
            .filter(uuid=uuid_du_billet)
            .first()
        )
        if billet_de_depart is None:
            return reponse_billet_introuvable()

        if billet_de_depart.reservation.event_id != uuid_de_l_evenement_choisi:
            return reponse_billet_d_un_autre_evenement(billet_de_depart)

        reservation = billet_de_depart.reservation
        billets_scannes_ici = []

        with transaction.atomic():
            # Les billets sont verrouillés dans l'ordre de leur uuid : deux appareils qui
            # valident la même réservation prennent les verrous dans le même ordre, et
            # ne se bloquent pas l'un l'autre.
            # Postgres relit la condition `status` après l'attente du verrou : un billet
            # scanné entre-temps par un autre appareil sort de la liste.
            # / Tickets are locked in uuid order so two devices never deadlock.
            billets_valides_non_scannes = (
                Ticket.objects.select_for_update(of=("self",))
                .select_related(*CHAMPS_LIES_DU_BILLET)
                .filter(reservation=reservation, status=Ticket.NOT_SCANNED)
                .order_by('uuid')
            )
            for billet_verrouille in billets_valides_non_scannes:
                billet_vient_d_etre_scanne = passer_le_billet_en_scanne_s_il_est_valide(
                    billet_verrouille, request.scan_app
                )
                if billet_vient_d_etre_scanne:
                    billets_scannes_ici.append(billet_verrouille)

        blocs_des_billets_scannes = []
        for billet_scanne in billets_scannes_ici:
            blocs_des_billets_scannes.append(bloc_du_billet_pour_l_app_scan(billet_scanne))

        nombre_de_billets_scannes = len(billets_scannes_ici)
        if nombre_de_billets_scannes == 0:
            succes_de_la_validation = False
            message_de_la_validation = "No ticket to validate"
            code_de_la_validation = "nothing_to_validate"
        else:
            succes_de_la_validation = True
            message_de_la_validation = "Reservation successfully validated"
            code_de_la_validation = "reservation_validated"

        return Response({
            "success": succes_de_la_validation,
            "message": message_de_la_validation,
            "code": code_de_la_validation,
            "validated_count": nombre_de_billets_scannes,
            "tickets": blocs_des_billets_scannes,
            "reservation": bloc_de_la_reservation_pour_l_app_scan(reservation),
        }, status=status.HTTP_200_OK)


class event_stats(APIView):
    """
    POST /scan/event_stats/ : compteur « billets scannés / billets valides » d'un
    événement, affiché sur l'écran de scan.
    / Scanned / valid tickets counter of an event.

    LOCALISATION : BaseBillet/views_scan.py

    Corps : {"event_uuid": "…"}. Un billet valide est « pas encore scanné » ou « scanné ».
    Erreurs : 400 missing_event_uuid / invalid_uuid, 404 event_not_found.
    """
    permission_classes = [HasScanApi]

    def post(self, request):
        validateur = EvenementValidator(data=request.data)
        if not validateur.is_valid():
            return reponse_pour_un_validateur_invalide(validateur)

        evenement = Event.objects.filter(uuid=validateur.validated_data['event_uuid']).first()
        if evenement is None:
            return reponse_evenement_introuvable()

        billets_de_l_evenement = Ticket.objects.filter(reservation__event=evenement)
        nombre_de_billets_valides = billets_de_l_evenement.filter(
            status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED]
        ).count()
        nombre_de_billets_scannes = billets_de_l_evenement.filter(
            status=Ticket.SCANNED
        ).count()

        return Response({
            "success": True,
            "valid_tickets": nombre_de_billets_valides,
            "scanned_tickets": nombre_de_billets_scannes,
        }, status=status.HTTP_200_OK)


class list_events(APIView):
    """
    GET /scan/events/ : événements du lieu que l'application peut scanner.
    / Events of the venue the app can scan.

    LOCALISATION : BaseBillet/views_scan.py

    - Publiés ou non : un événement dépublié se scanne encore le soir même.
    - Non archivés, sans parent (les sous-événements ne se scannent pas).
    - Pas encore terminés, même règle que Event.est_termine : avec une heure de fin,
      tant qu'elle n'est pas passée (un festival en cours reste) ; sans heure de fin,
      pendant 24 h après le début (une soirée de la veille sans fin reste visible le
      matin). Un concert dont l'heure de fin est passée ne revient plus.
    - Triés par date de début, au plus NOMBRE_MAXIMUM_D_EVENEMENTS_A_SCANNER.

    `public_key_pem` sert à l'application pour vérifier les billets hors ligne.
    get_public_pem() crée la clé RSA de l'événement si elle n'existe pas encore, et
    enregistre l'événement. Le premier appel peut donc être lent : une génération de
    clé par événement qui n'en a pas.
    / get_public_pem() creates and saves a missing RSA key: the first call can be slow.
    Une réponse 200 de cette route dit aussi à l'application que le serveur connaît
    les routes de la version 1.2 (validate_ticket, validate_reservation, event_stats).
    / A 200 here tells the app the server knows the 1.2 routes.
    """
    permission_classes = [HasScanApi]

    def get(self, request):
        maintenant = timezone.now()
        il_y_a_24_heures = maintenant - timedelta(hours=24)

        # Un début dans les dernières 24 h ne suffit pas : s'il y a une heure de fin
        # et qu'elle est passée, l'événement est terminé (Event.est_termine) et ne
        # doit plus apparaître. Sans heure de fin, les 24 h gardent la soirée de la
        # veille visible le matin.
        # / A start in the last 24 h is not enough once the end time has passed.
        pas_termine = Q(end_datetime__gte=maintenant) | Q(
            end_datetime__isnull=True, datetime__gte=il_y_a_24_heures
        )

        evenements_a_scanner = (
            Event.objects.filter(archived=False, parent__isnull=True)
            .filter(pas_termine)
            .select_related('rsa_key')
            .order_by('datetime')[:NOMBRE_MAXIMUM_D_EVENEMENTS_A_SCANNER]
        )

        resultats = []
        for evenement in evenements_a_scanner:
            resultats.append({
                "uuid": str(evenement.uuid),
                "name": evenement.name,
                "datetime": evenement.datetime,
                "end_datetime": evenement.end_datetime,
                "published": evenement.published,
                "public_key_pem": evenement.get_public_pem(),
            })

        return Response({
            "success": True,
            "results": resultats,
        }, status=status.HTTP_200_OK)


class list_tickets(APIView):
    """
    POST /scan/list_tickets/ : liste paginée des billets d'un événement.
    / Paginated list of an event's tickets.

    LOCALISATION : BaseBillet/views_scan.py

    Corps : voir ListTicketsValidator. Exemple :
        {"event_uuid": "<uuid>", "page": 1, "page_size": 40,
         "order_by": "reservation__datetime", "order_dir": "desc"}
    Réponse : métadonnées de pagination (count, total, page, page_size, total_pages,
    ordering) et `results`, un bloc billet par billet (bloc_du_billet_pour_l_app_scan).
    Erreurs : 400 missing_event_uuid / invalid_uuid / invalid_parameter,
    404 event_not_found.
    """
    permission_classes = [HasScanApi]

    def post(self, request):
        validateur = ListTicketsValidator(data=request.data)
        if not validateur.is_valid():
            return reponse_pour_un_validateur_invalide(validateur)

        donnees_validees = validateur.validated_data
        numero_de_page = donnees_validees['page']
        nombre_de_billets_par_page = donnees_validees['page_size']
        champ_de_tri = donnees_validees['order_by']
        sens_du_tri = donnees_validees['order_dir']

        evenement_du_scan = Event.objects.filter(uuid=donnees_validees['event_uuid']).first()
        if evenement_du_scan is None:
            return reponse_evenement_introuvable()

        # Un « - » devant le nom du champ veut dire « tri décroissant » pour Django.
        # / A leading "-" means descending order for Django.
        if sens_du_tri == 'desc':
            critere_de_tri = f"-{champ_de_tri}"
        else:
            critere_de_tri = champ_de_tri

        # L'uuid sert de second critère de tri. Sans lui, deux billets de même date de
        # réservation (tous les billets d'une même réservation) n'ont pas d'ordre fixe :
        # avec la pagination (LIMIT/OFFSET), un billet pourrait apparaître sur deux pages,
        # ou sur aucune.
        # / uuid is the tie-breaker: without it, paging could repeat or skip a ticket.
        billets_de_l_evenement = Ticket.objects.filter(
            reservation__event=evenement_du_scan
        ).select_related(*CHAMPS_LIES_DU_BILLET).order_by(critere_de_tri, 'uuid')

        nombre_total_de_billets = billets_de_l_evenement.count()
        position_du_premier_billet = (numero_de_page - 1) * nombre_de_billets_par_page
        position_apres_le_dernier_billet = position_du_premier_billet + nombre_de_billets_par_page
        billets_de_la_page = billets_de_l_evenement[
            position_du_premier_billet:position_apres_le_dernier_billet
        ]

        # Tous les billets sont du même événement : sa clé privée est chargée une
        # seule fois. La charger à chaque billet coûte environ 50 ms par billet
        # (elle est chiffrée) : plusieurs secondes pour une page.
        # On la charge AVANT de lire les billets : si l'événement n'a pas encore de
        # clé, get_private_key() la crée, et chaque billet lu ensuite porte cette clé.
        # / Load the event's private key once, before reading the tickets.
        cle_privee_de_l_evenement = evenement_du_scan.get_private_key()

        blocs_des_billets = []
        for billet in billets_de_la_page:
            bloc_du_billet = bloc_du_billet_pour_l_app_scan(billet)
            # TODO : retirer qrcode_data quand plus aucune application < 1.2 ne tourne.
            # Les applications 1.2 valident depuis la liste par POST /scan/validate_ticket/.
            # Ce QR signé permet de copier un billet (voir SCAN_APP/REVIEW-2026-12-08.md, S2).
            # / TODO: remove qrcode_data once no app < 1.2 remains.
            bloc_du_billet["qrcode_data"] = billet.qrcode(
                cle_privee_de_l_evenement=cle_privee_de_l_evenement
            )
            blocs_des_billets.append(bloc_du_billet)

        # Nombre de pages, arrondi au-dessus (page_size vaut au moins 1).
        # / Number of pages, rounded up (page_size is at least 1).
        nombre_total_de_pages = (
            nombre_total_de_billets + nombre_de_billets_par_page - 1
        ) // nombre_de_billets_par_page

        return Response({
            "success": True,
            "count": len(blocs_des_billets),
            "total": nombre_total_de_billets,
            "page": numero_de_page,
            "page_size": nombre_de_billets_par_page,
            "total_pages": nombre_total_de_pages,
            "ordering": {
                "order_by": champ_de_tri,
                "order_dir": sens_du_tri,
            },
            "results": blocs_des_billets,
        }, status=status.HTTP_200_OK)


class search_ticket(APIView):
    """
    POST /scan/search_ticket/ : cherche des billets d'un événement (début de l'uuid,
    nom, prénom, e-mail, tarif, produit, début de l'uuid de la réservation).
    / Searches an event's tickets.

    LOCALISATION : BaseBillet/views_scan.py

    Corps : {"event_uuid": "…", "search": "…"}. Au plus 50 résultats.
    Erreurs : 400 missing_event_uuid / invalid_uuid / missing_search,
    404 event_not_found.
    """
    permission_classes = [HasScanApi]

    def post(self, request):
        validateur = RechercheDeBilletValidator(data=request.data)
        if not validateur.is_valid():
            return reponse_pour_un_validateur_invalide(validateur)

        texte_recherche = validateur.validated_data['search']
        evenement_du_scan = Event.objects.filter(
            uuid=validateur.validated_data['event_uuid']
        ).first()
        if evenement_du_scan is None:
            return reponse_evenement_introuvable()

        # Les uuid sont convertis en texte pour chercher par leur début (le numéro
        # imprimé sur le billet est le début de son uuid).
        # / uuids are cast to text to search by prefix (the printed number).
        billets_de_l_evenement = Ticket.objects.filter(
            reservation__event=evenement_du_scan
        ).annotate(
            uuid_text=Cast('uuid', CharField()),
            reservation_uuid_text=Cast('reservation__uuid', CharField()),
        )

        # Un billet est trouvé si UN de ces champs correspond au texte cherché.
        # / A ticket matches if ANY of these fields matches the search text.
        conditions_de_recherche = (
            Q(uuid_text__istartswith=texte_recherche) |
            Q(first_name__icontains=texte_recherche) |
            Q(last_name__icontains=texte_recherche) |
            Q(reservation__user_commande__email__icontains=texte_recherche) |
            Q(pricesold__price__name__icontains=texte_recherche) |
            Q(pricesold__productsold__product__name__icontains=texte_recherche) |
            Q(reservation_uuid_text__istartswith=texte_recherche)
        )

        billets_trouves = billets_de_l_evenement.filter(
            conditions_de_recherche
        ).select_related(
            *CHAMPS_LIES_DU_BILLET
        ).order_by('last_name', 'first_name', 'uuid')[:50]

        # Tous les billets sont du même événement : sa clé privée est chargée une
        # seule fois. La charger à chaque billet coûte environ 50 ms par billet
        # (elle est chiffrée) : plusieurs secondes pour une page.
        # On la charge AVANT de lire les billets : si l'événement n'a pas encore de
        # clé, get_private_key() la crée, et chaque billet lu ensuite porte cette clé.
        # / Load the event's private key once, before reading the tickets.
        cle_privee_de_l_evenement = evenement_du_scan.get_private_key()

        blocs_des_billets = []
        for billet in billets_trouves:
            bloc_du_billet = bloc_du_billet_pour_l_app_scan(billet)
            # TODO : retirer qrcode_data quand plus aucune application < 1.2 ne tourne.
            # Les applications 1.2 valident depuis la liste par POST /scan/validate_ticket/.
            # Ce QR signé permet de copier un billet (voir SCAN_APP/REVIEW-2026-12-08.md, S2).
            # / TODO: remove qrcode_data once no app < 1.2 remains.
            bloc_du_billet["qrcode_data"] = billet.qrcode(
                cle_privee_de_l_evenement=cle_privee_de_l_evenement
            )
            blocs_des_billets.append(bloc_du_billet)

        return Response({
            "success": True,
            "count": len(blocs_des_billets),
            "results": blocs_des_billets,
        }, status=status.HTTP_200_OK)
