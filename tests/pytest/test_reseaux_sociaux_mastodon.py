"""
Tests de la connexion Mastodon et de l'admin des réseaux sociaux.
/ Tests of the Mastodon connection and the social networks admin.

LOCALISATION : tests/pytest/test_reseaux_sociaux_mastodon.py

Ce qui est testé :
- le client HTTP `reseaux_sociaux/mastodon.py` (requêtes simulées avec unittest.mock) ;
- l'admin du singleton : un jeton refusé n'est jamais enregistré, un jeton accepté l'est,
  chiffré, avec le nom du compte et la limite de caractères de l'instance ;
- le bouton « Tester la connexion » (route tester-mastodon/) ;
- le menu : la section « Réseaux sociaux » n'existe que module actif ;
- la page de configuration s'ouvre et n'affiche jamais le jeton.
/ What is tested: the HTTP client (mocked requests), the singleton admin, the menu,
and the configuration page.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_mastodon.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import tempfile  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402

import pytest  # noqa: E402
from django.contrib.messages import get_messages  # noqa: E402
from django.contrib.messages.storage.fallback import FallbackStorage  # noqa: E402
from django.contrib.sessions.middleware import SessionMiddleware  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.urls import reverse  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from Administration.admin.site import staff_admin_site  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Configuration  # noqa: E402
from reseaux_sociaux.mastodon import (  # noqa: E402
    ErreurMastodon,
    publier_sur_mastodon,
    verifier_le_jeton,
)
from reseaux_sociaux.models import ConfigurationReseauxSociaux  # noqa: E402

URL_DE_L_INSTANCE = "https://pouet.example"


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


def reponses_des_droits_presents():
    """
    Les réponses aux deux POST vides (statut, puis média) quand le jeton a les droits
    d'écriture : Mastodon refuse le contenu vide avec un 422, rien n'est créé.
    / The answers to the two empty POSTs when the token has the write rights: 422.
    """
    return [
        fausse_reponse(422, {"error": "Validation failed: Text can't be blank"}),
        fausse_reponse(422, {"error": "Validation failed: File can't be blank"}),
    ]


# --- Le client HTTP Mastodon / The Mastodon HTTP client ---


def test_verifier_le_jeton_renvoie_le_compte_et_la_limite():
    """
    Le jeton est vérifié, puis l'instance annonce sa limite de caractères.
    Le nom du compte prend la forme « @nom@hôte ».
    / The token is checked, then the instance announces its character limit.
    """
    reponses_simulees = [
        fausse_reponse(200, {"acct": "lieu"}),
        fausse_reponse(200, {"configuration": {"statuses": {"max_characters": 1000}}}),
    ]
    with (
        patch(
            "reseaux_sociaux.mastodon.requests.get", side_effect=reponses_simulees
        ) as faux_get,
        patch(
            "reseaux_sociaux.mastodon.requests.post",
            side_effect=reponses_des_droits_presents(),
        ) as faux_post,
    ):
        resultat = verifier_le_jeton(URL_DE_L_INSTANCE, "jeton-valide")

    assert resultat == {
        "nom_du_compte": "@lieu@pouet.example",
        "limite_de_caracteres": 1000,
    }
    # Les droits d'écriture sont contrôlés par deux POST vides : ni texte, ni fichier.
    # / The write rights are checked with two empty POSTs: no text, no file.
    adresses_des_post = [appel.args[0] for appel in faux_post.call_args_list]
    assert adresses_des_post == [
        "https://pouet.example/api/v1/statuses",
        "https://pouet.example/api/v2/media",
    ]
    for appel in faux_post.call_args_list:
        assert "data" not in appel.kwargs
        assert "json" not in appel.kwargs
        assert "files" not in appel.kwargs
        assert appel.kwargs["timeout"] == 15
    assert faux_get.call_args_list[0].args[0] == (
        "https://pouet.example/api/v1/accounts/verify_credentials"
    )
    assert faux_get.call_args_list[1].args[0] == "https://pouet.example/api/v2/instance"
    # Chaque appel a un délai maximum. / Every call has a timeout.
    for appel in faux_get.call_args_list:
        assert appel.kwargs["timeout"] == 15


def test_une_instance_sans_api_v2_garde_la_limite_par_defaut():
    """
    Une instance sans /api/v2/instance (Mastodon avant 4.0, certains Akkoma ou
    Pleroma) répond 404. Le jeton reste valide, la limite reste 500.
    / An instance without /api/v2/instance answers 404: the token stays valid,
    the limit stays 500.
    """
    reponses_simulees = [
        fausse_reponse(200, {"acct": "lieu"}),
        fausse_reponse(404, {"error": "Not Found"}),
    ]
    with (
        patch("reseaux_sociaux.mastodon.requests.get", side_effect=reponses_simulees),
        patch(
            "reseaux_sociaux.mastodon.requests.post",
            side_effect=reponses_des_droits_presents(),
        ),
    ):
        resultat = verifier_le_jeton(URL_DE_L_INSTANCE, "jeton-valide")

    assert resultat == {
        "nom_du_compte": "@lieu@pouet.example",
        "limite_de_caracteres": 500,
    }


def test_verifier_le_jeton_leve_une_erreur_si_l_instance_refuse():
    """
    Une réponse 401 lève ErreurMastodon. Le message ne contient jamais le jeton.
    / A 401 answer raises ErreurMastodon. The message never contains the token.
    """
    reponse_refusee = fausse_reponse(401, {"error": "The access token is invalid"})
    with patch("reseaux_sociaux.mastodon.requests.get", return_value=reponse_refusee):
        with pytest.raises(ErreurMastodon) as erreur:
            verifier_le_jeton(URL_DE_L_INSTANCE, "jeton-secret-refuse")

    assert "401" in str(erreur.value)
    assert "jeton-secret-refuse" not in str(erreur.value)


def test_un_jeton_sans_droit_d_envoyer_des_images_leve_une_erreur():
    """
    Un jeton valide, qui peut publier un statut mais pas envoyer d'image (portée
    write:media absente : HTTP 403), lève ErreurMastodon. Le message nomme la portée
    manquante, et seulement elle. Il ne contient jamais le jeton.
    / A valid token without write:media raises ErreurMastodon naming that scope only.
    """
    reponses_des_droits = [
        fausse_reponse(422, {"error": "Validation failed: Text can't be blank"}),
        fausse_reponse(403, {"error": "This action is outside the authorized scopes"}),
    ]
    with (
        patch(
            "reseaux_sociaux.mastodon.requests.get",
            return_value=fausse_reponse(200, {"acct": "lieu"}),
        ),
        patch(
            "reseaux_sociaux.mastodon.requests.post", side_effect=reponses_des_droits
        ),
    ):
        with pytest.raises(ErreurMastodon) as erreur:
            verifier_le_jeton(URL_DE_L_INSTANCE, "jeton-secret-sans-media")

    message_de_l_erreur = str(erreur.value)
    assert "write:media" in message_de_l_erreur
    assert "envoyer une image (portée write:media)" in message_de_l_erreur
    assert "publier un statut (portée write:statuses)" not in message_de_l_erreur
    assert "jeton-secret-sans-media" not in message_de_l_erreur


def test_une_instance_en_panne_au_controle_des_droits_n_est_pas_un_droit_manquant():
    """
    Un 503 sur un POST vide ne dit rien des droits : c'est une erreur de l'instance,
    citée telle quelle. Le message ne parle pas de portée manquante.
    / A 503 on an empty POST says nothing about the rights: an instance error.
    """
    with (
        patch(
            "reseaux_sociaux.mastodon.requests.get",
            return_value=fausse_reponse(200, {"acct": "lieu"}),
        ),
        patch(
            "reseaux_sociaux.mastodon.requests.post",
            return_value=fausse_reponse(503, "Service Unavailable"),
        ),
    ):
        with pytest.raises(ErreurMastodon) as erreur:
            verifier_le_jeton(URL_DE_L_INSTANCE, "jeton-valide")

    message_de_l_erreur = str(erreur.value)
    assert "HTTP 503" in message_de_l_erreur
    assert "https://pouet.example/api/v1/statuses" in message_de_l_erreur
    assert "ne peut pas" not in message_de_l_erreur


def test_publier_sur_mastodon_envoie_les_images_puis_le_statut():
    """
    Deux images : deux envois sur /api/v2/media, puis un seul statut qui
    porte les deux identifiants de média.
    / Two images: two uploads to /api/v2/media, then one status with both media ids.
    """
    reponses_simulees = [
        fausse_reponse(200, {"id": "media-1"}),
        fausse_reponse(200, {"id": "media-2"}),
        fausse_reponse(200, {"id": "109", "url": "https://pouet.example/@lieu/109"}),
    ]
    with tempfile.NamedTemporaryFile(suffix=".jpg") as image_1:
        with tempfile.NamedTemporaryFile(suffix=".jpg") as image_2:
            with patch(
                "reseaux_sociaux.mastodon.requests.post", side_effect=reponses_simulees
            ) as faux_post:
                resultat = publier_sur_mastodon(
                    URL_DE_L_INSTANCE,
                    "jeton-valide",
                    "Concert samedi !",
                    [image_1.name, image_2.name],
                )

    assert resultat == {"identifiant": "109", "url": "https://pouet.example/@lieu/109"}

    adresses_appelees = [appel.args[0] for appel in faux_post.call_args_list]
    assert adresses_appelees == [
        "https://pouet.example/api/v2/media",
        "https://pouet.example/api/v2/media",
        "https://pouet.example/api/v1/statuses",
    ]

    donnees_du_statut = faux_post.call_args_list[2].kwargs["data"]
    assert donnees_du_statut["status"] == "Concert samedi !"
    assert donnees_du_statut["media_ids[]"] == ["media-1", "media-2"]
    assert donnees_du_statut["visibility"] == "public"
    for appel in faux_post.call_args_list:
        assert appel.kwargs["timeout"] == 15


def test_une_image_introuvable_leve_une_erreur_mastodon():
    """
    Un fichier image absent du disque donne une ErreurMastodon lisible, qui cite
    le chemin. Rien n'est envoyé à l'instance.
    / A missing image file gives a readable ErreurMastodon; nothing is sent.
    """
    chemin_absent = "/tmp/image-qui-n-existe-pas-reseaux-sociaux.jpg"
    with patch("reseaux_sociaux.mastodon.requests.post") as faux_post:
        with pytest.raises(ErreurMastodon) as erreur_levee:
            publier_sur_mastodon(
                URL_DE_L_INSTANCE,
                "jeton-valide",
                "Concert samedi !",
                [chemin_absent],
            )

    assert "Image introuvable" in str(erreur_levee.value)
    assert chemin_absent in str(erreur_levee.value)
    faux_post.assert_not_called()


# --- L'admin et le menu / The admin and the menu ---


class TestAdminReseauxSociaux(FastTenantTestCase):
    """
    L'admin du singleton, la page de configuration et le menu, dans un lieu de test.
    / The singleton admin, the configuration page and the menu, in a test venue.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_mastodon"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-mastodon.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux mastodon"

    def setUp(self):
        """
        Le rollback du test précédent rend le search_path au public. Le cache de
        django-solo survit au rollback : on remet le compte Mastodon à vide, puis on
        sauvegarde (ce qui réécrit aussi le cache).
        / Previous rollback reset search_path; the solo cache survives it, so the
        Mastodon account is emptied and saved (which also rewrites the cache).
        """
        connection.set_tenant(self.tenant)
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = None
        configuration.mastodon_jeton = None
        configuration.mastodon_nom_du_compte = None
        configuration.mastodon_limite_de_caracteres = 500
        configuration.save()

    def _poser_l_etat_du_module(self, valeur):
        """
        get_solo() + save() : django-solo garde la configuration en cache,
        un update() laisserait ce cache périmé.
        / get_solo() + save(): django-solo caches the configuration.
        """
        configuration = Configuration.get_solo()
        configuration.module_reseaux_sociaux = valeur
        configuration.save()

    def _client_d_un_admin_du_lieu(self):
        """
        Un admin du lieu, connecté. `TibilletUser` vit dans le schéma public ;
        il est annulé avec le test.
        / A logged-in venue admin; rolled back with the test.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-reseaux-sociaux@example.org",
            username="admin-reseaux-sociaux@example.org",
            is_staff=True,
            is_active=True,
        )
        administrateur.client_admin.add(self.tenant)
        client = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        client.force_login(administrateur)
        return client

    def _requete_avec_messages(self):
        """
        Une requête POST qui accepte les messages de l'admin (succès, erreur).
        / A POST request that accepts admin messages.
        """
        requete = RequestFactory().post("/")
        SessionMiddleware(lambda r: None).process_request(requete)
        requete._messages = FallbackStorage(requete)
        return requete

    def _enregistrer_avec_un_nouveau_jeton(
        self, configuration, nouveau_jeton, champs_modifies=None
    ):
        """
        Appelle le save_model de l'admin avec un faux formulaire.
        `champs_modifies` joue le rôle de `form.changed_data`.
        / Calls the admin's save_model with a fake form.
        """
        if champs_modifies is None:
            champs_modifies = []
        from Administration.admin.reseaux_sociaux import (
            ConfigurationReseauxSociauxAdmin,
        )

        requete = self._requete_avec_messages()
        formulaire_factice = SimpleNamespace(
            cleaned_data={"nouveau_jeton_mastodon": nouveau_jeton},
            changed_data=champs_modifies,
        )
        admin_du_singleton = ConfigurationReseauxSociauxAdmin(
            ConfigurationReseauxSociaux, staff_admin_site
        )
        admin_du_singleton.save_model(
            requete, configuration, formulaire_factice, change=True
        )
        return requete

    def test_changer_d_instance_sans_nouveau_jeton_efface_l_ancien_jeton(self):
        """
        Le jeton d'une instance ne part jamais vers une autre. Si l'adresse change
        sans nouveau jeton, l'ancien jeton et le nom du compte sont effacés, et
        l'admin voit un avertissement.
        / A token is never sent to another server: changing the URL without a new
        token clears the old token and account name, with a warning.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.set_jeton_mastodon("jeton-de-l-instance-a")
        configuration.mastodon_nom_du_compte = "@lieu@pouet.example"
        configuration.save()

        configuration.mastodon_url_instance = "https://autre-instance.example"
        requete = self._enregistrer_avec_un_nouveau_jeton(
            configuration, "", champs_modifies=["mastodon_url_instance"]
        )

        configuration_relue = ConfigurationReseauxSociaux.objects.get(
            pk=configuration.pk
        )
        assert (
            configuration_relue.mastodon_url_instance
            == "https://autre-instance.example"
        )
        assert not configuration_relue.mastodon_jeton
        assert not configuration_relue.mastodon_nom_du_compte
        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "warning" in niveaux_des_messages

    def test_la_premiere_adresse_d_instance_n_affiche_pas_d_avertissement(self):
        """
        Au premier enregistrement de l'adresse, il n'y a aucun jeton à effacer : pas
        d'avertissement « l'ancien jeton Mastodon est effacé ».
        / First instance URL: no token to clear, so no warning.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        assert not configuration.mastodon_jeton

        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        requete = self._enregistrer_avec_un_nouveau_jeton(
            configuration, "", champs_modifies=["mastodon_url_instance"]
        )

        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "warning" not in niveaux_des_messages

    def test_changer_d_instance_avec_un_jeton_refuse_efface_l_ancien_jeton(self):
        """
        L'adresse change et le nouveau jeton est refusé : l'ancien jeton reste
        effacé. Il ne doit jamais partir vers la nouvelle instance.
        / New URL and refused new token: the old token stays cleared.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.set_jeton_mastodon("jeton-de-l-instance-a")
        configuration.mastodon_nom_du_compte = "@lieu@pouet.example"
        configuration.save()

        configuration.mastodon_url_instance = "https://autre-instance.example"
        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton",
            side_effect=ErreurMastodon("Mastodon a refusé le jeton (HTTP 401)"),
        ):
            requete = self._enregistrer_avec_un_nouveau_jeton(
                configuration,
                "jeton-refuse",
                champs_modifies=["mastodon_url_instance"],
            )

        configuration_relue = ConfigurationReseauxSociaux.objects.get(
            pk=configuration.pk
        )
        assert not configuration_relue.mastodon_jeton
        assert not configuration_relue.mastodon_nom_du_compte
        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "error" in niveaux_des_messages

    def test_un_jeton_refuse_n_est_jamais_enregistre(self):
        """
        Si l'instance refuse le jeton, le jeton n'est pas écrit en base.
        Le reste du formulaire est enregistré, et l'admin voit une erreur.
        / A refused token is never written; the rest of the form is saved.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.jours_avant_le_post = 5

        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton",
            side_effect=ErreurMastodon("Mastodon a refusé le jeton (HTTP 401)"),
        ):
            requete = self._enregistrer_avec_un_nouveau_jeton(
                configuration, "jeton-refuse"
            )

        configuration_relue = ConfigurationReseauxSociaux.objects.get(
            pk=configuration.pk
        )
        assert not configuration_relue.mastodon_jeton
        assert configuration_relue.jours_avant_le_post == 5
        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "error" in niveaux_des_messages

    def test_un_jeton_accepte_est_chiffre_avec_le_compte_et_la_limite(self):
        """
        Si l'instance accepte le jeton : il est chiffré en base, avec le nom
        du compte et la limite de caractères annoncée par l'instance.
        / An accepted token is encrypted, with the account name and the limit.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE

        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton",
            return_value={
                "nom_du_compte": "@lieu@pouet.example",
                "limite_de_caracteres": 1000,
            },
        ):
            self._enregistrer_avec_un_nouveau_jeton(configuration, "jeton-accepte")

        configuration_relue = ConfigurationReseauxSociaux.objects.get(
            pk=configuration.pk
        )
        assert configuration_relue.mastodon_jeton != "jeton-accepte"
        assert configuration_relue.get_jeton_mastodon() == "jeton-accepte"
        assert configuration_relue.mastodon_nom_du_compte == "@lieu@pouet.example"
        assert configuration_relue.mastodon_limite_de_caracteres == 1000

    def test_le_menu_reseaux_sociaux_n_apparait_que_si_le_module_est_actif(self):
        """
        Le lien « Réseaux sociaux » n'existe dans la sidebar que module actif.
        La sidebar affiche un lien par module, rangé dans son domaine.
        / The "Réseaux sociaux" link exists in the sidebar only when the module is on.
        """
        from Administration.admin.dashboard import (
            DOMAINES,
            MODULE_FIELDS,
            get_sidebar_navigation,
        )

        client = self._client_d_un_admin_du_lieu()
        titre_du_module = str(MODULE_FIELDS["module_reseaux_sociaux"]["name"])

        def _liens_de_la_sidebar_par_domaine():
            """Liste les couples (domaine, lien) de la sidebar. / Lists (domain, link) pairs."""
            requete = client.get("/admin/").wsgi_request
            connection.set_tenant(self.tenant)
            navigation = get_sidebar_navigation(requete)
            couples = []
            for groupe in navigation:
                for item in groupe["items"]:
                    couples.append((str(groupe.get("title")), str(item.get("title"))))
            return couples

        # --- Module ÉTEINT : pas de lien / Module OFF: no link ---
        self._poser_l_etat_du_module(False)
        titres_des_liens = [
            titre for _domaine, titre in _liens_de_la_sidebar_par_domaine()
        ]
        assert titre_du_module not in titres_des_liens

        # --- Module ALLUMÉ : le lien apparaît dans « Réseau » / Module ON: link in "Réseau" ---
        self._poser_l_etat_du_module(True)
        couples = _liens_de_la_sidebar_par_domaine()
        assert (str(DOMAINES["lerezo"]["titre"]), titre_du_module) in couples

    def test_la_page_de_configuration_s_ouvre_sans_jamais_afficher_le_jeton(self):
        """
        Module allumé, la page du singleton répond 200. Elle propose le champ
        du nouveau jeton, mais n'affiche ni le jeton en clair ni le jeton chiffré.
        / With the module on, the singleton page answers 200 and never shows the token.
        """
        self._poser_l_etat_du_module(True)
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.set_jeton_mastodon("jeton-tres-secret")
        configuration.save()

        client = self._client_d_un_admin_du_lieu()
        reponse = client.get(
            reverse(
                "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
            )
        )

        assert reponse.status_code == 200
        page = reponse.content.decode()
        assert 'name="nouveau_jeton_mastodon"' in page
        assert 'name="mastodon_jeton"' not in page
        assert "jeton-tres-secret" not in page
        assert configuration.mastodon_jeton not in page

    # --- Le bouton « Tester la connexion » / The "Tester la connexion" button ---

    def _enregistrer_un_jeton_mastodon(self):
        """
        Module actif, instance et jeton chiffré enregistrés : Mastodon est connecté.
        / Module on, instance and encrypted token saved: Mastodon is connected.
        """
        self._poser_l_etat_du_module(True)
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.set_jeton_mastodon("jeton-enregistre")
        configuration.mastodon_nom_du_compte = "@ancien_nom@pouet.example"
        configuration.mastodon_limite_de_caracteres = 500
        configuration.save()
        return configuration

    def test_le_bouton_de_test_est_rattache_au_formulaire_hors_de_la_page(self):
        """
        Avec un jeton enregistré, le bouton « Tester la connexion » est actif et
        appartient au formulaire séparé, rendu hors du formulaire de la page : il n'est
        pas le bouton par défaut de la touche Entrée.
        / With a saved token, the button is active and belongs to the separate form.
        """
        self._enregistrer_un_jeton_mastodon()
        client = self._client_d_un_admin_du_lieu()

        page = client.get(
            reverse(
                "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
            )
        ).content.decode()

        assert 'data-testid="reseaux-sociaux-bouton-tester-mastodon"' in page
        assert 'form="formulaire-tester-mastodon"' in page
        assert 'id="formulaire-tester-mastodon"' in page

    def test_la_route_de_test_refuse_le_get(self):
        """
        Le test envoie des requêtes d'écriture avec le jeton du lieu : un simple lien
        (GET) ne doit pas le déclencher.
        / The test sends write requests with the venue's token: a GET must not run it.
        """
        self._enregistrer_un_jeton_mastodon()
        client = self._client_d_un_admin_du_lieu()

        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton"
        ) as fausse_verification:
            reponse = client.get(
                reverse(
                    "staff_admin:reseaux_sociaux_configurationreseauxsociaux_tester_mastodon"
                )
            )

        assert reponse.status_code == 405
        fausse_verification.assert_not_called()

    def test_un_test_reussi_relit_le_compte_et_affiche_un_succes(self):
        """
        Un test réussi vérifie le jeton EN CLAIR, relit le nom du compte et la limite
        de caractères, puis revient à la page avec un message de succès.
        / A successful test checks the plain token, refreshes the account and the
        limit, and goes back with a success message.
        """
        self._enregistrer_un_jeton_mastodon()
        client = self._client_d_un_admin_du_lieu()

        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton",
            return_value={
                "nom_du_compte": "@nouveau_nom@pouet.example",
                "limite_de_caracteres": 1000,
            },
        ) as fausse_verification:
            reponse = client.post(
                reverse(
                    "staff_admin:reseaux_sociaux_configurationreseauxsociaux_tester_mastodon"
                )
            )

        assert reponse.status_code == 302
        assert reponse["Location"] == reverse(
            "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
        )
        fausse_verification.assert_called_once_with(
            URL_DE_L_INSTANCE, "jeton-enregistre"
        )
        configuration_relue = ConfigurationReseauxSociaux.objects.get()
        assert configuration_relue.mastodon_nom_du_compte == "@nouveau_nom@pouet.example"
        assert configuration_relue.mastodon_limite_de_caracteres == 1000
        niveaux_des_messages = [
            message.level_tag for message in get_messages(reponse.wsgi_request)
        ]
        assert niveaux_des_messages == ["success"]

    def test_un_test_rate_garde_le_jeton_et_affiche_l_erreur(self):
        """
        Un test raté n'efface pas le jeton : l'instance peut être en panne un moment.
        L'admin voit l'erreur de Mastodon.
        / A failed test keeps the token: the instance may be down for a while.
        """
        configuration = self._enregistrer_un_jeton_mastodon()
        jeton_chiffre_avant_le_test = configuration.mastodon_jeton
        client = self._client_d_un_admin_du_lieu()

        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton",
            side_effect=ErreurMastodon("Mastodon a refusé la requête (HTTP 503)"),
        ):
            reponse = client.post(
                reverse(
                    "staff_admin:reseaux_sociaux_configurationreseauxsociaux_tester_mastodon"
                )
            )

        assert reponse.status_code == 302
        configuration_relue = ConfigurationReseauxSociaux.objects.get()
        assert configuration_relue.mastodon_jeton == jeton_chiffre_avant_le_test
        assert configuration_relue.mastodon_nom_du_compte == "@ancien_nom@pouet.example"
        messages_affiches = list(get_messages(reponse.wsgi_request))
        assert [message.level_tag for message in messages_affiches] == ["error"]
        assert "HTTP 503" in str(messages_affiches[0])

    # --- App Instagram du lieu / The venue's Instagram app ---

    def _enregistrer_l_app_instagram(self, configuration, nouvelle_cle, champs_modifies):
        """
        Appelle le save_model de l'admin avec un faux formulaire qui porte la clé
        secrète collée. `champs_modifies` joue le rôle de `form.changed_data`.
        / Calls the admin's save_model with a fake form carrying the pasted secret.
        """
        from Administration.admin.reseaux_sociaux import (
            ConfigurationReseauxSociauxAdmin,
        )

        formulaire_factice = SimpleNamespace(
            cleaned_data={"nouvelle_cle_secrete_instagram": nouvelle_cle},
            changed_data=champs_modifies,
        )
        admin_du_singleton = ConfigurationReseauxSociauxAdmin(
            ConfigurationReseauxSociaux, staff_admin_site
        )
        admin_du_singleton.save_model(
            self._requete_avec_messages(), configuration, formulaire_factice, change=True
        )

    def test_une_cle_secrete_instagram_collee_est_chiffree(self):
        """
        La clé secrète collée est chiffrée en base, et se relit en clair.
        / The pasted secret is encrypted in the database and reads back in clear.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.instagram_id_de_l_app = "1002853442802118"

        self._enregistrer_l_app_instagram(
            configuration, "cle-secrete-de-l-app", champs_modifies=["instagram_id_de_l_app"]
        )

        configuration_relue = ConfigurationReseauxSociaux.objects.get(pk=configuration.pk)
        assert configuration_relue.instagram_cle_secrete_de_l_app != "cle-secrete-de-l-app"
        assert configuration_relue.get_cle_secrete_de_l_app_instagram() == "cle-secrete-de-l-app"
        assert configuration_relue.app_instagram_est_renseignee() is True

    def test_changer_d_app_instagram_sans_nouvelle_cle_efface_l_ancienne(self):
        """
        La clé secrète va avec son app : un nouvel ID d'app sans nouvelle clé efface
        l'ancienne clé, et le bouton de connexion redevient grisé.
        / A new app id without a new secret clears the old secret.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.instagram_id_de_l_app = "1002853442802118"
        configuration.set_cle_secrete_de_l_app_instagram("cle-de-l-ancienne-app")
        configuration.save()

        configuration.instagram_id_de_l_app = "9999999999999999"
        self._enregistrer_l_app_instagram(
            configuration, "", champs_modifies=["instagram_id_de_l_app"]
        )

        configuration_relue = ConfigurationReseauxSociaux.objects.get(pk=configuration.pk)
        assert configuration_relue.instagram_id_de_l_app == "9999999999999999"
        assert not configuration_relue.instagram_cle_secrete_de_l_app
        assert configuration_relue.app_instagram_est_renseignee() is False

    def test_la_page_de_configuration_n_affiche_jamais_la_cle_secrete_instagram(self):
        """
        La page propose le champ de la nouvelle clé, mais n'affiche ni la clé en clair
        ni la clé chiffrée. Elle affiche l'adresse de retour à déclarer chez Meta.
        / The page offers the new-secret field but never shows the secret.
        """
        self._poser_l_etat_du_module(True)
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.instagram_id_de_l_app = "1002853442802118"
        configuration.set_cle_secrete_de_l_app_instagram("cle-tres-secrete")
        configuration.save()

        client = self._client_d_un_admin_du_lieu()
        reponse = client.get(
            reverse("staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist")
        )

        assert reponse.status_code == 200
        page = reponse.content.decode()
        assert 'name="nouvelle_cle_secrete_instagram"' in page
        assert 'name="instagram_cle_secrete_de_l_app"' not in page
        assert "cle-tres-secrete" not in page
        assert configuration.instagram_cle_secrete_de_l_app not in page
        assert "/reseaux-sociaux/instagram/retour/" in page

    def test_la_page_de_configuration_ne_propose_pas_de_supprimer(self):
        """
        La configuration est un singleton : sa page ne propose pas de la supprimer.
        / The configuration is a singleton: its page offers no delete button.
        """
        self._poser_l_etat_du_module(True)
        configuration = ConfigurationReseauxSociaux.get_solo()

        client = self._client_d_un_admin_du_lieu()
        reponse = client.get(
            reverse(
                "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
            )
        )

        assert reponse.status_code == 200
        adresse_de_suppression = reverse(
            "staff_admin:reseaux_sociaux_configurationreseauxsociaux_delete",
            args=[configuration.pk],
        )
        assert adresse_de_suppression not in reponse.content.decode()

    def test_la_page_du_module_liste_la_configuration_et_les_publications(self):
        """
        Le module a deux pages : son lien dans la sidebar mène à sa page, sans onglets,
        qui liste la configuration et les publications.
        / Two-page module: its page lists the configuration and the publications.
        """
        self._poser_l_etat_du_module(True)
        client = self._client_d_un_admin_du_lieu()

        reponse = client.get(reverse("staff_admin:page_de_module", args=["reseaux_sociaux"]))

        assert reponse.status_code == 200
        page = reponse.content.decode()
        assert 'data-testid="module-tab-categories"' not in page
        assert reverse(
            "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
        ) in page
        assert reverse("staff_admin:reseaux_sociaux_publication_changelist") in page

    def test_la_liste_des_publications_ne_montre_que_celles_du_lieu(self):
        """
        La liste des publications répond 200, montre celles du lieu avec leur lien et
        leur message d'erreur, et jamais celles d'un autre lieu (app de tenant : une
        table par schéma). Elle est en lecture seule : pas d'ajout.
        / The publications list shows this venue's publications only, read-only.
        """
        from datetime import timedelta

        from django.utils import timezone
        from django_tenants.utils import tenant_context

        from BaseBillet.models import Event
        from Customers.models import Client
        from reseaux_sociaux.models import Publication

        self._poser_l_etat_du_module(True)
        evenement_du_lieu = Event.objects.create(
            name="TEST_publications evenement du lieu",
            datetime=timezone.now() + timedelta(days=10),
        )
        Publication.objects.create(
            event=evenement_du_lieu,
            reseau=Publication.RESEAU_MASTODON,
            format=Publication.FORMAT_POST,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now(),
            etat=Publication.ETAT_ECHEC,
            message_d_erreur="Le jeton Mastodon est refusé",
        )
        Publication.objects.create(
            event=evenement_du_lieu,
            reseau=Publication.RESEAU_INSTAGRAM,
            format=Publication.FORMAT_POST,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now(),
            etat=Publication.ETAT_PUBLIEE,
            url="https://www.instagram.com/p/publication-du-lieu/",
        )

        # Une publication dans un autre lieu (`lespass`), dans la même transaction :
        # elle disparaît au rollback du test.
        # / A publication in another venue, rolled back with the test.
        autre_lieu = Client.objects.get(schema_name="lespass")
        with tenant_context(autre_lieu):
            evenement_d_un_autre_lieu = Event.objects.create(
                name="TEST_publications evenement d'un autre lieu",
                datetime=timezone.now() + timedelta(days=10),
            )
            Publication.objects.create(
                event=evenement_d_un_autre_lieu,
                reseau=Publication.RESEAU_MASTODON,
                format=Publication.FORMAT_POST,
                moment=Publication.MOMENT_AVANT,
                date_prevue=timezone.now(),
            )
        connection.set_tenant(self.tenant)

        # « Tous » : par défaut, la liste cache les publications passées déjà publiées.
        # / "All": by default the list hides past published ones.
        client = self._client_d_un_admin_du_lieu()
        reponse = client.get(
            reverse("staff_admin:reseaux_sociaux_publication_changelist")
            + "?date_publication=tous"
        )

        assert reponse.status_code == 200
        page = reponse.content.decode()
        assert "TEST_publications evenement du lieu" in page
        assert "Le jeton Mastodon est refusé" in page
        assert 'href="https://www.instagram.com/p/publication-du-lieu/"' in page
        assert "TEST_publications evenement d&#x27;un autre lieu" not in page
        assert "TEST_publications evenement d'un autre lieu" not in page

        reponse_d_ajout = client.get(reverse("staff_admin:reseaux_sociaux_publication_add"))
        assert reponse_d_ajout.status_code == 403
