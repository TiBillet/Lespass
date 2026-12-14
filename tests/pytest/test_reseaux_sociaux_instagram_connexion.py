"""
Tests de la connexion Instagram (OAuth) et du renouvellement du jeton.
/ Tests of the Instagram connection (OAuth) and of the token renewal.

LOCALISATION : tests/pytest/test_reseaux_sociaux_instagram_connexion.py

Ce qui est testé :
- le client HTTP `reseaux_sociaux/instagram.py` (requêtes simulées avec unittest.mock) :
  l'adresse d'autorisation, le `state` signé, l'échange du code, et les messages
  d'erreur qui ne divulguent jamais le jeton ;
- la vue de retour du schéma public `reseaux_sociaux/views.py` : le jeton arrive
  chiffré dans le bon lieu, un `state` falsifié n'écrit rien ;
- le renouvellement des jetons de plus de 30 jours (`reseaux_sociaux/tasks.py`) ;
- le bouton « Connecter Instagram » de l'admin.
/ What is tested: the HTTP client (mocked requests), the public callback view,
the token renewal and the admin button.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_instagram_connexion.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import time  # noqa: E402
from datetime import timedelta  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402
from urllib.parse import parse_qs, urlparse  # noqa: E402

import pytest  # noqa: E402
import requests  # noqa: E402
from django.core import signing  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.urls import resolve  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from Administration.admin.site import staff_admin_site  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from reseaux_sociaux.instagram import (  # noqa: E402
    ErreurInstagram,
    adresse_d_autorisation,
    adresse_de_retour,
    echanger_le_code,
    lire_le_lieu_depuis_l_etat,
    renouveler_le_jeton,
)
from reseaux_sociaux.models import ConfigurationReseauxSociaux  # noqa: E402
from reseaux_sociaux.tasks import renouveler_les_jetons_instagram_du_lieu  # noqa: E402
from reseaux_sociaux.views import RetourInstagramViewSet  # noqa: E402
from root_billet.utils import fernet_encrypt  # noqa: E402

UUID_D_UN_LIEU = "0b6f1a2e-3c4d-4e5f-8a9b-0c1d2e3f4a5b"

# Un ID d'app Instagram de lieu, inventé. / A made-up venue Instagram app id.
ID_D_UNE_APP = "1002853442802118"

# Hors d'un lieu (tests sans schéma), adresse_de_retour() n'a pas de domaine principal à
# lire : ces tests la remplacent par cette adresse.
# / Outside a venue, adresse_de_retour() has no primary domain: these tests patch it.
ADRESSE_DE_RETOUR_DE_TEST = "https://lieu.example/reseaux-sociaux/instagram/retour/"


def _adresse_de_retour_de_test():
    """Remplace adresse_de_retour() hors d'un lieu. / Stands in for adresse_de_retour()."""
    return ADRESSE_DE_RETOUR_DE_TEST


# `new=` : le décorateur ne passe aucun argument au test.
# / `new=`: the decorator passes no argument to the test.
REMPLACER_L_ADRESSE_DE_RETOUR = patch(
    "reseaux_sociaux.instagram.adresse_de_retour", new=_adresse_de_retour_de_test
)


def fausse_reponse(code_http, contenu_json):
    """
    Une réponse HTTP simulée : un code et un corps JSON.
    / A mocked HTTP response: a status code and a JSON body.
    """
    reponse = MagicMock()
    reponse.status_code = code_http
    reponse.json.return_value = contenu_json
    reponse.text = str(contenu_json)
    return reponse


def etat_extrait_de_l_adresse(adresse):
    """
    Le paramètre `state` d'une adresse d'autorisation.
    / The `state` parameter of an authorization URL.
    """
    return parse_qs(urlparse(adresse).query)["state"][0]


# --- Le client HTTP Instagram / The Instagram HTTP client ---


