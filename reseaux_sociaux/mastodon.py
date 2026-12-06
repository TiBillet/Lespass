"""
Client de l'API de Mastodon.
/ Mastodon API client.

LOCALISATION : reseaux_sociaux/mastodon.py

Ce module ne connaît NI les événements NI TiBillet. Il sait deux choses :
- vérifier un jeton et lire la limite de caractères de l'instance ;
- publier un statut public avec ses images.
/ This module knows NOTHING about events or TiBillet. It checks a token and
publishes a public status with its images.

Le lieu crée une application dans son instance (Préférences → Développement →
Nouvelle application), avec les portées `read:accounts`, `write:statuses` et
`write:media`. Il colle le jeton dans l'admin. Il n'y a pas d'OAuth.
/ The venue creates an app in its instance and pastes the token. No OAuth.

RÈGLE : le jeton n'apparaît JAMAIS dans un message d'erreur ni dans un log.
Les messages d'erreur citent le code HTTP et le corps de la réponse, jamais les
en-têtes de la requête (c'est là que voyage le jeton).
/ RULE: the token NEVER appears in an error message or a log.

APPELÉ PAR :
- Administration/admin/reseaux_sociaux.py (verifier_le_jeton, à l'enregistrement du jeton
  et au clic sur « Tester la connexion »)
"""

from urllib.parse import urlparse

import requests

# Au-delà, on considère l'instance Mastodon injoignable.
# / Past this, the Mastodon instance is considered unreachable.
DELAI_MAX_DE_REPONSE_EN_SECONDES = 15

# Mastodon accepte 4 images au plus dans un statut.
# / Mastodon accepts at most 4 images in a status.
NOMBRE_MAXIMUM_D_IMAGES = 4

# La limite de la plupart des instances, si l'instance n'annonce pas la sienne.
# / Most instances' limit, used when the instance does not announce its own.
LIMITE_DE_CARACTERES_PAR_DEFAUT = 500

# Longueur maximale du corps de réponse recopié dans un message d'erreur.
# / Max length of the response body copied into an error message.
LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE = 300


class ErreurMastodon(Exception):
    """
    Mastodon est injoignable, a refusé la requête, ou a répondu sans le champ attendu.
    / Mastodon is unreachable, refused the request, or answered without the expected field.
    """


def _la_reponse_est_un_succes(reponse):
    """
    Vrai si le code HTTP est un 2xx. / True if the HTTP status is a 2xx.
    """
    return 200 <= reponse.status_code < 300


def _message_de_refus(adresse_appelee, reponse):
    """
    Le message d'une réponse refusée : l'adresse, le code HTTP et le début du corps.
    / The message of a refused answer: the URL, the status code and the start of the body.
    """
    debut_du_corps = reponse.text[:LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE]
    return (
        f"Mastodon a refusé la requête {adresse_appelee} "
        f"(HTTP {reponse.status_code}) : {debut_du_corps}"
    )


