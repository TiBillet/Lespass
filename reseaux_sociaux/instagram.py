"""
Client de l'API d'Instagram : connexion OAuth et renouvellement du jeton.
/ Instagram API client: OAuth connection and token renewal.

LOCALISATION : reseaux_sociaux/instagram.py

C'est l'« Instagram API with Instagram Login » : elle publie sur un compte Instagram
professionnel (Business ou Creator), sans Page Facebook. Voir SPEC §5.
/ The "Instagram API with Instagram Login": a professional account, no Facebook Page.

Ce module ne connaît NI les événements NI les lieux. Il sait :
- construire l'adresse d'autorisation, avec un `state` signé qui porte l'uuid du lieu ;
- relire ce `state` (signature et durée de vie de 15 minutes) ;
- échanger le code reçu contre un jeton long (60 jours) et lire le compte ;
- renouveler un jeton long.
/ This module knows NOTHING about events or venues.

L'ID et le secret de l'app Instagram sont communs à tous les lieux. Ils viennent des
variables d'environnement INSTAGRAM_APP_ID et INSTAGRAM_APP_SECRET (TiBillet/settings.py).
/ The app id and secret are shared by all venues, read from the environment.

RÈGLE : chez Instagram, le jeton, le secret de l'app et le code voyagent dans les
paramètres de l'adresse ou dans le corps du formulaire. Un message d'erreur ne cite
donc JAMAIS l'adresse avec ses paramètres, ni les paramètres eux-mêmes : seulement
l'hôte et le chemin, le code HTTP et le corps de la réponse. Une erreur de `requests`
(son message contient l'adresse complète) est remplacée par une ErreurInstagram, sans
chaînage (`from None`) : Sentry ne voit pas l'erreur d'origine.
/ RULE: token, secret and code travel in the query string or form body. An error
message NEVER contains them; a requests error is replaced, unchained.

APPELÉ PAR :
- Administration/admin/reseaux_sociaux.py (adresse_d_autorisation, bouton « Connecter Instagram »)
- reseaux_sociaux/views.py (lire_le_lieu_depuis_l_etat, echanger_le_code)
- reseaux_sociaux/tasks.py (renouveler_le_jeton)
"""

from urllib.parse import urlencode

import requests
from django.conf import settings
from django.core import signing

from Customers.models import Client

# Version de l'API Graph d'Instagram. C'est la version utilisée par Postiz sur sa
# branche main au 2026-11-27 (facebook.provider.ts:27). À reconfirmer dans la doc
# Meta avant la mise en production.
# / Instagram Graph API version, as used by Postiz on 2026-11-27. To be reconfirmed
# in Meta's documentation before going live.
GRAPH_API_VERSION = "v25.0"

# Les deux permissions demandées au lieu. Meta valide toutes celles du cas
# d'utilisation : elles doivent toutes être activées dans la console Meta.
# / The two permissions asked from the venue.
PERMISSIONS = "instagram_business_basic,instagram_business_content_publish"

# Le sel de la signature du `state` : une signature faite pour un autre usage de
# django.core.signing n'est pas acceptée ici.
# / The state signature's salt: a signature made for another use is refused here.
SEL_DE_SIGNATURE = "reseaux_sociaux.instagram"

# Le `state` expire 15 minutes après sa signature.
# / The state expires 15 minutes after being signed.
DUREE_DE_VIE_DE_L_ETAT_EN_SECONDES = 900

# Au-delà, on considère Instagram injoignable.
# / Past this, Instagram is considered unreachable.
DELAI_MAX_DE_REPONSE_EN_SECONDES = 15

# Longueur maximale du corps de réponse recopié dans un message d'erreur.
# / Max length of the response body copied into an error message.
LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE = 300

ADRESSE_D_AUTORISATION = "https://www.instagram.com/oauth/authorize"
ADRESSE_DU_JETON_COURT = "https://api.instagram.com/oauth/access_token"
ADRESSE_DU_JETON_LONG = "https://graph.instagram.com/access_token"
ADRESSE_DU_RENOUVELLEMENT = "https://graph.instagram.com/refresh_access_token"
ADRESSE_DU_COMPTE = f"https://graph.instagram.com/{GRAPH_API_VERSION}/me"


class ErreurInstagram(Exception):
    """
    Instagram est injoignable, a refusé la requête, ou a répondu sans le champ attendu.
    Le message ne contient jamais de jeton, de secret ni de code.
    / Instagram is unreachable, refused the request, or answered without the expected
    field. The message never contains a token, a secret or a code.
    """