@REMPLACER_L_ADRESSE_DE_RETOUR
def test_l_adresse_d_autorisation_porte_un_etat_signe_du_lieu():
    """
    L'adresse d'autorisation vise Instagram, avec l'ID d'app, l'adresse de retour,
    les deux permissions, et un `state` signé qui redonne l'uuid du lieu.
    / The authorization URL carries the app id, the callback, the scopes and a
    signed state that gives back the venue's uuid.
    """
    adresse = adresse_d_autorisation(UUID_D_UN_LIEU, ID_D_UNE_APP)

    adresse_decoupee = urlparse(adresse)
    parametres_de_l_adresse = parse_qs(adresse_decoupee.query)
    assert adresse_decoupee.netloc == "www.instagram.com"
    assert adresse_decoupee.path == "/oauth/authorize"
    assert parametres_de_l_adresse["client_id"] == ["1002853442802118"]
    assert parametres_de_l_adresse["redirect_uri"] == [ADRESSE_DE_RETOUR_DE_TEST]
    assert parametres_de_l_adresse["response_type"] == ["code"]
    assert parametres_de_l_adresse["scope"] == [
        "instagram_business_basic,instagram_business_content_publish"
    ]
    assert parametres_de_l_adresse["enable_fb_login"] == ["0"]

    etat_signe = etat_extrait_de_l_adresse(adresse)
    assert lire_le_lieu_depuis_l_etat(etat_signe) == UUID_D_UN_LIEU


def test_un_etat_falsifie_est_refuse():
    """
    Un `state` qui n'a pas été signé par Lespass est refusé.
    / A state not signed by Lespass is refused.
    """
    with pytest.raises(signing.BadSignature):
        lire_le_lieu_depuis_l_etat("faux")


@REMPLACER_L_ADRESSE_DE_RETOUR
def test_un_etat_de_plus_de_quinze_minutes_est_refuse():
    """
    Un `state` signé il y a plus de 15 minutes (901 s) est refusé.
    / A state signed more than 15 minutes ago is refused.
    """
    etat_signe = etat_extrait_de_l_adresse(adresse_d_autorisation(UUID_D_UN_LIEU, ID_D_UNE_APP))

    moment_dans_901_secondes = time.time() + 901
    with patch("django.core.signing.time.time", return_value=moment_dans_901_secondes):
        with pytest.raises(signing.SignatureExpired):
            lire_le_lieu_depuis_l_etat(etat_signe)


@REMPLACER_L_ADRESSE_DE_RETOUR
def test_echanger_le_code_renvoie_un_jeton_long_et_le_compte():
    """
    Trois appels : le code contre un jeton court, le jeton court contre un jeton
    long, puis le compte. Le jeton renvoyé est le jeton LONG.
    / Three calls: code for a short token, short for a long token, then the account.
    The returned token is the LONG one.
    """
    reponse_du_jeton_court = fausse_reponse(
        200, {"access_token": "jeton-court", "user_id": 17841400000000000}
    )
    reponses_des_get = [
        fausse_reponse(
            200,
            {
                "access_token": "jeton-long",
                "token_type": "bearer",
                "expires_in": 5183944,
            },
        ),
        fausse_reponse(
            200,
            {"user_id": "17841400000000000", "username": "lieu_de_test", "id": "26"},
        ),
    ]
    with (
        patch(
            "reseaux_sociaux.instagram.requests.post",
            return_value=reponse_du_jeton_court,
        ) as faux_post,
        patch(
            "reseaux_sociaux.instagram.requests.get", side_effect=reponses_des_get
        ) as faux_get,
    ):
        compte_instagram = echanger_le_code("code-d-autorisation", ID_D_UNE_APP, "secret-de-l-app")

    assert compte_instagram == {
        "jeton": "jeton-long",
        "identifiant_utilisateur": "17841400000000000",
        "nom_du_compte": "lieu_de_test",
    }

    # Le code part dans le corps du POST, avec l'adresse de retour exacte.
    # / The code goes in the POST body, with the exact callback URL.
    assert faux_post.call_args.args[0] == "https://api.instagram.com/oauth/access_token"
    donnees_envoyees = faux_post.call_args.kwargs["data"]
    assert donnees_envoyees["code"] == "code-d-autorisation"
    assert donnees_envoyees["grant_type"] == "authorization_code"
    assert donnees_envoyees["client_id"] == "1002853442802118"
    assert donnees_envoyees["client_secret"] == "secret-de-l-app"
    assert donnees_envoyees["redirect_uri"] == ADRESSE_DE_RETOUR_DE_TEST

    # Le jeton long s'obtient avec le jeton COURT, le compte se lit avec le jeton LONG.
    # / The long token is obtained with the SHORT one; the account is read with the LONG one.
    appel_du_jeton_long, appel_du_compte = faux_get.call_args_list
    assert appel_du_jeton_long.args[0] == "https://graph.instagram.com/access_token"
    assert appel_du_jeton_long.kwargs["params"]["grant_type"] == "ig_exchange_token"
    assert appel_du_jeton_long.kwargs["params"]["access_token"] == "jeton-court"
    assert appel_du_compte.args[0] == "https://graph.instagram.com/v25.0/me"
    assert appel_du_compte.kwargs["params"]["access_token"] == "jeton-long"
    assert appel_du_compte.kwargs["params"]["fields"] == "user_id,username"

    # Chaque appel a un délai maximum. / Every call has a timeout.
    assert faux_post.call_args.kwargs["timeout"] == 15
    for appel in faux_get.call_args_list:
        assert appel.kwargs["timeout"] == 15


