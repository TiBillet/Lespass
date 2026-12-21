"""
API de la borne de reprise de solde (Raspberry Pi).
/ API of the balance takeover kiosk (Raspberry Pi).

LOCALISATION : laboutik/views_reprise_de_solde.py

La borne (controlvanne/Pi/reprise_solde/) lit une ancienne carte (125 kHz), puis une
carte TiBillet (RC522). Elle appelle deux routes, en JSON (le client est un programme
Python, pas une page HTMX) :
- POST /laboutik/reprise-solde/consulter/ {ancien_uid} → l'état de l'ancienne carte ;
- POST /laboutik/reprise-solde/reprendre/ {ancien_uid, tag_id} → la reprise.

Le métier est dans laboutik/reprise_de_solde.py. Ici : authentification, limite de
débit, validation, et traduction des résultats en réponses HTTP.
/ Business logic lives in laboutik/reprise_de_solde.py; here: auth, throttle,
validation, HTTP responses.

AUTHENTIFICATION : clé d'API d'un terminal LaBoutik (en-tête
`Authorization: Api-Key <clé>`), obtenue à l'appairage par code PIN. Le montant vient
toujours du CSV du serveur : une clé volée ne crée pas d'argent.

Spec : TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md §5.5-5.6
"""

import logging

from django.core.cache import cache
from django.db import connection
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from BaseBillet.permissions import HasLaBoutikTerminalAccess
from laboutik.reprise_de_solde import (
    FichierDeRepriseAbsent,
    RepriseRefusee,
    chemin_du_csv_du_lieu,
    etat_de_l_ancienne_carte,
    reprendre_le_solde,
)
from laboutik.serializers import AncienneCarteSerializer, RepriseDeSoldeSerializer

logger = logging.getLogger(__name__)


class RepriseDeSoldeThrottle(SimpleRateThrottle):
    """
    Limite les appels de la borne : 20 par minute et par clé.
    / Limits kiosk calls: 20 per minute per key.

    POURQUOI : `consulter` dit si un identifiant d'ancienne carte existe et son
    solde. Sans limite, une clé volée permettrait d'essayer des identifiants voisins
    en masse, puis de verser les soldes trouvés sur une seule carte. Une vraie borne
    sert au plus quelques clients par minute (2 appels chacun).
    / Without a limit, a stolen key could scan neighbour ids in bulk.

    Compté PAR CLÉ (dans un bar, les appareils sortent souvent par la même IP), le
    lieu dans la clé de cache (règle multi-tenant). Même modèle que
    `AuthorizeTireuseThrottle` (controlvanne/viewsets.py).
    """

    scope = "laboutik_reprise_de_solde"
    rate = "20/min"

    def get_cache_key(self, request, view):
        """
        La clé du compteur : la clé d'API (ou le compte, ou l'IP) et le lieu.
        / The counter key: API key (or account, or IP) and venue.
        """
        cle_de_la_requete = getattr(request, "laboutik_api_key", None)
        if cle_de_la_requete is not None:
            identifiant = f"cle-{cle_de_la_requete.prefix}"
        elif request.user and request.user.is_authenticated:
            identifiant = f"compte-{request.user.pk}"
        else:
            identifiant = f"ip-{self.get_ident(request)}"
        identifiant_du_lieu = connection.tenant.pk
        return self.cache_format % {
            "scope": self.scope,
            "ident": f"{identifiant_du_lieu}-{identifiant}",
        }


# Au-delà de ce nombre de cartes inconnues en une heure, la clé est bloquée.
# POURQUOI : les identifiants des anciennes cartes se suivent (lots). Avec une clé
# volée, la limite de 20 appels par minute laisserait balayer tout le fichier en
# quelques semaines. Une vraie borne ne voit presque jamais de carte inconnue.
# / Beyond this many unknown cards per hour, the key is blocked (grouped ids).
NOMBRE_MAX_DE_CARTES_INCONNUES_PAR_HEURE = 30
DUREE_DU_COMPTEUR_DES_CARTES_INCONNUES_EN_SECONDES = 3600


def _cle_du_compteur_des_cartes_inconnues(request):
    """
    La clé de cache du compteur des cartes inconnues : par lieu et par clé d'API
    (même identification que `RepriseDeSoldeThrottle`).
    / Cache key of the unknown-cards counter: per venue and per API key.
    """
    cle_de_la_requete = getattr(request, "laboutik_api_key", None)
    if cle_de_la_requete is not None:
        identifiant = f"cle-{cle_de_la_requete.prefix}"
    else:
        identifiant = f"compte-{request.user.pk}"
    return f"reprise_de_solde:cartes_inconnues:{connection.tenant.pk}:{identifiant}"


def _la_borne_a_vu_trop_de_cartes_inconnues(request):
    """
    Vrai si cette clé a vu 30 cartes inconnues ou plus dans l'heure.
    / True if this key saw 30 or more unknown cards within the hour.
    """
    nombre_de_cartes_inconnues = cache.get(
        _cle_du_compteur_des_cartes_inconnues(request), 0
    )
    return nombre_de_cartes_inconnues >= NOMBRE_MAX_DE_CARTES_INCONNUES_PAR_HEURE


def _compter_une_carte_inconnue(request):
    """
    Ajoute 1 au compteur. Le compteur disparaît une heure après la PREMIÈRE carte
    inconnue (fenêtre fixe).
    / Adds 1; the counter expires one hour after the first unknown card.
    """
    cle_du_compteur = _cle_du_compteur_des_cartes_inconnues(request)
    cache.add(cle_du_compteur, 0, DUREE_DU_COMPTEUR_DES_CARTES_INCONNUES_EN_SECONDES)
    cache.incr(cle_du_compteur)