def _droits_de_publication_manquants(url_nettoyee, entetes):
    """
    Vérifie que le jeton peut publier un statut et envoyer une image. NE PUBLIE RIEN.
    / Checks that the token can post a status and upload an image. POSTS NOTHING.

    LOCALISATION : reseaux_sociaux/mastodon.py

    MÉTHODE : on envoie un POST VIDE à chaque adresse d'écriture.
    Mastodon (comme Pleroma et Akkoma) contrôle la portée du jeton AVANT de lire le
    contenu de la requête :
    - portée absente (ou compte bloqué, non confirmé) : refus HTTP 401 ou 403 ;
    - portée présente : le contenu vide est refusé, HTTP 422 (ou 400). Rien n'est créé.
    Tout autre code (429 trop de requêtes, 5xx instance en panne) ne dit rien des droits :
    c'est une erreur, pas un droit manquant.
    / An EMPTY POST to each write endpoint. The scope is checked BEFORE the body:
    401/403 = right missing, 422/400 = right present, nothing created. Any other code
    says nothing about the rights: it is an error.

    :param url_nettoyee: l'adresse de l'instance, sans slash final
    :param entetes: les en-têtes avec le jeton
    :return: la liste des droits manquants, chacun décrit en une phrase (vide si tout va bien)
    :raises ErreurMastodon: instance injoignable, ou réponse qui ne dit rien des droits
    """
    CODES_HTTP_DROIT_PRESENT = (400, 422)
    CODES_HTTP_DROIT_ABSENT = (401, 403)

    # Chaque droit : l'adresse d'écriture et la phrase affichée s'il manque.
    # / Each right: the write endpoint and the sentence shown when it is missing.
    droits_a_verifier = [
        (
            f"{url_nettoyee}/api/v1/statuses",
            "publier un statut (portée write:statuses)",
        ),
        (
            f"{url_nettoyee}/api/v2/media",
            "envoyer une image (portée write:media)",
        ),
    ]

    droits_manquants = []
    for adresse_d_ecriture, description_du_droit in droits_a_verifier:
        try:
            reponse = requests.post(
                adresse_d_ecriture,
                headers=entetes,
                timeout=DELAI_MAX_DE_REPONSE_EN_SECONDES,
            )
        except requests.exceptions.RequestException as erreur_reseau:
            raise ErreurMastodon(f"Instance Mastodon injoignable : {erreur_reseau}")

        if reponse.status_code in CODES_HTTP_DROIT_PRESENT:
            continue

        if reponse.status_code in CODES_HTTP_DROIT_ABSENT:
            # Le corps de la réponse dit pourquoi : portée absente, ou compte bloqué.
            # / The response body says why: missing scope, or blocked account.
            debut_du_corps = reponse.text[:LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE]
            droits_manquants.append(
                f"{description_du_droit} (HTTP {reponse.status_code} : {debut_du_corps})"
            )
            continue

        raise ErreurMastodon(_message_de_refus(adresse_d_ecriture, reponse))

    return droits_manquants