@REMPLACER_L_ADRESSE_DE_RETOUR
def test_echanger_le_code_accepte_la_reponse_dans_data():
    """
    La doc de Meta montre la réponse du jeton court dans une liste `data` :
    {"data": [{"access_token", "user_id", "permissions"}]}. Elle est acceptée comme
    la forme à plat. Si le premier élément n'a pas de jeton, l'erreur ne cite que
    les clés reçues.
    / Meta's docs show the short-lived token answer inside a `data` list: it is
    accepted like the flat one. Without a token, the error only lists the keys.
    """
    reponse_du_jeton_court = fausse_reponse(
        200,
        {
            "data": [
                {
                    "access_token": "jeton-court-dans-data",
                    "user_id": "17841400000000000",
                    "permissions": "instagram_business_basic",
                }
            ]
        },
    )
    reponses_des_get = [
        fausse_reponse(200, {"access_token": "jeton-long", "expires_in": 5183944}),
        fausse_reponse(200, {"user_id": "17841400000000000", "username": "lieu"}),
    ]
    with (
        patch(
            "reseaux_sociaux.instagram.requests.post",
            return_value=reponse_du_jeton_court,
        ),
        patch(
            "reseaux_sociaux.instagram.requests.get", side_effect=reponses_des_get
        ) as faux_get,
    ):
        compte_instagram = echanger_le_code("code-d-autorisation", ID_D_UNE_APP, "secret-de-l-app")

    assert compte_instagram["jeton"] == "jeton-long"
    appel_du_jeton_long = faux_get.call_args_list[0]
    assert appel_du_jeton_long.kwargs["params"]["access_token"] == (
        "jeton-court-dans-data"
    )

    # Un élément de `data` sans jeton : ErreurInstagram, avec les clés seulement.
    # / A `data` item without a token: ErreurInstagram, keys only.
    reponse_sans_jeton = fausse_reponse(
        200, {"data": [{"user_id": "17841400000000000", "permissions": "secret-x"}]}
    )
    with patch(
        "reseaux_sociaux.instagram.requests.post", return_value=reponse_sans_jeton
    ):
        with pytest.raises(ErreurInstagram) as erreur:
            echanger_le_code("code-d-autorisation", ID_D_UNE_APP, "secret-de-l-app")

    assert "access_token" in str(erreur.value)
    assert "permissions, user_id" in str(erreur.value)
    assert "secret-x" not in str(erreur.value)


def test_renouveler_le_jeton_renvoie_le_nouveau_jeton():
    """
    Le renouvellement appelle refresh_access_token avec l'ancien jeton.
    / Renewal calls refresh_access_token with the old token.
    """
    reponse_du_renouvellement = fausse_reponse(
        200, {"access_token": "jeton-renouvele", "expires_in": 5183944}
    )
    with patch(
        "reseaux_sociaux.instagram.requests.get", return_value=reponse_du_renouvellement
    ) as faux_get:
        nouveau_jeton = renouveler_le_jeton("ancien-jeton")

    assert nouveau_jeton == "jeton-renouvele"
    assert (
        faux_get.call_args.args[0] == "https://graph.instagram.com/refresh_access_token"
    )
    assert faux_get.call_args.kwargs["params"] == {
        "grant_type": "ig_refresh_token",
        "access_token": "ancien-jeton",
    }


