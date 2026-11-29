"""
Client de l'API GraphQL de Mobilizon : connexion OAuth, groupes, image, événements.
/ Mobilizon GraphQL API client: OAuth connection, groups, image, events.

LOCALISATION : reseaux_sociaux/mobilizon.py

Mobilizon est un logiciel libre d'agenda d'événements, fédéré. Chaque instance a sa
propre adresse, saisie par le lieu. L'API est un point GraphQL unique : `<instance>/api`.
L'OAuth passe par `<instance>/apps`, `/oauth/authorize` et `/oauth/token`.
Voir TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md §4.
/ Mobilizon is a free, federated events calendar. One GraphQL endpoint per instance.

Ce module ne connaît NI les événements de Lespass NI les lieux. Il reçoit des valeurs
et renvoie des valeurs. Il sait :
- enregistrer l'app de Lespass sur une instance ;
- construire l'adresse d'autorisation, avec un `state` signé qui porte l'uuid du lieu ;
- relire ce `state` (signature propre à Mobilizon, 15 minutes) ;
- échanger le code contre des jetons, et renouveler le jeton d'accès ;
- lire les groupes où la personne connectée peut publier, et créer un groupe ;
- envoyer une image, créer, modifier et annuler un événement ;
- retrouver la copie d'un événement par sa métadonnée `tibillet:event_uuid`.
/ This module knows NOTHING about Lespass events or venues.

RÈGLE : une erreur GraphQL arrive en HTTP 200, avec un champ `errors`. C'est un échec,
au même titre qu'un code HTTP différent de 200.
/ RULE: a GraphQL error comes as HTTP 200 with `errors`: it is a failure.

RÈGLE : un message d'erreur ne cite JAMAIS un jeton, un secret ou un code. Il cite
seulement l'adresse sans paramètres, le code HTTP et le début du corps de la réponse.
Une erreur de `requests` (son message peut citer la requête) est remplacée par une
ErreurMobilizon, sans chaînage (`from None`) : Sentry ne voit pas l'erreur d'origine.
/ RULE: an error message NEVER holds a token, a secret or a code; requests errors are
replaced, unchained.

RÈGLE : Sentry masque seulement les variables locales dont le NOM est dans sa liste
(TiBillet/settings.py, noms_des_variables_masquees_dans_sentry). Le masquage n'est pas
récursif. Un corps de requête ou une réponse qui contient un jeton est donc toujours
rangé dans une variable de cette liste : `parametres`, `entetes`, `contenu_de_la_reponse`,
`jeton`, `jeton_de_renouvellement`, `client_secret`, `code`.
/ RULE: Sentry masks locals by exact name only: bodies holding a token use those names.

EN DEV : l'adresse publique de l'instance (https://mobilizon.tibillet.localhost) n'est
pas joignable depuis le conteneur. Les appels du serveur passent donc par
adresse_pour_le_serveur(). L'adresse d'autorisation, ouverte par le navigateur, garde
l'adresse publique.
/ IN DEV: server calls go through adresse_pour_le_serveur(); the browser URL does not.

APPELÉ PAR (chantier 06, PLAN-06-mobilizon) :
- Administration/admin/reseaux_sociaux.py (enregistrer_l_app, adresse_d_autorisation)
- reseaux_sociaux/views.py (lire_le_lieu_depuis_l_etat, echanger_le_code, lire_les_groupes)
- reseaux_sociaux/copie_mobilizon.py (renouveler_le_jeton, envoyer_une_image,
  creer_l_evenement, modifier_l_evenement, chercher_la_copie, creer_un_groupe,
  lire_les_groupes)
- reseaux_sociaux/tasks.py (annuler_l_evenement)
"""

import json
import mimetypes
from datetime import timedelta
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.core import signing
from django.utils import timezone


# Les portées demandées au lieu, séparées par des espaces (spec §4).
# write:group:create permet au lieu sans groupe de créer le sien (spec §5.2 bis).
# Un lieu dont le jeton n'a pas cette portée doit se reconnecter.
# / The scopes asked from the venue, space-separated. write:group:create lets a venue
# create its group; a venue whose token lacks it must reconnect.
PORTEES = (
    "write:event:create write:event:update write:media:upload read:user:memberships "
    "write:group:create"
)

# Le sel de la signature du `state`. Il est différent de celui d'Instagram : un `state`
# signé pour Instagram n'est pas accepté au retour de Mobilizon.
# / The state signature's salt; an Instagram state is refused here.
SEL_DE_SIGNATURE = "reseaux_sociaux.mobilizon"

# Le `state` expire 15 minutes après sa signature.
# / The state expires 15 minutes after being signed.
DUREE_DE_VIE_DE_L_ETAT_EN_SECONDES = 900

