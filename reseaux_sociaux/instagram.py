"""
Client de l'API d'Instagram : connexion OAuth, renouvellement du jeton, publication.
/ Instagram API client: OAuth connection, token renewal, publishing.

LOCALISATION : reseaux_sociaux/instagram.py

C'est l'« Instagram API with Instagram Login » : elle publie sur un compte Instagram
professionnel (Business ou Creator), sans Page Facebook. Voir SPEC §5.
/ The "Instagram API with Instagram Login": a professional account, no Facebook Page.

Ce module ne connaît NI les événements NI les lieux. Il sait :
- construire l'adresse d'autorisation, avec un `state` signé qui porte l'uuid du lieu ;
- relire ce `state` (signature et durée de vie de 15 minutes) ;
- échanger le code reçu contre un jeton long (60 jours) et lire le compte ;
- renouveler un jeton long ;
- publier un post, un carrousel ou une story, à partir d'adresses d'images.
/ This module knows NOTHING about events or venues.

Chaque lieu a sa propre app Instagram. Son ID et sa clé secrète sont rangés dans la
ConfigurationReseauxSociaux du lieu, et passés en paramètre aux fonctions de ce module.
/ Each venue has its own Instagram app; its id and secret are passed as parameters.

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
- reseaux_sociaux/publication.py (publier_sur_instagram)
"""

import time
from urllib.parse import urlencode

import requests
from django.core import signing
from django.db import connection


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
ADRESSE_DE_L_API_GRAPH = f"https://graph.instagram.com/{GRAPH_API_VERSION}"