def _appeler_instagram(verbe, adresse, champs_attendus, parametres):
    """
    Envoie une requête à Instagram et renvoie le contenu JSON de la réponse.
    / Sends a request to Instagram and returns the answer's JSON content.

    LOCALISATION : reseaux_sociaux/instagram.py

    `parametres` part dans le corps du formulaire pour un POST, dans l'adresse pour
    un GET. `adresse` n'a jamais de paramètres : c'est elle, seule, que citent les
    messages d'erreur.
    / `parametres` goes in the form body (POST) or the query string (GET). `adresse`
    never has parameters: it is the only URL quoted in error messages.

    :param verbe: "POST" ou "GET"
    :param adresse: l'adresse SANS paramètres (hôte et chemin)
    :param champs_attendus: les champs qui doivent être dans la réponse
    :param parametres: le dict des paramètres (il peut contenir jeton, secret, code)
    :return: le dict de la réponse
    :raises ErreurInstagram: injoignable, refus, réponse illisible ou incomplète
    """
    try:
        if verbe == "POST":
            reponse = requests.post(
                adresse, data=parametres, timeout=DELAI_MAX_DE_REPONSE_EN_SECONDES
            )
        else:
            reponse = requests.get(
                adresse, params=parametres, timeout=DELAI_MAX_DE_REPONSE_EN_SECONDES
            )
    except requests.RequestException as erreur_reseau:
        # INDISPENSABLE : ni str(erreur_reseau) (il contient l'adresse et ses
        # paramètres, donc le jeton), ni chaînage (`from None`).
        # / REQUIRED: never str(erreur_reseau) (it holds the token), never chained.
        raise ErreurInstagram(
            f"Instagram injoignable : {adresse} ({type(erreur_reseau).__name__})"
        ) from None

    la_reponse_est_un_succes = 200 <= reponse.status_code < 300
    if not la_reponse_est_un_succes:
        debut_du_corps = reponse.text[:LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE]
        raise ErreurInstagram(
            f"Instagram a refusé la requête {adresse} "
            f"(HTTP {reponse.status_code}) : {debut_du_corps}"
        )

    try:
        contenu_de_la_reponse = reponse.json()
    except ValueError:
        raise ErreurInstagram(f"Réponse d'Instagram illisible : {adresse}") from None

    _verifier_les_champs(contenu_de_la_reponse, champs_attendus, adresse)
    return contenu_de_la_reponse


def _verifier_les_champs(contenu_de_la_reponse, champs_attendus, adresse):
    """
    Vérifie que la réponse est un dict qui contient tous les champs attendus.
    / Checks that the answer is a dict holding every expected field.

    Le corps d'une réponse réussie peut contenir un jeton : le message ne cite que
    les noms des clés reçues, jamais leurs valeurs.
    / A successful body may hold a token: the message only lists the keys received.

    :raises ErreurInstagram: réponse qui n'est pas un dict, ou champ manquant
    """
    if not isinstance(contenu_de_la_reponse, dict):
        raise ErreurInstagram(f"Réponse d'Instagram inattendue : {adresse}")
    for nom_du_champ in champs_attendus:
        if nom_du_champ not in contenu_de_la_reponse:
            cles_recues = ", ".join(sorted(contenu_de_la_reponse.keys()))
            raise ErreurInstagram(
                f"Réponse d'Instagram sans le champ {nom_du_champ} ({adresse}). "
                f"Clés reçues : {cles_recues}"
            )


def adresse_de_retour():
    """
    L'adresse où Instagram renvoie la personne après l'autorisation.
    / The URL Instagram sends the person back to after authorization.

    Une seule adresse pour tous les lieux, servie par le schéma public
    (TiBillet/urls_public.py). Elle doit être déclarée À L'IDENTIQUE dans la console
    Meta, et envoyée à l'identique à l'autorisation et à l'échange du code.
    / One URL for all venues, served by the public schema; declared identically in
    the Meta console, and sent identically at authorization and code exchange.

    :return: "https://<domaine du Client public>/reseaux-sociaux/instagram/retour/"
    """
    domaine_public = Client.objects.get(schema_name="public").get_primary_domain()
    return f"https://{domaine_public.domain}/reseaux-sociaux/instagram/retour/"


def adresse_d_autorisation(uuid_du_lieu):
    """
    L'adresse de la page d'autorisation d'Instagram, pour un lieu.
    / The Instagram authorization page URL, for a venue.

    Le `state` est l'uuid du lieu, signé avec le sel SEL_DE_SIGNATURE et horodaté.
    Il n'est pas chiffré : l'uuid d'un lieu n'est pas un secret. La signature empêche
    de le fabriquer ou de le modifier.
    / The state is the signed, timestamped venue uuid. Not encrypted (not a secret);
    the signature prevents forging it.

    :param uuid_du_lieu: l'uuid du Client du lieu (str)
    :return: l'adresse complète, à ouvrir dans le navigateur
    """
    etat_signe = signing.dumps(uuid_du_lieu, salt=SEL_DE_SIGNATURE)
    parametres_de_l_autorisation = {
        "enable_fb_login": "0",
        "client_id": settings.INSTAGRAM_APP_ID,
        "redirect_uri": adresse_de_retour(),
        "response_type": "code",
        "scope": PERMISSIONS,
        "state": etat_signe,
    }
    return f"{ADRESSE_D_AUTORISATION}?{urlencode(parametres_de_l_autorisation)}"