def test_une_erreur_reseau_ne_divulgue_pas_le_jeton():
    """
    Le message d'une erreur réseau de `requests` contient l'adresse complète, avec
    le jeton dans les paramètres. ErreurInstagram ne doit jamais le reprendre.
    / A requests network error message holds the full URL with the token in the
    query. ErreurInstagram must never repeat it.
    """
    erreur_reseau_simulee = requests.ConnectionError(
        "Max retries exceeded with url: /refresh_access_token"
        "?grant_type=ig_refresh_token&access_token=jeton-tres-secret"
    )
    with patch(
        "reseaux_sociaux.instagram.requests.get", side_effect=erreur_reseau_simulee
    ):
        with pytest.raises(ErreurInstagram) as erreur:
            renouveler_le_jeton("jeton-tres-secret")

    assert "jeton-tres-secret" not in str(erreur.value)
    assert "graph.instagram.com/refresh_access_token" in str(erreur.value)
    assert "ConnectionError" in str(erreur.value)
    # L'erreur de `requests` n'est pas chaînée : Sentry ne la verra pas.
    # / The requests error is not chained: Sentry will not see it.
    assert erreur.value.__cause__ is None
    assert erreur.value.__suppress_context__ is True


def test_un_refus_d_instagram_ne_divulgue_pas_le_jeton():
    """
    Une réponse non 2xx lève ErreurInstagram avec le code HTTP et le corps de la
    réponse, jamais les paramètres de la requête.
    / A non-2xx answer raises ErreurInstagram with the status and the body, never
    the request parameters.
    """
    reponse_refusee = fausse_reponse(
        400,
        {
            "error": {
                "message": "Error validating access token",
                "type": "OAuthException",
                "code": 190,
            }
        },
    )
    with patch("reseaux_sociaux.instagram.requests.get", return_value=reponse_refusee):
        with pytest.raises(ErreurInstagram) as erreur:
            renouveler_le_jeton("jeton-tres-secret")

    assert "400" in str(erreur.value)
    assert "Error validating access token" in str(erreur.value)
    assert "jeton-tres-secret" not in str(erreur.value)


def test_une_reponse_sans_jeton_ne_divulgue_pas_le_corps():
    """
    Une réponse 2xx sans le champ attendu lève ErreurInstagram. Le message cite
    les clés reçues, pas le corps : il pourrait contenir un jeton.
    / A 2xx answer without the expected field raises ErreurInstagram. The message
    lists the received keys, not the body, which could hold a token.
    """
    reponse_incomplete = fausse_reponse(
        200, {"data": [{"access_token": "jeton-dans-une-liste"}]}
    )
    with patch(
        "reseaux_sociaux.instagram.requests.get", return_value=reponse_incomplete
    ):
        with pytest.raises(ErreurInstagram) as erreur:
            renouveler_le_jeton("ancien-jeton")

    assert "access_token" in str(erreur.value)
    assert "jeton-dans-une-liste" not in str(erreur.value)


# --- La vue de retour, le renouvellement et l'admin, dans un lieu de test ---
# / The callback view, the renewal and the admin, in a test venue