def _reponse_trop_de_cartes_inconnues():
    """
    Réponse 429 d'une clé bloquée, journalisée pour qu'un responsable la voie.
    / 429 answer of a blocked key, logged.
    """
    logger.warning(
        f"Reprise de solde : clé bloquée, plus de "
        f"{NOMBRE_MAX_DE_CARTES_INCONNUES_PAR_HEURE} cartes inconnues en une heure "
        f"(lieu {connection.schema_name})."
    )
    return Response(
        {"statut": "trop_de_cartes_inconnues"},
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )


def _reponse_sans_fichier_de_reprise():
    """
    Le lieu n'a pas de CSV de reprise : la fonctionnalité n'existe pas pour lui.
    / No takeover CSV: the feature does not exist for this venue.
    """
    return Response({"statut": "pas_de_reprise"}, status=status.HTTP_404_NOT_FOUND)


class RepriseDeSoldeViewSet(viewsets.ViewSet):
    """
    Les deux routes de la borne de reprise de solde.
    / The two routes of the balance takeover kiosk.

    - consulter() → état d'une ancienne carte, sans rien écrire
    - reprendre() → crédit TLF + vente « Reprise de solde »
    """

    permission_classes = [HasLaBoutikTerminalAccess]
    throttle_classes = [RepriseDeSoldeThrottle]

    @action(detail=False, methods=["post"], url_path="consulter", url_name="consulter")
    def consulter(self, request):
        """
        L'état d'une ancienne carte : inconnue, à reprendre (avec son montant), déjà
        reprise (avec la date et la carte créditée), ou à zéro. N'écrit rien.
        / An old card's state. Writes nothing.

        Réponses : 200 {statut, montant_en_centimes, date_de_reprise,
        numero_de_la_carte_creditee} ; 400 entrée invalide ; 404 pas de CSV ; 429.
        """
        if not chemin_du_csv_du_lieu().exists():
            return _reponse_sans_fichier_de_reprise()

        if _la_borne_a_vu_trop_de_cartes_inconnues(request):
            return _reponse_trop_de_cartes_inconnues()

        validateur = AncienneCarteSerializer(data=request.data)
        if not validateur.is_valid():
            return Response(validateur.errors, status=status.HTTP_400_BAD_REQUEST)
        ancien_uid = validateur.validated_data["ancien_uid"]

        try:
            etat = etat_de_l_ancienne_carte(ancien_uid)
        except FichierDeRepriseAbsent:
            return _reponse_sans_fichier_de_reprise()

        # Une carte inconnue est comptée et journalisée : une série d'inconnues
        # révèle un balayage d'identifiants, et bloque la clé au-delà de 30 par heure.
        # / An unknown card is counted and logged; beyond 30 per hour the key is blocked.
        if etat.statut == "inconnue":
            _compter_une_carte_inconnue(request)
            logger.warning(
                f"Reprise de solde : ancienne carte inconnue {ancien_uid} "
                f"(lieu {connection.schema_name})."
            )

        date_de_reprise = None
        if etat.date_de_reprise is not None:
            date_de_reprise = etat.date_de_reprise.isoformat()

        return Response(
            {
                "statut": etat.statut,
                "montant_en_centimes": etat.montant_en_centimes,
                "date_de_reprise": date_de_reprise,
                "numero_de_la_carte_creditee": etat.numero_de_la_carte_creditee,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=["post"], url_path="reprendre", url_name="reprendre")
    def reprendre(self, request):
        """
        Reprend le solde d'une ancienne carte sur une carte TiBillet.
        / Takes over an old card's balance onto a TiBillet card.

        Réponses : 200 {statut: "reprise_faite", montant_en_centimes,
        numero_de_la_carte, nouveau_solde_tlf_en_centimes} ; 409 {statut: <code du
        refus>} ; 400 entrée invalide ; 404 pas de CSV ; 429.
        """
        if not chemin_du_csv_du_lieu().exists():
            return _reponse_sans_fichier_de_reprise()

        if _la_borne_a_vu_trop_de_cartes_inconnues(request):
            return _reponse_trop_de_cartes_inconnues()

        validateur = RepriseDeSoldeSerializer(data=request.data)
        if not validateur.is_valid():
            return Response(validateur.errors, status=status.HTTP_400_BAD_REQUEST)

        adresse_de_la_borne = request.META.get("REMOTE_ADDR", "0.0.0.0")
        try:
            resultat = reprendre_le_solde(
                validateur.validated_data["ancien_uid"],
                validateur.validated_data["tag_id"],
                adresse_de_la_borne,
            )
        except FichierDeRepriseAbsent:
            return _reponse_sans_fichier_de_reprise()
        except RepriseRefusee as refus:
            if refus.code == "ancienne_carte_inconnue":
                _compter_une_carte_inconnue(request)
            return Response({"statut": refus.code}, status=status.HTTP_409_CONFLICT)

        return Response(
            {
                "statut": "reprise_faite",
                "montant_en_centimes": resultat.montant_en_centimes,
                "numero_de_la_carte": resultat.numero_de_la_carte,
                "nouveau_solde_tlf_en_centimes": resultat.nouveau_solde_tlf_en_centimes,
            },
            status=status.HTTP_200_OK,
        )