def verifier_le_jeton(url_instance, jeton):
    """
    Vérifie le jeton et ses droits de publication, puis lit le nom du compte et la
    limite de caractères. NE PUBLIE RIEN sur l'instance.
    / Checks the token and its posting rights, then reads the account name and the
    character limit. POSTS NOTHING on the instance.

    LOCALISATION : reseaux_sociaux/mastodon.py

    FLUX :
    1. GET /api/v1/accounts/verify_credentials : le jeton est-il valide ? Pour quel compte ?
    2. POST vides sur /api/v1/statuses et /api/v2/media : le jeton peut-il publier
       un statut et envoyer une image ? (voir _droits_de_publication_manquants)
    3. GET /api/v2/instance : quelle est la limite de caractères d'un statut ?
       Elle est dans `configuration.statuses.max_characters`. Si elle manque, ou si
       l'instance répond 404 à cette adresse : 500.

    :param url_instance: l'adresse de l'instance (ex : https://pouet.example)
    :param jeton: le jeton en clair
    :return: {"nom_du_compte": "@nom@hote", "limite_de_caracteres": int}
    :raises ErreurMastodon: instance injoignable, jeton refusé, droit de publication
        manquant ou réponse incomplète
    """
    # URLField accepte un slash final : sans ce nettoyage, on produirait //api/...
    # / URLField allows a trailing slash: without this we would emit //api/...
    url_nettoyee = url_instance.rstrip("/")
    entetes = {"Authorization": f"Bearer {jeton}"}

    # --- 1. Le jeton et le compte / The token and the account ---
    adresse_du_compte = f"{url_nettoyee}/api/v1/accounts/verify_credentials"
    try:
        reponse_du_compte = requests.get(
            adresse_du_compte,
            headers=entetes,
            timeout=DELAI_MAX_DE_REPONSE_EN_SECONDES,
        )
    except requests.exceptions.RequestException as erreur_reseau:
        raise ErreurMastodon(f"Instance Mastodon injoignable : {erreur_reseau}")

    if not _la_reponse_est_un_succes(reponse_du_compte):
        raise ErreurMastodon(_message_de_refus(adresse_du_compte, reponse_du_compte))

    try:
        nom_local_du_compte = reponse_du_compte.json()["acct"]
    except (ValueError, KeyError, TypeError) as erreur_de_lecture:
        raise ErreurMastodon(
            f"Réponse de Mastodon sans nom de compte ({erreur_de_lecture}) : "
            f"{reponse_du_compte.text[:LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE]}"
        )

    # Pour un compte de l'instance, `acct` ne contient que le nom (« lieu »).
    # On ajoute l'hôte de l'instance pour obtenir l'adresse complète : « @lieu@pouet.example ».
    # / For a local account, `acct` is the bare name; add the host for the full handle.
    hote_de_l_instance = urlparse(url_nettoyee).hostname
    nom_du_compte = f"@{nom_local_du_compte}@{hote_de_l_instance}"

    # --- 2. Les droits de publication / The posting rights ---
    # Un jeton sans ces droits passe l'étape 1, mais chaque publication échouerait.
    # / A token without these rights passes step 1, but every post would fail.
    droits_manquants = _droits_de_publication_manquants(url_nettoyee, entetes)
    if droits_manquants:
        raise ErreurMastodon(
            f"le jeton du compte {nom_du_compte} ne peut pas "
            + " ; ni ".join(droits_manquants)
            + ". Dans votre instance, cochez les portées write:statuses et "
            "write:media, puis collez le nouveau jeton."
        )

    # --- 3. La limite de caractères / The character limit ---
    adresse_de_l_instance = f"{url_nettoyee}/api/v2/instance"
    try:
        reponse_de_l_instance = requests.get(
            adresse_de_l_instance,
            headers=entetes,
            timeout=DELAI_MAX_DE_REPONSE_EN_SECONDES,
        )
    except requests.exceptions.RequestException as erreur_reseau:
        raise ErreurMastodon(f"Instance Mastodon injoignable : {erreur_reseau}")

    # Les instances sans /api/v2/instance (Mastodon avant 4.0, certains Akkoma ou
    # Pleroma) répondent 404. Le jeton est valide : on garde la limite par défaut.
    # Tout autre refus reste une erreur.
    # / Instances without /api/v2/instance answer 404: the token is valid, keep the
    # default limit. Any other refusal is still an error.
    CODE_HTTP_ADRESSE_INCONNUE = 404
    if reponse_de_l_instance.status_code == CODE_HTTP_ADRESSE_INCONNUE:
        return {
            "nom_du_compte": nom_du_compte,
            "limite_de_caracteres": LIMITE_DE_CARACTERES_PAR_DEFAUT,
        }

    if not _la_reponse_est_un_succes(reponse_de_l_instance):
        raise ErreurMastodon(
            _message_de_refus(adresse_de_l_instance, reponse_de_l_instance)
        )

    try:
        description_de_l_instance = reponse_de_l_instance.json()
    except ValueError as erreur_de_lecture:
        raise ErreurMastodon(
            f"Réponse de Mastodon illisible ({erreur_de_lecture}) : "
            f"{reponse_de_l_instance.text[:LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE]}"
        )

    # La limite est facultative dans la réponse : sans elle, on garde 500.
    # / The limit is optional in the answer: without it, keep 500.
    try:
        limite_de_caracteres = int(
            description_de_l_instance["configuration"]["statuses"]["max_characters"]
        )
    except (KeyError, TypeError, ValueError):
        limite_de_caracteres = LIMITE_DE_CARACTERES_PAR_DEFAUT

    return {
        "nom_du_compte": nom_du_compte,
        "limite_de_caracteres": limite_de_caracteres,
    }


