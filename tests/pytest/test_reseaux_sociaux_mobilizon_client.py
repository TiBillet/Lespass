"""
Tests du client GraphQL de Mobilizon, sans base de données.
/ Tests of the Mobilizon GraphQL client, without a database.

LOCALISATION : tests/pytest/test_reseaux_sociaux_mobilizon_client.py

Ce qui est testé : le module `reseaux_sociaux/mobilizon.py`. Les requêtes HTTP sont
simulées avec unittest.mock : aucun appel ne part vers une vraie instance.
- une réponse GraphQL avec `errors` est un échec, même en HTTP 200 ;
- une erreur réseau ne divulgue ni le jeton ni l'adresse ;
- l'adresse d'autorisation et son `state` signé avec le sel de Mobilizon ;
- le renouvellement rend le NOUVEAU jeton de renouvellement ;
- seuls les groupes où l'on peut publier sont gardés ;
- l'image part en multipart, au format propre à Mobilizon ;
- en dev, le serveur appelle l'adresse interne de l'instance ;
- la copie d'un événement est retrouvée par sa métadonnée, page après page ;
- la création d'un groupe envoie le nom, le résumé et l'adresse du lieu.
/ What is tested: the Mobilizon client, with mocked HTTP requests.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest -q -p no:randomly tests/pytest/test_reseaux_sociaux_mobilizon_client.py"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import json  # noqa: E402
from datetime import timedelta  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402
from urllib.parse import parse_qs, urlparse  # noqa: E402

import pytest  # noqa: E402
import requests  # noqa: E402
from django.core import signing  # noqa: E402
from django.test import override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402

from reseaux_sociaux.mobilizon import (  # noqa: E402
    PORTEES,
    ErreurMobilizon,
    adresse_d_autorisation,
    appeler_graphql,
    chercher_la_copie,
    creer_l_evenement,
    creer_un_groupe,
    envoyer_une_image,
    lire_le_lieu_depuis_l_etat,
    lire_les_groupes,
    modifier_l_evenement,
    renouveler_le_jeton,
)

UUID_D_UN_LIEU = "0b6f1a2e-3c4d-4e5f-8a9b-0c1d2e3f4a5b"
UUID_D_UN_EVENEMENT = "7c1e9d4a-2b3f-4a5e-9c8d-1f2e3d4c5b6a"
ADRESSE_DE_L_INSTANCE = "https://mobilizon.example"
ADRESSE_DE_RETOUR = "https://lieu.example/reseaux-sociaux/mobilizon/retour/"

# Le client patché : toutes les requêtes du module passent par requests.post.
# / The patched client: every request of the module goes through requests.post.
REQUESTS_POST_DU_MODULE = "reseaux_sociaux.mobilizon.requests.post"


def fausse_reponse(code_http, contenu_json):
    """
    Une réponse HTTP simulée : un code et un corps JSON.
    / A mocked HTTP response: a status code and a JSON body.
    """
    reponse = MagicMock()
    reponse.status_code = code_http
    reponse.json.return_value = contenu_json
    reponse.text = json.dumps(contenu_json)
    return reponse


def test_une_reponse_avec_errors_leve_une_erreur_mobilizon():
    """
    Mobilizon répond HTTP 200 avec un champ `errors` quand il refuse : c'est un échec.
    Le message de l'erreur reprend le message de Mobilizon.
    / Mobilizon answers HTTP 200 with `errors` when it refuses: it is a failure.
    """
    reponse_avec_errors = fausse_reponse(
        200,
        {
            "data": {"createEvent": None},
            "errors": [
                {
                    "message": "Organizer profile doesn't have permission to create "
                    "an event on behalf of this group"
                }
            ],
        },
    )
    with patch(REQUESTS_POST_DU_MODULE, return_value=reponse_avec_errors):
        with pytest.raises(ErreurMobilizon) as erreur_levee:
            appeler_graphql(ADRESSE_DE_L_INSTANCE, "mutation { x }", {}, "un-jeton")

    assert "permission" in str(erreur_levee.value)


def test_une_erreur_reseau_ne_divulgue_ni_jeton_ni_adresse():
    """
    Une erreur de `requests` peut citer la requête. Elle est remplacée par une
    ErreurMobilizon qui ne contient ni jeton ni paramètres, et qui n'est pas chaînée.
    Le message peut citer l'adresse de l'API, mais sans paramètres (pas de « ? »).
    / A requests error is replaced by an unchained ErreurMobilizon with neither token
    nor parameters; the API address may appear, without parameters.
    """
    erreur_de_requests = requests.ConnectionError(
        "Échec vers https://mobilizon.example/api?access_token=jeton-secret "
        "Authorization: Bearer jeton-secret"
    )
    with patch(REQUESTS_POST_DU_MODULE, side_effect=erreur_de_requests):
        with pytest.raises(ErreurMobilizon) as erreur_levee:
            appeler_graphql(
                ADRESSE_DE_L_INSTANCE, "query { x }", {"a": 1}, "jeton-secret"
            )

    message_de_l_erreur = str(erreur_levee.value)
    assert "jeton-secret" not in message_de_l_erreur
    assert "Bearer" not in message_de_l_erreur
    assert "?" not in message_de_l_erreur
    assert erreur_levee.value.__cause__ is None
    assert erreur_levee.value.__suppress_context__ is True


def test_l_adresse_d_autorisation_porte_les_portees_et_un_etat_signe():
    """
    L'adresse d'autorisation vise /oauth/authorize de l'instance, avec les portées,
    `response_type=code` et un `state` signé qui redonne l'uuid du lieu.
    / The authorization URL carries the scopes, response_type=code and a signed state.
    """
    adresse = adresse_d_autorisation(
        ADRESSE_DE_L_INSTANCE, "id-de-l-app", ADRESSE_DE_RETOUR, UUID_D_UN_LIEU
    )

    adresse_decoupee = urlparse(adresse)
    parametres_de_l_adresse = parse_qs(adresse_decoupee.query)
    assert adresse_decoupee.netloc == "mobilizon.example"
    assert adresse_decoupee.path == "/oauth/authorize"
    assert parametres_de_l_adresse["client_id"] == ["id-de-l-app"]
    assert parametres_de_l_adresse["redirect_uri"] == [ADRESSE_DE_RETOUR]
    assert parametres_de_l_adresse["scope"] == [PORTEES]
    assert parametres_de_l_adresse["response_type"] == ["code"]

    etat_signe = parametres_de_l_adresse["state"][0]
    assert lire_le_lieu_depuis_l_etat(etat_signe) == UUID_D_UN_LIEU


def test_un_etat_instagram_est_refuse():
    """
    Un `state` signé pour Instagram n'est pas accepté au retour de Mobilizon.
    / A state signed for Instagram is refused on the Mobilizon callback.
    """
    etat_signe_pour_instagram = signing.dumps(
        UUID_D_UN_LIEU, salt="reseaux_sociaux.instagram"
    )
    with pytest.raises(signing.BadSignature):
        lire_le_lieu_depuis_l_etat(etat_signe_pour_instagram)


def test_le_renouvellement_rend_le_nouveau_jeton_de_renouvellement():
    """
    Le jeton de renouvellement change à chaque usage : la fonction rend le nouveau.
    Elle envoie `grant_type=refresh_token` à /oauth/token.
    / The refresh token changes at every use: the new one is returned.
    """
    reponse_du_jeton = fausse_reponse(
        200,
        {
            "access_token": "nouveau-jeton-d-acces",
            "refresh_token": "nouveau-jeton-de-renouvellement",
            "expires_in": 28800,
            "refresh_token_expires_in": 15811200,
            "token_type": "bearer",
            "scope": PORTEES,
        },
    )
    with patch(REQUESTS_POST_DU_MODULE, return_value=reponse_du_jeton) as faux_post:
        jetons_renouveles = renouveler_le_jeton(
            ADRESSE_DE_L_INSTANCE,
            "id-de-l-app",
            "secret-de-l-app",
            "ancien-jeton-de-renouvellement",
        )

    assert jetons_renouveles["jeton"] == "nouveau-jeton-d-acces"
    assert (
        jetons_renouveles["jeton_de_renouvellement"]
        == "nouveau-jeton-de-renouvellement"
    )
    # L'expiration tombe 28 800 secondes (8 h) après maintenant, à 60 secondes près.
    # / The expiry is 28,800 seconds (8 h) from now, within 60 seconds.
    expiration_attendue = timezone.now() + timedelta(seconds=28800)
    ecart_avec_l_attendu = abs(jetons_renouveles["expire_le"] - expiration_attendue)
    assert ecart_avec_l_attendu <= timedelta(seconds=60)

    adresse_appelee = faux_post.call_args.args[0]
    corps_envoye = faux_post.call_args.kwargs["data"]
    assert adresse_appelee == "https://mobilizon.example/oauth/token"
    assert corps_envoye["grant_type"] == "refresh_token"
    assert corps_envoye["refresh_token"] == "ancien-jeton-de-renouvellement"


def test_lire_les_groupes_ecarte_les_simples_membres():
    """
    Un simple MEMBER ne peut pas créer d'événement du groupe : seul le groupe où la
    personne est ADMINISTRATOR est gardé, avec son profil membre (actor.id).
    / Only groups where the person can publish are kept, with the member profile.
    """
    reponse_des_adhesions = fausse_reponse(
        200,
        {
            "data": {
                "loggedUser": {
                    "memberships": {
                        "elements": [
                            {
                                "role": "ADMINISTRATOR",
                                "actor": {"id": "3"},
                                "parent": {
                                    "id": "4",
                                    "name": "Groupe du lieu",
                                    "preferredUsername": "lieudetest",
                                },
                            },
                            {
                                "role": "MEMBER",
                                "actor": {"id": "3"},
                                "parent": {
                                    "id": "9",
                                    "name": "Autre groupe",
                                    "preferredUsername": "autregroupe",
                                },
                            },
                        ]
                    }
                }
            }
        },
    )
    with patch(REQUESTS_POST_DU_MODULE, return_value=reponse_des_adhesions):
        groupes_ou_l_on_peut_publier = lire_les_groupes(
            ADRESSE_DE_L_INSTANCE, "un-jeton"
        )

    assert groupes_ou_l_on_peut_publier == [
        {
            "id_du_groupe": "4",
            "nom": "Groupe du lieu",
            "nom_d_utilisateur": "lieudetest",
            "id_du_profil": "3",
            "role": "ADMINISTRATOR",
        }
    ]


def test_l_image_part_en_multipart_avec_media_uuid(tmp_path):
    """
    L'image part en multipart propre à Mobilizon : `variables` désigne la partie
    `image1`, qui porte les octets. La fonction renvoie l'uuid du média.
    / The image goes as Mobilizon's own multipart; the media uuid is returned.
    """
    chemin_de_l_image = tmp_path / "affiche.jpg"
    chemin_de_l_image.write_bytes(b"octets-de-l-image")
    reponse_de_l_envoi = fausse_reponse(
        200,
        {
            "data": {
                "uploadMedia": {
                    "uuid": "uuid-du-media",
                    "url": "https://mobilizon.example/media/affiche.jpg",
                }
            }
        },
    )
    with patch(REQUESTS_POST_DU_MODULE, return_value=reponse_de_l_envoi) as faux_post:
        uuid_du_media = envoyer_une_image(
            ADRESSE_DE_L_INSTANCE, "un-jeton", str(chemin_de_l_image), "affiche.jpg"
        )

    assert uuid_du_media == "uuid-du-media"

    champs_envoyes = faux_post.call_args.kwargs["data"]
    fichiers_envoyes = faux_post.call_args.kwargs["files"]
    assert json.loads(champs_envoyes["variables"]) == {
        "name": "affiche.jpg",
        "file": "image1",
    }
    assert "uploadMedia" in champs_envoyes["query"]
    nom_du_fichier, octets_du_fichier, type_du_fichier = fichiers_envoyes["image1"]
    assert nom_du_fichier == "affiche.jpg"
    assert octets_du_fichier == b"octets-de-l-image"
    assert type_du_fichier == "image/jpeg"


def test_en_dev_le_serveur_appelle_l_adresse_interne():
    """
    En dev, l'adresse publique de l'instance n'est pas joignable depuis le conteneur :
    le serveur appelle l'adresse interne déclarée dans les réglages.
    / In dev, the server calls the internal address declared in the settings.
    """
    reponse_vide = fausse_reponse(200, {"data": {}})
    with override_settings(
        MOBILIZON_ADRESSE_INTERNE_EN_DEV={
            "https://mobilizon.tibillet.localhost": "http://mobilizon:4000"
        }
    ):
        with patch(REQUESTS_POST_DU_MODULE, return_value=reponse_vide) as faux_post:
            appeler_graphql(
                "https://mobilizon.tibillet.localhost/", "query { x }", {}, "un-jeton"
            )

    adresse_appelee = faux_post.call_args.args[0]
    assert adresse_appelee == "http://mobilizon:4000/api"


def test_chercher_la_copie_parcourt_les_pages_et_trouve_la_metadonnee():
    """
    La copie est l'événement du groupe dont la métadonnée tibillet:event_uuid vaut
    l'uuid de l'événement. Elle est cherchée page après page.
    / The copy is the group event whose metadata holds the uuid, searched page by page.
    """
    premiere_page = fausse_reponse(
        200,
        {
            "data": {
                "group": {
                    "organizedEvents": {
                        "total": 2,
                        "elements": [
                            {
                                "id": "2",
                                "url": "https://mobilizon.example/events/a",
                                "metadata": [],
                            }
                        ],
                    }
                }
            }
        },
    )
    deuxieme_page = fausse_reponse(
        200,
        {
            "data": {
                "group": {
                    "organizedEvents": {
                        "total": 2,
                        "elements": [
                            {
                                "id": "5",
                                "url": "https://mobilizon.example/events/b",
                                "metadata": [
                                    {
                                        "key": "tibillet:event_uuid",
                                        "value": UUID_D_UN_EVENEMENT,
                                    }
                                ],
                            }
                        ],
                    }
                }
            }
        },
    )
    with patch(
        REQUESTS_POST_DU_MODULE, side_effect=[premiere_page, deuxieme_page]
    ) as faux_post:
        copie_trouvee = chercher_la_copie(
            ADRESSE_DE_L_INSTANCE, "un-jeton", "lieudetest", UUID_D_UN_EVENEMENT
        )

    assert copie_trouvee == {
        "identifiant": "5",
        "url": "https://mobilizon.example/events/b",
    }
    assert faux_post.call_count == 2


def test_chercher_la_copie_renvoie_none_sans_metadonnee():
    """
    Aucun événement du groupe ne porte l'uuid : la fonction renvoie None.
    / No group event holds the uuid: None is returned.
    """
    page_sans_la_copie = fausse_reponse(
        200,
        {
            "data": {
                "group": {
                    "organizedEvents": {
                        "total": 1,
                        "elements": [
                            {
                                "id": "2",
                                "url": "https://mobilizon.example/events/a",
                                "metadata": [
                                    {"key": "tibillet:event_uuid", "value": "autre"}
                                ],
                            }
                        ],
                    }
                }
            }
        },
    )
    with patch(REQUESTS_POST_DU_MODULE, return_value=page_sans_la_copie):
        copie_trouvee = chercher_la_copie(
            ADRESSE_DE_L_INSTANCE, "un-jeton", "lieudetest", UUID_D_UN_EVENEMENT
        )

    assert copie_trouvee is None


# Un contenu d'événement complet, avec les clés GraphQL de createEvent, et le type
# GraphQL que chaque variable doit avoir dans la mutation.
# / A full event content, with createEvent's GraphQL keys, and each variable's type.
CONTENU_COMPLET_D_UN_EVENEMENT = {
    "organizerActorId": "3",
    "attributedToId": "4",
    "title": "Concert de test",
    "description": "<p>Description <b>HTML</b></p>",
    "beginsOn": "2027-03-15T20:00:00+01:00",
    "endsOn": "2027-03-15T23:00:00+01:00",
    "visibility": "PUBLIC",
    "status": "CONFIRMED",
    "draft": False,
    "joinOptions": "EXTERNAL",
    "externalParticipationUrl": "https://lieu.example/event/concert-de-test/",
    "tags": ["concert", "test"],
    "picture": {"media_uuid": "uuid-du-media"},
    "physicalAddress": {
        "street": "1 rue du Test",
        "locality": "Saint-Denis",
        "postalCode": "97400",
        "country": "France",
        "geom": "55.45;-20.88",
    },
    "metadata": [
        {"key": "tibillet:event_uuid", "value": UUID_D_UN_EVENEMENT, "type": "STRING"}
    ],
}
TYPES_ATTENDUS_DES_VARIABLES = {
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
    "tags": "[String]",
    "picture": "MediaInput",
    "physicalAddress": "AddressInput",
    "metadata": "[EventMetadataInput]",
}


def test_creer_l_evenement_declare_chaque_variable_avec_son_type():
    """
    createEvent reçoit tout le contenu en variables. La mutation déclare chaque
    variable avec son type GraphQL, et la passe en argument.
    / createEvent gets the whole content as variables, each declared with its type.
    """
    reponse_de_la_creation = fausse_reponse(
        200,
        {
            "data": {
                "createEvent": {"id": "6", "url": "https://mobilizon.example/events/c"}
            }
        },
    )
    with patch(
        REQUESTS_POST_DU_MODULE, return_value=reponse_de_la_creation
    ) as faux_post:
        evenement_cree = creer_l_evenement(
            ADRESSE_DE_L_INSTANCE, "un-jeton", CONTENU_COMPLET_D_UN_EVENEMENT
        )

    assert evenement_cree == {
        "identifiant": "6",
        "url": "https://mobilizon.example/events/c",
    }
    corps_envoye = faux_post.call_args.kwargs["json"]
    assert corps_envoye["variables"] == CONTENU_COMPLET_D_UN_EVENEMENT
    texte_de_la_mutation = corps_envoye["query"]
    assert "createEvent(" in texte_de_la_mutation
    for nom_de_la_variable, type_attendu in TYPES_ATTENDUS_DES_VARIABLES.items():
        assert f"${nom_de_la_variable}: {type_attendu}" in texte_de_la_mutation
        assert f"{nom_de_la_variable}: ${nom_de_la_variable}" in texte_de_la_mutation


def test_modifier_l_evenement_declare_event_id_et_chaque_variable():
    """
    updateEvent reçoit le contenu et l'id de l'événement (`eventId: ID!`) en variables.
    Le contenu reçu par la fonction n'est pas modifié.
    / updateEvent gets the content and the event id (`eventId: ID!`) as variables.
    """
    contenu_avant_l_appel = dict(CONTENU_COMPLET_D_UN_EVENEMENT)
    reponse_de_la_modification = fausse_reponse(
        200,
        {
            "data": {
                "updateEvent": {"id": "6", "url": "https://mobilizon.example/events/c"}
            }
        },
    )
    with patch(
        REQUESTS_POST_DU_MODULE, return_value=reponse_de_la_modification
    ) as faux_post:
        evenement_modifie = modifier_l_evenement(
            ADRESSE_DE_L_INSTANCE, "un-jeton", "6", CONTENU_COMPLET_D_UN_EVENEMENT
        )

    assert evenement_modifie == {
        "identifiant": "6",
        "url": "https://mobilizon.example/events/c",
    }
    assert CONTENU_COMPLET_D_UN_EVENEMENT == contenu_avant_l_appel

    corps_envoye = faux_post.call_args.kwargs["json"]
    variables_attendues = dict(CONTENU_COMPLET_D_UN_EVENEMENT)
    variables_attendues["eventId"] = "6"
    assert corps_envoye["variables"] == variables_attendues
    texte_de_la_mutation = corps_envoye["query"]
    assert "updateEvent(" in texte_de_la_mutation
    assert "$eventId: ID!" in texte_de_la_mutation
    assert "eventId: $eventId" in texte_de_la_mutation
    for nom_de_la_variable, type_attendu in TYPES_ATTENDUS_DES_VARIABLES.items():
        assert f"${nom_de_la_variable}: {type_attendu}" in texte_de_la_mutation


def test_les_portees_permettent_de_creer_un_groupe():
    """
    La connexion demande la portée write:group:create : le lieu sans groupe peut créer
    le sien depuis Lespass (spec §5.2 bis).
    / The connection asks for write:group:create, so a venue can create its group.
    """
    assert "write:group:create" in PORTEES.split()


def test_creer_un_groupe_envoie_le_nom_et_l_adresse():
    """
    createGroup reçoit l'identifiant, le nom, le résumé et l'adresse en variables.
    La fonction renvoie l'id du groupe et son identifiant.
    / createGroup gets the username, name, summary and address as variables.
    """
    adresse_du_lieu = {
        "street": "1 rue du Test",
        "locality": "Saint-Denis",
        "postalCode": "97400",
        "country": "France",
    }
    reponse_de_la_creation = fausse_reponse(
        200,
        {
            "data": {
                "createGroup": {"id": "42", "preferredUsername": "la_raffinerie"}
            }
        },
    )
    with patch(
        REQUESTS_POST_DU_MODULE, return_value=reponse_de_la_creation
    ) as faux_post:
        groupe_cree = creer_un_groupe(
            ADRESSE_DE_L_INSTANCE,
            "un-jeton",
            "la_raffinerie",
            "La Raffinerie",
            "Un tiers-lieu culturel",
            adresse_du_lieu,
        )

    assert groupe_cree == {"id_du_groupe": "42", "nom_d_utilisateur": "la_raffinerie"}
    corps_envoye = faux_post.call_args.kwargs["json"]
    assert "createGroup(" in corps_envoye["query"]
    assert corps_envoye["variables"] == {
        "preferredUsername": "la_raffinerie",
        "name": "La Raffinerie",
        "summary": "Un tiers-lieu culturel",
        "physicalAddress": adresse_du_lieu,
    }