# Les rôles qui peuvent créer un événement au nom du groupe. Un simple MEMBER reçoit
# « Organizer profile doesn't have permission to create an event on behalf of this group ».
# / The roles allowed to create an event on behalf of the group.
ROLES_QUI_PEUVENT_PUBLIER = ("CREATOR", "ADMINISTRATOR", "MODERATOR")

# La clé de la métadonnée qui relie la copie Mobilizon à l'événement de Lespass.
# / The metadata key linking the Mobilizon copy to the Lespass event.
CLE_DE_LA_METADONNEE = "tibillet:event_uuid"

# Au-delà, on considère Mobilizon injoignable. L'envoi d'une image peut être long.
# / Past this, Mobilizon is considered unreachable. An image upload can be slow.
DELAI_MAX_DE_REPONSE_EN_SECONDES = 30

# Longueur maximale du corps de réponse recopié dans un message d'erreur.
# / Max length of the response body copied into an error message.
LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE = 300

# Mobilizon rend 10 groupes par défaut. 100 couvre une personne membre de beaucoup
# de groupes, en une seule requête.
# / Mobilizon returns 10 memberships by default; 100 covers many groups in one request.
NOMBRE_MAX_DE_GROUPES_LUS = 100

# Le nombre d'événements du groupe lus par page, quand on cherche une copie.
# / How many group events are read per page when looking for a copy.
NOMBRE_D_EVENEMENTS_PAR_PAGE = 50

# Le type GraphQL de chaque champ accepté par createEvent et updateEvent (lu dans le
# schéma de Mobilizon 5.3.0). Les types obligatoires de createEvent (`!`) sont gardés
# pour updateEvent : une variable obligatoire est acceptée là où le champ est facultatif,
# l'inverse est refusé par GraphQL.
# / GraphQL type of each createEvent / updateEvent field. createEvent's required types
# are kept for updateEvent: a non-null variable fits a nullable argument.
TYPES_GRAPHQL_DES_CHAMPS_DE_L_EVENEMENT = {
    "eventId": "ID!",
    "organizerActorId": "ID!",
    "attributedToId": "ID",
    "title": "String!",
    "description": "String!",
    "beginsOn": "DateTime!",
    "endsOn": "DateTime",
    "visibility": "EventVisibility",
    "status": "EventStatus",
    "draft": "Boolean",
    "joinOptions": "EventJoinOptions",
    "externalParticipationUrl": "String",
    "onlineAddress": "String",
    "physicalAddress": "AddressInput",
    "tags": "[String]",
    "picture": "MediaInput",
    "metadata": "[EventMetadataInput]",
    "language": "String",
    "category": "EventCategory",
}


class ErreurMobilizon(Exception):
    """
    Mobilizon est injoignable, a refusé la requête, ou a répondu sans le champ attendu.
    Le message ne contient jamais de jeton, de secret ni de code.
    / Mobilizon is unreachable, refused the request, or answered without the expected
    field. The message never contains a token, a secret or a code.

    LOCALISATION : reseaux_sociaux/mobilizon.py
    """


def adresse_pour_le_serveur(url_instance):
    """
    L'adresse que le SERVEUR utilise pour joindre l'instance.
    / The address the SERVER uses to reach the instance.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    En dev, settings.MOBILIZON_ADRESSE_INTERNE_EN_DEV associe l'adresse publique à
    l'adresse interne du conteneur (par exemple http://mobilizon:4000). Les clés de ce
    réglage n'ont pas de « / » final : on le retire avant de chercher.
    Hors dev, le réglage est vide et l'adresse reste la même.
    Le « / » final est retiré dans tous les cas : les appelants ajoutent « /api ».
    / In dev, maps the public address to the internal one. The trailing "/" is always
    removed: callers append "/api".

    :param url_instance: l'adresse publique de l'instance, saisie par le lieu
    :return: l'adresse à appeler, sans « / » final
    """
    adresse_sans_barre_finale = url_instance.rstrip("/")
    adresses_internes_en_dev = settings.MOBILIZON_ADRESSE_INTERNE_EN_DEV
    if adresse_sans_barre_finale in adresses_internes_en_dev:
        return adresses_internes_en_dev[adresse_sans_barre_finale]
    return adresse_sans_barre_finale