def lire_le_lieu_depuis_l_etat(state):
    """
    Vérifie la signature et l'âge du `state`, puis renvoie l'uuid du lieu.
    / Checks the state's signature and age, then returns the venue's uuid.

    :param state: le `state` renvoyé par Instagram dans l'adresse de retour
    :return: l'uuid du lieu (str)
    :raises signing.BadSignature: state falsifié (et SignatureExpired, sa sous-classe,
        si le state a plus de 15 minutes)
    """
    return signing.loads(
        state,
        salt=SEL_DE_SIGNATURE,
        max_age=DUREE_DE_VIE_DE_L_ETAT_EN_SECONDES,
    )


def echanger_le_code(code):
    """
    Échange le code reçu contre un jeton long, puis lit le compte Instagram.
    / Exchanges the received code for a long-lived token, then reads the account.

    LOCALISATION : reseaux_sociaux/instagram.py

    FLUX :
    1. POST api.instagram.com/oauth/access_token : le code contre un jeton court (1 h).
       L'adresse de retour doit être celle envoyée à l'autorisation.
    2. GET graph.instagram.com/access_token (ig_exchange_token) : le jeton court
       contre un jeton long (60 jours).
    3. GET graph.instagram.com/{version}/me : l'identifiant et le nom du compte.

    :param code: le code d'autorisation reçu dans l'adresse de retour
    :return: {"jeton": str, "identifiant_utilisateur": str, "nom_du_compte": str}
    :raises ErreurInstagram: injoignable, refus ou réponse incomplète
    """
    # --- 1. Le jeton court / The short-lived token ---
    # Les champs sont vérifiés plus bas : la réponse a deux formes possibles.
    # / Fields are checked below: the answer has two possible shapes.
    reponse_du_jeton_court = _appeler_instagram(
        "POST",
        ADRESSE_DU_JETON_COURT,
        champs_attendus=[],
        parametres={
            "client_id": settings.INSTAGRAM_APP_ID,
            "client_secret": settings.INSTAGRAM_APP_SECRET,
            "grant_type": "authorization_code",
            "redirect_uri": adresse_de_retour(),
            "code": code,
        },
    )
    # Instagram renvoie le jeton court à plat ({"access_token", "user_id"}), ou,
    # selon la doc de Meta, dans une liste : {"data": [{"access_token", "user_id",
    # "permissions"}]}. Les deux formes sont acceptées.
    # / The short-lived token comes flat, or inside a `data` list: both are accepted.
    liste_data = reponse_du_jeton_court.get("data")
    if isinstance(liste_data, list) and liste_data:
        reponse_du_jeton_court = liste_data[0]
    _verifier_les_champs(
        reponse_du_jeton_court, ["access_token"], ADRESSE_DU_JETON_COURT
    )
    jeton_court = reponse_du_jeton_court["access_token"]

    # --- 2. Le jeton long / The long-lived token ---
    reponse_du_jeton_long = _appeler_instagram(
        "GET",
        ADRESSE_DU_JETON_LONG,
        champs_attendus=["access_token"],
        parametres={
            "grant_type": "ig_exchange_token",
            "client_secret": settings.INSTAGRAM_APP_SECRET,
            "access_token": jeton_court,
        },
    )
    jeton_long = reponse_du_jeton_long["access_token"]

    # --- 3. Le compte / The account ---
    # `user_id` est l'identifiant du compte professionnel : c'est lui qui sert à
    # publier (/{user_id}/media). `id` est un autre identifiant, propre à l'app.
    # / user_id is the professional account id used to publish; id is app-scoped.
    reponse_du_compte = _appeler_instagram(
        "GET",
        ADRESSE_DU_COMPTE,
        champs_attendus=["user_id", "username"],
        parametres={
            "fields": "user_id,username",
            "access_token": jeton_long,
        },
    )

    return {
        "jeton": jeton_long,
        "identifiant_utilisateur": str(reponse_du_compte["user_id"]),
        "nom_du_compte": reponse_du_compte["username"],
    }


def renouveler_le_jeton(jeton):
    """
    Renouvelle un jeton long : Instagram renvoie un nouveau jeton de 60 jours.
    / Renews a long-lived token: Instagram returns a new 60-day token.

    Le jeton doit avoir plus de 24 h et être encore valide (SPEC §5).
    / The token must be older than 24 h and still valid.

    :param jeton: le jeton long actuel, en clair
    :return: le nouveau jeton, en clair
    :raises ErreurInstagram: injoignable, refus ou réponse incomplète
    """
    reponse_du_renouvellement = _appeler_instagram(
        "GET",
        ADRESSE_DU_RENOUVELLEMENT,
        champs_attendus=["access_token"],
        parametres={
            "grant_type": "ig_refresh_token",
            "access_token": jeton,
        },
    )
    return reponse_du_renouvellement["access_token"]