def publier_sur_mastodon(url_instance, jeton, texte, chemins_des_images):
    """
    Publie un statut public avec ses images.
    / Publishes a public status with its images.

    LOCALISATION : reseaux_sociaux/mastodon.py

    FLUX :
    1. Pour chaque image : POST /api/v2/media (le fichier est envoyé, pas une URL).
       Mastodon renvoie l'identifiant du média.
    2. POST /api/v1/statuses avec le texte, les identifiants des médias et
       visibility="public". Mastodon renvoie l'identifiant et l'adresse du statut.

    :param url_instance: l'adresse de l'instance (ex : https://pouet.example)
    :param jeton: le jeton en clair
    :param texte: le texte du statut
    :param chemins_des_images: les chemins des fichiers image sur le disque (4 au plus)
    :return: {"identifiant": str, "url": str}
    :raises ErreurMastodon: trop d'images, instance injoignable, refus ou réponse incomplète
    """
    if len(chemins_des_images) > NOMBRE_MAXIMUM_D_IMAGES:
        raise ErreurMastodon(
            f"Mastodon accepte {NOMBRE_MAXIMUM_D_IMAGES} images au plus, "
            f"{len(chemins_des_images)} reçues."
        )

    url_nettoyee = url_instance.rstrip("/")
    entetes = {"Authorization": f"Bearer {jeton}"}

    # --- 1. Les images / The images ---
    adresse_des_medias = f"{url_nettoyee}/api/v2/media"
    identifiants_des_medias = []
    for chemin_de_l_image in chemins_des_images:
        # Un fichier absent ou illisible devient une ErreurMastodon lisible. Une
        # OSError qui remonterait plus haut emporterait le jeton dans les variables
        # locales de la pile d'appels (Sentry).
        # / A missing file becomes a readable ErreurMastodon, not an OSError.
        try:
            fichier_image = open(chemin_de_l_image, "rb")
        except OSError:
            raise ErreurMastodon(f"Image introuvable : {chemin_de_l_image}")

        with fichier_image:
            try:
                reponse_du_media = requests.post(
                    adresse_des_medias,
                    headers=entetes,
                    files={"file": fichier_image},
                    timeout=DELAI_MAX_DE_REPONSE_EN_SECONDES,
                )
            except requests.exceptions.RequestException as erreur_reseau:
                raise ErreurMastodon(f"Instance Mastodon injoignable : {erreur_reseau}")

        if not _la_reponse_est_un_succes(reponse_du_media):
            raise ErreurMastodon(
                _message_de_refus(adresse_des_medias, reponse_du_media)
            )

        try:
            identifiant_du_media = str(reponse_du_media.json()["id"])
        except (ValueError, KeyError, TypeError) as erreur_de_lecture:
            raise ErreurMastodon(
                f"Réponse de Mastodon sans identifiant de média ({erreur_de_lecture}) : "
                f"{reponse_du_media.text[:LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE]}"
            )
        identifiants_des_medias.append(identifiant_du_media)

    # --- 2. Le statut / The status ---
    # `requests` envoie une liste comme une clé répétée : media_ids[]=1&media_ids[]=2.
    # C'est la forme attendue par Mastodon.
    # / requests sends a list as a repeated key, which is what Mastodon expects.
    adresse_des_statuts = f"{url_nettoyee}/api/v1/statuses"
    donnees_du_statut = {
        "status": texte,
        "media_ids[]": identifiants_des_medias,
        "visibility": "public",
    }
    try:
        reponse_du_statut = requests.post(
            adresse_des_statuts,
            headers=entetes,
            data=donnees_du_statut,
            timeout=DELAI_MAX_DE_REPONSE_EN_SECONDES,
        )
    except requests.exceptions.RequestException as erreur_reseau:
        raise ErreurMastodon(f"Instance Mastodon injoignable : {erreur_reseau}")

    if not _la_reponse_est_un_succes(reponse_du_statut):
        raise ErreurMastodon(_message_de_refus(adresse_des_statuts, reponse_du_statut))

    # INDISPENSABLE : le statut est déjà publié. Un champ absent ou vide (Mastodon
    # peut renvoyer "url": null) donne une chaîne vide, pas une erreur ni None :
    # un échec ici ferait republier l'annonce à la reprogrammation, et None ne
    # s'enregistre pas dans Publication.url. Seule une réponse qui n'est pas un
    # objet JSON reste une erreur.
    # / REQUIRED: the status is already published. A missing or null field gives "",
    # not an error nor None. Only a non-JSON-object answer is an error.
    try:
        statut_publie = reponse_du_statut.json()
        identifiant_du_statut = str(statut_publie.get("id") or "")
        adresse_du_statut = statut_publie.get("url") or ""
    except (ValueError, AttributeError) as erreur_de_lecture:
        raise ErreurMastodon(
            f"Réponse de Mastodon illisible ({erreur_de_lecture}) : "
            f"{reponse_du_statut.text[:LONGUEUR_MAX_DU_CORPS_DANS_UN_MESSAGE]}"
        )

    return {"identifiant": identifiant_du_statut, "url": adresse_du_statut}