def _envoyer_a_mobilizon(
    adresse, entetes=None, parametres=None, corps_json=None, fichiers=None
):
    """
    Envoie un POST à Mobilizon et renvoie le contenu JSON de la réponse.
    / Sends a POST to Mobilizon and returns the answer's JSON content.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    `adresse` n'a jamais de paramètres : c'est elle, seule, que citent les messages
    d'erreur. Les noms `entetes` et `parametres` sont masqués par Sentry : ils portent
    le jeton (en-tête Authorization) ou le secret de l'app (formulaire /oauth/token).
    / `adresse` never has parameters. `entetes` and `parametres` are masked by Sentry.

    :param adresse: l'adresse SANS paramètres
    :param entetes: les en-têtes HTTP (dict), ou None
    :param parametres: le corps en formulaire (dict), ou None
    :param corps_json: le corps en JSON (dict), ou None
    :param fichiers: les fichiers d'un envoi multipart (dict), ou None
    :return: le dict de la réponse
    :raises ErreurMobilizon: injoignable, refus, réponse illisible
    """
    try:
        reponse = requests.post(
            adresse,
            headers=entetes,
            data=parametres,
            json=corps_json,
            files=fichiers,
            timeout=DELAI_MAX_DE_REPONSE_EN_SECONDES,
        )
    except requests.RequestException as erreur_reseau:
        # INDISPENSABLE : ni str(erreur_reseau) (il peut citer la requête), ni
        # chaînage (`from None`).
        # / REQUIRED: never str(erreur_reseau), never chained.
        raise ErreurMobilizon(
            f"Mobilizon injoignable : {adresse} ({type(erreur_reseau).__name__})"
        ) from None

    if reponse.status_code != 200:
        debut_du_corps = reponse.text[:LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE]
        raise ErreurMobilizon(
            f"Mobilizon a refusé la requête {adresse} "
            f"(HTTP {reponse.status_code}) : {debut_du_corps}"
        )

    try:
        contenu_de_la_reponse = reponse.json()
    except ValueError:
        raise ErreurMobilizon(f"Réponse de Mobilizon illisible : {adresse}") from None

    if not isinstance(contenu_de_la_reponse, dict):
        raise ErreurMobilizon(f"Réponse de Mobilizon inattendue : {adresse}")
    return contenu_de_la_reponse


def _verifier_les_champs(contenu_de_la_reponse, champs_attendus, adresse):
    """
    Vérifie que la réponse contient tous les champs attendus.
    / Checks that the answer holds every expected field.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    Le corps d'une réponse réussie peut contenir un jeton : le message ne cite que les
    noms des clés reçues, jamais leurs valeurs.
    / A successful body may hold a token: the message only lists the keys received.

    :raises ErreurMobilizon: un champ manque
    """
    for nom_du_champ in champs_attendus:
        if nom_du_champ not in contenu_de_la_reponse:
            cles_recues = ", ".join(sorted(contenu_de_la_reponse.keys()))
            raise ErreurMobilizon(
                f"Réponse de Mobilizon sans le champ {nom_du_champ} ({adresse}). "
                f"Clés reçues : {cles_recues}"
            )


def _lire_les_donnees_graphql(contenu_de_la_reponse, adresse):
    """
    Renvoie le champ `data` d'une réponse GraphQL, ou lève si `errors` est présent.
    / Returns the `data` field of a GraphQL answer, or raises if `errors` is present.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    Mobilizon répond HTTP 200 même quand il refuse : le refus est dans `errors`, une
    liste d'objets qui ont chacun un `message`.
    / Mobilizon answers HTTP 200 even when it refuses: the refusal is in `errors`.

    :raises ErreurMobilizon: `errors` présent, ou `data` absent
    """
    erreurs_graphql = contenu_de_la_reponse.get("errors")
    if erreurs_graphql:
        messages_des_erreurs = []
        for erreur_graphql in erreurs_graphql:
            messages_des_erreurs.append(str(erreur_graphql.get("message", "")))
        messages_des_erreurs_a_la_suite = " ; ".join(messages_des_erreurs)
        raise ErreurMobilizon(
            f"Mobilizon a refusé la requête {adresse} : {messages_des_erreurs_a_la_suite}"
        )

    _verifier_les_champs(contenu_de_la_reponse, ["data"], adresse)
    return contenu_de_la_reponse["data"]


def appeler_graphql(url_instance, requete, variables, jeton):
    """
    Envoie une requête GraphQL à l'instance et renvoie son champ `data`.
    / Sends a GraphQL request to the instance and returns its `data` field.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    :param url_instance: l'adresse publique de l'instance
    :param requete: la requête ou la mutation GraphQL, en texte
    :param variables: les variables de la requête (dict)
    :param jeton: le jeton d'accès OAuth, en clair
    :return: le dict `data` de la réponse
    :raises ErreurMobilizon: injoignable, refus HTTP, ou `errors` dans la réponse
    """
    adresse_de_l_api = f"{adresse_pour_le_serveur(url_instance)}/api"
    entetes = {"Authorization": f"Bearer {jeton}"}
    contenu_de_la_reponse = _envoyer_a_mobilizon(
        adresse_de_l_api,
        entetes=entetes,
        corps_json={"query": requete, "variables": variables},
    )
    return _lire_les_donnees_graphql(contenu_de_la_reponse, adresse_de_l_api)