# L'attente d'un conteneur : 5 essais, 10 secondes entre deux essais. Au-delà,
# c'est un échec (SPEC §7.7).
# / Waiting for a container: 5 tries, 10 seconds apart. Past that, it fails.
NOMBRE_D_ESSAIS_D_ATTENTE_DU_CONTENEUR = 5
SECONDES_ENTRE_DEUX_ESSAIS = 10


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

    L'adresse est sur le domaine PRINCIPAL du lieu courant (Domain.is_primary), et la
    route est dans TiBillet/urls_tenants.py. Le lieu la déclare À L'IDENTIQUE dans la
    console Meta de son app. Elle est envoyée à l'identique à l'autorisation et à
    l'échange du code : les deux appels se font dans le schéma du lieu.
    Si le domaine principal du lieu change, l'adresse est à redéclarer chez Meta.
    / On the current venue's PRIMARY domain; declared identically in the venue app's
    Meta console. Must be re-declared if the primary domain changes.

    :return: "https://<domaine principal du lieu>/reseaux-sociaux/instagram/retour/"
    """
    domaine_principal_du_lieu = connection.tenant.get_primary_domain()
    return f"https://{domaine_principal_du_lieu.domain}/reseaux-sociaux/instagram/retour/"


def adresse_d_autorisation(uuid_du_lieu, id_de_l_app):
    """
    L'adresse de la page d'autorisation d'Instagram, pour un lieu.
    / The Instagram authorization page URL, for a venue.

    Le `state` est l'uuid du lieu, signé avec le sel SEL_DE_SIGNATURE et horodaté.
    Il n'est pas chiffré : l'uuid d'un lieu n'est pas un secret. La signature empêche
    de le fabriquer ou de le modifier.
    / The state is the signed, timestamped venue uuid. Not encrypted (not a secret);
    the signature prevents forging it.

    :param uuid_du_lieu: l'uuid du Client du lieu (str)
    :param id_de_l_app: l'ID de l'app Instagram du lieu (str)
    :return: l'adresse complète, à ouvrir dans le navigateur
    """
    etat_signe = signing.dumps(uuid_du_lieu, salt=SEL_DE_SIGNATURE)
    parametres_de_l_autorisation = {
        "enable_fb_login": "0",
        "client_id": id_de_l_app,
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


def echanger_le_code(code, id_de_l_app, cle_secrete_de_l_app):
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
    :param id_de_l_app: l'ID de l'app Instagram du lieu (str)
    :param cle_secrete_de_l_app: la clé secrète de l'app Instagram du lieu, en clair (str)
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
            "client_id": id_de_l_app,
            "client_secret": cle_secrete_de_l_app,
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
            "client_secret": cle_secrete_de_l_app,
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


def _attendre_que_le_conteneur_soit_pret(identifiant_du_conteneur, jeton):
    """
    Attend qu'Instagram ait fini de préparer un conteneur (`status_code` FINISHED).
    / Waits until Instagram has finished preparing a container (FINISHED).

    LOCALISATION : reseaux_sociaux/instagram.py

    Instagram va chercher l'image par son adresse, puis la traite : le conteneur
    passe par IN_PROGRESS avant FINISHED. On le relit jusqu'à 5 fois, avec
    10 secondes d'attente entre deux lectures (pas après la dernière).
    / Instagram fetches then processes the image. Up to 5 reads, 10 s apart.

    :param identifiant_du_conteneur: l'identifiant renvoyé par POST /{id}/media
    :param jeton: le jeton long, en clair
    :return: None quand le conteneur est FINISHED
    :raises ErreurInstagram: ERROR, EXPIRED, ou toujours pas prêt après 5 essais
    """
    adresse_du_conteneur = f"{ADRESSE_DE_L_API_GRAPH}/{identifiant_du_conteneur}"

    for numero_de_l_essai in range(1, NOMBRE_D_ESSAIS_D_ATTENTE_DU_CONTENEUR + 1):
        reponse_du_conteneur = _appeler_instagram(
            "GET",
            adresse_du_conteneur,
            champs_attendus=["status_code"],
            parametres={"fields": "status_code", "access_token": jeton},
        )
        statut_du_conteneur = reponse_du_conteneur["status_code"]

        if statut_du_conteneur == "FINISHED":
            return
        if statut_du_conteneur in ("ERROR", "EXPIRED"):
            raise ErreurInstagram(
                f"Instagram n'a pas pu préparer l'image ({statut_du_conteneur}) : "
                f"{adresse_du_conteneur}"
            )

        c_etait_le_dernier_essai = (
            numero_de_l_essai == NOMBRE_D_ESSAIS_D_ATTENTE_DU_CONTENEUR
        )
        if not c_etait_le_dernier_essai:
            time.sleep(SECONDES_ENTRE_DEUX_ESSAIS)

    raise ErreurInstagram(
        f"Instagram n'a pas fini de préparer l'image après "
        f"{NOMBRE_D_ESSAIS_D_ATTENTE_DU_CONTENEUR} essais ({statut_du_conteneur}) : "
        f"{adresse_du_conteneur}"
    )


def publier_sur_instagram(
    identifiant_utilisateur: str,
    jeton: str,
    format: str,
    texte: str,
    urls_des_images: list[str],
) -> dict:
    """
    Publie un post (une image), un carrousel (2 à 10 images) ou une story.
    / Publishes a post (one image), a carousel (2 to 10 images) or a story.

    LOCALISATION : reseaux_sociaux/instagram.py

    Instagram publie en deux temps (SPEC §5) : on crée un conteneur, on attend
    qu'il soit prêt, puis on le publie.
    / Two steps: create a container, wait until it is ready, publish it.

    FLUX :
    1. Le conteneur à publier :
       - story : POST /{id}/media (image_url, media_type=STORIES), sans légende :
         l'API ne permet aucun texte sur une story ;
       - post d'une image : POST /{id}/media (image_url, caption) ;
       - post de 2 à 10 images : un conteneur par image (is_carousel_item=true),
         chacun attendu jusqu'à FINISHED, puis POST /{id}/media (media_type=CAROUSEL,
         children=les identifiants séparés par des virgules, caption).
    2. Attendre que le conteneur à publier soit FINISHED.
    3. POST /{id}/media_publish (creation_id) : le média est publié.
    4. GET /{media}?fields=permalink : le lien du média.

    Les images doivent être des JPEG, à des adresses HTTPS publiques : Instagram
    va les chercher lui-même (voir reseaux_sociaux/images.py).
    / Images must be JPEGs at public HTTPS URLs: Instagram fetches them.

    :param identifiant_utilisateur: l'identifiant du compte professionnel (user_id)
    :param jeton: le jeton long, en clair
    :param format: "post" ou "story" (Publication.FORMAT_POST / FORMAT_STORY)
    :param texte: la légende du post ; ignorée pour une story
    :param urls_des_images: les adresses des JPEG ; une seule est lue pour une story
    :return: {"identifiant": str, "url": str} ; "url" est vide si Instagram ne
        donne pas de permalink (c'est le cas des stories)
    :raises ErreurInstagram: injoignable, refus, conteneur en erreur ou jamais prêt
    """
    adresse_des_medias = f"{ADRESSE_DE_L_API_GRAPH}/{identifiant_utilisateur}/media"
    adresse_de_publication = (
        f"{ADRESSE_DE_L_API_GRAPH}/{identifiant_utilisateur}/media_publish"
    )

    # --- 1. Le conteneur à publier / The container to publish ---
    if format == "story":
        reponse_du_conteneur = _appeler_instagram(
            "POST",
            adresse_des_medias,
            champs_attendus=["id"],
            parametres={
                "image_url": urls_des_images[0],
                "media_type": "STORIES",
                "access_token": jeton,
            },
        )
    elif len(urls_des_images) == 1:
        reponse_du_conteneur = _appeler_instagram(
            "POST",
            adresse_des_medias,
            champs_attendus=["id"],
            parametres={
                "image_url": urls_des_images[0],
                "caption": texte,
                "access_token": jeton,
            },
        )
    else:
        identifiants_des_enfants = []
        for url_de_l_image in urls_des_images:
            reponse_de_l_enfant = _appeler_instagram(
                "POST",
                adresse_des_medias,
                champs_attendus=["id"],
                parametres={
                    "image_url": url_de_l_image,
                    "is_carousel_item": "true",
                    "access_token": jeton,
                },
            )
            identifiant_de_l_enfant = str(reponse_de_l_enfant["id"])
            _attendre_que_le_conteneur_soit_pret(identifiant_de_l_enfant, jeton)
            identifiants_des_enfants.append(identifiant_de_l_enfant)

        reponse_du_conteneur = _appeler_instagram(
            "POST",
            adresse_des_medias,
            champs_attendus=["id"],
            parametres={
                "media_type": "CAROUSEL",
                "children": ",".join(identifiants_des_enfants),
                "caption": texte,
                "access_token": jeton,
            },
        )
    identifiant_du_conteneur = str(reponse_du_conteneur["id"])

    # --- 2. Attendre le conteneur / Wait for the container ---
    _attendre_que_le_conteneur_soit_pret(identifiant_du_conteneur, jeton)

    # --- 3. Publier / Publish ---
    reponse_de_la_publication = _appeler_instagram(
        "POST",
        adresse_de_publication,
        champs_attendus=["id"],
        parametres={"creation_id": identifiant_du_conteneur, "access_token": jeton},
    )
    identifiant_du_media = str(reponse_de_la_publication["id"])

    # --- 4. Le lien du média / The media link ---
    # INDISPENSABLE : le média est déjà publié. Une erreur ici ne doit pas faire
    # passer l'annonce en échec, sinon la reprogrammation la publierait une
    # seconde fois. Sans lien, "url" reste vide.
    # / REQUIRED: the media is already published. An error here must not fail the
    # announcement, or rescheduling would publish it twice. No link: empty "url".
    try:
        reponse_du_media = _appeler_instagram(
            "GET",
            f"{ADRESSE_DE_L_API_GRAPH}/{identifiant_du_media}",
            champs_attendus=[],
            parametres={"fields": "permalink", "access_token": jeton},
        )
        # `or ""` : un permalink null donne une chaîne vide, jamais None
        # (Publication.url ne s'enregistre pas à None).
        # / A null permalink gives "", never None.
        lien_du_media = reponse_du_media.get("permalink") or ""
    except ErreurInstagram:
        lien_du_media = ""

    return {"identifiant": identifiant_du_media, "url": lien_du_media}