class TestConnexionInstagramDuLieu(FastTenantTestCase):
    """
    La vue de retour, le renouvellement et le bouton de l'admin, dans un lieu de test.
    / The callback view, the renewal and the admin button, in a test venue.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_instagram_connexion"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-instagram-connexion.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux instagram connexion"

    def setUp(self):
        """
        Le rollback du test précédent rend le search_path au public. Le cache de
        django-solo survit au rollback : on remet le compte Instagram à vide, puis on
        sauvegarde (ce qui réécrit aussi le cache).
        / Previous rollback reset search_path; the solo cache survives it, so the
        Instagram account is emptied and saved (which also rewrites the cache).
        """
        connection.set_tenant(self.tenant)
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.instagram_identifiant_utilisateur = None
        configuration.instagram_nom_du_compte = None
        configuration.instagram_jeton = None
        configuration.instagram_jeton_obtenu_le = None
        configuration.instagram_renouvellement_echoue_le = None
        configuration.instagram_id_de_l_app = ID_D_UNE_APP
        configuration.set_cle_secrete_de_l_app_instagram("secret-de-l-app")
        configuration.save()

    def _appeler_la_vue_de_retour(self, parametres_de_l_adresse):
        """
        Appelle la vue de retour comme Instagram le fait : un GET avec `code` et `state`.
        / Calls the callback view like Instagram does: a GET with code and state.
        """
        requete = RequestFactory().get(
            "/reseaux-sociaux/instagram/retour/", parametres_de_l_adresse
        )
        vue_de_retour = RetourInstagramViewSet.as_view({"get": "list"})
        return vue_de_retour(requete)

    def _connecter_un_compte_instagram(self, jeton, obtenu_le):
        """
        Un compte Instagram connecté, avec son jeton chiffré et sa date d'obtention.
        / A connected Instagram account, with its encrypted token and its date.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.instagram_identifiant_utilisateur = "17841400000000000"
        configuration.instagram_nom_du_compte = "lieu_de_test"
        configuration.set_jeton_instagram(jeton)
        configuration.instagram_jeton_obtenu_le = obtenu_le
        configuration.save()
        return configuration

    # --- La vue de retour / The callback view ---

    def test_le_retour_enregistre_le_jeton_chiffre_dans_le_bon_lieu(self):
        """
        Un `state` valide : le jeton long est chiffré dans la configuration du lieu,
        avec l'identifiant et le nom du compte, puis la personne revient à l'admin
        du lieu avec ?instagram=connecte.
        / A valid state: the long token is encrypted in the venue's configuration,
        then the person goes back to the venue's admin.
        """
        etat_signe = etat_extrait_de_l_adresse(
            adresse_d_autorisation(str(self.tenant.uuid), ID_D_UNE_APP)
        )
        compte_simule = {
            "jeton": "jeton-long",
            "identifiant_utilisateur": "17841400000000000",
            "nom_du_compte": "lieu_de_test",
        }
        with patch(
            "reseaux_sociaux.views.echanger_le_code", return_value=compte_simule
        ) as faux_echange:
            reponse = self._appeler_la_vue_de_retour(
                {"code": "code-d-autorisation", "state": etat_signe}
            )

        faux_echange.assert_called_once_with(
            "code-d-autorisation", ID_D_UNE_APP, "secret-de-l-app"
        )
        assert reponse.status_code == 302
        assert reponse["Location"] == (
            "/admin/reseaux_sociaux/configurationreseauxsociaux/?instagram=connecte"
        )

        connection.set_tenant(self.tenant)
        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.get_jeton_instagram() == "jeton-long"
        assert configuration.instagram_jeton != "jeton-long"
        assert configuration.instagram_identifiant_utilisateur == "17841400000000000"
        assert configuration.instagram_nom_du_compte == "lieu_de_test"
        assert configuration.instagram_jeton_obtenu_le is not None
        assert configuration.instagram_renouvellement_echoue_le is None

    def test_l_adresse_de_retour_est_sur_le_domaine_principal_du_lieu(self):
        """
        L'adresse de retour est sur le domaine principal du lieu, et la route existe
        dans les URL des lieux.
        / The callback is on the venue's primary domain, and the route exists.
        """
        domaine_principal = self.tenant.get_primary_domain().domain
        assert adresse_de_retour() == (
            f"https://{domaine_principal}/reseaux-sociaux/instagram/retour/"
        )

        route_trouvee = resolve(
            "/reseaux-sociaux/instagram/retour/", urlconf="TiBillet.urls_tenants"
        )
        assert route_trouvee.func.cls is RetourInstagramViewSet

    def test_le_retour_avec_le_state_d_un_autre_lieu_est_refuse(self):
        """
        Un `state` valide mais signé pour un autre lieu : page d'erreur 400, aucun
        appel à Instagram.
        / A valid state signed for another venue: error 400, no call to Instagram.
        """
        etat_d_un_autre_lieu = etat_extrait_de_l_adresse(
            adresse_d_autorisation(UUID_D_UN_LIEU, ID_D_UNE_APP)
        )
        with patch("reseaux_sociaux.views.echanger_le_code") as faux_echange:
            reponse = self._appeler_la_vue_de_retour(
                {"code": "code-d-autorisation", "state": etat_d_un_autre_lieu}
            )

        assert reponse.status_code == 400
        faux_echange.assert_not_called()

    def test_le_retour_avec_un_etat_falsifie_n_ecrit_rien(self):
        """
        Un `state` falsifié : page d'erreur 400, aucun appel à Instagram, rien d'écrit.
        / A forged state: error 400, no call to Instagram, nothing written.
        """
        with patch("reseaux_sociaux.views.echanger_le_code") as faux_echange:
            reponse = self._appeler_la_vue_de_retour(
                {"code": "code-d-autorisation", "state": "faux"}
            )

        assert reponse.status_code == 400
        faux_echange.assert_not_called()

        connection.set_tenant(self.tenant)
        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.instagram_jeton is None
        assert configuration.instagram_identifiant_utilisateur is None

    def test_le_retour_avec_une_erreur_instagram_renvoie_vers_l_admin_en_echec(self):
        """
        Instagram refuse le code : la personne revient à l'admin du lieu avec
        ?instagram=echec, et rien n'est écrit.
        / Instagram refuses the code: back to the venue's admin with ?instagram=echec.
        """
        etat_signe = etat_extrait_de_l_adresse(
            adresse_d_autorisation(str(self.tenant.uuid), ID_D_UNE_APP)
        )
        with patch(
            "reseaux_sociaux.views.echanger_le_code",
            side_effect=ErreurInstagram("Instagram a refusé la requête (HTTP 400)"),
        ):
            reponse = self._appeler_la_vue_de_retour(
                {"code": "code-perime", "state": etat_signe}
            )

        assert reponse.status_code == 302
        assert reponse["Location"].endswith(
            "/admin/reseaux_sociaux/configurationreseauxsociaux/?instagram=echec"
        )

        connection.set_tenant(self.tenant)
        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.instagram_jeton is None

    # --- Le renouvellement / The renewal ---

    def test_un_jeton_de_plus_de_trente_jours_est_renouvele(self):
        """
        Un jeton obtenu il y a 31 jours est renouvelé : nouveau jeton chiffré,
        nouvelle date d'obtention, échec effacé.
        / A 31-day-old token is renewed: new encrypted token, new date, failure cleared.
        """
        self._connecter_un_compte_instagram(
            "ancien-jeton", timezone.now() - timedelta(days=31)
        )
        reponse_du_renouvellement = fausse_reponse(
            200, {"access_token": "jeton-renouvele", "expires_in": 5183944}
        )
        with patch(
            "reseaux_sociaux.instagram.requests.get",
            return_value=reponse_du_renouvellement,
        ) as faux_get:
            renouveler_les_jetons_instagram_du_lieu()

        assert faux_get.call_args.kwargs["params"]["access_token"] == "ancien-jeton"
        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.get_jeton_instagram() == "jeton-renouvele"
        assert configuration.instagram_jeton != "jeton-renouvele"
        assert configuration.instagram_jeton_obtenu_le > timezone.now() - timedelta(
            minutes=1
        )
        assert configuration.instagram_renouvellement_echoue_le is None

    def test_un_jeton_recent_n_est_pas_renouvele(self):
        """
        Un jeton obtenu il y a 29 jours n'est pas renouvelé : aucun appel à Instagram.
        / A 29-day-old token is not renewed: no call to Instagram.
        """
        self._connecter_un_compte_instagram(
            "jeton-recent", timezone.now() - timedelta(days=29)
        )
        with patch("reseaux_sociaux.instagram.requests.get") as faux_get:
            renouveler_les_jetons_instagram_du_lieu()

        faux_get.assert_not_called()
        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.get_jeton_instagram() == "jeton-recent"

    def test_un_renouvellement_rate_est_note(self):
        """
        Instagram refuse le renouvellement : la date de l'échec est notée, le jeton
        et sa date d'obtention ne changent pas.
        / Instagram refuses the renewal: the failure date is stored, the token and
        its date do not change.
        """
        il_y_a_trente_et_un_jours = timezone.now() - timedelta(days=31)
        configuration_avant = self._connecter_un_compte_instagram(
            "ancien-jeton", il_y_a_trente_et_un_jours
        )
        jeton_chiffre_avant = configuration_avant.instagram_jeton
        reponse_refusee = fausse_reponse(
            400, {"error": {"message": "Session has expired", "code": 190}}
        )
        with patch(
            "reseaux_sociaux.instagram.requests.get", return_value=reponse_refusee
        ):
            renouveler_les_jetons_instagram_du_lieu()

        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.instagram_renouvellement_echoue_le is not None
        assert configuration.instagram_jeton == jeton_chiffre_avant
        assert configuration.get_jeton_instagram() == "ancien-jeton"
        assert configuration.instagram_jeton_obtenu_le == il_y_a_trente_et_un_jours

    # --- Les jetons Mobilizon ne sont pas réécrits / Mobilizon tokens are not rewritten ---

    def _renouveler_le_jeton_mobilizon_en_base_seulement(self):
        """
        Écrit un nouveau jeton de renouvellement Mobilizon EN BASE, sans toucher au cache
        de django-solo. C'est ce que fait une autre tâche qui renouvelle le jeton
        Mobilizon pendant que le code Instagram travaille sur un objet lu avant.
        / Writes a new Mobilizon refresh token in the DATABASE only, as a concurrent
        Mobilizon renewal would, while Instagram code holds an object read before.

        :return: le nouveau jeton de renouvellement, en clair
        """
        nouveau_jeton_de_renouvellement_mobilizon = "jeton-mobilizon-renouvele-ailleurs"
        ConfigurationReseauxSociaux.objects.filter(
            pk=ConfigurationReseauxSociaux.singleton_instance_id
        ).update(
            mobilizon_jeton_de_renouvellement=fernet_encrypt(
                nouveau_jeton_de_renouvellement_mobilizon
            )
        )
        return nouveau_jeton_de_renouvellement_mobilizon

    def test_le_renouvellement_instagram_ne_reecrit_pas_le_jeton_mobilizon(self):
        """
        Le cache de django-solo garde la configuration lue AVANT le renouvellement
        Mobilizon. Le renouvellement Instagram ne doit écrire que ses champs : le jeton
        de renouvellement Mobilizon en base reste le nouveau.
        / The solo cache holds the configuration read BEFORE the Mobilizon renewal;
        the Instagram renewal writes its own fields only.
        """
        self._connecter_un_compte_instagram(
            "ancien-jeton", timezone.now() - timedelta(days=31)
        )
        jeton_mobilizon_attendu = self._renouveler_le_jeton_mobilizon_en_base_seulement()

        reponse_du_renouvellement = fausse_reponse(
            200, {"access_token": "jeton-renouvele", "expires_in": 5183944}
        )
        with patch(
            "reseaux_sociaux.instagram.requests.get",
            return_value=reponse_du_renouvellement,
        ):
            renouveler_les_jetons_instagram_du_lieu()

        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.get_jeton_instagram() == "jeton-renouvele"
        assert (
            configuration.get_jeton_de_renouvellement_mobilizon()
            == jeton_mobilizon_attendu
        )

    def test_un_renouvellement_instagram_rate_ne_reecrit_pas_le_jeton_mobilizon(self):
        """
        Même garantie quand Instagram refuse : seule la date de l'échec est écrite.
        / Same guarantee when Instagram refuses: only the failure date is written.
        """
        self._connecter_un_compte_instagram(
            "ancien-jeton", timezone.now() - timedelta(days=31)
        )
        jeton_mobilizon_attendu = self._renouveler_le_jeton_mobilizon_en_base_seulement()

        reponse_refusee = fausse_reponse(
            400, {"error": {"message": "Session has expired", "code": 190}}
        )
        with patch(
            "reseaux_sociaux.instagram.requests.get", return_value=reponse_refusee
        ):
            renouveler_les_jetons_instagram_du_lieu()

        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.instagram_renouvellement_echoue_le is not None
        assert (
            configuration.get_jeton_de_renouvellement_mobilizon()
            == jeton_mobilizon_attendu
        )

    def test_le_retour_instagram_ne_reecrit_pas_le_jeton_mobilizon(self):
        """
        La vue de retour Instagram n'écrit que les champs Instagram : le jeton de
        renouvellement Mobilizon en base reste le nouveau.
        / The Instagram callback view writes Instagram fields only.
        """
        jeton_mobilizon_attendu = self._renouveler_le_jeton_mobilizon_en_base_seulement()
        etat_signe = etat_extrait_de_l_adresse(
            adresse_d_autorisation(str(self.tenant.uuid), ID_D_UNE_APP)
        )
        compte_simule = {
            "jeton": "jeton-long",
            "identifiant_utilisateur": "17841400000000000",
            "nom_du_compte": "lieu_de_test",
        }
        with patch(
            "reseaux_sociaux.views.echanger_le_code", return_value=compte_simule
        ):
            self._appeler_la_vue_de_retour(
                {"code": "code-d-autorisation", "state": etat_signe}
            )

        connection.set_tenant(self.tenant)
        configuration = ConfigurationReseauxSociaux.objects.get()
        assert configuration.get_jeton_instagram() == "jeton-long"
        assert (
            configuration.get_jeton_de_renouvellement_mobilizon()
            == jeton_mobilizon_attendu
        )

    # --- L'admin / The admin ---

    def _bouton_de_l_admin(self):
        """
        Le HTML du bouton « Connecter Instagram » de l'onglet Instagram.
        / The HTML of the "Connecter Instagram" button.
        """
        from Administration.admin.reseaux_sociaux import (
            ConfigurationReseauxSociauxAdmin,
        )

        admin_du_singleton = ConfigurationReseauxSociauxAdmin(
            ConfigurationReseauxSociaux, staff_admin_site
        )
        return str(
            admin_du_singleton.bouton_de_connexion_instagram(
                ConfigurationReseauxSociaux.get_solo()
            )
        )

    def test_le_bouton_est_desactive_sans_cle_secrete_de_l_app(self):
        """
        Sans la clé secrète de l'app Instagram du lieu, le bouton est désactivé et
        une phrase dit pourquoi.
        / Without the venue's app secret, the button is disabled with an explanation.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.instagram_cle_secrete_de_l_app = None
        configuration.save()

        bouton = self._bouton_de_l_admin()

        assert "disabled" in bouton
        assert "connecter-instagram/" not in bouton
        assert "Renseignez d&#x27;abord l&#x27;ID et la clé secrète" in bouton

    def test_le_bouton_mene_a_la_connexion_avec_l_app_du_lieu(self):
        """
        Avec l'ID et la clé secrète de l'app du lieu, le bouton est un lien vers la connexion.
        / With the venue's app id and secret, the button links to the connection.
        """
        bouton = self._bouton_de_l_admin()

        assert "disabled" not in bouton
        assert "connecter-instagram/" in bouton

    def test_connecter_instagram_redirige_vers_instagram_avec_l_uuid_du_lieu(self):
        """
        Un admin du lieu ouvre « connecter-instagram/ » : il part vers Instagram, avec
        un `state` signé qui porte l'uuid de CE lieu.
        / A venue admin opens "connecter-instagram/": off to Instagram, with a signed
        state carrying THIS venue's uuid.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-instagram@example.org",
            username="admin-instagram@example.org",
            is_staff=True,
            is_active=True,
        )
        administrateur.client_admin.add(self.tenant)
        client = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        client.force_login(administrateur)

        reponse = client.get(
            "/admin/reseaux_sociaux/configurationreseauxsociaux/connecter-instagram/"
        )

        assert reponse.status_code == 302
        assert reponse["Location"].startswith(
            "https://www.instagram.com/oauth/authorize?"
        )
        etat_signe = etat_extrait_de_l_adresse(reponse["Location"])
        assert lire_le_lieu_depuis_l_etat(etat_signe) == str(self.tenant.uuid)
        parametres = parse_qs(urlparse(reponse["Location"]).query)
        assert parametres["client_id"] == [ID_D_UNE_APP]

    def test_la_page_de_configuration_affiche_le_resultat_de_la_connexion(self):
        """
        Au retour d'Instagram, la page de configuration affiche le résultat lu dans
        ?instagram= : succès pour « connecte », erreur pour « echec ».
        / Back from Instagram, the configuration page shows the result read from ?instagram=.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-instagram-page@example.org",
            username="admin-instagram-page@example.org",
            is_staff=True,
            is_active=True,
        )
        administrateur.client_admin.add(self.tenant)
        client = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        client.force_login(administrateur)
        adresse_de_la_page = "/admin/reseaux_sociaux/configurationreseauxsociaux/"

        page_apres_succes = client.get(adresse_de_la_page, {"instagram": "connecte"})
        page_apres_echec = client.get(adresse_de_la_page, {"instagram": "echec"})

        assert page_apres_succes.status_code == 200
        assert "Compte Instagram connecté." in page_apres_succes.content.decode()
        assert "reseaux-sociaux-bouton-connecter-instagram" in (
            page_apres_succes.content.decode()
        )
        assert page_apres_echec.status_code == 200
        assert "La connexion Instagram a échoué." in page_apres_echec.content.decode()