def enregistrer_l_app(url_instance, nom, adresse_de_retour, site):
    """
    Enregistre l'app de Lespass sur l'instance (POST /apps, sans connexion).
    / Registers Lespass' app on the instance (POST /apps, no login needed).

    LOCALISATION : reseaux_sociaux/mobilizon.py

    L'adresse de retour est figée dans l'app : elle doit être envoyée à l'identique à
    l'autorisation et à l'échange du code.
    / The callback is fixed in the app: it must be sent identically later.

    :param url_instance: l'adresse publique de l'instance
    :param nom: le nom de l'app, affiché à la personne qui autorise
    :param adresse_de_retour: l'adresse où Mobilizon renvoie la personne
    :param site: le site public du lieu
    :return: (client_id, client_secret), en clair
    :raises ErreurMobilizon: injoignable, refus ou réponse incomplète
    """
    adresse_des_apps = f"{adresse_pour_le_serveur(url_instance)}/apps"
    contenu_de_la_reponse = _envoyer_a_mobilizon(
        adresse_des_apps,
        parametres={
            "name": nom,
            "redirect_uri": adresse_de_retour,
            "website": site,
            "scope": PORTEES,
        },
    )
    _verifier_les_champs(
        contenu_de_la_reponse, ["client_id", "client_secret"], adresse_des_apps
    )
    return (
        str(contenu_de_la_reponse["client_id"]),
        str(contenu_de_la_reponse["client_secret"]),
    )


def adresse_d_autorisation(url_instance, client_id, adresse_de_retour, uuid_du_lieu):
    """
    L'adresse de la page d'autorisation de l'instance, pour un lieu.
    / The instance's authorization page URL, for a venue.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    C'est le NAVIGATEUR qui ouvre cette adresse : elle garde l'adresse publique de
    l'instance (pas adresse_pour_le_serveur).
    Le `state` est l'uuid du lieu, signé avec SEL_DE_SIGNATURE et horodaté. Il n'est pas
    chiffré : l'uuid d'un lieu n'est pas un secret. La signature empêche de le fabriquer.
    / The BROWSER opens this URL: it keeps the public address. The state is the signed,
    timestamped venue uuid.

    :param url_instance: l'adresse publique de l'instance
    :param client_id: l'identifiant de l'app de Lespass sur l'instance
    :param adresse_de_retour: l'adresse de retour enregistrée avec l'app
    :param uuid_du_lieu: l'uuid du Client du lieu (str)
    :return: l'adresse complète, à ouvrir dans le navigateur
    """
    etat_signe = signing.dumps(uuid_du_lieu, salt=SEL_DE_SIGNATURE)
    parametres_de_l_autorisation = {
        "client_id": client_id,
        "redirect_uri": adresse_de_retour,
        "scope": PORTEES,
        "state": etat_signe,
        "response_type": "code",
    }
    adresse_publique_de_l_instance = url_instance.rstrip("/")
    return (
        f"{adresse_publique_de_l_instance}/oauth/authorize?"
        f"{urlencode(parametres_de_l_autorisation)}"
    )


def lire_le_lieu_depuis_l_etat(state):
    """
    Vérifie la signature et l'âge du `state`, puis renvoie l'uuid du lieu.
    / Checks the state's signature and age, then returns the venue's uuid.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    :param state: le `state` renvoyé par Mobilizon dans l'adresse de retour
    :return: l'uuid du lieu (str)
    :raises signing.BadSignature: state falsifié ou signé pour un autre usage (et
        SignatureExpired, sa sous-classe, si le state a plus de 15 minutes)
    """
    return signing.loads(
        state,
        salt=SEL_DE_SIGNATURE,
        max_age=DUREE_DE_VIE_DE_L_ETAT_EN_SECONDES,
    )


def _lire_les_jetons(contenu_de_la_reponse, adresse):
    """
    Lit les jetons d'une réponse de /oauth/token.
    / Reads the tokens from a /oauth/token answer.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    La réponse a la même forme pour l'échange du code et pour le renouvellement :
    access_token (8 h), refresh_token (3 mois), expires_in (en secondes).
    / Same shape for the code exchange and the renewal.

    :return: {"jeton": str, "jeton_de_renouvellement": str, "expire_le": datetime}
    :raises ErreurMobilizon: un champ manque
    """
    _verifier_les_champs(
        contenu_de_la_reponse,
        ["access_token", "refresh_token", "expires_in"],
        adresse,
    )
    duree_de_validite_en_secondes = int(contenu_de_la_reponse["expires_in"])
    return {
        "jeton": contenu_de_la_reponse["access_token"],
        "jeton_de_renouvellement": contenu_de_la_reponse["refresh_token"],
        "expire_le": timezone.now() + timedelta(seconds=duree_de_validite_en_secondes),
    }


def echanger_le_code(url_instance, client_id, client_secret, code, adresse_de_retour):
    """
    Échange le code d'autorisation contre un jeton d'accès et un jeton de renouvellement.
    / Exchanges the authorization code for an access token and a refresh token.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    POST /oauth/token, grant_type=authorization_code. L'adresse de retour doit être
    celle enregistrée avec l'app.
    / The callback must be the one registered with the app.

    :param url_instance: l'adresse publique de l'instance
    :param client_id: l'identifiant de l'app
    :param client_secret: la clé secrète de l'app, en clair
    :param code: le code reçu dans l'adresse de retour
    :param adresse_de_retour: l'adresse de retour enregistrée avec l'app
    :return: {"jeton": str, "jeton_de_renouvellement": str, "expire_le": datetime}
    :raises ErreurMobilizon: injoignable, refus ou réponse incomplète
    """
    adresse_du_jeton = f"{adresse_pour_le_serveur(url_instance)}/oauth/token"
    parametres = {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": adresse_de_retour,
        "scope": PORTEES,
    }
    contenu_de_la_reponse = _envoyer_a_mobilizon(
        adresse_du_jeton, parametres=parametres
    )
    return _lire_les_jetons(contenu_de_la_reponse, adresse_du_jeton)


def renouveler_le_jeton(
    url_instance, client_id, client_secret, jeton_de_renouvellement
):
    """
    Renouvelle le jeton d'accès avec le jeton de renouvellement.
    / Renews the access token with the refresh token.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    POST /oauth/token, grant_type=refresh_token.
    ATTENTION : le jeton de renouvellement change à chaque usage. L'ancien devient
    invalide (400 invalid_grant). L'appelant doit enregistrer le NOUVEAU, renvoyé ici.
    / WARNING: the refresh token changes at every use; the caller must store the new one.

    :param url_instance: l'adresse publique de l'instance
    :param client_id: l'identifiant de l'app
    :param client_secret: la clé secrète de l'app, en clair
    :param jeton_de_renouvellement: le jeton de renouvellement actuel, en clair
    :return: {"jeton": str, "jeton_de_renouvellement": str, "expire_le": datetime}
    :raises ErreurMobilizon: injoignable, refus ou réponse incomplète
    """
    adresse_du_jeton = f"{adresse_pour_le_serveur(url_instance)}/oauth/token"
    parametres = {
        "grant_type": "refresh_token",
        "refresh_token": jeton_de_renouvellement,
        "client_id": client_id,
        "client_secret": client_secret,
    }
    contenu_de_la_reponse = _envoyer_a_mobilizon(
        adresse_du_jeton, parametres=parametres
    )
    return _lire_les_jetons(contenu_de_la_reponse, adresse_du_jeton)


def lire_les_groupes(url_instance, jeton):
    """
    Les groupes où la personne connectée peut publier un événement.
    / The groups where the logged-in person can publish an event.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    Requête `loggedUser.memberships` (portée read:user:memberships). Chaque adhésion
    donne le groupe (`parent`), le profil membre (`actor`) et le rôle. Seuls les rôles
    de ROLES_QUI_PEUVENT_PUBLIER sont gardés. Le profil membre sert d'organizerActorId.
    / Only roles in ROLES_QUI_PEUVENT_PUBLIER are kept. The member profile is the
    organizerActorId.

    :param url_instance: l'adresse publique de l'instance
    :param jeton: le jeton d'accès, en clair
    :return: une liste de {"id_du_groupe", "nom", "nom_d_utilisateur", "id_du_profil",
        "role"} : le format de ConfigurationReseauxSociaux.mobilizon_groupes
    :raises ErreurMobilizon: injoignable ou refus
    """
    # Mobilizon rend 10 adhésions par défaut. On en demande NOMBRE_MAX_DE_GROUPES_LUS
    # (100) en une seule requête, sans lire de page suivante : au-delà de 100 groupes,
    # les suivants ne sont pas proposés au lieu.
    # / Mobilizon returns 10 memberships by default; we ask for 100 in one request,
    # with no next page: groups past 100 are not offered.
    requete_des_adhesions = (
        "query($limit: Int) { loggedUser { memberships(limit: $limit) { elements "
        "{ role actor { id } parent { id name preferredUsername } } } } }"
    )
    donnees = appeler_graphql(
        url_instance,
        requete_des_adhesions,
        {"limit": NOMBRE_MAX_DE_GROUPES_LUS},
        jeton,
    )

    adhesions = donnees["loggedUser"]["memberships"]["elements"]
    groupes_ou_l_on_peut_publier = []
    for adhesion in adhesions:
        if adhesion["role"] not in ROLES_QUI_PEUVENT_PUBLIER:
            continue
        groupe = adhesion["parent"]
        groupes_ou_l_on_peut_publier.append(
            {
                "id_du_groupe": str(groupe["id"]),
                "nom": groupe["name"],
                "nom_d_utilisateur": groupe["preferredUsername"],
                "id_du_profil": str(adhesion["actor"]["id"]),
                "role": adhesion["role"],
            }
        )
    return groupes_ou_l_on_peut_publier


def creer_un_groupe(url_instance, jeton, nom_d_utilisateur, nom, resume, adresse):
    """
    Crée un groupe sur l'instance, au nom de la personne connectée.
    / Creates a group on the instance, on behalf of the logged-in person.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    Mutation `createGroup` (portée write:group:create). Mobilizon fait du profil de la
    personne connectée l'administrateur du groupe. Un identifiant déjà pris sur
    l'instance répond `errors` : ErreurMobilizon.
    ESSAYÉ sur une instance locale Mobilizon 5.3.0 (2026-11-29) : une app OAuth peut
    appeler createGroup. Elle ne peut pas créer de profil (createPerson est refusé) :
    le profil reste à créer par la personne, sur l'instance.
    / createGroup (scope write:group:create); a taken username answers `errors`.
    An OAuth app can create a group, not a profile.

    :param url_instance: l'adresse publique de l'instance
    :param jeton: le jeton d'accès, en clair
    :param nom_d_utilisateur: l'identifiant du groupe (preferredUsername)
    :param nom: le nom affiché du groupe
    :param resume: la description courte du groupe, ou None (envoyée vide)
    :param adresse: l'adresse du groupe (dict, clés de AddressInput), ou None
    :return: {"id_du_groupe": str, "nom_d_utilisateur": str}
    :raises ErreurMobilizon: injoignable, refus ou `errors` dans la réponse
    """
    mutation_de_creation = (
        "mutation($preferredUsername: String!, $name: String, $summary: String, "
        "$physicalAddress: AddressInput) { createGroup("
        "preferredUsername: $preferredUsername, name: $name, summary: $summary, "
        "physicalAddress: $physicalAddress) { id preferredUsername } }"
    )
    # INDISPENSABLE : `summary: null` fait planter Mobilizon 5.3.0 (HTTP 500,
    # String.trim(nil), essayé le 2026-11-29). Sans résumé, on envoie un texte vide.
    # / REQUIRED: `summary: null` crashes Mobilizon 5.3.0 (HTTP 500): send "" instead.
    variables = {
        "preferredUsername": nom_d_utilisateur,
        "name": nom,
        "summary": resume or "",
        "physicalAddress": adresse,
    }
    donnees = appeler_graphql(url_instance, mutation_de_creation, variables, jeton)
    groupe_cree = donnees["createGroup"]
    return {
        "id_du_groupe": str(groupe_cree["id"]),
        "nom_d_utilisateur": groupe_cree["preferredUsername"],
    }


def envoyer_une_image(url_instance, jeton, chemin_de_l_image, nom):
    """
    Envoie une image à l'instance et renvoie l'uuid du média.
    / Uploads an image to the instance and returns the media uuid.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    L'envoi est un multipart PROPRE À MOBILIZON (pas la norme « graphql multipart
    request ») : une partie `query`, une partie `variables` (JSON) où le champ `file`
    vaut le NOM d'une autre partie (`image1`), et la partie `image1` avec les octets.
    L'uuid renvoyé se met dans `picture: {"media_uuid": <uuid>}` de l'événement.
    / Mobilizon's own multipart: `variables.file` names the part holding the bytes.

    :param url_instance: l'adresse publique de l'instance
    :param jeton: le jeton d'accès, en clair
    :param chemin_de_l_image: le chemin du fichier image sur le disque
    :param nom: le nom du fichier envoyé (par exemple "affiche.jpg")
    :return: l'uuid du média (str)
    :raises ErreurMobilizon: injoignable, refus ou `errors` dans la réponse
    """
    adresse_de_l_api = f"{adresse_pour_le_serveur(url_instance)}/api"
    entetes = {"Authorization": f"Bearer {jeton}"}
    mutation_d_envoi = (
        "mutation($file: Upload!, $name: String!) "
        "{ uploadMedia(file: $file, name: $name) { uuid url } }"
    )
    type_du_fichier, _encodage = mimetypes.guess_type(nom)

    with open(chemin_de_l_image, "rb") as fichier_de_l_image:
        octets_de_l_image = fichier_de_l_image.read()

    contenu_de_la_reponse = _envoyer_a_mobilizon(
        adresse_de_l_api,
        entetes=entetes,
        parametres={
            "query": mutation_d_envoi,
            "variables": json.dumps({"name": nom, "file": "image1"}),
        },
        fichiers={"image1": (nom, octets_de_l_image, type_du_fichier)},
    )
    donnees = _lire_les_donnees_graphql(contenu_de_la_reponse, adresse_de_l_api)
    return str(donnees["uploadMedia"]["uuid"])


def _declarer_les_variables(noms_des_champs):
    """
    Les déclarations et les arguments GraphQL d'une mutation d'événement.
    / The GraphQL declarations and arguments of an event mutation.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    Pour chaque champ, la déclaration est `$title: String!` et l'argument est
    `title: $title`. Seuls les champs reçus sont déclarés et envoyés. Un champ inconnu de
    TYPES_GRAPHQL_DES_CHAMPS_DE_L_EVENEMENT lève une KeyError : c'est une erreur de code.
    / Only the given fields are declared; an unknown field raises KeyError (code bug).

    :param noms_des_champs: les noms GraphQL des champs (par exemple "title")
    :return: (déclarations, arguments), deux textes séparés par des virgules
    """
    declarations = []
    arguments = []
    for nom_du_champ in noms_des_champs:
        type_graphql = TYPES_GRAPHQL_DES_CHAMPS_DE_L_EVENEMENT[nom_du_champ]
        declarations.append(f"${nom_du_champ}: {type_graphql}")
        arguments.append(f"{nom_du_champ}: ${nom_du_champ}")
    return ", ".join(declarations), ", ".join(arguments)


def creer_l_evenement(url_instance, jeton, contenu):
    """
    Crée un événement sur l'instance.
    / Creates an event on the instance.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    `contenu` a déjà les clés GraphQL de createEvent : organizerActorId (le profil
    membre), attributedToId (le groupe), title, description (HTML), beginsOn, etc., et
    metadata avec la clé CLE_DE_LA_METADONNEE.
    / `contenu` already has createEvent's GraphQL keys.

    :param url_instance: l'adresse publique de l'instance
    :param jeton: le jeton d'accès, en clair
    :param contenu: les champs de l'événement (dict, clés GraphQL)
    :return: {"identifiant": str, "url": str}
    :raises ErreurMobilizon: injoignable, refus ou `errors` dans la réponse
    """
    declarations, arguments = _declarer_les_variables(contenu.keys())
    mutation_de_creation = (
        f"mutation({declarations}) {{ createEvent({arguments}) {{ id url }} }}"
    )
    donnees = appeler_graphql(url_instance, mutation_de_creation, contenu, jeton)
    evenement_cree = donnees["createEvent"]
    return {"identifiant": str(evenement_cree["id"]), "url": evenement_cree["url"]}


def modifier_l_evenement(url_instance, jeton, identifiant, contenu):
    """
    Modifie un événement de l'instance.
    / Updates an event on the instance.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    Seuls les champs de `contenu` sont envoyés.
    ATTENTION : un champ absent n'est pas toujours gardé par Mobilizon. Essayé sur
    l'instance locale 5.3.0 : sans `tags`, updateEvent EFFACE les tags ; sans `picture`
    ni `metadata`, l'image et la métadonnée restent. L'appelant envoie donc le contenu
    complet de l'événement à chaque modification.
    / WARNING: a missing field is not always kept (missing `tags` clears the tags).
    The caller sends the full event content at every update.

    :param url_instance: l'adresse publique de l'instance
    :param jeton: le jeton d'accès, en clair
    :param identifiant: l'id Mobilizon de l'événement
    :param contenu: les champs à modifier (dict, clés GraphQL)
    :return: {"identifiant": str, "url": str}
    :raises ErreurMobilizon: injoignable, refus ou `errors` dans la réponse
    """
    variables = dict(contenu)
    variables["eventId"] = identifiant
    declarations, arguments = _declarer_les_variables(variables.keys())
    mutation_de_modification = (
        f"mutation({declarations}) {{ updateEvent({arguments}) {{ id url }} }}"
    )
    donnees = appeler_graphql(url_instance, mutation_de_modification, variables, jeton)
    evenement_modifie = donnees["updateEvent"]
    return {
        "identifiant": str(evenement_modifie["id"]),
        "url": evenement_modifie["url"],
    }


def annuler_l_evenement(url_instance, jeton, identifiant):
    """
    Annule un événement de l'instance : son statut passe à CANCELLED.
    / Cancels an event on the instance: its status becomes CANCELLED.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    L'événement n'est jamais effacé (pas de deleteEvent) : il reste visible, marqué
    annulé.
    / The event is never deleted: it stays visible, marked cancelled.

    :param url_instance: l'adresse publique de l'instance
    :param jeton: le jeton d'accès, en clair
    :param identifiant: l'id Mobilizon de l'événement
    :return: None
    :raises ErreurMobilizon: injoignable, refus ou `errors` dans la réponse
    """
    mutation_d_annulation = (
        "mutation($eventId: ID!) { updateEvent(eventId: $eventId, status: CANCELLED) "
        "{ id } }"
    )
    appeler_graphql(
        url_instance, mutation_d_annulation, {"eventId": identifiant}, jeton
    )


def chercher_la_copie(url_instance, jeton, nom_d_utilisateur_du_groupe, uuid_tibillet):
    """
    Cherche, parmi les événements du groupe, la copie d'un événement de Lespass.
    / Looks among the group's events for the copy of a Lespass event.

    LOCALISATION : reseaux_sociaux/mobilizon.py

    La copie est l'événement dont la métadonnée CLE_DE_LA_METADONNEE vaut l'uuid de
    l'événement de Lespass. Elle permet de reprendre une copie déjà créée (par exemple
    si la réponse de createEvent s'est perdue) au lieu d'en créer une seconde.
    / The copy is the event whose metadata holds the Lespass uuid.

    REQUÊTE ESSAYÉE sur une instance locale Mobilizon 5.3.0 (2026-11-29), avec les
    seules PORTEES (aucune portée en plus) ; elle répond aussi sans jeton pour les
    événements publics :
        query($nom: String!, $page: Int, $limit: Int) {
          group(preferredUsername: $nom) {
            organizedEvents(page: $page, limit: $limit) {
              total elements { id url metadata { key value } }
            }
          }
        }
    `organizedEvents` rend 10 événements par défaut (`limit`), à partir de la page 1 :
    on lit les pages une à une, jusqu'à une page vide ou jusqu'au `total`.
    Un groupe inconnu répond `errors` « Group not found » : ErreurMobilizon.
    / Tried on a local 5.3.0 instance with PORTEES only. Paginated, 10 by default.

    :param url_instance: l'adresse publique de l'instance
    :param jeton: le jeton d'accès, en clair
    :param nom_d_utilisateur_du_groupe: le preferredUsername du groupe
    :param uuid_tibillet: l'uuid de l'événement de Lespass (str)
    :return: {"identifiant": str, "url": str}, ou None si aucune copie n'existe
    :raises ErreurMobilizon: injoignable, refus ou `errors` dans la réponse
    """
    requete_des_evenements_du_groupe = (
        "query($nom: String!, $page: Int, $limit: Int) { group(preferredUsername: $nom) "
        "{ organizedEvents(page: $page, limit: $limit) "
        "{ total elements { id url metadata { key value } } } } }"
    )
    uuid_cherche = str(uuid_tibillet)
    numero_de_la_page = 1
    nombre_d_evenements_lus = 0

    while True:
        donnees = appeler_graphql(
            url_instance,
            requete_des_evenements_du_groupe,
            {
                "nom": nom_d_utilisateur_du_groupe,
                "page": numero_de_la_page,
                "limit": NOMBRE_D_EVENEMENTS_PAR_PAGE,
            },
            jeton,
        )
        evenements_du_groupe = donnees["group"]["organizedEvents"]
        evenements_de_la_page = evenements_du_groupe["elements"]

        for evenement in evenements_de_la_page:
            for metadonnee in evenement["metadata"]:
                c_est_la_copie = (
                    metadonnee["key"] == CLE_DE_LA_METADONNEE
                    and metadonnee["value"] == uuid_cherche
                )
                if c_est_la_copie:
                    return {
                        "identifiant": str(evenement["id"]),
                        "url": evenement["url"],
                    }

        nombre_d_evenements_lus += len(evenements_de_la_page)
        la_page_est_vide = len(evenements_de_la_page) == 0
        tout_est_lu = nombre_d_evenements_lus >= evenements_du_groupe["total"]
        if la_page_est_vide or tout_est_lu:
            return None
        numero_de_la_page += 1
